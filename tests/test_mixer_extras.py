import pytest
from tests.track_fakes import setup, finish


def test_split_pan_crossfade_and_master_only_controls(setup):
    rs, inst, track, master, token = setup
    out = finish(rs, inst._cmd_set_track_mixer({'target_id': token, 'pan_mode': 'Split', 'left_pan': -.5, 'crossfade': 'B'}))
    assert out['pan_mode'] == 'Split' and out['crossfade'] == 'B' and out['left_pan']['value'] == -.5
    assert out['performance_impact'] == .25
    with pytest.raises(ValueError): inst._cmd_set_track_mixer({'target_id': token, 'crossfader': .5})
    with pytest.raises(ValueError): inst._cmd_set_track_mixer({'target_id': token, 'pan_mode': 'split'})
    master_id = inst._get_target_identity({'track_type': 'master'})['target_id']
    with pytest.raises(ValueError): inst._cmd_set_track_mixer({'track_type': 'master', 'target_id': master_id, 'crossfade': 'A'})
    out = finish(rs, inst._cmd_set_track_mixer({'track_type': 'master', 'target_id': master_id, 'crossfader': .5}))
    assert out['crossfader']['value'] == .5 and 'crossfade' not in out


def test_split_pan_reads_back_in_stereo_mode_and_ranges_are_checked(setup):
    rs, inst, track, master, token = setup
    out = finish(rs, inst._cmd_set_track_mixer({'target_id': token, 'right_pan': .25}))
    assert out['pan_mode'] == 'Stereo' and out['right_pan']['value'] == .25
    master_id = inst._get_target_identity({'track_type': 'master'})['target_id']
    for bad in ({'target_id': token, 'left_pan': -1.5}, {'target_id': token, 'right_pan': 2}):
        with pytest.raises(ValueError): inst._cmd_set_track_mixer(bad)
    for bad in ({'crossfader': 1.5}, {'cue_volume': -0.1}):
        with pytest.raises(ValueError): inst._cmd_set_track_mixer(dict(bad, track_type='master', target_id=master_id))
    assert track.mixer_device.left_split_stereo.value == -1 and master.mixer_device.crossfader.value == 0
