import sys
import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class Clip:
    is_midi_clip = True
    def __init__(self):
        self.notes = [types.SimpleNamespace(note_id=1, pitch=60, start_time=1.0, duration=.5, velocity=90),
                      types.SimpleNamespace(note_id=2, pitch=64, start_time=2.0, duration=.5, velocity=90)]
        self.calls = []
    def quantize_pitch(self, *args): self.calls.append(('quantize_pitch',) + args)
    def duplicate_region(self, *args): self.calls.append(('region',) + args); self.notes.append(types.SimpleNamespace(note_id=9))
    def add_new_notes(self, specs): self.calls.append(('add', specs)); self.notes.append(types.SimpleNamespace(note_id=8))


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    clip = Clip(); track = types.SimpleNamespace(name='T', clip_slots=[types.SimpleNamespace(has_clip=True, clip=clip)])
    inst._song = types.SimpleNamespace(tracks=[track])
    inst._bounded_native_notes = lambda c: list(c.notes)
    inst._checked_midi_clip_type_for_write = lambda c: None
    return rs, inst, clip, {'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}


def test_three_edits(setup, monkeypatch):
    rs, inst, clip, ids = setup
    inst._cmd_edit_notes(dict(ids, action='quantize_pitch', pitch=60, grid='1/8')).poll()
    out = inst._cmd_edit_notes(dict(ids, action='duplicate_region', region_length=2, destination_time=4, transpose=12)).poll()
    assert out['notes_after'] == 3
    live = types.ModuleType('Live'); live.Clip = types.SimpleNamespace(MidiNoteSpecification=lambda **kw: kw)
    monkeypatch.setitem(sys.modules, 'Live', live)
    inst._cmd_edit_notes(dict(ids, action='duplicate_notes', note_ids=[1, 2], transpose=-12)).poll()
    assert clip.calls[:2] == [('quantize_pitch', 60, 2, 1.0), ('region', 0, 2, 4, -1, 12)]
    added = clip.calls[2][1]
    # no destination: right after the selection (1.0..2.5), like Live's own duplicate
    assert [(n['pitch'], n['start_time']) for n in added] == [(48, 2.5), (52, 3.5)] and added[0]['velocity'] == 90


def test_bad_edits_refused(setup):
    rs, inst, clip, ids = setup
    for bad in ({'action': 'quantize_pitch'}, {'action': 'quantize_pitch', 'pitch': 200}, {'action': 'duplicate_region', 'destination_time': 4},
                {'action': 'duplicate_region', 'region_length': 1, 'destination_time': 4, 'transpose': 1.5}, {'action': 'scramble'}):
        with pytest.raises((ValueError, TypeError, IndexError)): inst._cmd_edit_notes(dict(ids, **bad))
    with pytest.raises(rs.CommandFailure): inst._cmd_edit_notes(dict(ids, action='duplicate_notes', note_ids=[7]))
    assert clip.calls == []


def test_empty_region_and_unused_keys_refused_before_write(setup):
    rs, inst, clip, ids = setup
    region = dict(ids, action='duplicate_region', region_start=4, region_length=2, destination_time=8)
    with pytest.raises(ValueError, match='No notes in the region'): inst._cmd_edit_notes(region)
    with pytest.raises(ValueError, match='at pitch 61'): inst._cmd_edit_notes(dict(region, region_start=0, pitch=61))
    for bad in ({'action': 'duplicate_notes', 'note_ids': [1], 'pitch': 99}, {'action': 'duplicate_notes', 'note_ids': [1], 'grid': '1/4'},
                {'action': 'quantize_pitch', 'pitch': 60, 'transpose': 12}, {'action': 'duplicate_region', 'region_length': 1, 'destination_time': 4, 'amount': .5}):
        with pytest.raises(ValueError, match='does not use'): inst._cmd_edit_notes(dict(ids, **bad))
    assert clip.calls == []
