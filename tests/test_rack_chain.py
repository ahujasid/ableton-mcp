import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Chain:
    name = 'Chain'  # identity equality, as each Live chain is its own object


class Rack:
    name, class_name, parameters, can_have_chains = 'Rack', 'AudioEffectGroupDevice', [], True
    def __init__(self, drum=False, nested=False): self.chains = []; self.drum = drum; self.nested = nested
    @property
    def can_have_drum_pads(self): return self.drum
    @property
    def has_drum_pads(self):
        # Live: a Drum Rack nested in another rack's chain has no pads; other racks raise.
        if not self.drum: raise RuntimeError('Only drum racks can have pads!')
        return not self.nested
    def insert_chain(self, index=None):
        self.chains.insert(len(self.chains) if index is None else index, Chain())


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    rack, drums, eq = Rack(), Rack(drum=True), types.SimpleNamespace(name='EQ', class_name='Eq8', parameters=[], can_have_chains=False)
    track = types.SimpleNamespace(name='T', devices=[rack, drums, eq, Rack(drum=True, nested=True)])
    inst._song = types.SimpleNamespace(tracks=[track])
    ids = lambda i, d: {'target_id': inst._identity_for(track), 'device_path': [i], 'device_id': inst._identity_for(d)}
    return rs, inst, rack, drums, eq, ids


def test_insert_named_chain(setup):
    rs, inst, rack, drums, eq, ids = setup
    out = inst._cmd_insert_rack_chain(dict(ids(0, rack), name='Wet')).poll()
    assert out['chain_index'] == 0 and out['name'] == 'Wet'
    assert inst._cmd_insert_rack_chain(dict(ids(0, rack), index=0)).poll()['chain_index'] == 0
    assert [c.name for c in rack.chains] == ['Chain', 'Wet']


def test_refusals_change_nothing(setup):
    rs, inst, rack, drums, eq, ids = setup
    nested = inst._song.tracks[0].devices[3]
    for bad in (ids(1, drums), ids(2, eq), dict(ids(0, rack), index=3), dict(ids(0, rack), name=7)):
        with pytest.raises((ValueError, IndexError)): inst._cmd_insert_rack_chain(bad)
    with pytest.raises(ValueError, match='Drum Rack'): inst._cmd_insert_rack_chain(ids(3, nested))
    assert rack.chains == [] and drums.chains == [] and nested.chains == []


def test_before_live_12_3_refused(setup):
    rs, inst, rack, drums, eq, ids = setup
    rack.insert_chain = None
    with pytest.raises(ValueError, match='12.3'): inst._cmd_insert_rack_chain(ids(0, rack))
    assert rack.chains == []


def test_failure_after_insert_reports_chain_left(setup, monkeypatch):
    rs, inst, rack, drums, eq, ids = setup
    original = rack.insert_chain
    def insert_then_fail(index=None):
        original(index); raise RuntimeError('boom')
    rack.insert_chain = insert_then_fail
    with pytest.raises(rs.CommandFailure) as error: inst._cmd_insert_rack_chain(ids(0, rack))
    assert error.value.code == 'create_failed' and len(rack.chains) == 1
    assert error.value.details['rollback_requested'] is False and error.value.details['rollback_complete'] is False
    assert 'delete_chain' in error.value.details['cleanup_error']
    rack.insert_chain = original

    class Unnamed(object):
        @property
        def name(self): return 'Chain'
        @name.setter
        def name(self, value): raise RuntimeError('rename refused')
    rack.insert_chain = lambda index=None: rack.chains.append(Unnamed())
    with pytest.raises(rs.CommandFailure) as error: inst._cmd_insert_rack_chain(dict(ids(0, rack), name='Wet'))
    assert error.value.details == {'rollback_requested': False, 'rollback_complete': False} and len(rack.chains) == 2

    rack.insert_chain = original
    op = inst._cmd_insert_rack_chain(ids(0, rack))
    def broken(*args, **kwargs): raise RuntimeError('report broke')
    monkeypatch.setattr(inst, '_target_record', broken)
    with pytest.raises(rs.CommandFailure) as error: op.poll()
    assert error.value.details == {'rollback_requested': False, 'rollback_complete': False} and len(rack.chains) == 3
