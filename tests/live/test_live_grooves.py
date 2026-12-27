"""Live check of the groove pool and assigning a groove to a clip."""
import pytest


def test_grooves(live, new_track):
    pool = live.cmd("get_grooves")
    if not pool["grooves"]:
        pytest.skip("the groove pool is empty: drag a groove in from Live's browser to run this test")
    groove = pool["grooves"][0]
    sel = dict(groove_index=0, groove_id=groove["target_id"])
    out = live.cmd("set_groove", timing_amount=55.5, base="1/8", **sel)
    assert (out["timing_amount"], out["base"]) == (55.5, "1/8")
    track = new_track(clip_length=4)
    clip = live.call("get_target_identity", track_index=track["track_index"], clip_index=0)["clip"]
    out = live.cmd("set_clip_groove", track_index=track["track_index"], target_id=track["target_id"], location="session", clip_index=0,
                   clip_id=clip["target_id"], **sel)
    assert out["groove"]["target_id"] == groove["target_id"]
    restore = {"timing_amount": groove["timing_amount"], "base": groove["base"]}
    live.cmd("set_groove", **{k: v for k, v in restore.items() if v is not None}, **sel)
