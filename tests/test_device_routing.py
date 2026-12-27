import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


def route(name): return types.SimpleNamespace(display_name=name)


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    none, kick = route('No Input'), route('1-Kick')
    comp = types.SimpleNamespace(name='Comp', class_name='Compressor2', parameters=[], can_have_chains=False,
        input_routing_type=none, input_routing_channel=route('-'), available_input_routing_types=[none, kick],
        available_input_routing_channels=[route('-')])
    eq = types.SimpleNamespace(name='EQ', class_name='Eq8', parameters=[], can_have_chains=False)
    track = types.SimpleNamespace(name='T', devices=[comp, eq])
    inst._song = types.SimpleNamespace(tracks=[track])
    return rs, inst, track, comp, eq


def test_read_and_set_sidechain(setup):
    rs, inst, track, comp, eq = setup
    assert inst._cmd_get_device_routing({'device_path': [0]})['available_input_type'] == ['No Input', '1-Kick']
    assert inst._cmd_get_device_routing({'device_path': [1]})['has_routing'] is False
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(comp)}
    assert inst._cmd_set_device_routing(dict(ids, input_type='1-Kick')).poll()['input_type'] == '1-Kick'


def test_unsafe_requests_fail_before_writes(setup):
    rs, inst, track, comp, eq = setup
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(comp)}
    for bad in (dict(ids, input_type='2-Snare'), dict(ids, input_type='1-Kick', input_channel='-'), dict(ids)):
        with pytest.raises(ValueError): inst._cmd_set_device_routing(bad)
    eq_ids = {'target_id': ids['target_id'], 'device_path': [1], 'device_id': inst._identity_for(eq)}
    with pytest.raises(ValueError): inst._cmd_set_device_routing(dict(eq_ids, input_type='1-Kick'))
    assert comp.input_routing_type.display_name == 'No Input'


def test_unknown_field_rollback_and_choice_limit(setup):
    rs, inst, track, comp, eq = setup
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(comp)}
    with pytest.raises(ValueError): inst._cmd_set_device_routing(dict(ids, output_type='1-Kick'))
    old = comp.input_routing_type
    comp.available_input_routing_types = [route('Src %d' % i) for i in range(300)]
    with pytest.raises(ValueError, match='Too many'): inst._cmd_set_device_routing(dict(ids, input_type='Src 3'))
    assert comp.input_routing_type is old
    # Live ignores the write: the transaction reports it and puts the old routing back.
    kick = route('1-Kick'); comp.available_input_routing_types = [old, kick]
    class Stuck(types.SimpleNamespace):
        def __setattr__(self, key, value):
            if key != 'input_routing_type': types.SimpleNamespace.__setattr__(self, key, value)
    stuck = Stuck(**vars(comp)); track.devices[0] = stuck
    ids['device_id'] = inst._identity_for(stuck)
    op = inst._cmd_set_device_routing(dict(ids, input_type='1-Kick'))
    with pytest.raises(rs.CommandFailure): 
        result = op.poll()
        while result is rs._WAIT_FOR_TICK: result = op.poll()
    assert stuck.input_routing_type is old
