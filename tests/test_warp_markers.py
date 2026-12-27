import sys
import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Clip:
    is_audio_clip, is_midi_clip, warping, sample_length, sample_rate = True, False, True, 441000, 44100.0
    def __init__(self): self.warp_markers = [M(beat_time=0.0, sample_time=0.0), M(beat_time=8.0, sample_time=4.0)]
    def add_warp_marker(self, m): self.warp_markers = sorted(self.warp_markers + [M(beat_time=m[1], sample_time=m[0])], key=lambda w: w.beat_time)
    def move_warp_marker(self, beat, distance): next(m for m in self.warp_markers if m.beat_time == beat).beat_time += distance
    def remove_warp_marker(self, beat): self.warp_markers = [m for m in self.warp_markers if m.beat_time != beat]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    live = types.ModuleType('Live'); live.Clip = M(WarpMarker=lambda s, b: (s, b))
    monkeypatch.setitem(sys.modules, 'Live', live)
    rs = _load_script_module(); inst = make_instance(rs)
    clip = Clip(); track = M(name='T', clip_slots=[M(has_clip=True, clip=clip)])
    inst._song = M(tracks=[track], file_path='')
    return rs, inst, clip, {'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}


def test_add_keeps_timing_then_move_and_remove(setup):
    rs, inst, clip, ids = setup
    out = inst._cmd_edit_warp_markers(dict(ids, action='add', beat_time=4)).poll()
    assert {'beat_time': 4.0, 'sample_time': 2.0} in out['warp_markers']
    inst._cmd_edit_warp_markers(dict(ids, action='move', beat_time=4, distance=1)).poll()
    out = inst._cmd_edit_warp_markers(dict(ids, action='remove', beat_time=5)).poll()
    assert [m['beat_time'] for m in out['warp_markers']] == [0, 8]
    assert inst._cmd_get_warp_markers({'location': 'session', 'clip_index': 0})['sample_length_seconds'] == 10


def test_refusals_and_unchanged(setup):
    rs, inst, clip, ids = setup
    for bad in ({'action': 'add', 'beat_time': 0}, {'action': 'remove', 'beat_time': 3}, {'action': 'add', 'beat_time': 2, 'sample_time': 99}, {'action': 'x', 'beat_time': 0}):
        with pytest.raises(ValueError): inst._cmd_edit_warp_markers(dict(ids, **bad))
        assert [(m.beat_time, m.sample_time) for m in clip.warp_markers] == [(0, 0), (8, 4)]
    clip.remove_warp_marker = lambda beat: None
    with pytest.raises(rs.CommandFailure): inst._cmd_edit_warp_markers(dict(ids, action='remove', beat_time=8)).poll()


def test_add_before_the_first_marker_extends_the_first_segment(setup):
    rs, inst, clip, ids = setup
    clip.warp_markers = [M(beat_time=b, sample_time=t) for b, t in ((0, 1.0), (4, 1.5), (8, 5.0), (16, 9.0))]
    out = inst._cmd_edit_warp_markers(dict(ids, action='add', beat_time=-1)).poll()
    assert {'beat_time': -1.0, 'sample_time': 0.875} in out['warp_markers']
    out = inst._cmd_edit_warp_markers(dict(ids, action='add', beat_time=18)).poll()
    assert {'beat_time': 18.0, 'sample_time': 10.0} in out['warp_markers']


def test_remove_is_a_delete(setup, monkeypatch, tmp_path):
    rs, inst, clip, ids = setup
    path = tmp_path / 'default.json'; path.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    with pytest.raises(rs.CommandFailure, match='delete'): inst._cmd_edit_warp_markers(dict(ids, action='remove', beat_time=8))
    assert len(clip.warp_markers) == 2
