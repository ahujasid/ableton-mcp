import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    groove = M(name='Swing 16ths 66', base=3, quantization_amount=0.0, random_amount=0.0, timing_amount=100.0, velocity_amount=0.0)
    clip = M(is_midi_clip=True, groove=None)
    track = M(name='T', clip_slots=[M(has_clip=True, clip=clip)])
    inst._song = M(tracks=[track], groove_pool=M(grooves=[groove]), groove_amount=1.0)
    return rs, inst, groove, clip, inst._identity_for(track)


def test_edit_and_assign(setup):
    rs, inst, groove, clip, tid = setup
    gid = inst._cmd_get_grooves({})['grooves'][0]['target_id']
    out = inst._cmd_set_groove({'groove_index': 0, 'groove_id': gid, 'base': '1/8', 'timing_amount': 50}).poll()
    assert (out['base'], out['timing_amount']) == ('1/8', 50)
    out = inst._cmd_set_clip_groove({'track_index': 0, 'target_id': tid, 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip), 'groove_index': 0, 'groove_id': gid}).poll()
    assert clip.groove is groove and out['groove']['name'] == 'Swing 16ths 66'


def test_refusals(setup):
    rs, inst, groove, clip, tid = setup
    gid = inst._identity_for(groove)
    for bad in ({'base': '1/2'}, {'timing_amount': 101}, {}, {'name': ''}):
        with pytest.raises(ValueError): inst._cmd_set_groove(dict(bad, groove_index=0, groove_id=gid))
    with pytest.raises(rs.CommandFailure): inst._cmd_set_groove({'groove_index': 0, 'timing_amount': 1})
    inst._song.groove_pool.grooves = []
    with pytest.raises(ValueError, match='empty'): inst._cmd_set_groove({'groove_index': 0, 'timing_amount': 1})


def test_velocity_amount_allows_negative(setup):
    rs, inst, groove, clip, tid = setup
    gid = inst._identity_for(groove)
    out = inst._cmd_set_groove({'groove_index': 0, 'groove_id': gid, 'velocity_amount': -100}).poll()
    assert out['velocity_amount'] == -100
    with pytest.raises(ValueError, match='velocity_amount'): inst._cmd_set_groove({'groove_index': 0, 'groove_id': gid, 'velocity_amount': -101})
    with pytest.raises(ValueError, match='timing_amount'): inst._cmd_set_groove({'groove_index': 0, 'groove_id': gid, 'timing_amount': -1})


def _clip_params(inst, tid, clip, groove, **extra):
    return dict({'track_index': 0, 'target_id': tid, 'location': 'session', 'clip_index': 0,
                 'clip_id': inst._identity_for(clip), 'groove_index': 0, 'groove_id': inst._identity_for(groove)}, **extra)


def test_set_clip_groove_stale_ids_refused_before_write(setup):
    rs, inst, groove, clip, tid = setup
    for bad in ({'clip_id': 'stale'}, {'groove_id': 'stale'}):
        with pytest.raises(rs.CommandFailure): inst._cmd_set_clip_groove(_clip_params(inst, tid, clip, groove, **bad))
    for missing in ('clip_id', 'groove_id'):
        params = _clip_params(inst, tid, clip, groove); del params[missing]
        with pytest.raises(rs.CommandFailure): inst._cmd_set_clip_groove(params)
    assert clip.groove is None


def test_set_clip_groove_readback_mismatch(setup):
    rs, inst, groove, clip, tid = setup
    class Deaf(types.SimpleNamespace):
        def __setattr__(self, key, value):
            if key != 'groove': object.__setattr__(self, key, value)
    deaf = Deaf(is_midi_clip=True); object.__setattr__(deaf, 'groove', None)
    inst._song.tracks[0].clip_slots[0].clip = deaf
    op = inst._cmd_set_clip_groove(_clip_params(inst, tid, deaf, groove))
    with pytest.raises(rs.CommandFailure, match='did not change'): op.poll()
    op.close(failed=True)  # nothing assigned, nothing to report


def test_failed_assign_on_clip_without_groove_reports_it_stays(setup):
    rs, inst, groove, clip, tid = setup
    op = inst._cmd_set_clip_groove(_clip_params(inst, tid, clip, groove))
    with pytest.raises(rs.CommandFailure) as caught: op.close(failed=True)
    assert caught.value.details['rollback_complete'] is False and clip.groove is groove
