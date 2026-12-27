import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


def param(value): return M(value=value, min=0.0, max=1.0, str_for_value=lambda v: "%.1f dB" % (v * 10 - 10) if v else "-inf dB")


class DrumRack:
    name, class_name, parameters, can_have_chains = 'Kit', 'DrumGroupDevice', [], True
    def __init__(self):
        self.chains = [M(name='Kick', mute=False, solo=False, color_index=1, in_note=36, out_note=60, choke_group=0, mixer_device=M(volume=param(.5), panning=param(.5)))]
        self.drum_pads = []


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    rack = DrumRack(); track = M(name='T', devices=[rack])
    inst._song = M(tracks=[track])
    inst._is_drum_rack = lambda d: True
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(rack), 'chain_index': 0, 'chain_id': inst._identity_for(rack.chains[0])}
    return rs, inst, rack, ids


def test_name_colour_notes_choke(setup):
    rs, inst, rack, ids = setup
    out = inst._cmd_set_rack_chain(dict(ids, name='Big Kick', color_index=5, in_note=37, choke_group=2)).poll()
    assert (out['name'], out['color_index'], out['in_note'], out['choke_group']) == ('Big Kick', 5, 37, 2)


def test_refusals(setup):
    rs, inst, rack, ids = setup
    for bad, match in (({'in_note': 128}, 'in_note must be -1..127'), ({'in_note': -2}, 'in_note must be a nonnegative'),
                       ({'choke_group': 17}, 'choke_group must be 0..16'), ({'color_index': 70}, 'color_index must be 0..69'),
                       ({'volume': .5, 'volume_db': 0}, 'volume or volume_db'), ({}, 'No rack chain change')):
        with pytest.raises(ValueError, match=match): inst._cmd_set_rack_chain(dict(ids, **bad))
    inst._is_drum_rack = lambda d: False
    with pytest.raises(ValueError, match='Drum Rack'): inst._cmd_set_rack_chain(dict(ids, in_note=40))
    assert rack.chains[0].in_note == 36


def test_in_note_all_notes(setup):
    rs, inst, rack, ids = setup
    assert inst._cmd_set_rack_chain(dict(ids, in_note=-1)).poll()['in_note'] == -1


def test_in_note_on_old_live(setup):
    rs, inst, rack, ids = setup
    del rack.chains[0].in_note
    with pytest.raises(ValueError, match='Live 12.3'): inst._cmd_set_rack_chain(dict(ids, in_note=40))


def test_volume_db(setup):
    rs, inst, rack, ids = setup
    out = inst._cmd_set_rack_chain(dict(ids, volume_db=-5)).poll()
    assert rack.chains[0].mixer_device.volume.value == pytest.approx(.5, abs=.01) and out['volume'] is not None
    out = inst._cmd_set_rack_chain(dict(ids, volume_db=0)).poll()
    assert rack.chains[0].mixer_device.volume.value == pytest.approx(1.0, abs=.01)
