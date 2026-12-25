import json
import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

@pytest.fixture
def rs(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'
    path.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    return _load_script_module()

@pytest.mark.parametrize('raw', [
    {'read_only': 'false'}, {'read_only': 0}, {'allow': {'delete': 'false'}},
    {'deny_commands': 'delete_track'}, {'allow_commands': 'delete_track'},
    {'allow': []}, {'allow': {'mystery': True}}, {'unknown': True},
    {'saved_set_allow': {'delete': 1}}, {'deny_commands': [7]},
])
def test_malformed_policy_rejected(rs, raw):
    with pytest.raises(ValueError): rs.validate_safety_config(raw)


def test_false_never_enables_deletion(rs):
    cfg = rs.validate_safety_config({'allow': {'delete': False}, 'allow_commands': ['delete_clip']})
    assert cfg['allow']['delete'] is False


@pytest.mark.parametrize('raw', [
    {'read_only': True}, {'allow': {'edit': False}},
    {'deny_commands': ['set_tempo']}, {'allow': {'edit': 'false'}},
])
def test_direct_dispatch_cannot_bypass_policy(rs, monkeypatch, tmp_path, raw):
    path = tmp_path / 'direct.json'
    path.write_text(json.dumps(raw))
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    inst = make_instance(rs)
    writes = []
    inst._set_tempo = lambda value: writes.append(value)
    result = inst._execute_command({'type': 'set_tempo', 'params': {'tempo': 130}})
    assert result['error']['code'] == 'safety_refused'
    assert writes == []


def test_missing_explicit_policy_fails_closed(rs, monkeypatch, tmp_path):
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(tmp_path / 'missing.json'))
    inst = make_instance(rs)
    assert inst._execute_command({'type': 'start_playback'})['error']['code'] == 'safety_refused'
    assert inst._execute_command({'type': 'get_script_info'})['status'] == 'success'


def _refuse_clear(rs, monkeypatch, tmp_path, config, file_path):
    path = tmp_path / 'policy.json'
    path.write_text(json.dumps(config))
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    inst = make_instance(rs)
    inst._song = types.SimpleNamespace(file_path=file_path)
    inst._clear_notes_from_clip = lambda *args: {'cleared_count': 1}
    return inst._execute_command({'type': 'clear_notes_from_clip', 'params': {}})


def _suggested_config(message):
    start = message.index('{')
    return json.JSONDecoder().raw_decode(message[start:])[0]


@pytest.mark.parametrize('config, file_path, suggested', [
    ({}, '', {'allow': {'delete': True}, 'saved_set_allow': {'delete': True}}),
    ({}, '/sets/a.als', {'allow': {'delete': True}, 'saved_set_allow': {'delete': True}}),
    ({'allow': {'delete': True}}, '/sets/a.als', {'saved_set_allow': {'delete': True}}),
    ({'allow': {'delete': True}}, None, {'saved_set_allow': {'delete': True}}),  # saved state unknown
    ({'saved_set_allow': {'delete': True}}, '', {'allow': {'delete': True}}),
])
def test_refusal_names_settings_that_allow_it(rs, monkeypatch, tmp_path, config, file_path, suggested):
    refused = _refuse_clear(rs, monkeypatch, tmp_path, config, file_path)
    assert refused['error']['code'] == 'safety_refused'
    assert 'ABLETON_MCP_SAFETY_CONFIG' in refused['message']
    assert 'Ask the user' in refused['message']
    assert _suggested_config(refused['message']) == suggested
    assert ('unless Live reports the set as unsaved' in refused['message']) == (len(suggested) == 2)
    # Following the advice must work, not lead to a second refusal.
    fixed = dict(config, **suggested)
    assert _refuse_clear(rs, monkeypatch, tmp_path, fixed, file_path)['status'] == 'success'


def test_refusal_names_default_policy_file(rs, monkeypatch, tmp_path):
    monkeypatch.delenv('ABLETON_MCP_SAFETY_CONFIG')
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    result = make_instance(rs)._execute_command({'type': 'delete_clip', 'params': {}})
    assert '~/.config/ableton-mcp/safety.json' in result['message']
    assert str(tmp_path) not in result['message']


def test_read_only_refusal_does_not_suggest_allow(rs, monkeypatch, tmp_path):
    result = _refuse_clear(rs, monkeypatch, tmp_path, {'read_only': True}, '')
    assert 'read_only is true' in result['message']
    assert '{' not in result['message']
