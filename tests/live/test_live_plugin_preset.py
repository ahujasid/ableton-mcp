"""Live check of set_plugin_preset.

Loading an arbitrary plugin can hang Live (a heavy VST3 did under Wine), so this
check only loads the plugin named in ABLETON_MCP_LIVE_PLUGIN (browser name, e.g.
"CHOWTapeModel"), and is skipped without it.
"""
import os

import pytest


def test_plugin_preset(live, new_track):
    name = os.environ.get("ABLETON_MCP_LIVE_PLUGIN")
    if not name:
        pytest.skip("set ABLETON_MCP_LIVE_PLUGIN to a plugin with several presets")
    hits = [h for h in live.cmd("search_browser", query=name, category="plugins", max_results=10)["results"]
            if h["is_loadable"] and h["name"] == name]
    if not hits:
        pytest.skip("plugin %r not found in the browser" % name)
    track = new_track()
    i = track["track_index"]
    live.text("load_instrument_or_effect", track_index=i, uri=hits[0]["uri"])
    chain = live.cmd("get_device_chain", track_index=i)
    plugin = chain["devices"][-1]
    assert plugin["class_name"] == "PluginDevice" and plugin["presets"], plugin
    assert 0 <= plugin["selected_preset_index"] < len(plugin["presets"])
    if len(plugin["presets"]) < 2:
        # Live lists VST2 programs; for many VST3 plugins it shows only "Default".
        pytest.skip("%s exposes only %r; switching needs a plugin with several presets" % (name, plugin["presets"]))
    out = live.cmd("set_plugin_preset", track_index=i, target_id=chain["target_id"], device_path=plugin["device_path"],
                   device_id=plugin["target_id"], preset=1)
    assert out["selected_preset_index"] == 1 and out["preset"] == plugin["presets"][1]
