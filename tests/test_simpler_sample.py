import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Sample:
    def __init__(self, path): self.file_path, self.length, self.sample_rate, self.start_marker, self.end_marker, self.warping, self.slicing_style, self.slices = path, 44100, 44100, 0, 44100, False, 0, [0]
    def insert_slice(self, t): self.slices = sorted(self.slices + [t])
    def remove_slice(self, t): self.slices.remove(t)
    def clear_slices(self): self.slices = []


class Simpler:
    name, class_name, parameters, can_have_chains, voices, retrigger, playback_mode = 'Simpler', 'OriginalSimpler', [], False, 1, False, 0
    def __init__(self): self.sample, self.calls = None, []
    def replace_sample(self, path): self.sample = Sample(path)
    def reverse(self): self.calls.append('reverse')
    def warp_as(self, beats): self.calls.append(('warp_as', beats))


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    device = Simpler(); track = types.SimpleNamespace(name='T', devices=[device])
    inst._song = types.SimpleNamespace(tracks=[track])
    return rs, inst, device, {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(device)}


def test_replace_slice_and_edit(setup):
    rs, inst, device, ids = setup
    with pytest.raises(ValueError, match='no sample'): inst._cmd_simpler_sample(dict(ids, action='reverse'))
    assert inst._cmd_simpler_sample(dict(ids, action='replace_sample', file_path='/k.wav')).poll()['sample']['file_path'] == '/k.wav'
    assert inst._cmd_simpler_sample(dict(ids, action='slicing_style', slicing_style='Manual')).poll()['sample']['slicing_style'] == 'Manual'
    assert 22050 in inst._cmd_simpler_sample(dict(ids, action='insert_slice', time=22050)).poll()['sample']['slices']
    inst._cmd_simpler_sample(dict(ids, action='warp_as', beats=8)).poll()
    assert device.calls == [('warp_as', 8)]


def test_refusals(setup):
    rs, inst, device, ids = setup
    device.replace_sample('/k.wav')
    for bad in ({'action': 'remove_slice', 'time': 5}, {'action': 'insert_slice', 'time': 0}, {'action': 'insert_slice', 'time': 99999},
                {'action': 'slicing_style', 'slicing_style': 'Random'}, {'action': 'warp_as', 'beats': 0}, {'action': 'shred'}):
        with pytest.raises(ValueError): inst._cmd_simpler_sample(dict(ids, **bad))
    device.sample.insert_slice = lambda t: None
    with pytest.raises(rs.CommandFailure): inst._cmd_simpler_sample(dict(ids, action='insert_slice', time=100)).poll()


def test_slice_removal_is_a_delete(setup, monkeypatch, tmp_path):
    rs, inst, device, ids = setup
    device.replace_sample('/k.wav'); device.sample.slices = [0, 100]; inst._song.file_path = ''
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    for action in ({'action': 'remove_slice', 'time': 100}, {'action': 'clear_slices'}):
        assert inst._execute_command({'type': 'simpler_sample', 'params': dict(ids, **action)})['error']['code'] == 'safety_refused'
    assert device.sample.slices == [0, 100]
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    assert 100 not in inst._cmd_simpler_sample(dict(ids, action='remove_slice', time=100)).poll()['sample']['slices']


def test_replace_with_same_file_is_success(setup):
    rs, inst, device, ids = setup
    device.replace_sample('/k.wav')
    assert inst._cmd_simpler_sample(dict(ids, action='replace_sample', file_path='/k.wav')).poll()['sample']['file_path'] == '/k.wav'
    device.replace_sample = lambda path: None
    device.sample = None
    with pytest.raises(rs.CommandFailure, match='did not apply'):
        inst._cmd_simpler_sample(dict(ids, action='replace_sample', file_path='/k.wav')).poll()
