import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


def test_clear_all(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    clip = M(is_midi_clip=True, has_envelopes=True)
    clip.clear_all_envelopes = lambda: setattr(clip, 'has_envelopes', False)
    track = M(name='T', clip_slots=[M(has_clip=True, clip=clip)])
    inst._song = M(tracks=[track], file_path='')
    ids = {'track_index': 0, 'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}
    with pytest.raises(ValueError): inst._cmd_clear_clip_envelope(dict(ids, all=True, mixer='volume'))
    assert inst._cmd_clear_clip_envelope(dict(ids, all=True)).poll() == {'cleared': 'all'}
    with pytest.raises(ValueError, match='no envelopes'): inst._cmd_clear_clip_envelope(dict(ids, all=True))


def _clip_setup(monkeypatch, tmp_path, clip):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    track = M(name='T', clip_slots=[M(has_clip=True, clip=clip)])
    inst._song = M(tracks=[track], file_path='')
    ids = {'track_index': 0, 'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}
    return rs, inst, ids


def test_clear_all_refuses_any_parameter_field(monkeypatch, tmp_path):
    cleared = []
    clip = M(is_midi_clip=True, has_envelopes=True, clear_all_envelopes=lambda: cleared.append(1))
    rs, inst, ids = _clip_setup(monkeypatch, tmp_path, clip)
    for extra in ({'send_index': 0}, {'device_id': 'x'}, {'parameter_id': 'x'}):
        with pytest.raises(ValueError, match='not both'): inst._cmd_clear_clip_envelope(dict(ids, all=True, **extra))
    assert cleared == []


def test_clear_all_needs_has_envelopes(monkeypatch, tmp_path):
    cleared = []
    clip = M(is_midi_clip=True, clear_all_envelopes=lambda: cleared.append(1))
    rs, inst, ids = _clip_setup(monkeypatch, tmp_path, clip)
    with pytest.raises(ValueError, match='unsupported'): inst._cmd_clear_clip_envelope(dict(ids, all=True))
    assert cleared == []
