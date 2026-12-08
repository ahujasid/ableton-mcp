"""The installer must not crash when stdout can't encode non-ASCII (cp1252 pipe/console)."""
import io
import sys

from MCP_Server import remote_script_install


def _cp1252_stream():
    return io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")


def test_install_survives_cp1252_stdout(tmp_path, monkeypatch):
    monkeypatch.delenv("ABLETON_MCP_SKIP_SCRIPT_INSTALL", raising=False)
    out, err = _cp1252_stream(), _cp1252_stream()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    # A non-ASCII target path as well, like a Cyrillic Windows user name.
    target = tmp_path / "разUser" / "Remote Scripts"
    rc = remote_script_install.main(["--target", str(target)])

    assert rc == 0
    assert (target / "AbletonMCP" / "__init__.py").exists()
    out.flush()
    printed = out.buffer.getvalue().decode("cp1252")
    assert "installed:" in printed
    assert "Preferences -> Link/Tempo/MIDI -> Control Surface" in printed
