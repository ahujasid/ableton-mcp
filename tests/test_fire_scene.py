import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


def test_fire_needs_identity_and_launches(monkeypatch, tmp_path):
    rs = _load_script_module(); inst = make_instance(rs)
    fired = []
    scene = types.SimpleNamespace(name='Chorus', fire=lambda: fired.append(1))
    inst._song = types.SimpleNamespace(scenes=[scene])
    with pytest.raises(rs.CommandFailure): inst._cmd_fire_scene({'scene_index': 0})
    sid = inst._identity_for(scene)
    assert inst._cmd_fire_scene({'scene_index': 0, 'scene_id': sid}) == {'fire_requested': True, 'scene_index': 0, 'name': 'Chorus'}
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"playback": false}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    assert inst._execute_command({'type': 'fire_scene', 'params': {'scene_index': 0, 'scene_id': sid}})['error']['code'] == 'safety_refused'
    assert fired == [1]


def test_unknown_field_is_refused_before_fire():
    rs = _load_script_module(); inst = make_instance(rs)
    fired = []
    scene = types.SimpleNamespace(name='Chorus', fire=lambda: fired.append(1))
    inst._song = types.SimpleNamespace(scenes=[scene])
    sid = inst._identity_for(scene)
    with pytest.raises(ValueError, match='Unknown scene field'):
        inst._cmd_fire_scene({'scene_index': 0, 'scene_id': sid, 'force_legato': True})
    assert fired == []
