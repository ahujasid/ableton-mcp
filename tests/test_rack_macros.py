import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Rack:
    name, class_name, parameters, can_have_chains, chains = 'Rack', 'AudioEffectGroupDevice', [], True, []
    def __init__(self): self.visible_macro_count, self.variation_count, self.selected_variation_index, self.calls = 8, 0, -1, []
    def add_macro(self): self.visible_macro_count += 2  # Live adds macros in pairs
    def remove_macro(self): self.visible_macro_count -= 2
    def randomize_macros(self): self.calls.append('randomize')
    def store_variation(self): self.variation_count += 1
    def recall_selected_variation(self): self.calls.append(('recall', self.selected_variation_index))
    def recall_last_used_variation(self): self.calls.append('last')
    def delete_selected_variation(self): self.variation_count -= 1


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    rack = Rack(); track = types.SimpleNamespace(name='T', devices=[rack])
    inst._song = types.SimpleNamespace(tracks=[track], file_path='')
    return rs, inst, rack, {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(rack)}


def test_macro_count_and_variations(setup):
    rs, inst, rack, ids = setup
    assert inst._cmd_rack_macros(dict(ids, action='add_macro')).poll()['visible_macro_count'] == 10
    assert inst._cmd_rack_macros(dict(ids, action='store_variation')).poll()['variation_count'] == 1
    assert inst._cmd_rack_macros(dict(ids, action='recall_variation', variation=0)).poll()['selected_variation_index'] == 0
    assert rack.calls == [('recall', 0)]
    assert inst._cmd_rack_macros(dict(ids, action='randomize')).poll()['action'] == 'randomize'
    assert inst._cmd_delete_rack_variation(dict(ids, variation=0)).poll()['variation_count'] == 0
    assert inst._cmd_get_rack({'device_path': [0]})['visible_macro_count'] == 10


def test_limits_and_unapplied_actions(setup):
    rs, inst, rack, ids = setup
    with pytest.raises(IndexError): inst._cmd_rack_macros(dict(ids, action='recall_variation', variation=0))
    with pytest.raises(ValueError): inst._cmd_rack_macros(dict(ids, action='recall_last_variation'))
    with pytest.raises(ValueError): inst._cmd_rack_macros(dict(ids, action='explode'))
    rack.visible_macro_count = 16
    with pytest.raises(ValueError): inst._cmd_rack_macros(dict(ids, action='add_macro'))
    rack.visible_macro_count = 8; rack.store_variation = lambda: None
    with pytest.raises(rs.CommandFailure, match='did not apply'): inst._cmd_rack_macros(dict(ids, action='store_variation')).poll()


def test_delete_variation_is_a_delete(setup, monkeypatch, tmp_path):
    rs, inst, rack, ids = setup
    rack.variation_count = 1
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    assert inst._execute_command({'type': 'delete_rack_variation', 'params': dict(ids, variation=0)})['error']['code'] == 'safety_refused'
    assert rack.variation_count == 1


def test_remove_macro(setup):
    rs, inst, rack, ids = setup
    assert inst._cmd_rack_macros(dict(ids, action='remove_macro')).poll()['visible_macro_count'] == 6
    rack.visible_macro_count = 1
    with pytest.raises(ValueError): inst._cmd_rack_macros(dict(ids, action='remove_macro'))
    assert rack.visible_macro_count == 1


def test_variation_only_with_recall_variation(setup):
    rs, inst, rack, ids = setup
    rack.variation_count = 3
    for action in ('recall_last_variation', 'store_variation', 'randomize', 'add_macro'):
        with pytest.raises(ValueError, match='only to recall_variation'): inst._cmd_rack_macros(dict(ids, action=action, variation=2))
    assert rack.calls == [] and rack.variation_count == 3 and rack.visible_macro_count == 8


def test_delete_variation_unverified(setup):
    rs, inst, rack, ids = setup
    rack.variation_count = 2; rack.delete_selected_variation = lambda: None
    with pytest.raises(rs.CommandFailure) as error: inst._cmd_delete_rack_variation(dict(ids, variation=1)).poll()
    assert error.value.code == 'delete_unverified'
