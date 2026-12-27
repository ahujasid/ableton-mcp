import pytest
from tests.track_fakes import setup, finish


def test_track_look_colour_and_fold(setup):
    rs, inst, track, master, token = setup
    with pytest.raises(ValueError): inst._cmd_set_track_look({'target_id': token, 'color_index': 70})
    with pytest.raises(ValueError): inst._cmd_set_track_look({'target_id': token, 'folded': True})
    assert track.color_index == 3
    assert finish(rs, inst._cmd_set_track_look({'target_id': token, 'color_index': 12}))['color_index'] == 12


def test_group_track_folds_and_a_bad_field_writes_nothing(setup):
    rs, inst, track, master, token = setup
    track.is_foldable = True
    with pytest.raises(ValueError): inst._cmd_set_track_look({'target_id': token, 'color_index': 5, 'folded': 'yes'})
    assert track.color_index == 3 and track.fold_state == 0
    out = finish(rs, inst._cmd_set_track_look({'target_id': token, 'color_index': 5, 'folded': True}))
    assert out['folded'] is True and out['color_index'] == 5 and track.fold_state == 1
