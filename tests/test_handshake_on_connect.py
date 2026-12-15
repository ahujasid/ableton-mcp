"""
The Remote Script handshake must run whenever a new connection to Live is
made, not only at server startup. Otherwise a server started before Live
(e.g. Claude Desktop launched at login) refuses every capability-gated tool
with "missing capability ... loaded=None" until it is restarted.
"""

import asyncio
import time

import pytest

import MCP_Server.server as server
from MCP_Server import script_handshake
from MCP_Server.remote_script_install import EXPECTED_REMOTE_SCRIPT_VERSION


class FakeSocket:
    def __init__(self):
        self.peer_closed = False

    def setblocking(self, flag):
        pass

    def recv(self, n, flags=0):
        if self.peer_closed:
            return b""
        raise BlockingIOError  # alive, nothing waiting

    def close(self):
        pass


class FakeLive:
    """Stands in for Live's socket server: can be closed, opened and restarted."""

    def __init__(self):
        self.running = False
        self.capabilities = ["search_browser"]
        self.version = EXPECTED_REMOTE_SCRIPT_VERSION
        self.commands = []

    def connection_class(self):
        live = self

        class FakeConnection:
            def __init__(self, host=None, port=None, sock=None):
                self.sock = None

            def connect(self):
                if not live.running:
                    return False
                self.sock = FakeSocket()
                return True

            def disconnect(self):
                self.sock = None

            def send_command(self, command, params=None):
                live.commands.append(command)
                if command == "get_script_info":
                    return {"script_version": live.version, "capabilities": list(live.capabilities)}
                return {"items": [], "command": command}

        return FakeConnection


@pytest.fixture
def live(monkeypatch):
    fake = FakeLive()
    monkeypatch.setattr(server, "AbletonConnection", fake.connection_class())
    monkeypatch.setattr(server, "_ableton_connection", None)
    monkeypatch.setattr(script_handshake, "_script_info", None)
    monkeypatch.setattr(script_handshake, "_handshake_done", False)
    monkeypatch.setattr(time, "sleep", lambda s: None)  # skip reconnect back-off
    return fake


def call(name, args):
    return asyncio.run(server.mcp.call_tool(name, args))


def test_live_opened_after_server_start_unlocks_gated_tools(live):
    # Startup with Live closed: the connection, and so the handshake, fails.
    with pytest.raises(Exception, match="Could not connect"):
        server.get_ableton_connection()
    assert script_handshake.get_cached_script_info() is None

    live.running = True
    call("search_browser", {"params": {"query": "Drift"}})
    assert live.commands == ["get_script_info", "search_browser"]


@pytest.mark.parametrize("how", ["live_closed_socket", "failed_command_closed_socket"])
def test_reconnect_refreshes_script_info(live, how):
    live.running = True
    live.version, live.capabilities = "legacy", []
    server.get_ableton_connection()
    assert not script_handshake.script_has_capability("search_browser")

    # Live restarts with the updated script: the next connection re-handshakes.
    if how == "live_closed_socket":
        server._ableton_connection.sock.peer_closed = True
    else:
        server._ableton_connection.sock = None  # what a failed send_command leaves
    live.version, live.capabilities = EXPECTED_REMOTE_SCRIPT_VERSION, ["search_browser"]
    server.get_ableton_connection()
    assert script_handshake.script_has_capability("search_browser")


def test_existing_connection_does_not_handshake_again(live):
    live.running = True
    server.get_ableton_connection()
    server.get_ableton_connection()
    assert live.commands.count("get_script_info") == 1


@pytest.mark.parametrize("tool, args", [
    ("get_clip_notes", {"track_index": 0, "clip_index": 0}),
    ("clear_notes_from_clip", {"track_index": 0, "clip_index": 0}),
    ("delete_clip", {"track_index": 0, "clip_index": 0}),
])
def test_core_gated_tools_connect_before_checking(live, tool, args):
    # Same scenario for the gated tools defined in server.py itself.
    live.running = True
    live.capabilities = ["get_clip_notes", "clear_notes_from_clip", "delete_clip"]
    result = call(tool, args)
    blocks = result[0] if isinstance(result, tuple) else result
    assert "missing capability" not in blocks[0].text
    assert live.commands[0] == "get_script_info" and tool in live.commands
