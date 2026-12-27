import pytest
from tests.track_fakes import setup, finish


def test_automation_overrides_and_track_re_enable(setup):
    rs, inst, track, master, token = setup
    listed = inst._cmd_get_automation_overrides({})
    assert listed['overridden_count'] == 2 and {p['parameter'] for p in listed['parameters']} == {'Volume'}
    out = finish(rs, inst._cmd_re_enable_automation({'track_index': 0, 'target_id': token}))
    assert out['re_enabled'] == ['mixer / Volume'] and track.mixer_device.volume.automation_state == 1
    with pytest.raises(rs.CommandFailure): inst._cmd_re_enable_automation({'track_index': 0})


def test_track_on_tempo_and_nested_rack_devices_are_found(setup):
    import types
    from tests.track_fakes import Auto
    rs, inst, track, master, token = setup
    track.mixer_device.volume.automation_state = 0
    master.mixer_device.volume.automation_state = 0
    track.mixer_device.track_activator = Auto('Track On', 2)
    master.mixer_device.song_tempo = Auto('Song Tempo', 2)
    inner = types.SimpleNamespace(name='EQ Eight', parameters=[Auto('Gain', 2)], can_have_chains=False)
    rack = types.SimpleNamespace(name='Audio Effect Rack', parameters=[], can_have_chains=True, can_have_drum_pads=False,
                                 chains=[types.SimpleNamespace(name='Chain', devices=[inner])])
    track.devices = [rack]
    listed = inst._cmd_get_automation_overrides({})
    found = {(p['parameter'], tuple(p['device_path'] or ())) for p in listed['parameters']}
    assert found == {('Track On', ()), ('Song Tempo', ()), ('Gain', (0, 0, 0))}
    out = finish(rs, inst._cmd_re_enable_automation({'track_index': 0, 'target_id': token}))
    assert sorted(out['re_enabled']) == ['EQ Eight / Gain', 'mixer / Track On']
    assert inner.parameters[0].automation_state == 1


def test_truncated_listing_keeps_its_shape(setup, monkeypatch):
    rs, inst, track, master, token = setup
    from tests.track_fakes import Auto
    track.mixer_device.sends = [Auto('Send', 2) for _ in range(4100)]
    listed = inst._cmd_get_automation_overrides({})
    assert listed['truncated'] is True and len(listed['parameters']) == 4096
    assert listed['overridden_count'] == 4096 and 're_enable_automation_enabled' in listed
