from tests.track_fakes import setup, finish


def test_back_to_arrangement_only_writes_when_lit(setup):
    rs, inst, track, master, token = setup
    assert finish(rs, inst._cmd_back_to_arrangement({}))['changed'] is True
    assert inst._cmd_back_to_arrangement({}) == {'back_to_arranger': False, 'changed': False}


def test_back_to_arrangement_is_a_playback_command(setup, monkeypatch, tmp_path):
    import json
    rs, inst, track, master, token = setup
    inst._song.file_path = ''
    inst._song.begin_undo_step = inst._song.end_undo_step = lambda: None
    path = tmp_path / 'safety.json'
    path.write_text(json.dumps({'allow': {'playback': False}}))
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    out = inst._execute_command({'type': 'back_to_arrangement', 'params': {}})
    assert out['error']['code'] == 'safety_refused' and inst._song.back_to_arranger is True
    path.write_text('{}')
    assert inst._execute_command({'type': 'back_to_arrangement', 'params': {'x': 1}})['status'] == 'error'
    assert finish(rs, inst._execute_command({'type': 'back_to_arrangement', 'params': {}}))['changed'] is True
