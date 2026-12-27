import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


def make(name, chains=()):
    return types.SimpleNamespace(name=name, class_name=name, parameters=[], can_have_chains=bool(chains), chains=list(chains))


class Holder:
    def __init__(self, devices): self.devices = devices
    def delete_device(self, i): self.devices.pop(i)


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    inner = make('Comp'); chain = Holder([inner]); rack = make('Rack', [chain])
    track = Holder([rack, make('EQ')]); track.name = 'T'
    inst._song = types.SimpleNamespace(tracks=[track], file_path='')
    return rs, inst, track, chain, inner


def test_delete_inside_a_rack_chain_is_verified(setup):
    rs, inst, track, chain, inner = setup
    ids = {'target_id': inst._identity_for(track), 'device_path': [0, 0, 0], 'device_id': inst._identity_for(inner)}
    assert inst._cmd_delete_device(ids).poll() == {'deleted': True, 'device_path': [0, 0, 0]}
    assert chain.devices == [] and len(track.devices) == 2


def test_unobserved_delete_is_reported(setup):
    rs, inst, track, chain, inner = setup
    eq = track.devices[1]
    track.delete_device = lambda i: None
    op = inst._cmd_delete_device({'target_id': inst._identity_for(track), 'device_path': [1], 'device_id': inst._identity_for(eq)})
    with pytest.raises(rs.CommandFailure, match='not observed'): op.poll()


def test_delete_needs_identity_and_safety(setup, monkeypatch, tmp_path):
    rs, inst, track, chain, inner = setup
    with pytest.raises(rs.CommandFailure): inst._cmd_delete_device({'device_path': [1]})
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    ids = {'target_id': inst._identity_for(track), 'device_path': [1], 'device_id': inst._identity_for(track.devices[1])}
    assert inst._execute_command({'type': 'delete_device', 'params': ids})['error']['code'] == 'safety_refused'
    assert len(track.devices) == 2


def test_wrong_device_identity_or_unknown_field_deletes_nothing(setup):
    rs, inst, track, chain, inner = setup
    base = {'target_id': inst._identity_for(track), 'device_path': [1]}
    for bad in ({}, {'device_id': inst._identity_for(inner)}, {'device_id': inst._identity_for(track.devices[1]), 'bogus': 1}):
        with pytest.raises(ValueError): inst._cmd_delete_device(dict(base, **bad))
    assert len(track.devices) == 2 and chain.devices == [inner]
