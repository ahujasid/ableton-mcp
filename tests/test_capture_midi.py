import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


def test_capture_only_when_live_has_midi():
    rs = _load_script_module(); inst = make_instance(rs)
    calls = []
    inst._song = types.SimpleNamespace(can_capture_midi=False, capture_midi=lambda: calls.append(1))
    with pytest.raises(rs.CommandFailure): inst._cmd_capture_midi({})
    with pytest.raises(ValueError): inst._cmd_capture_midi({"x": 1})
    inst._song.can_capture_midi = True
    assert inst._cmd_capture_midi({}) == {"capture_requested": True} and calls == [1]


def test_capture_is_structure(monkeypatch, tmp_path):
    rs = _load_script_module(); inst = make_instance(rs)
    calls = []
    inst._song = types.SimpleNamespace(can_capture_midi=True, capture_midi=lambda: calls.append(1), file_path='')
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"structure": false}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    out = inst._execute_command({'type': 'capture_midi', 'params': {}})
    assert out['error']['code'] == 'safety_refused' and 'structure' in out['message'] and calls == []
