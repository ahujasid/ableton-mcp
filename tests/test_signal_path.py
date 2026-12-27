import types
from tests.test_remote_script_bridge import _load_script_module, make_instance

M = types.SimpleNamespace


def param(name, value, display, minimum=0.0, maximum=1.0, automation=0):
    return M(name=name, value=value, min=minimum, max=maximum, automation_state=automation, str_for_value=lambda v, d=display: d)


def routing(name): return M(display_name=name)


def test_problems_are_explained():
    rs = _load_script_module(); inst = make_instance(rs)
    mixer = M(volume=param('Track Volume', 0.0, '-inf dB'), panning=param('Track Panning', 0.0, 'C', -1.0), sends=[param('Send', .5, '-6.0 dB')],
              panning_mode=0, crossfade_assign=1)
    device = M(name='Utility', is_active=True, parameters=[param('Device On', 0.0, 'Off'), param('Gain', .5, '-3.0 dB', automation=1)])
    track = M(name='Vox', mute=True, solo=False, arm=False, can_be_armed=True, current_monitoring_state=1, mixer_device=mixer, devices=[device],
              performance_impact=0.0, input_routing_type=routing('No Input'), input_routing_channel=routing(''), output_routing_type=routing('Sends Only'),
              output_routing_channel=routing(''), available_input_routing_types=[], available_input_routing_channels=[],
              available_output_routing_types=[], available_output_routing_channels=[])
    soloed = M(name='Drums', solo=True, input_routing_type=routing('Vox'), input_routing_channel=routing('Post FX'))
    inst._song = M(tracks=[track, soloed], return_tracks=[])
    out = inst._cmd_get_signal_path({'track_index': 0})
    text = ' | '.join(out['problems'])
    for phrase in ('muted', '-inf dB', 'No Input', 'Sends Only', 'switched off', 'automated (playing)'):
        assert phrase in text, phrase
    assert 'not armed' in ' | '.join(out['notes']) and 'not armed' not in text
    assert out['fed_to_tracks'] == [{'track_index': 1, 'name': 'Drums', 'input_channel': 'Post FX'}]
    assert out['sends_in_use'][0]['send_index'] == 0


def plain_track(name, monitoring=1, solo=False, **extra):
    mixer = M(volume=param('Track Volume', .85, '0.0 dB'), panning=param('Track Panning', 0.0, 'C', -1.0), sends=[], panning_mode=0, crossfade_assign=1)
    fields = dict(name=name, mute=False, solo=solo, arm=False, can_be_armed=True, current_monitoring_state=monitoring, mixer_device=mixer, devices=[],
                  performance_impact=0.0, input_routing_type=routing('Ext. In'), input_routing_channel=routing('1'), output_routing_type=routing('Main'),
                  output_routing_channel=routing(''), available_input_routing_types=[], available_input_routing_channels=[],
                  available_output_routing_types=[], available_output_routing_channels=[], is_grouped=False, group_track=None)
    fields.update(extra)
    return M(**fields)


def signal_path(tracks, index=0, returns=(), **params):
    rs = _load_script_module(); inst = make_instance(rs)
    inst._song = M(tracks=tracks, return_tracks=list(returns), master_track=returns[0] if returns else None)
    return inst._cmd_get_signal_path(dict({'track_index': index}, **params))


def test_fresh_track_has_no_problems_and_monitoring_in_is_one():
    assert signal_path([plain_track('Fresh')])['problems'] == []
    assert any('monitoring is In' in p for p in signal_path([plain_track('Input', monitoring=0)])['problems'])


def test_solo_is_not_reported_when_the_track_is_still_heard():
    group = plain_track('Group', solo=True, is_foldable=True)
    member = plain_track('Member', is_grouped=True, group_track=group)
    assert signal_path([group, member], 1)['problems'] == []
    source = plain_track('Source')
    resampler = plain_track('Resample', solo=True, input_routing_type=routing('Source'))
    assert signal_path([source, resampler])['problems'] == []
    parent = plain_track('Parent', is_foldable=True)
    child = plain_track('Child', solo=True, is_grouped=True, group_track=parent)
    assert signal_path([parent, child])['problems'] == []
    other = plain_track('Other', solo=True)
    assert signal_path([plain_track('Quiet'), other])['problems'] == ['another track is soloed (Other), so this one may be silent']


def test_fed_to_tracks_flags_a_shared_name():
    tracks = [plain_track('Vox'), plain_track('Vox'), plain_track('Bus', solo=True, input_routing_type=routing('Vox'))]
    out = signal_path(tracks)
    assert out['fed_to_tracks'][0]['track_index'] == 2 and 'ambiguous' in out['fed_to_tracks'][0]
    assert 'may be silent' in ' | '.join(out['problems'])


def test_return_and_master_tracks():
    ret = plain_track('A-Reverb')
    del ret.arm, ret.can_be_armed
    out = signal_path([plain_track('Vox', solo=True)], 0, returns=[ret], track_type='return')
    assert out['mixer']['track_type'] == 'return' and out['routing']['output_type'] == 'Main' and out['problems'] == []
    assert 'monitoring' not in out
    master = plain_track('Main')
    master.mixer_device.crossfader = param('Crossfader', 0.0, 'C', -1.0)
    master.mixer_device.cue_volume = param('Cue', .85, '0.0 dB')
    out = signal_path([plain_track('Vox')], 0, returns=[master], track_type='master')
    assert out['routing'] is None and 'mute' not in out['mixer'] and out['problems'] == []


def test_monitoring_off_is_a_note_not_a_problem():
    out = signal_path([plain_track('Off', monitoring=2)])
    assert out['problems'] == [] and any('monitoring is Off' in n for n in out['notes'])
