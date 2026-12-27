import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


class View:
    def __init__(self, track, scene): self.selected_track, self.selected_scene, self.highlighted_clip_slot, self.detail_clip, self.follow_song, self.draw_mode = track, scene, None, None, False, False
    def select_device(self, device): self.selected_track.view.selected_device = device


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    device = M(name='EQ Eight')
    tracks = [M(name=n, clip_slots=[M(has_clip=False, slot=n + '0'), M(has_clip=False, slot=n + '1')], devices=[device], view=M(selected_device=None)) for n in ('A', 'B')]
    scenes = [M(name='1'), M(name='2')]
    visible = set(['Session'])
    app = M(is_view_visible=lambda n: n in visible, show_view=visible.add, hide_view=visible.discard, focus_view=visible.add)
    inst._song = M(tracks=tracks, return_tracks=[], master_track=M(name='Main'), scenes=scenes, view=View(tracks[0], scenes[0]))
    inst.application = lambda: M(view=app)
    return rs, inst, tracks, scenes


def test_select_and_show(setup):
    rs, inst, tracks, scenes = setup
    out = inst._cmd_set_view({'track_index': 1, 'clip_index': 1, 'device_path': [0], 'scene_index': 1, 'show': 'Arranger', 'follow_song': True}).poll()
    assert out['selected_track']['track_index'] == 1 and out['selected_scene']['scene_index'] == 1
    assert out['highlighted_clip_slot'] == {'track_index': 1, 'clip_index': 1, 'has_clip': False}
    assert out['selected_device']['device_path'] == [0] and 'Arranger' in out['visible_views'] and out['follow_song'] is True


def test_refusals(setup):
    rs, inst, tracks, scenes = setup
    for bad in ({}, {'show': 'Mixer'}, {'clip_index': 0}, {'track_index': 9}, {'draw_mode': 1}, {'bogus': 1}):
        with pytest.raises((ValueError, IndexError)): inst._cmd_set_view(bad)
    assert inst._song.view.selected_track is tracks[0]


def test_scene_must_match_the_highlighted_slot(setup):
    rs, inst, tracks, scenes = setup
    with pytest.raises(ValueError, match='scene_index equal to clip_index'):
        inst._cmd_set_view({'track_index': 1, 'clip_index': 1, 'scene_index': 0, 'show': 'Arranger'})
    view = inst._song.view
    assert view.selected_track is tracks[0] and view.selected_scene is scenes[0] and view.highlighted_clip_slot is None
    assert inst._cmd_set_view({'track_index': 1, 'clip_index': 1, 'scene_index': 1}).poll()['selected_scene']['scene_index'] == 1


def test_track_type_or_ids_without_their_index_are_refused(setup):
    rs, inst, tracks, scenes = setup
    for bad in ({'track_type': 'bogus'}, {'track_type': 'return'}, {'target_id': 'x'}, {'track_index': 0, 'device_id': 'x'}):
        with pytest.raises(ValueError): inst._cmd_set_view(bad)
    assert inst._cmd_set_view({'track_type': 'master'}).poll()['selected_track']['track_type'] == 'master'


def test_identities_are_checked(setup):
    rs, inst, tracks, scenes = setup
    read = inst._cmd_get_view({})
    inst._song.view.selected_track.view.selected_device = tracks[0].devices[0]
    device = inst._cmd_get_view({})['selected_device']
    out = inst._cmd_set_view({'track_index': 0, 'target_id': read['selected_track']['target_id'], 'device_path': [0], 'device_id': device['target_id']}).poll()
    assert out['selected_device']['target_id'] == device['target_id']
    with pytest.raises(rs.CommandFailure):
        inst._cmd_set_view({'track_index': 1, 'target_id': read['selected_track']['target_id']})
    assert inst._song.view.selected_track is tracks[0]


def test_get_view(setup):
    rs, inst, tracks, scenes = setup
    view = inst._song.view
    view.selected_scene, view.highlighted_clip_slot = scenes[1], tracks[0].clip_slots[1]
    nested = M(name='Inner')
    tracks[0].view.selected_device = nested
    out = inst._cmd_get_view({})
    assert out['selected_track']['track_index'] == 0 and out['selected_scene']['scene_index'] == 1
    assert out['highlighted_clip_slot'] == {'track_index': 0, 'clip_index': 1, 'has_clip': False}
    assert out['selected_device']['device_path'] is None and out['selected_device']['target_id']
    assert out['visible_views'] == ['Session'] and out['follow_song'] is False and 'unavailable' not in out
    with pytest.raises(ValueError): inst._cmd_get_view({'x': 1})


def test_readback_mismatch_when_live_ignores_a_selection(setup):
    rs, inst, tracks, scenes = setup
    class Stubborn(type(inst._song.view)):
        def __setattr__(self, key, value):
            if key == 'selected_track' and 'selected_track' in self.__dict__: return
            object.__setattr__(self, key, value)
    inst._song.view = Stubborn(tracks[0], scenes[0])
    with pytest.raises(rs.CommandFailure) as error:
        inst._cmd_set_view({'track_index': 1}).poll()
    assert error.value.code == 'readback_mismatch' and 'track' in str(error.value)
