import pytest
from tests.track_fakes import setup, finish


def test_monitoring_needs_identity_and_known_state(setup):
    rs, inst, track, master, token = setup
    with pytest.raises(rs.CommandFailure): inst._cmd_set_track_monitoring({'state': 'in'})
    with pytest.raises(ValueError): inst._cmd_set_track_monitoring({'target_id': token, 'state': 'IN'})
    assert finish(rs, inst._cmd_set_track_monitoring({'target_id': token, 'state': 'off'}))['monitoring'] == 'off'
    assert track.current_monitoring_state == 2


def test_unarmable_tracks_and_unknown_fields_are_refused(setup):
    rs, inst, track, master, token = setup
    for bad in ({'track_index': 0, 'target_id': token, 'state': 'in', 'bogus': 1},
                {'track_type': 'master', 'state': 'in'}):
        with pytest.raises(ValueError): inst._cmd_set_track_monitoring(bad)
    track.can_be_armed = False  # e.g. a group track
    with pytest.raises(ValueError): inst._cmd_set_track_monitoring({'track_index': 0, 'target_id': token, 'state': 'in'})
    assert track.current_monitoring_state == 1
