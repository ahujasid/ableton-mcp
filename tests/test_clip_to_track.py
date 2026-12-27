import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class Slot:
    def __init__(self, clip=None): self.clip, self.has_clip = clip, clip is not None
    def duplicate_clip_to(self, dest): dest.clip, dest.has_clip = M(name=self.clip.name), True
    def delete_clip(self): self.clip, self.has_clip = None, False


def test_copy_to_another_midi_track_only():
    rs = _load_script_module(); inst = make_instance(rs)
    source = M(name='A', has_midi_input=True, clip_slots=[Slot(M(name='Riff'))])
    other = M(name='B', has_midi_input=True, clip_slots=[Slot(), Slot()])
    audio = M(name='C', has_midi_input=False, clip_slots=[Slot()])
    inst._song = M(tracks=[source, other, audio], file_path='')
    base = {'action': 'duplicate_clip', 'track_index': 0, 'target_id': inst._identity_for(source), 'clip_index': 0, 'clip_id': inst._identity_for(source.clip_slots[0].clip)}
    out = inst._cmd_edit_structure(dict(base, destination_track_index=1, destination_track_id=inst._identity_for(other), destination_index=1,
                                        destination_slot_id=inst._identity_for(other.clip_slots[1]))).poll()
    assert other.clip_slots[1].clip.name == 'Riff' and out['target_id']
    with pytest.raises(ValueError, match='same kind'):
        inst._cmd_edit_structure(dict(base, destination_track_index=2, destination_track_id=inst._identity_for(audio), destination_index=0,
                                      destination_slot_id=inst._identity_for(audio.clip_slots[0])))
    with pytest.raises(rs.CommandFailure, match='identity'):
        inst._cmd_edit_structure(dict(base, destination_track_index=1, destination_index=0, destination_slot_id=inst._identity_for(other.clip_slots[0])))


def _setup(rs, inst):
    source = M(name='A', has_midi_input=False, has_audio_input=True, clip_slots=[Slot(M(name='Loop'))])
    other = M(name='B', has_midi_input=False, has_audio_input=True, clip_slots=[Slot()])
    group = M(name='G', has_midi_input=False, has_audio_input=False, is_foldable=True, clip_slots=[Slot()])
    inst._song = M(tracks=[source, other, group], file_path='')
    base = {'action': 'duplicate_clip', 'track_index': 0, 'target_id': inst._identity_for(source), 'clip_index': 0, 'clip_id': inst._identity_for(source.clip_slots[0].clip)}
    return source, other, group, base


def test_destination_track_failures_change_nothing():
    rs = _load_script_module(); inst = make_instance(rs)
    source, other, group, base = _setup(rs, inst)
    slot_id = inst._identity_for(other.clip_slots[0])
    with pytest.raises(ValueError, match='goes with destination_track_index'):
        inst._cmd_edit_structure(dict(base, destination_track_id=inst._identity_for(other), destination_index=0, destination_slot_id=slot_id))
    with pytest.raises(rs.CommandFailure) as stale:
        inst._cmd_edit_structure(dict(base, destination_track_index=1, destination_track_id=inst._identity_for(source), destination_index=0, destination_slot_id=slot_id))
    assert stale.value.code == 'stale_target'
    with pytest.raises(ValueError, match='group track'):
        inst._cmd_edit_structure(dict(base, destination_track_index=2, destination_track_id=inst._identity_for(group), destination_index=0,
                                      destination_slot_id=inst._identity_for(group.clip_slots[0])))
    assert not other.clip_slots[0].has_clip and not group.clip_slots[0].has_clip


def test_destination_track_fields_refused_outside_duplicate_clip():
    rs = _load_script_module(); inst = make_instance(rs)
    source, other, group, base = _setup(rs, inst)
    with pytest.raises(ValueError, match='only with duplicate_clip'):
        inst._cmd_edit_structure(dict(base, action='rename_clip', name='X', destination_track_index=99))
    assert source.clip_slots[0].clip.name == 'Loop'

