import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Clip:
    is_midi_clip, is_audio_clip, looping, loop_start, start_marker, muted, color_index, launch_mode = True, False, True, 0.0, 0.0, False, 0, 0
    def __init__(self): self.length = self.loop_end = self.end_marker = 4.0; self.calls = []
    def quantize(self, grid, amount): self.calls.append(('quantize', grid, amount))
    def duplicate_loop(self): self.length = self.loop_end = 8.0
    def crop(self): self.calls.append('crop')


def _safety(monkeypatch, tmp_path, text):
    path = tmp_path / 'safety.json'; path.write_text(text)
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))


@pytest.fixture
def setup(monkeypatch, tmp_path):
    _safety(monkeypatch, tmp_path, '{"allow": {"delete": true}}')
    rs = _load_script_module(); inst = make_instance(rs)
    clip = Clip(); track = types.SimpleNamespace(name='T', clip_slots=[types.SimpleNamespace(has_clip=True, clip=clip)])
    inst._song = types.SimpleNamespace(tracks=[track], file_path='')
    return rs, inst, clip, {'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}


def test_quantize_duplicate_crop(setup):
    rs, inst, clip, ids = setup
    inst._cmd_edit_clip(dict(ids, action='quantize', grid='1/8T', amount=.5)).poll()
    assert clip.calls == [('quantize', 3, .5)]
    assert inst._cmd_edit_clip(dict(ids, action='duplicate_loop')).poll()['length'] == 8
    inst._cmd_edit_clip(dict(ids, action='crop')).poll()
    assert clip.calls[-1] == 'crop'


def test_bad_edits_refused(setup):
    rs, inst, clip, ids = setup
    for bad in ({'action': 'quantize', 'grid': 'None'}, {'action': 'quantize', 'amount': 0}, {'action': 'shred'},
                {'action': 'crop', 'grid': '1/4'}, {'action': 'duplicate_loop', 'amount': 1}, {'action': 'quantize', 'swing': 1}):
        with pytest.raises(ValueError): inst._cmd_edit_clip(dict(ids, **bad))
    clip.is_midi_clip, clip.is_audio_clip = False, True
    with pytest.raises(ValueError, match='MIDI'): inst._cmd_edit_clip(dict(ids, action='duplicate_loop'))
    clip.is_midi_clip, clip.is_audio_clip = True, False
    clip.duplicate_loop = lambda: None
    with pytest.raises(rs.CommandFailure): inst._cmd_edit_clip(dict(ids, action='duplicate_loop')).poll()
    assert clip.calls == []


def test_crop_is_a_delete(setup, monkeypatch, tmp_path):
    rs, inst, clip, ids = setup
    _safety(monkeypatch, tmp_path, '{}')
    inst._song.file_path = '/songs/saved.als'
    out = inst._execute_command({'type': 'edit_clip', 'params': dict(ids, action='crop')})
    assert out['error']['code'] == 'safety_refused' and 'delete' in out['message']
    assert clip.calls == []
    # quantize stays an edit and runs under the same default policy
    inst._execute_command({'type': 'edit_clip', 'params': dict(ids, action='quantize')}).poll()
    assert clip.calls == [('quantize', 5, 1.0)]
