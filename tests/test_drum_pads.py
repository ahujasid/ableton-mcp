import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Pad:
    def __init__(self, note, chains=()): self.note, self.chains, self.mute, self.solo = note, list(chains), False, False
    def delete_all_chains(self): self.chains = []


class DrumRack:
    name, class_name, parameters, can_have_chains, chains, has_drum_pads, can_have_drum_pads = 'Kit', 'DrumGroupDevice', [], True, [], True, True
    visible_macro_count, variation_count, selected_variation_index = 8, 0, -1
    def __init__(self):
        self.drum_pads = [Pad(n) for n in range(128)]
        self.drum_pads[36].chains = [types.SimpleNamespace(name='Kick')]
        self.drum_pads[38].chains = [types.SimpleNamespace(name='Snare')]
    def copy_pad(self, source, dest): self.drum_pads[dest].chains = list(self.drum_pads[source].chains)


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    rack = DrumRack(); track = types.SimpleNamespace(name='T', devices=[rack])
    inst._song = types.SimpleNamespace(tracks=[track], file_path='')
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(rack)}
    pads = {p['note']: p['target_id'] for p in inst._cmd_get_rack({'device_path': [0]})['drum_pads']}
    return rs, inst, rack, ids, pads


def test_filled_pads_listed_and_edited(setup):
    rs, inst, rack, ids, pads = setup
    assert sorted(pads) == [36, 38]
    out = inst._cmd_set_drum_pad(dict(ids, pad=36, pad_id=pads[36], name='Big Kick', mute=True)).poll()
    assert out['mute'] is True and rack.drum_pads[36].chains[0].name == 'Big Kick'


def test_copy_guards_filled_destinations(setup):
    rs, inst, rack, ids, pads = setup
    out = inst._cmd_copy_drum_pad(dict(ids, source=36, source_id=pads[36], destination=40)).poll()
    assert out['note'] == 40 and rack.drum_pads[40].chains[0].name == 'Kick'
    with pytest.raises(rs.CommandFailure): inst._cmd_copy_drum_pad(dict(ids, source=36, source_id=pads[36], destination=38, overwrite=True))
    with pytest.raises(ValueError): inst._cmd_copy_drum_pad(dict(ids, source=36, source_id=pads[36], destination=38, destination_id=pads[38]))
    assert rack.drum_pads[38].chains[0].name == 'Snare'


def test_clear_and_refusals(setup, monkeypatch, tmp_path):
    rs, inst, rack, ids, pads = setup
    empty = inst._pad_record(rack.drum_pads[37])['target_id']
    with pytest.raises(ValueError, match='empty'): inst._cmd_set_drum_pad(dict(ids, pad=37, pad_id=empty, mute=True))
    assert inst._cmd_clear_drum_pad(dict(ids, pad=38, pad_id=pads[38])).poll()['chains'] == 0
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    assert inst._execute_command({'type': 'clear_drum_pad', 'params': dict(ids, pad=36, pad_id=pads[36])})['error']['code'] == 'safety_refused'
    assert rack.drum_pads[36].chains


def test_include_empty_pads(setup):
    rs, inst, rack, ids, pads = setup
    every = inst._cmd_get_rack({'device_path': [0], 'include_empty_pads': True})['drum_pads']
    assert len(every) == 128 and [p['note'] for p in every if p['chains']] == [36, 38]
    with pytest.raises(ValueError): inst._cmd_get_rack({'device_path': [0], 'include_empty_pads': 'yes'})


def test_include_empty_pads_refused_on_other_racks(setup):
    rs, inst, rack, ids, pads = setup
    inst._song.tracks[0].devices.append(types.SimpleNamespace(name='Inst', class_name='InstrumentGroupDevice', parameters=[], can_have_chains=True, chains=[],
                                                              has_drum_pads=False, visible_macro_count=8, variation_count=0, selected_variation_index=-1))
    assert inst._cmd_get_rack({'device_path': [1]})['class_name'] == 'InstrumentGroupDevice'
    with pytest.raises(ValueError, match='Drum Racks'): inst._cmd_get_rack({'device_path': [1], 'include_empty_pads': True})
