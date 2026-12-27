import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance
from tests.test_integrated_mixer import Param


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    switch = Param(1, 0, 1); switch.name = switch.original_name = 'Device On'
    dev = types.SimpleNamespace(name='EQ', class_name='Eq8', parameters=[switch], is_active=True, can_have_chains=False)
    track = types.SimpleNamespace(name='T', devices=[dev])
    inst._song = types.SimpleNamespace(tracks=[track])
    ids = {'target_id': inst._identity_for(track), 'device_id': inst._identity_for(dev), 'device_path': [0]}
    return rs, inst, dev, switch, ids


def test_switch_off_is_verified(setup):
    rs, inst, dev, switch, ids = setup
    out = inst._cmd_set_device_active(dict(ids, active=False)).poll()
    assert switch.value == 0 and out['device_on'] is False


def test_needs_identity_and_boolean(setup):
    rs, inst, dev, switch, ids = setup
    with pytest.raises(rs.CommandFailure): inst._cmd_set_device_active({'device_path': [0], 'active': False})
    with pytest.raises(ValueError): inst._cmd_set_device_active(dict(ids, active='off'))
    dev.parameters = []
    with pytest.raises(ValueError): inst._cmd_set_device_active(dict(ids, active=False))
    assert switch.value == 1


def test_device_identity_and_macro_mapped_switch(setup):
    rs, inst, dev, switch, ids = setup
    for bad in ({'device_id': None}, {'device_id': 'stale'}):
        with pytest.raises(rs.CommandFailure): inst._cmd_set_device_active(dict(ids, active=False, **bad))
    switch.is_enabled = False  # mapped to a rack macro: only the macro can change it
    with pytest.raises(ValueError, match='macro'): inst._cmd_set_device_active(dict(ids, active=False))
    assert switch.value == 1
