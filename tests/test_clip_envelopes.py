import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Envelope:
    def __init__(self): self.steps = []
    def insert_step(self, time, length, value): self.steps.append((time, length, value))
    def value_at_time(self, time):
        held = [v for t, l, v in self.steps if t <= time < t + l]
        return held[-1] if held else 0.0


class Clip:
    is_midi_clip, is_audio_clip, looping, loop_start, loop_end = True, False, True, 0.0, 4.0
    def __init__(self): self.envelopes = {}
    def automation_envelope(self, p): return self.envelopes.get(id(p))
    def create_automation_envelope(self, p): self.envelopes[id(p)] = Envelope(); return self.envelopes[id(p)]
    def clear_envelope(self, p): self.envelopes.pop(id(p), None)


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    volume = M(name='Track Volume', min=0.0, max=1.0, value=.85, str_for_value=lambda v: '%.2f' % v)
    clip = Clip()
    track = M(name='T', clip_slots=[M(has_clip=True, clip=clip)], mixer_device=M(volume=volume, panning=None, sends=[]), devices=[])
    inst._song = M(tracks=[track], file_path='')
    ids = {'track_index': 0, 'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip), 'mixer': 'volume'}
    return rs, inst, clip, volume, ids


def test_write_read_clear(setup):
    rs, inst, clip, volume, ids = setup
    out = inst._cmd_set_clip_envelope(dict(ids, steps=[{'time': 2, 'value': .2}, {'time': 0, 'value': .5}])).poll()
    assert out['created'] and [s['length'] for s in out['steps']] == [2, 2]
    samples = inst._cmd_get_clip_envelope(dict(ids, points=9))['samples']
    assert [s['value'] for s in samples[1:8:2]] == [.5, .5, .2, .2]
    assert inst._cmd_clear_clip_envelope(ids).poll()['cleared']


def test_refusals(setup):
    rs, inst, clip, volume, ids = setup
    for bad in ({'steps': []}, {'steps': [{'time': 9, 'value': .1}]}, {'steps': [{'time': 0, 'value': 2}]}, {'steps': [{'time': 0}]},
                {'location': 'arrangement', 'steps': [{'time': 0, 'value': .1}]}, {'mixer': 'width', 'steps': [{'time': 0, 'value': .1}]}):
        with pytest.raises((ValueError, IndexError)): inst._cmd_set_clip_envelope(dict(ids, **bad))
    assert clip.envelopes == {}
    with pytest.raises(ValueError): inst._cmd_clear_clip_envelope(ids)


def test_overlapping_steps_are_refused_before_any_write(setup):
    rs, inst, clip, volume, ids = setup
    existing = clip.create_automation_envelope(volume)
    for steps in ([{'time': 0, 'value': .5, 'length': 4}, {'time': 2, 'value': .2}],
                  [{'time': 1, 'value': .5}, {'time': 1, 'value': .2}],
                  [{'time': 4, 'value': .5}],
                  [{'time': '1', 'value': .5}, {'time': 2, 'value': .2}]):
        with pytest.raises(ValueError): inst._cmd_set_clip_envelope(dict(ids, steps=steps))
    assert existing.steps == []


def test_quantized_value_must_be_an_integer(setup):
    rs, inst, clip, volume, ids = setup
    volume.is_quantized, volume.max = True, 2.0
    with pytest.raises(ValueError, match='integer'): inst._cmd_set_clip_envelope(dict(ids, steps=[{'time': 0, 'value': .5}]))
    assert clip.envelopes == {}


def test_failed_readback_clears_only_a_created_envelope(setup, monkeypatch):
    rs, inst, clip, volume, ids = setup
    monkeypatch.setattr(Envelope, 'value_at_time', lambda self, time: -1.0)  # Live ignores the steps
    op = inst._cmd_set_clip_envelope(dict(ids, steps=[{'time': 0, 'value': .5}]))
    with pytest.raises(rs.CommandFailure, match='does not hold'): op.poll()
    op.close(failed=True)
    assert clip.envelopes == {}
    existing = clip.create_automation_envelope(volume)
    op = inst._cmd_set_clip_envelope(dict(ids, steps=[{'time': 0, 'value': .5}]))
    with pytest.raises(rs.CommandFailure): op.poll()
    op.close(failed=True)
    assert clip.automation_envelope(volume) is existing


def test_device_parameter_and_missing_envelope(setup):
    rs, inst, clip, volume, ids = setup
    balance = M(name='Balance', min=-1.0, max=1.0, value=0.0)
    device = M(name='Utility', class_name='StereoGain', parameters=[M(name='Device On', min=0.0, max=1.0, value=1.0), balance])
    inst._song.tracks[0].devices = [device]
    dids = dict(ids, device_path=[0], device_id=inst._identity_for(device), parameter_index=1, parameter_id=inst._identity_for(balance))
    del dids['mixer']
    assert inst._cmd_get_clip_envelope(dids)['has_envelope'] is False
    out = inst._cmd_set_clip_envelope(dict(dids, steps=[{'time': 1, 'value': 1.0, 'length': 1}])).poll()
    assert out['parameter'] == 'Balance' and clip.automation_envelope(balance).steps == [(1, 1, 1.0)]
