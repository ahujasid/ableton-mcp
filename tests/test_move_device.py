import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


def make(name):
    return types.SimpleNamespace(name=name, class_name=name, parameters=[], can_have_chains=False)


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    eq, comp = make('EQ'), make('Comp')
    a = types.SimpleNamespace(name='A', devices=[eq, comp]); b = types.SimpleNamespace(name='B', devices=[])
    def move_device(device, target, position):
        for t in (a, b):
            if device in t.devices: t.devices.remove(device)
        target.devices.insert(position, device)
    inst._song = types.SimpleNamespace(tracks=[a, b], move_device=move_device)
    return rs, inst, a, b, eq


def test_move_to_another_track_is_verified(setup):
    rs, inst, a, b, eq = setup
    out = inst._cmd_move_device({'target_id': inst._identity_for(a), 'device_path': [0], 'device_id': inst._identity_for(eq),
                                 'destination_track_index': 1, 'destination_target_id': inst._identity_for(b)}).poll()
    assert b.devices == [eq] and out['track_index'] == 1 and out['device_path'] == [0]


def test_destination_needs_identity_and_range(setup):
    rs, inst, a, b, eq = setup
    ids = {'target_id': inst._identity_for(a), 'device_path': [0], 'device_id': inst._identity_for(eq)}
    with pytest.raises(rs.CommandFailure): inst._cmd_move_device(dict(ids, destination_track_index=1))
    with pytest.raises(IndexError): inst._cmd_move_device(dict(ids, destination_track_index=1, destination_target_id=inst._identity_for(b), destination_index=2))
    assert a.devices[0] is eq


def test_unobserved_move_is_reported(setup):
    rs, inst, a, b, eq = setup
    inst._song.move_device = lambda *args: None
    op = inst._cmd_move_device({'target_id': inst._identity_for(a), 'device_path': [0], 'device_id': inst._identity_for(eq),
                                'destination_track_index': 1, 'destination_target_id': inst._identity_for(b)})
    with pytest.raises(rs.CommandFailure, match='not found'): op.poll()


def test_reorder_on_one_track_and_unknown_field(setup):
    rs, inst, a, b, eq = setup
    ids = {'target_id': inst._identity_for(a), 'device_path': [0], 'device_id': inst._identity_for(eq)}
    with pytest.raises(ValueError): inst._cmd_move_device(dict(ids, bogus=1))
    out = inst._cmd_move_device(dict(ids, destination_index=2)).poll()
    assert a.devices[1] is eq and out['device_path'] == [1]


def test_ignored_reorder_is_reported(setup):
    rs, inst, a, b, eq = setup
    inst._song.move_device = lambda *args: None
    op = inst._cmd_move_device({'target_id': inst._identity_for(a), 'device_path': [0], 'device_id': inst._identity_for(eq),
                                'destination_index': 2})
    with pytest.raises(rs.CommandFailure, match='old position'): op.poll()


def test_another_track_type_needs_its_own_index(setup):
    rs, inst, a, b, eq = setup
    master = types.SimpleNamespace(name='Master', devices=[])
    inst._song.master_track, inst._song.return_tracks = master, []
    ids = {'target_id': inst._identity_for(a), 'device_path': [0], 'device_id': inst._identity_for(eq)}
    with pytest.raises(ValueError, match='destination_track_index is required'):
        inst._cmd_move_device(dict(ids, destination_track_type='return'))
    out = inst._cmd_move_device(dict(ids, destination_track_type='master', destination_target_id=inst._identity_for(master))).poll()
    assert master.devices == [eq] and out['track_type'] == 'master'
