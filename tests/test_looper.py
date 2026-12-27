import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Looper:
    name, class_name, can_have_chains, record_length_list = 'Looper', 'Looper', False, [' 1 bar']
    def __init__(self):
        self.state = M(name='State', value=0, str_for_value=lambda v: ['Stop', 'Record', 'Play', 'Overdub'][int(v)])
        self.parameters = [M(name='Device On', value=1), self.state]
        self.loop_length, self.tempo, self.calls = 0.0, 120.0, []
    def record(self): self.state.value = 1
    def stop(self): self.state.value = 0
    def double_speed(self): self.calls.append('double_speed')
    def export_to_clip_slot(self, slot): slot.has_clip, slot.clip = True, M(name='Loop')
    def clear(self): self.loop_length = 0.0


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    looper = Looper(); slot = M(has_clip=False)
    track = M(name='Gtr', devices=[looper], has_audio_input=True, clip_slots=[slot])
    inst._song = M(tracks=[track], file_path='')
    ids = {'track_index': 0, 'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(looper)}
    return rs, inst, looper, slot, ids


def test_transport_edit_export(setup):
    rs, inst, looper, slot, ids = setup
    assert inst._cmd_looper_transport(dict(ids, action='record')).poll()['state'] == 'Record'
    with pytest.raises(ValueError, match='no recorded loop'):
        inst._cmd_looper_edit(dict(ids, action='export', export_track_index=0, export_track_id=ids['target_id'], export_clip_index=0))
    looper.loop_length = 8.0
    out = inst._cmd_looper_edit(dict(ids, action='export', export_track_index=0, export_track_id=ids['target_id'], export_clip_index=0)).poll()
    assert out['exported']['name'] == 'Loop'
    inst._cmd_looper_edit(dict(ids, action='double_speed')).poll()
    assert looper.calls == ['double_speed']


def test_refusals(setup, monkeypatch, tmp_path):
    rs, inst, looper, slot, ids = setup
    for bad in ({'action': 'rewind'}, {'action': 'undo', 'export_clip_index': 0}):
        with pytest.raises(ValueError): inst._cmd_looper_edit(dict(ids, **bad))
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    assert inst._execute_command({'type': 'clear_looper', 'params': ids})['error']['code'] == 'safety_refused'


def _export(ids, **extra):
    return dict(ids, action='export', export_track_index=0, export_track_id=ids['target_id'], export_clip_index=0, **extra)


def test_export_waits_then_fails_when_no_clip(setup):
    rs, inst, looper, slot, ids = setup
    looper.loop_length = 8.0
    looper.export_to_clip_slot = lambda s: None
    op = inst._cmd_looper_edit(_export(ids))
    for _ in range(9): assert op.poll() is rs._WAIT_FOR_TICK
    with pytest.raises(rs.CommandFailure, match='made no clip'): op.poll()


def test_export_clip_arriving_late_is_reported(setup):
    rs, inst, looper, slot, ids = setup
    looper.loop_length = 8.0
    looper.export_to_clip_slot = lambda s: None
    op = inst._cmd_looper_edit(_export(ids))
    assert op.poll() is rs._WAIT_FOR_TICK
    slot.has_clip, slot.clip = True, M(name='Loop')
    assert op.poll()['exported']['name'] == 'Loop'


def test_export_refusals(setup):
    rs, inst, looper, slot, ids = setup
    looper.loop_length = 8.0
    track = inst._song.tracks[0]
    track.is_frozen = True
    with pytest.raises(ValueError, match='frozen'): inst._cmd_looper_edit(_export(ids))
    track.is_frozen = False
    slot.has_clip = True
    with pytest.raises(ValueError, match='not empty'): inst._cmd_looper_edit(_export(ids))
    slot.has_clip = False
    track.devices[0] = M(name='Reverb', class_name='Reverb', can_have_chains=False, parameters=[])
    ids = dict(ids, device_id=inst._identity_for(track.devices[0]))
    with pytest.raises(ValueError, match='not a Looper'): inst._cmd_looper_edit(_export(ids))
