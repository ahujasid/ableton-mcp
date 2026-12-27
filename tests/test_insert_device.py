import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Holder:
    def __init__(self, devices=()): self.devices = list(devices); self.name = 'T'
    def insert_device(self, name, index=None):
        if name == 'Nope': raise RuntimeError('Unknown device')
        dev = types.SimpleNamespace(name=name, class_name=name.replace(' ', ''), parameters=[], can_have_chains=False)
        self.devices.insert(len(self.devices) if index is None else index, dev)
    def delete_device(self, i): self.devices.pop(i)


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    chain = Holder()
    rack = types.SimpleNamespace(name='Rack', class_name='AudioEffectGroupDevice', parameters=[], can_have_chains=True, chains=[chain])
    track = Holder([rack])
    inst._song = types.SimpleNamespace(tracks=[track])
    return rs, inst, track, chain


def test_insert_on_track_and_in_chain(setup):
    rs, inst, track, chain = setup
    tid = inst._identity_for(track)
    out = inst._cmd_insert_device({'target_id': tid, 'device_name': 'EQ Eight', 'index': 0}).poll()
    assert out['device_path'] == [0] and out['class_name'] == 'EQEight' and track.devices[0].name == 'EQ Eight'
    out = inst._cmd_insert_device({'target_id': tid, 'device_name': 'Utility', 'chain_path': [1, 0]}).poll()
    assert out['device_path'] == [1, 0, 0] and chain.devices[0].name == 'Utility'


def test_bad_requests_change_nothing(setup):
    rs, inst, track, chain = setup
    tid = inst._identity_for(track)
    for bad in ({'device_name': 'Utility'}, {'target_id': tid, 'device_name': ''}, {'target_id': tid, 'device_name': 'Utility', 'chain_path': [0]},
                {'target_id': tid, 'device_name': 'Utility', 'index': 5}):
        with pytest.raises((ValueError, IndexError, rs.CommandFailure)): inst._cmd_insert_device(bad)
    with pytest.raises(rs.CommandFailure): inst._cmd_insert_device({'target_id': tid, 'device_name': 'Nope'})
    assert len(track.devices) == 1 and chain.devices == []


def test_chain_path_refusals_and_vanished_device(setup):
    rs, inst, track, chain = setup
    tid = inst._identity_for(track)
    track.devices.append(types.SimpleNamespace(name='EQ', class_name='Eq8', parameters=[], can_have_chains=False))
    for bad in ({'chain_path': [1, 0]}, {'chain_path': [0, 3]}):  # not a rack; chain out of range
        with pytest.raises((ValueError, IndexError)): inst._cmd_insert_device(dict(bad, target_id=tid, device_name='Utility'))
    assert chain.devices == [] and len(track.devices) == 2
    op = inst._cmd_insert_device({'target_id': tid, 'device_name': 'Utility', 'chain_path': [0, 0]})
    chain.devices.clear()
    with pytest.raises(rs.CommandFailure) as failure: op.poll()
    assert failure.value.code == 'stale_target'


def test_failed_report_removes_the_inserted_device(setup):
    rs, inst, track, chain = setup
    op = inst._cmd_insert_device({'target_id': inst._identity_for(track), 'device_name': 'Utility', 'chain_path': [0, 0]})
    assert len(chain.devices) == 1
    op.close(failed=True)
    assert chain.devices == []
