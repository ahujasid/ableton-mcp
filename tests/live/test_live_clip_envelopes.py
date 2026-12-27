"""Live check of clip envelopes on the mixer volume and a device parameter."""
import pytest
from tests.live.harness import LiveToolError


def test_volume_and_device_envelopes(live, new_track):
    track = new_track(clip_length=4)
    i = track["track_index"]
    clip = live.call("get_target_identity", track_index=i, clip_index=0)["clip"]
    sel = dict(track_index=i, target_id=track["target_id"], location="session", clip_index=0, clip_id=clip["target_id"])
    out = live.cmd("set_clip_envelope", mixer="volume", steps=[{"time": 0, "value": 0.5}, {"time": 2, "display_value": "-12 dB"}], **sel)
    assert out["created"] is True
    samples = live.cmd("get_clip_envelope", track_index=i, location="session", clip_index=0, mixer="volume", points=9)["samples"]
    # samples at 0, 0.5, ... 4 beats; a sample exactly on a step's start reads the value before it
    assert samples[1]["value"] == 0.5 and samples[5]["display"].startswith("-12"), samples
    utility = next(h for h in live.cmd("search_browser", query="Utility", category="audio_effects", max_results=10)["results"] if h["name"] == "Utility")
    live.text("load_instrument_or_effect", track_index=i, uri=utility["uri"])
    device = live.cmd("get_device_chain", track_index=i)["devices"][-1]
    balance = next(p for p in device["parameters"] if p["name"] == "Balance")
    dsel = dict(sel)
    dsel.update(device_path=device["device_path"], device_id=device["target_id"], parameter_index=balance["parameter_index"], parameter_id=balance["parameter_id"])
    live.cmd("set_clip_envelope", steps=[{"time": 1, "value": balance["max"], "length": 1}], **dsel)
    probe = live.cmd("get_clip_envelope", track_index=i, location="session", clip_index=0, device_path=device["device_path"], parameter_index=balance["parameter_index"], points=9)
    assert probe["has_envelope"] and probe["samples"][3]["value"] == balance["max"], probe["samples"]
    with pytest.raises(LiveToolError, match="refuses delete"):
        live.cmd("clear_clip_envelope", mixer="volume", **sel)
