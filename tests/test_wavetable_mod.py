import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Wavetable:
    name, class_name, can_have_chains, oscillator_wavetable_categories = 'Wavetable', 'InstrumentVector', False, ['Basics']
    def __init__(self):
        self.parameters = [M(name='Device On'), M(name='Filter 1 Freq'), M(name='Osc 1 Pos')]
        self.visible_modulation_target_names = ['Amp']
        self.matrix = {}
    def get_modulation_value(self, row, column):
        if not (0 <= row < len(self.visible_modulation_target_names) and 0 <= column < 13): raise RuntimeError('out of range')
        return self.matrix.get((row, column), 0.0)
    def set_modulation_value(self, row, column, value): self.matrix[(row, column)] = value
    def is_parameter_modulatable(self, p): return p.name != 'Device On'
    def add_parameter_to_modulation_matrix(self, p): self.visible_modulation_target_names = self.visible_modulation_target_names + [p.name]


def run(rs, op):
    while True:
        out = op.poll()
        if out is not rs._WAIT_FOR_TICK: return out


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    device = Wavetable(); track = M(name='T', devices=[device])
    inst._song = M(tracks=[track])
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(device)}
    return rs, inst, device, ids


def test_add_target_then_set_amount(setup):
    rs, inst, device, ids = setup
    out = run(rs, inst._cmd_set_wavetable_modulation(dict(ids, parameter_index=1, parameter_id=inst._identity_for(device.parameters[1]), source=2, amount=.5)))
    assert out['added_target'] and out['source_count'] == 13 and out['targets'][1]['amounts'][2] == .5
    out = run(rs, inst._cmd_set_wavetable_modulation(dict(ids, target='Amp', source=0, amount=-.25)))
    assert out['targets'][0]['amounts'][0] == -.25


def test_refusals(setup):
    rs, inst, device, ids = setup
    pid = inst._identity_for(device.parameters[0])
    for bad in ({'target': 'Nope', 'source': 0, 'amount': .1}, {'target': 'Amp', 'source': 0, 'amount': 2}, {'source': 0, 'amount': .1},
                {'parameter_index': 0, 'parameter_id': pid, 'source': 0, 'amount': .1}):
        with pytest.raises(ValueError): inst._cmd_set_wavetable_modulation(dict(ids, **bad))
    with pytest.raises(ValueError): run(rs, inst._cmd_set_wavetable_modulation(dict(ids, target='Amp', source=20, amount=.1)))
    fid = inst._identity_for(device.parameters[1])
    with pytest.raises(ValueError): inst._cmd_set_wavetable_modulation(dict(ids, parameter_index=1, parameter_id=fid, source=20, amount=.1))
    with pytest.raises(ValueError, match='exactly one'): inst._cmd_set_wavetable_modulation(dict(ids, source=0, amount=.1))
    assert device.matrix == {} and device.visible_modulation_target_names == ['Amp']
