import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Lane:
    def __init__(self, name): self.name, self.arrangement_clips = name, []


class Track:
    name = 'Vox'
    def __init__(self): self.take_lanes = [Lane('Take 1')]
    def create_take_lane(self): self.take_lanes = self.take_lanes + [Lane('')]


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    track = Track(); inst._song = M(tracks=[track])
    return rs, inst, track, {'track_index': 0, 'target_id': inst._identity_for(track)}


def run(rs, op):
    while True:
        out = op.poll()
        if out is not rs._WAIT_FOR_TICK: return out


def test_create_named_then_rename(setup):
    rs, inst, track, ids = setup
    out = run(rs, inst._cmd_create_take_lane(dict(ids, name='Comp')))
    assert (out['take_lane_index'], out['name']) == (1, 'Comp')
    out = inst._cmd_set_take_lane(dict(ids, take_lane_index=1, take_lane_id=out['target_id'], name='Best')).poll()
    assert out['name'] == 'Best' and [l['name'] for l in inst._cmd_get_take_lanes({'track_index': 0})['take_lanes']] == ['Take 1', 'Best']


def test_refusals(setup):
    rs, inst, track, ids = setup
    with pytest.raises(rs.CommandFailure): inst._cmd_set_take_lane(dict(ids, take_lane_index=0, name='x'))
    with pytest.raises(ValueError): inst._cmd_set_take_lane(dict(ids, take_lane_index=0, take_lane_id=inst._identity_for(track.take_lanes[0]), name=''))
    track.create_take_lane = lambda: None
    with pytest.raises(rs.CommandFailure): run(rs, inst._cmd_create_take_lane(ids))


def test_late_listing_is_named_in_later_tick_and_flagged(setup):
    rs, inst, track = setup[:3]; ids = setup[3]
    pending = []
    track.create_take_lane = lambda: pending.append(Lane(''))
    op = inst._cmd_create_take_lane(dict(ids, name='Comp'))
    assert op.poll() is rs._WAIT_FOR_TICK
    track.take_lanes = track.take_lanes + pending
    assert op.poll() is rs._WAIT_FOR_TICK
    out = op.poll()
    assert out['name'] == 'Comp' and out['named_in_separate_undo_step'] is True


def test_same_tick_name_has_no_flag(setup):
    rs, inst, track, ids = setup
    assert 'named_in_separate_undo_step' not in run(rs, inst._cmd_create_take_lane(dict(ids, name='Comp')))


def test_name_that_does_not_land_is_readback_mismatch(setup):
    rs, inst, track, ids = setup
    class Stubborn(Lane):
        def __setattr__(self, key, value): object.__setattr__(self, key, 'Take 2' if key == 'name' else value)
    track.create_take_lane = lambda: setattr(track, 'take_lanes', track.take_lanes + [Stubborn('')])
    with pytest.raises(rs.CommandFailure, match='did not land'): run(rs, inst._cmd_create_take_lane(dict(ids, name='Comp')))


def test_create_refuses_empty_name_before_write(setup):
    rs, inst, track, ids = setup
    with pytest.raises(ValueError, match='non-empty'): inst._cmd_create_take_lane(dict(ids, name=''))
    assert len(track.take_lanes) == 1


def test_create_take_lane_is_structure(setup, monkeypatch, tmp_path):
    rs, inst, track, ids = setup
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"structure": false}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    assert inst._execute_command({'type': 'create_take_lane', 'params': ids})['error']['code'] == 'safety_refused'
    assert len(track.take_lanes) == 1
