import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Clip:
    is_midi_clip = True
    def __init__(self): self.notes = [types.SimpleNamespace(note_id=i) for i in (1, 2, 3)]
    def get_all_notes_extended(self): return tuple(self.notes)
    def remove_notes_by_id(self, ids): self.notes = [n for n in self.notes if n.note_id not in ids]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    path = tmp_path / 'safety.json'; path.write_text('{"allow": {"delete": true}}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(path))
    rs = _load_script_module(); inst = make_instance(rs)
    clip = Clip()
    track = types.SimpleNamespace(name='T', clip_slots=[types.SimpleNamespace(has_clip=True, clip=clip)])
    inst._song = types.SimpleNamespace(tracks=[track], file_path='')
    inst._checked_midi_clip_type_for_write = lambda c: None
    ids = {'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}
    return rs, inst, clip, ids


def test_remove_by_id_is_verified(setup):
    rs, inst, clip, ids = setup
    assert inst._cmd_remove_notes(dict(ids, note_ids=[1, 3])).poll()['removed'] == 2
    assert [n.note_id for n in clip.notes] == [2]


def test_stale_ids_and_safety(setup, monkeypatch, tmp_path):
    rs, inst, clip, ids = setup
    with pytest.raises(rs.CommandFailure): inst._cmd_remove_notes(dict(ids, note_ids=[1, 9]))
    with pytest.raises(ValueError): inst._cmd_remove_notes(dict(ids, note_ids=[]))
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    assert inst._execute_command({'type': 'remove_notes', 'params': dict(ids, note_ids=[1])})['error']['code'] == 'safety_refused'
    assert len(clip.notes) == 3


def test_duplicate_ids_and_note_limit_refused(setup):
    rs, inst, clip, ids = setup
    clip.remove_notes_by_id = lambda ids: pytest.fail('nothing may be removed')
    with pytest.raises(ValueError, match='Duplicate'): inst._cmd_remove_notes(dict(ids, note_ids=[1, 1, 1]))
    clip.notes = [types.SimpleNamespace(note_id=i) for i in range(10001)]
    with pytest.raises(ValueError, match='10000'): inst._cmd_remove_notes(dict(ids, note_ids=[1]))
