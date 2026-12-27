import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Clip:
    is_midi_clip, is_audio_clip, looping, loop_start, start_marker, muted, color_index, launch_mode = True, False, False, 0.0, 0.0, False, 0, 0
    def __init__(self, start, length): self.start_time, self.length, self.loop_end, self.end_marker, self.name = start, length, length, length, ''


class Lane:
    def __init__(self, name): self.name, self.arrangement_clips = name, []
    def create_midi_clip(self, start, length): self.arrangement_clips.append(Clip(start, length))


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    lane = Lane('Take 1')
    track = M(name='T', has_midi_input=True, has_audio_input=False, take_lanes=[lane], arrangement_clips=[], clip_slots=[], delete_clip=lambda c: None)
    inst._song = M(tracks=[track])
    return rs, inst, lane, {'track_index': 0, 'target_id': inst._identity_for(track), 'take_lane_index': 0, 'take_lane_id': inst._identity_for(lane)}


def test_create_read_and_edit_on_a_take_lane(setup):
    rs, inst, lane, ids = setup
    out = inst._cmd_create_arrangement_clip(dict(ids, start_time=4, length=8, name='Take A')).poll()
    assert (out['location'], out['take_lane_index'], out['clip_index'], out['name']) == ('take_lane', 0, 0, 'Take A')
    read = inst._cmd_get_clip_info({'track_index': 0, 'location': 'take_lane', 'take_lane_index': 0, 'clip_index': 0})
    assert read['target_id'] == out['target_id']
    sel = dict(ids, location='take_lane', clip_index=0, clip_id=out['target_id'])
    assert inst._cmd_set_clip_properties(dict(sel, muted=True)).poll()['muted'] is True


def test_take_lane_identity_and_pairing(setup):
    rs, inst, lane, ids = setup
    lane.create_midi_clip(0, 4)
    with pytest.raises(rs.CommandFailure):
        inst._cmd_set_clip_properties({'track_index': 0, 'target_id': ids['target_id'], 'location': 'take_lane', 'take_lane_index': 0,
                                       'clip_index': 0, 'clip_id': inst._identity_for(lane.arrangement_clips[0]), 'muted': True})
    with pytest.raises(ValueError): inst._cmd_get_clip_info({'track_index': 0, 'location': 'take_lane', 'clip_index': 0})
    with pytest.raises(ValueError): inst._cmd_get_clip_info({'track_index': 0, 'location': 'session', 'take_lane_index': 0, 'clip_index': 0})


def test_take_lane_id_without_index_is_refused_before_write(setup):
    rs, inst, lane, ids = setup
    track = inst._song.tracks[0]
    track.create_midi_clip = lambda start, length: track.arrangement_clips.append(Clip(start, length))
    params = dict(ids, start_time=0, length=4); del params['take_lane_index']
    with pytest.raises(ValueError, match='take_lane_id goes with take_lane_index'): inst._cmd_create_arrangement_clip(params)
    assert track.arrangement_clips == [] and lane.arrangement_clips == []
    track.arrangement_clips.append(Clip(0, 4))
    with pytest.raises(ValueError, match='take_lane_id goes with take_lane_index'):
        inst._cmd_set_clip_properties({'track_index': 0, 'target_id': ids['target_id'], 'location': 'arrangement', 'clip_index': 0,
                                       'clip_id': inst._identity_for(track.arrangement_clips[0]), 'take_lane_id': ids['take_lane_id'], 'muted': True})
    assert track.arrangement_clips[0].muted is False


def test_audio_clip_on_a_take_lane(setup):
    rs, inst, lane, ids = setup
    track = inst._song.tracks[0]
    track.has_midi_input, track.has_audio_input = False, True
    made = []
    def create_audio_clip(path, start):
        clip = Clip(start, 2); clip.is_midi_clip, clip.is_audio_clip = False, True; made.append(path); lane.arrangement_clips.append(clip)
    lane.create_audio_clip = create_audio_clip
    out = inst._cmd_create_arrangement_clip(dict(ids, start_time=2, file_path='/a.wav')).poll()
    assert made == ['/a.wav'] and (out['location'], out['take_lane_index'], out['start_time']) == ('take_lane', 0, 2)


def test_failed_lane_create_reports_no_rollback_requested(setup):
    rs, inst, lane, ids = setup
    def broken(start, length): lane.arrangement_clips.append(Clip(start, length)); raise RuntimeError('boom')
    lane.create_midi_clip = broken
    with pytest.raises(rs.CommandFailure) as caught: inst._cmd_create_arrangement_clip(dict(ids, start_time=0, length=4))
    details = caught.value.details
    assert details['rollback_requested'] is False and details['rollback_complete'] is False and "can't be deleted" in details['cleanup_error']


def test_no_take_lanes_on_this_live(setup):
    rs, inst, lane, ids = setup
    del inst._song.tracks[0].take_lanes
    with pytest.raises(ValueError, match='Live 12.2'): inst._cmd_create_arrangement_clip(dict(ids, start_time=0, length=4))
    with pytest.raises(ValueError, match='Live 12.2'): inst._cmd_get_clip_info({'track_index': 0, 'location': 'take_lane', 'take_lane_index': 0, 'clip_index': 0})


def test_get_clip_info_checks_take_lane_id(setup):
    rs, inst, lane, ids = setup
    lane.create_midi_clip(0, 4)
    read = {'track_index': 0, 'location': 'take_lane', 'take_lane_index': 0, 'clip_index': 0}
    assert inst._cmd_get_clip_info(dict(read, take_lane_id=ids['take_lane_id']))['clip_index'] == 0
    with pytest.raises(rs.CommandFailure): inst._cmd_get_clip_info(dict(read, take_lane_id='stale'))
