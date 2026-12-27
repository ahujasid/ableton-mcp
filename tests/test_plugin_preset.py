import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    plug = types.SimpleNamespace(name='Synth', class_name='PluginDevice', parameters=[], can_have_chains=False,
                                 presets=['Init', 'Pad', 'Pad'], selected_preset_index=0)
    track = types.SimpleNamespace(name='T', devices=[plug])
    inst._song = types.SimpleNamespace(tracks=[track])
    ids = {'target_id': inst._identity_for(track), 'device_path': [0], 'device_id': inst._identity_for(plug)}
    return rs, inst, plug, ids


def test_presets_listed_and_selected(setup):
    rs, inst, plug, ids = setup
    record = inst._cmd_get_device_chain({})['devices'][0]
    assert record['presets'] == ['Init', 'Pad', 'Pad'] and record['selected_preset_index'] == 0
    out = inst._cmd_set_plugin_preset(dict(ids, preset=1)).poll()
    assert out['preset'] == 'Pad' and plug.selected_preset_index == 1


def test_ambiguous_or_missing_names_refused(setup):
    rs, inst, plug, ids = setup
    for bad in ('Pad', 'Lead', 3, True, None):
        with pytest.raises((ValueError, IndexError)): inst._cmd_set_plugin_preset(dict(ids, preset=bad))
    assert plug.selected_preset_index == 0


def test_native_device_unknown_field_and_long_names(setup):
    rs, inst, plug, ids = setup
    with pytest.raises(ValueError): inst._cmd_set_plugin_preset(dict(ids, preset=0, bogus=1))
    long_name = 'L' * 300
    plug.presets = ['Init', long_name]
    listed = inst._cmd_get_device_chain({})['devices'][0]['presets'][1]
    assert inst._cmd_set_plugin_preset(dict(ids, preset=listed)).poll()['selected_preset_index'] == 1
    del plug.selected_preset_index  # a native device has no presets list
    with pytest.raises(ValueError, match='not a plugin'): inst._cmd_set_plugin_preset(dict(ids, preset=0))
