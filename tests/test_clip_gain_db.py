import math
import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class AudioClip:
    is_audio_clip, is_midi_clip, looping, loop_start, loop_end, start_marker, end_marker, muted, color_index, launch_mode, length = True, False, True, 0.0, 4.0, 0.0, 4.0, False, 0, 0, 4.0
    pitch_coarse, pitch_fine, warping, warp_mode = 0, 0.0, True, 0
    gain = 0.4
    @property
    def gain_display_string(self):
        # rounded to 2 decimals, -inf at the bottom, like Live
        return "-inf dB" if self.gain == 0 else "%.2f dB" % (40 * math.log10(self.gain / 0.4) if self.gain > 0 else 0)


def test_gain_db_lands_on_the_display():
    rs = _load_script_module(); inst = make_instance(rs)
    clip = AudioClip(); track = types.SimpleNamespace(name='T', clip_slots=[types.SimpleNamespace(has_clip=True, clip=clip)])
    inst._song = types.SimpleNamespace(tracks=[track])
    ids = {'target_id': inst._identity_for(track), 'location': 'session', 'clip_index': 0, 'clip_id': inst._identity_for(clip)}
    out = inst._cmd_set_clip_properties(dict(ids, gain_db=-6)).poll()
    assert out['gain_display_string'] == '-6.00 dB'
    for bad in ({'gain_db': 50}, {'gain_db': -6, 'gain': .5}):
        with pytest.raises(ValueError): inst._cmd_set_clip_properties(dict(ids, **bad))
    assert clip.gain_display_string == '-6.00 dB'
