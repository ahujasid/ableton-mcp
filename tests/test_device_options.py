import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Wavetable:
    name, class_name, parameters, can_have_chains = 'Wavetable', 'InstrumentVector', [], False
    oscillator_wavetable_categories = ['Basics', 'Collection']
    _tables = {0: ['Sine', 'Saw'], 1: ['Glass', 'Metal', 'Voice']}
    def __init__(self):
        self.oscillator_1_wavetable_category = self.oscillator_2_wavetable_category = 0
        self.oscillator_1_wavetable_index = self.oscillator_2_wavetable_index = 0
        self.oscillator_1_effect_mode = self.oscillator_2_effect_mode = 0
        self.filter_routing = self.mono_poly = 0; self.poly_voices = 8; self.unison_mode = 0; self.unison_voice_count = 2
    @property
    def oscillator_1_wavetables(self): return self._tables[self.oscillator_1_wavetable_category]
    @property
    def oscillator_2_wavetables(self): return self._tables[self.oscillator_2_wavetable_category]


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    device = Wavetable(); track = types.SimpleNamespace(name='T', devices=[device])
    inst._song = types.SimpleNamespace(tracks=[track])
    return rs, inst, device, {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(device)}


def run(rs, op):
    while True:
        out = op.poll()
        if out is not rs._WAIT_FOR_TICK: return out


def test_dependent_list_is_set_on_the_next_tick(setup):
    rs, inst, device, ids = setup
    out = run(rs, inst._cmd_set_device_options(dict(ids, options={'osc1_category': 'Collection', 'osc1_wavetable': 'Voice', 'unison_mode': 'Shimmer'})))
    assert out['options']['osc1_wavetable']['label'] == 'Voice' and out['options']['unison_mode']['label'] == 'Shimmer'
    assert inst._cmd_get_device_options({'device_path': [0]})['kind'] == 'Wavetable'


def test_refusals_change_nothing(setup):
    rs, inst, device, ids = setup
    for bad in ({'nope': 1}, {'unison_mode': 'Loud'}, {'filter_routing': 9}, {}, {'osc1_wavetable': 'Voice'}):
        with pytest.raises(ValueError): inst._cmd_set_device_options(dict(ids, options=bad))
    assert (device.unison_mode, device.oscillator_1_wavetable_index) == (0, 0)


def test_numeric_labels_win_over_indexes():
    rs = _load_script_module()
    assert rs.AbletonMCP._option_choice('4', ['2', '3', '4'], 'voices') == 2
    assert rs.AbletonMCP._option_choice(' 1 bar'.strip(), [' 1 bar', ' 2 bars'], 'length') == 0


def test_numeric_label_enums_take_ints_as_labels():
    rs = _load_script_module(); choice = rs.AbletonMCP._option_choice
    meld = ['2', '3', '4', '5', '6', '8', '12']
    assert choice(4, meld, 'poly_voices') == 2 and choice(8, meld, 'poly_voices') == 5
    assert choice(2, ['2', '4', '8', '16'], 'polyphony') == 0
    assert choice(2, ['Off', '2', '3', '4'], 'unison_voices') == 1
    for bad in (1, 7, 0):
        with pytest.raises(ValueError): choice(bad, meld, 'poly_voices')
    assert choice(1, ['Sine', 'Saw'], 'wavetable') == 1


class Strict(Wavetable):
    """Refuses a voice count Live can't take, as Live does."""
    def __setattr__(self, key, value):
        if key == 'poly_voices' and value > 32: raise RuntimeError('poly_voices out of range')
        object.__setattr__(self, key, value)


def test_a_failed_first_write_restores_the_earlier_ones(setup):
    rs, inst, _, ids = setup
    device = Strict(); inst._song.tracks[0].devices[0] = device
    ids = dict(ids, device_id=inst._identity_for(device))
    with pytest.raises(RuntimeError): inst._cmd_set_device_options(dict(ids, options={'unison_mode': 'Shimmer', 'poly_voices': 999}))
    assert (device.unison_mode, device.poly_voices) == (0, 8)


def test_float_readback_at_live_precision(setup):
    import struct
    rs, inst, _, ids = setup
    class Reverb:
        name, class_name, parameters, can_have_chains = 'Hybrid Reverb', 'Hybrid', [], False
        ir_category_list, ir_file_list = ['Halls'], ['Big']
        ir_category_index = ir_file_index = 0; ir_attack_time = ir_decay_time = 0.0; ir_time_shaping_on = False
        _size = 0.5
        @property
        def ir_size_factor(self): return self._size
        @ir_size_factor.setter
        def ir_size_factor(self, value): self._size = struct.unpack('f', struct.pack('f', value))[0]
    device = Reverb(); inst._song.tracks[0].devices[0] = device
    out = run(rs, inst._cmd_set_device_options(dict(ids, device_id=inst._identity_for(device), options={'ir_size': 0.3})))
    assert abs(out['options']['ir_size']['value'] - 0.3) < 1e-6


def test_malformed_dependent_value_writes_nothing(setup):
    rs, inst, device, ids = setup
    for bad in (True, 1.5, None, ['Voice']):
        with pytest.raises(ValueError): inst._cmd_set_device_options(dict(ids, options={'osc1_category': 'Collection', 'osc1_wavetable': bad}))
    assert device.oscillator_1_wavetable_category == 0


def test_effect_mode_is_a_bounded_enum(setup):
    rs, inst, device, ids = setup
    out = run(rs, inst._cmd_set_device_options(dict(ids, options={'osc1_effect_mode': 'Modern'})))
    assert out['options']['osc1_effect_mode']['label'] == 'Modern' and device.oscillator_1_effect_mode == 3
    with pytest.raises(ValueError): inst._cmd_set_device_options(dict(ids, options={'osc2_effect_mode': 4}))
