"""Live check of get_rack include_empty_pads on the 505 kit."""


def test_empty_pads_listed(live, new_track):
    track = new_track()
    i = track["track_index"]
    kit = next(h for h in live.cmd("search_browser", query="505 Core Kit", category="drums", max_results=10)["results"] if h["is_loadable"])
    live.text("load_instrument_or_effect", track_index=i, uri=kit["uri"])
    filled = live.cmd("get_rack", track_index=i, device_path=[0])["drum_pads"]
    every = live.cmd("get_rack", track_index=i, device_path=[0], include_empty_pads=True)["drum_pads"]
    assert len(every) == 128 and sum(1 for p in every if p["chains"]) == len(filled)
    assert [p["note"] for p in every] == list(range(128))
