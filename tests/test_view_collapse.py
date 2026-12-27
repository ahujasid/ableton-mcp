import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


def test_collapse_track_and_device():
    rs = _load_script_module(); inst = make_instance(rs)
    device = M(name='EQ', view=M(is_collapsed=False))
    track = M(name='A', clip_slots=[], devices=[device], view=M(selected_device=None, is_collapsed=False))
    view = M(selected_track=track, selected_scene=None, highlighted_clip_slot=None, detail_clip=None, follow_song=False, draw_mode=False,
             select_device=lambda d: setattr(track.view, 'selected_device', d))
    inst._song = M(tracks=[track], return_tracks=[], master_track=M(name='Main'), scenes=[], view=view)
    inst.application = lambda: M(view=M(is_view_visible=lambda n: False, show_view=print, hide_view=print, focus_view=print))
    out = inst._cmd_set_view({'track_index': 0, 'collapsed': True, 'device_path': [0], 'device_collapsed': True}).poll()
    assert out['track_collapsed'] is True and out['device_collapsed'] is True
    for bad in ({'collapsed': True}, {'track_index': 0, 'device_collapsed': True}, {'track_index': 0, 'collapsed': 1}):
        with pytest.raises(ValueError): inst._cmd_set_view(bad)


class StuckView:
    selected_device = None
    @property
    def is_collapsed(self): return False
    @is_collapsed.setter
    def is_collapsed(self, value): pass


def _song(inst, track, master):
    view = M(selected_track=track, selected_scene=None, highlighted_clip_slot=None, detail_clip=None, follow_song=False, draw_mode=False,
             select_device=lambda d: None)
    inst._song = M(tracks=[track], return_tracks=[], master_track=master, scenes=[], view=view)
    inst.application = lambda: M(view=M(is_view_visible=lambda n: False, show_view=print, hide_view=print, focus_view=print))
    view.selected_track = track


def test_collapse_that_does_not_stick_is_reported():
    rs = _load_script_module(); inst = make_instance(rs)
    track = M(name='A', clip_slots=[], devices=[], view=StuckView())
    _song(inst, track, M(name='Main', view=M(is_collapsed=False)))
    with pytest.raises(rs.CommandFailure, match='collapsed') as err:
        inst._cmd_set_view({'track_index': 0, 'collapsed': True}).poll()
    assert err.value.code == 'readback_mismatch'


def test_collapse_master_without_index():
    rs = _load_script_module(); inst = make_instance(rs)
    master = M(name='Main', clip_slots=[], devices=[], view=M(selected_device=None, is_collapsed=False))
    _song(inst, master, master)
    out = inst._cmd_set_view({'track_type': 'master', 'collapsed': True}).poll()
    assert out['track_collapsed'] is True and master.view.is_collapsed is True
