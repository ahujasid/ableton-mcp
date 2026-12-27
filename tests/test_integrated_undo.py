import json
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Song:
    def __init__(self, can_undo=True, can_redo=False):
        self.can_undo, self.can_redo, self.calls = can_undo, can_redo, []
        self.file_path = ''  # unsaved set
    def undo(self): self.calls.append('undo'); self.can_undo, self.can_redo = False, True
    def redo(self): self.calls.append('redo'); self.can_undo, self.can_redo = True, False
    def begin_undo_step(self): self.calls.append('begin')
    def end_undo_step(self): self.calls.append('end')


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'
    path.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module()
    inst = make_instance(rs)
    inst._song = Song()
    return rs, inst, path



def test_undo_reports_state_after_the_tick_and_opens_no_undo_step(setup):
    rs, inst, _ = setup
    op = inst._execute_command({'type': 'undo', 'params': {}})
    assert isinstance(op, rs.DeferredOperation)
    assert op.poll() == {'can_undo': False, 'can_redo': True, 'undone': True}
    assert inst._song.calls == ['undo']  # never wrapped in begin/end_undo_step
    assert inst._execute_command({'type': 'redo', 'params': {}}).poll()['redone'] is True


def test_nothing_to_undo_and_unknown_params_refused(setup):
    rs, inst, _ = setup
    inst._song.can_undo = False
    assert inst._execute_command({'type': 'undo', 'params': {}})['error']['code'] == 'nothing_to_undo'
    assert inst._execute_command({'type': 'redo', 'params': {}})['error']['code'] == 'nothing_to_redo'
    assert inst._execute_command({'type': 'undo', 'params': {'steps': 3}})['status'] == 'error'
    assert inst._song.calls == []


def test_undo_is_gated_by_its_safety_category(setup):
    rs, inst, path = setup
    path.write_text(json.dumps({'allow': {'undo': False}}))
    assert inst._execute_command({'type': 'undo', 'params': {}})['error']['code'] == 'safety_refused'
    assert inst._execute_command({'type': 'get_undo_state', 'params': {}})['result'] == {'can_undo': True, 'can_redo': False}
    assert inst._song.calls == []


def test_undo_is_refused_in_saved_sets_by_default(setup):
    # Undo reverts whoever made the newest step, so it must not remove a user's saved work.
    rs, inst, path = setup
    inst._song.file_path = '/home/u/My Song.als'
    for command in ('undo', 'redo'):
        assert inst._execute_command({'type': command, 'params': {}})['error']['code'] == 'safety_refused'
    assert inst._song.calls == []
    path.write_text(json.dumps({'saved_set_allow': {'undo': True}}))
    assert inst._execute_command({'type': 'undo', 'params': {}}).poll()['undone'] is True


def test_undo_tools_are_registered_and_advertised(setup):
    rs, inst, _ = setup
    from MCP_Server.integration_tools import TOOL_DESCRIPTIONS
    for name in ('get_undo_state', 'undo', 'redo'):
        assert name in TOOL_DESCRIPTIONS and name in rs.SCRIPT_CAPABILITIES
    assert TOOL_DESCRIPTIONS['undo'][0] and not TOOL_DESCRIPTIONS['get_undo_state'][0]
