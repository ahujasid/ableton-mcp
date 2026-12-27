"""Fakes shared by the track and mixer extra tests."""
import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance
from tests.test_integrated_mixer import Param


class Auto(Param):
    def __init__(self, name, state):
        Param.__init__(self, .5); self.name, self.automation_state = name, state
    def re_enable_automation(self): self.automation_state = 1


def make_track(name='T', **extra):
    mixer = types.SimpleNamespace(volume=Auto('Volume', 2), panning=Auto('Pan', 0), sends=[],
        panning_mode=0, crossfade_assign=1, left_split_stereo=Param(-1, -1, 1, '50L'), right_split_stereo=Param(1, -1, 1, '50R'),
        crossfader=Param(0, -1, 1, '0'), cue_volume=Param(.85, 0, 1, '0.0 dB'))
    fields = dict(name=name, mute=False, solo=False, arm=False, can_be_armed=True, mixer_device=mixer, devices=[],
                  current_monitoring_state=1, color_index=3, is_foldable=False, fold_state=0, performance_impact=.25,
                  output_meter_left=.5, output_meter_right=.25, output_meter_level=.5)
    fields.update(extra)
    return types.SimpleNamespace(**fields)


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    track, master = make_track(), make_track('Master')
    inst._song = types.SimpleNamespace(tracks=[track], return_tracks=[], master_track=master,
                                       re_enable_automation_enabled=True, back_to_arranger=True)
    return rs, inst, track, master, inst._get_target_identity({})['target_id']


def finish(rs, op):
    result = op.poll()
    while result is rs._WAIT_FOR_TICK: result = op.poll()
    return result
