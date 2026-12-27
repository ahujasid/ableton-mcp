"""Live check of device options on Wavetable, Meld and EQ Eight."""
import pytest
from tests.live.harness import LiveToolError


def _insert(live, track, name):
    out = live.cmd("insert_device", track_index=track["track_index"], target_id=track["target_id"], device_name=name)
    return dict(track_index=track["track_index"], target_id=track["target_id"], device_path=out["device_path"], device_id=out["target_id"])


def test_wavetable_options(live, new_track):
    track = new_track()
    sel = _insert(live, track, "Wavetable")
    read = live.cmd("get_device_options", track_index=sel["track_index"], device_path=sel["device_path"])
    assert read["kind"] == "Wavetable"
    categories = read["options"]["osc1_category"]["choices"]
    other = next(c for c in categories if c != read["options"]["osc1_category"]["label"])
    out = live.cmd("set_device_options", options={"osc1_category": other, "unison_mode": "Shimmer", "unison_voices": 4}, **sel)
    assert out["options"]["osc1_category"]["label"] == other and out["options"]["unison_mode"]["label"] == "Shimmer"
    both = live.cmd("set_device_options", options={"osc1_category": categories[0], "osc1_wavetable": 1}, **sel)
    assert both["options"]["osc1_category"]["label"] == categories[0] and both["options"]["osc1_wavetable"]["value"] == 1
    with pytest.raises(LiveToolError, match="choose one of"):
        live.cmd("set_device_options", options={"unison_mode": "Loud"}, **sel)


def test_meld_numeric_labels_and_eq_eight(live, new_track):
    track = new_track()
    sel = _insert(live, track, "Meld")
    out = live.cmd("set_device_options", options={"mono_poly": "Poly", "poly_voices": "4"}, **sel)
    assert out["options"]["poly_voices"]["label"] == "4", out["options"]["poly_voices"]
    out = live.cmd("set_device_options", options={"poly_voices": 8}, **sel)
    assert out["options"]["poly_voices"]["label"] == "8", out["options"]["poly_voices"]
    eq = _insert(live, track, "EQ Eight")
    out = live.cmd("set_device_options", options={"global_mode": "M/S", "oversample": True}, **eq)
    assert out["options"]["global_mode"]["label"] == "M/S" and out["options"]["oversample"]["value"] is True
