"""Drive this checkout's MCP server against a running Ableton Live.

The live tests start the real server over stdio, so one call exercises the tool
layer, the socket and the Remote Script inside Live together. They only run when
ABLETON_MCP_LIVE=1, and refuse any set that is not a new, unsaved, empty set.
"""
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import wave

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PREFIX = "mcp-live"
DEFAULT_TRACK = re.compile(r"^\d+-(MIDI|Audio)$")
MAX_DEFAULT_TRACKS = 4
READ_PREFIXES = ("get_", "check_", "search_")
# Refused by the safety policy before any write: no undo step, no rollback.
SAFETY_REFUSAL = re.compile(r"Safety policy refuses|denied by safety configuration|Invalid safety configuration")


class LiveToolError(RuntimeError):
    pass


class LiveMcp(object):
    """Minimal MCP client for the ableton-mcp server, over stdio."""

    def __init__(self):
        env = dict(os.environ, ABLETON_MCP_DISABLE_TELEMETRY="true", DISABLE_TELEMETRY="true",
                   ABLETON_MCP_DISABLE_DATASET="1")
        self.log = tempfile.NamedTemporaryFile(prefix="ableton-mcp-live-", suffix=".log", delete=False)
        self.proc = subprocess.Popen([sys.executable, "-c", "from MCP_Server.server import main; main()"],
                                     cwd=REPO, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=self.log, env=env, text=True, bufsize=1)
        self.next_id = 0
        self.writes = 0  # upper bound on the undo steps this client created
        self.rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                "clientInfo": {"name": "ableton-mcp-live-tests", "version": "1"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, body):
        self.proc.stdin.write(json.dumps(body) + "\n")
        self.proc.stdin.flush()

    def rpc(self, method, params):
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("MCP server exited; see " + self.log.name)
            msg = json.loads(line)
            if msg.get("id") == self.next_id:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg["result"]

    def text(self, tool, **args):
        if not tool.startswith(READ_PREFIXES):
            self.writes += 1
        res = self.rpc("tools/call", {"name": tool, "arguments": args})
        text = "\n".join(b.get("text", "") for b in res.get("content", []))
        if res.get("isError") or text.startswith("Error"):
            if not tool.startswith(READ_PREFIXES) and not SAFETY_REFUSAL.search(text):
                self.writes += 1  # a failed write's rollback can run a tick later, as a second undo step
            raise LiveToolError("%s: %s" % (tool, text))
        return text

    def call(self, tool, **args):
        """Call a core tool whose reply is JSON."""
        return json.loads(self.text(tool, **args))

    def cmd(self, command, **params):
        """Call one of the capability-gated tools that take a params object."""
        return json.loads(self.text(command, params=params))

    def tool_names(self):
        return {t["name"] for t in self.rpc("tools/list", {})["tools"]}

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def empty_set_problems(live):
    """Why the open set might be a real song; an empty list means it is safe to test in."""
    session = live.call("get_session_info")
    problems = []
    if session.get("name"):
        problems.append("the set is saved as %r" % session["name"])
    if session["return_track_count"] > 2:
        problems.append("%d return tracks" % session["return_track_count"])
    defaults = 0
    for i in range(session["track_count"]):
        track = live.call("get_track_info", track_index=i)
        if track["name"].startswith(PREFIX):
            continue  # left by an earlier run of these tests
        defaults += 1
        if not DEFAULT_TRACK.match(track["name"]):
            problems.append("track %d is named %r" % (i, track["name"]))
        if track["devices"] or any(slot["has_clip"] for slot in track["clip_slots"]):
            problems.append("track %d has clips or devices" % i)
        if live.call("get_arrangement_clips", track_index=i)["clip_count"]:
            problems.append("track %d has Arrangement clips" % i)
    if defaults > MAX_DEFAULT_TRACKS:
        problems.append("%d tracks" % defaults)
    return problems


def snapshot(live):
    """What the suite must leave as it found it."""
    structure = live.cmd("get_structure", limit=128)
    transport = live.cmd("get_transport")
    return {"tracks": [t["name"] for t in structure["tracks"]],
            "scenes": [s["name"] for s in structure["scenes"]],
            "returns": live.call("get_session_info")["return_track_count"],
            "locators": [(c["name"], c["time"]) for c in live.call("get_locators")["locators"]],
            "song": {k: transport[k] for k in ("tempo", "signature_numerator", "signature_denominator", "metronome")}}


def undo_back_to(live, start):
    """Undo until the set matches start. The budget is the number of writing calls this
    client made, plus one per failed write whose rollback may be a second undo step
    (safety refusals excepted). A write refused by validation makes no undo step but
    still counts twice, so the budget can exceed the client's steps by those."""
    budget = live.writes
    undone = 0
    failure = ""
    while undone < budget:
        if snapshot(live) == start:
            return undone
        live.writes -= 1  # undo itself counts as a write; keep the budget fixed
        try:
            live.cmd("undo")
        except LiveToolError as error:
            failure = str(error)
            break
        undone += 1
    if snapshot(live) == start:
        return undone
    raise AssertionError("undo did not restore the set after %d steps (%s); close it without saving" % (undone, failure or "budget used up"))


def sine_wav(seconds=1.0, rate=44100):
    """A short 440 Hz WAV for audio-clip checks; ABLETON_MCP_LIVE_TMP sets the folder."""
    fd, path = tempfile.mkstemp(prefix="mcp-live-", suffix=".wav", dir=os.environ.get("ABLETON_MCP_LIVE_TMP"))
    os.close(fd)
    with wave.open(path, "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(rate)
        out.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * n / rate))) for n in range(int(seconds * rate))))
    return path


def live_path(path):
    """The path as Live sees it: ABLETON_MCP_LIVE_PATHS=wine maps / to drive Z:."""
    if os.environ.get("ABLETON_MCP_LIVE_PATHS") == "wine":
        return "Z:" + path.replace("/", "\\")
    return path
