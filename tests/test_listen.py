"""
Tests for the listen tool (MCP_Server.listen + server.listen).

ffmpeg and codex are faked, so these run anywhere: no Ableton, no BlackHole,
no network. One opt-in test at the bottom calls the real Codex CLI:

    ABLETON_MCP_LIVE_CODEX=1 uv run pytest -v tests/test_listen.py -k live
"""

import asyncio
import base64
import math
import os
import shutil
import struct
import subprocess
import wave

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import AudioContent, TextContent

from MCP_Server import audio, listen

DEVICE_LIST = """\
[AVFoundation indev @ 0x1] AVFoundation audio devices:
[AVFoundation indev @ 0x1] [0] BlackHole 2ch
"""


def write_wav(path, seconds=0.25, rate=24000, freq=440.0):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"".join(
            struct.pack("<h", int(0.5 * 32767 * math.sin(2 * math.pi * freq * i / rate)))
            for i in range(int(seconds * rate))
        ))


class FakeTools:
    """Stands in for ffmpeg and codex: records each command and writes the
    files they would have written."""

    def __init__(self):
        self.calls = []
        self.critique = "Dark saw bass around A1. Open the filter to ~2.5 kHz."
        self.codex_returncode = 0

    def run(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        if "-list_devices" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", DEVICE_LIST)
        if cmd[0].endswith("codex"):
            out = cmd[cmd.index("-o") + 1]
            if self.codex_returncode == 0:
                with open(out, "w") as f:
                    f.write(self.critique)
            return subprocess.CompletedProcess(cmd, self.codex_returncode, "", "codex: boom")
        write_wav(next(a for a in reversed(cmd) if a.endswith(".wav")))  # the output path
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def ffmpeg_calls(self):
        return [c for c, _ in self.calls if c[0].endswith("ffmpeg") and "-list_devices" not in c]

    def sox_calls(self):
        return [c for c, _ in self.calls if c[0].endswith("sox")]

    def audio_calls(self):
        return self.ffmpeg_calls() + self.sox_calls()

    def codex_calls(self):
        return [c for c, _ in self.calls if c[0].endswith("codex")]


@pytest.fixture
def tools(monkeypatch, tmp_path):
    fake = FakeTools()
    monkeypatch.setattr(audio.sys, "platform", "darwin")
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/local/bin/{name}")
    monkeypatch.setattr(subprocess, "run", fake.run)
    monkeypatch.setenv("ABLETON_MCP_CLIP_DIR", str(tmp_path / "clips"))
    return fake


def arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


# --------------------------------------------------------------------------
# capture
# --------------------------------------------------------------------------

def test_capture_records_short_mono_24k_clip_and_keeps_it(tools, tmp_path):
    path = listen.capture_clip(4)
    cmd = tools.sox_calls()[-1]
    assert arg(cmd, "-c") == "1"
    assert arg(cmd, "-r") == "24000"
    assert arg(cmd, "trim") == "0" and cmd[-1] == "4.000"
    assert os.path.dirname(path) == str(tmp_path / "clips")
    # Not owned by the temp-file cleanup that analyze_audio and atexit use.
    audio._cleanup_all()
    assert os.path.exists(path)


@pytest.mark.parametrize("seconds", [0, 10.5, 30, float("nan"), True])
def test_capture_rejects_long_or_bad_durations_before_recording(tools, seconds):
    with pytest.raises(ValueError):
        listen.capture_clip(seconds)
    assert tools.audio_calls() == []


def test_record_audio_defaults_are_unchanged(tools, tmp_path):
    out = audio.record(2, out_path=str(tmp_path / "x.wav"))
    cmd = tools.sox_calls()[-1]
    assert (arg(cmd, "-c"), arg(cmd, "-r")) == ("2", "44100")
    audio._cleanup_all()
    assert not os.path.exists(out)  # still a temp recording, cleaned at exit


def test_old_clips_are_pruned(tools, monkeypatch):
    monkeypatch.setattr(listen, "MAX_KEPT_CLIPS", 3)
    paths = [listen.capture_clip(1) for _ in range(5)]
    left = sorted(p for p in os.listdir(listen.clip_dir()) if p.endswith(".wav"))
    assert len(left) == 3
    assert os.path.basename(paths[-1]) in left


def test_reference_is_trimmed_to_a_short_mono_clip(tools, tmp_path):
    ref = tmp_path / "reference.wav"
    write_wav(ref, seconds=1, rate=44100)
    out = listen.prepare_reference(str(ref))
    cmd = tools.ffmpeg_calls()[-1]
    assert arg(cmd, "-i") == str(ref)
    assert (arg(cmd, "-ac"), arg(cmd, "-ar"), arg(cmd, "-t")) == ("1", "24000", "10.000")
    assert os.path.dirname(out) == str(listen.clip_dir())


def test_missing_reference_is_an_error(tools, tmp_path):
    with pytest.raises(FileNotFoundError):
        listen.prepare_reference(str(tmp_path / "nope.wav"))


# --------------------------------------------------------------------------
# critique (codex faked)
# --------------------------------------------------------------------------

def test_critique_runs_codex_read_only_with_the_clip(tools, tmp_path):
    clip = tmp_path / "clip.wav"
    write_wav(clip)
    text = listen.critique(str(clip), target="bright plucky lead around A4")
    assert text == tools.critique
    cmd = tools.codex_calls()[-1]
    assert cmd[1] == "exec"
    assert arg(cmd, "-m") == listen.DEFAULT_MODEL
    assert arg(cmd, "-s") == "read-only"
    assert "--ephemeral" in cmd
    assert arg(cmd, "-C") == str(tmp_path)
    prompt = cmd[-1]
    assert "clip.wav" in prompt and "bright plucky lead around A4" in prompt
    assert listen.CANNOT_HEAR in prompt
    kwargs = tools.calls[-1][1]
    assert kwargs["stdin"] is subprocess.DEVNULL and kwargs["timeout"] > 0


def test_critique_mentions_reference(tools, tmp_path):
    clip, ref = tmp_path / "clip.wav", tmp_path / "ref.wav"
    write_wav(clip), write_wav(ref)
    listen.critique(str(clip), reference_path=str(ref))
    prompt = tools.codex_calls()[-1][-1]
    assert str(ref) in prompt


def test_earlier_clip_is_recognised_as_previous_take(tools, tmp_path):
    earlier = listen.capture_clip(2)
    assert listen.is_previous_take(earlier)
    other = tmp_path / "reference.wav"
    write_wav(other)
    assert not listen.is_previous_take(str(other))
    assert not listen.is_previous_take("")


def test_prompt_compares_against_previous_take(tools, tmp_path):
    clip = tmp_path / "clip.wav"
    write_wav(clip)
    listen.critique(str(clip), target="plucky stab", reference_path="/clips/before.wav", reference_is_previous=True)
    prompt = tools.codex_calls()[-1][-1]
    assert "previous take" in prompt and "/clips/before.wav" in prompt
    assert "improved" in prompt and "worse" in prompt


def test_prompt_treats_other_files_as_target_reference(tools, tmp_path):
    clip = tmp_path / "clip.wav"
    write_wav(clip)
    listen.critique(str(clip), reference_path="/music/ref.wav")
    prompt = tools.codex_calls()[-1][-1]
    assert "previous take" not in prompt and "/music/ref.wav" in prompt


def test_listen_passes_earlier_clip_straight_through(tools):
    import MCP_Server.server as server
    earlier = listen.capture_clip(2)
    before = len(tools.audio_calls())
    asyncio.run(server.listen(None, seconds=2, reference_path=earlier))
    # One call for the new recording; no transcode of the earlier take.
    assert len(tools.audio_calls()) == before + 1
    prompt = tools.codex_calls()[-1][-1]
    assert "previous take" in prompt and earlier in prompt


def test_critique_reports_when_model_cannot_hear(tools, tmp_path):
    clip = tmp_path / "clip.wav"
    write_wav(clip)
    tools.critique = listen.CANNOT_HEAR
    with pytest.raises(RuntimeError, match="could not hear"):
        listen.critique(str(clip))


def test_critique_surfaces_codex_failure(tools, tmp_path):
    clip = tmp_path / "clip.wav"
    write_wav(clip)
    tools.codex_returncode = 1
    with pytest.raises(RuntimeError, match="codex exec failed"):
        listen.critique(str(clip))


def test_critique_without_codex(tools, monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="codex login"):
        listen.critique(str(tmp_path / "clip.wav"))


# --------------------------------------------------------------------------
# the MCP tool
# --------------------------------------------------------------------------

def test_listen_audio_mode_returns_an_audio_block(tools):
    import MCP_Server.server as server
    result = asyncio.run(server.listen(None, seconds=2, mode="audio"))
    text, clip = result
    assert isinstance(text, TextContent) and isinstance(clip, AudioContent)
    assert clip.mimeType == "audio/wav"
    path = text.text.split("Kept clip: ", 1)[1].split()[0]
    with open(path, "rb") as f:
        assert base64.b64decode(clip.data) == f.read()
    assert tools.codex_calls() == []


def test_listen_critique_mode_returns_text(tools):
    import MCP_Server.server as server
    result = asyncio.run(server.listen(None, seconds=2, target="warm pad"))
    assert isinstance(result, str)
    assert tools.critique in result and "Kept clip: " in result
    assert "warm pad" in tools.codex_calls()[-1][-1]


def test_listen_rejects_bad_mode_before_recording(tools):
    import MCP_Server.server as server
    with pytest.raises(ToolError, match="mode"):
        asyncio.run(server.listen(None, seconds=2, mode="both"))
    assert tools.audio_calls() == []


def test_listen_runs_off_the_event_loop(tools, monkeypatch):
    import MCP_Server.server as server
    used = []
    real = asyncio.to_thread

    async def spy(func, *args, **kwargs):
        used.append(func)
        return await real(func, *args, **kwargs)

    monkeypatch.setattr(server.asyncio, "to_thread", spy)
    asyncio.run(server.listen(None, seconds=2))
    assert listen.capture_clip in used and listen.critique in used


# --------------------------------------------------------------------------
# opt-in: real Codex
# --------------------------------------------------------------------------

@pytest.mark.skipif(os.environ.get("ABLETON_MCP_LIVE_CODEX") != "1",
                    reason="set ABLETON_MCP_LIVE_CODEX=1 to call the real Codex CLI")
def test_live_codex_hears_a_tone(tmp_path):
    clip = tmp_path / "tone.wav"
    write_wav(clip, seconds=3, freq=440.0)
    text = listen.critique(str(clip), target="describe the pitch")
    assert listen.CANNOT_HEAR not in text
    assert "440" in text or "A4" in text
