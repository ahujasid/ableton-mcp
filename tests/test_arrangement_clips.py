import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Clip:
    is_midi_clip, is_audio_clip, looping, loop_start, start_marker, muted, color_index, launch_mode = True, False, False, 0.0, 0.0, False, 0, 0
    def __init__(self, start, length): self.start_time, self.length, self.loop_end, self.end_marker, self.name = start, length, length, length, ''


class Track:
    name, has_midi_input, has_audio_input = 'T', True, False
    def __init__(self): self.arrangement_clips, self.clip_slots = [], []
    def create_midi_clip(self, start, length): self.arrangement_clips.append(Clip(start, length))
    def delete_clip(self, clip): self.arrangement_clips = [c for c in self.arrangement_clips if c is not clip]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    track = Track(); inst._song = types.SimpleNamespace(tracks=[track], file_path='')
    return rs, inst, track, inst._identity_for(track)


def test_create_and_delete(setup):
    rs, inst, track, tid = setup
    out = inst._cmd_create_arrangement_clip({'track_index': 0, 'target_id': tid, 'start_time': 8, 'length': 4, 'name': 'Verse'}).poll()
    assert (out['clip_index'], out['start_time'], out['name'], out['length']) == (0, 8, 'Verse', 4)
    assert inst._cmd_delete_arrangement_clip({'track_index': 0, 'target_id': tid, 'clip_index': 0, 'clip_id': out['target_id']}).poll() == {'deleted': True}
    assert track.arrangement_clips == []


def test_refusals(setup):
    rs, inst, track, tid = setup
    for bad in ({'start_time': -1}, {'length': 0}, {'file_path': 'a.wav'}, {'bogus': 1}):
        with pytest.raises(ValueError): inst._cmd_create_arrangement_clip(dict(bad, track_index=0, target_id=tid))
    track.create_midi_clip(0, 4)
    with pytest.raises(rs.CommandFailure): inst._cmd_delete_arrangement_clip({'track_index': 0, 'target_id': tid, 'clip_index': 0})
    track.delete_clip = lambda clip: None
    cid = inst._identity_for(track.arrangement_clips[0])
    with pytest.raises(rs.CommandFailure): inst._cmd_delete_arrangement_clip({'track_index': 0, 'target_id': tid, 'clip_index': 0, 'clip_id': cid}).poll()


def test_create_is_a_structure_command(setup, monkeypatch, tmp_path):
    rs, inst, track, tid = setup
    path = tmp_path / 'no-structure.json'; path.write_text('{"allow": {"structure": false}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    with pytest.raises(rs.CommandFailure, match='structure'): inst._check_safety('create_arrangement_clip')


def test_failed_naming_removes_the_new_clip(setup, monkeypatch):
    rs, inst, track, tid = setup
    monkeypatch.setattr(Clip, 'name', property(lambda self: '', lambda self, value: (_ for _ in ()).throw(RuntimeError('read-only'))), raising=False)
    monkeypatch.setattr(Clip, '__init__', lambda self, start, length: self.__dict__.update(start_time=start, length=length, loop_end=length, end_marker=length))
    with pytest.raises(RuntimeError): inst._cmd_create_arrangement_clip({'track_index': 0, 'target_id': tid, 'length': 4, 'name': 'Verse'})
    assert track.arrangement_clips == []


def test_failed_readback_removes_the_new_clip(setup):
    rs, inst, track, tid = setup
    op = inst._cmd_create_arrangement_clip({'track_index': 0, 'target_id': tid, 'length': 4})
    track.arrangement_clips = list(track.arrangement_clips)
    owned = track.arrangement_clips[0]
    track.arrangement_clips.remove(owned)  # the clip vanished before the readback
    with pytest.raises(rs.CommandFailure, match='no longer in the Arrangement'): op.poll()
    track.arrangement_clips.append(owned)
    op.close(failed=True)
    assert owned not in track.arrangement_clips


def test_audio_clip_from_a_file(setup):
    rs, inst, track, tid = setup
    track.has_midi_input, track.has_audio_input = False, True
    track.create_audio_clip = lambda path, start: track.arrangement_clips.append(Clip(start, 2))
    out = inst._cmd_create_arrangement_clip({'track_index': 0, 'target_id': tid, 'file_path': '/tmp/a.wav', 'start_time': 2}).poll()
    assert (out['start_time'], out['length']) == (2, 2)
    with pytest.raises(ValueError): inst._cmd_create_arrangement_clip({'track_index': 0, 'target_id': tid, 'start_time': 2})
