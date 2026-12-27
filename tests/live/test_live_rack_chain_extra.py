"""Live check of rack chain name, colour, dB volume and drum-chain notes / choke group on the 505 kit."""


def test_drum_chain_settings(live, new_track):
    track = new_track()
    i = track["track_index"]
    kit = next(h for h in live.cmd("search_browser", query="505 Core Kit", category="drums", max_results=10)["results"] if h["is_loadable"])
    live.text("load_instrument_or_effect", track_index=i, uri=kit["uri"])
    rack = live.cmd("get_device_chain", track_index=i)["devices"][0]
    chain = live.cmd("get_rack", track_index=i, device_path=[0])["chains"][0]
    sel = dict(track_index=i, target_id=track["target_id"], device_path=[0], device_id=rack["target_id"], chain_index=0, chain_id=chain["target_id"])
    out = live.cmd("set_rack_chain", name="mcp-live-chain", color_index=12, volume_db=-6, choke_group=3, out_note=62, **sel)
    assert (out["name"], out["color_index"], out["choke_group"], out["out_note"]) == ("mcp-live-chain", 12, 3, 62), out
    assert abs(out["volume"]["db"] + 6) < 0.05
