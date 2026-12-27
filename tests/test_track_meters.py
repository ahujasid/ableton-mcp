import pytest
from tests.track_fakes import setup, finish


def test_meters_sample_per_tick_and_unknown_is_not_silent(setup, monkeypatch):
    rs, inst, track, master, token = setup
    clock = [0.]
    monkeypatch.setattr(rs, '_command_clock', lambda: clock[0])
    op = inst._cmd_get_track_meters({'tracks': [{'track_index': 0}], 'duration_ms': 100})
    assert op.poll() is rs._WAIT_FOR_TICK  # never sleeps on Live's thread
    track.output_meter_left = .75
    clock[0] = 1.
    result = op.poll()
    entry = result['tracks'][0]
    assert result['samples'] == 2 and entry['peaks']['output_meter_left'] == .75
    assert entry['output_signal'] is True and entry['input_signal'] is None
    assert set(entry['unavailable']) == {'input_meter_left', 'input_meter_right', 'input_meter_level'}


def test_meter_limits(setup):
    rs, inst, *_ = setup
    for bad in ({'duration_ms': 9000}, {'tracks': []}, {'tracks': [3]}, {'bogus': 1}):
        with pytest.raises(ValueError): inst._cmd_get_track_meters(bad)


def test_track_entries_are_checked(setup):
    rs, inst, *_ = setup
    for bad in ({'tracks': [{}]}, {'tracks': [{'track_idx': 0}]}, {'tracks': [{'track_index': 0, 'bogus': 1}]}):
        with pytest.raises(ValueError): inst._cmd_get_track_meters(bad)
    inst._cmd_get_track_meters({'tracks': [{'track_type': 'master'}], 'duration_ms': 0})


def test_held_level_meter_does_not_decide_signal(setup):
    # Live's *_meter_level holds a peak for 1 s; a quiet track with a held level is not "playing".
    rs, inst, track, master, token = setup
    track.output_meter_left = track.output_meter_right = 0.0
    track.output_meter_level = .9
    result = finish(rs, inst._cmd_get_track_meters({'tracks': [{'track_index': 0}], 'duration_ms': 0}))
    entry = result['tracks'][0]
    assert entry['output_signal'] is False and entry['peaks']['output_meter_level'] == .9
    assert result['truncated'] is False
