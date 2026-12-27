"""Live check of Wavetable's modulation matrix."""


def test_modulation_matrix(live, new_track):
    track = new_track()
    out = live.cmd("insert_device", track_index=track["track_index"], target_id=track["target_id"], device_name="Wavetable")
    sel = dict(track_index=track["track_index"], target_id=track["target_id"], device_path=out["device_path"], device_id=out["target_id"])
    read = live.cmd("get_wavetable_modulation", track_index=sel["track_index"], device_path=sel["device_path"])
    assert 2 <= read["source_count"] < 64 and read["targets"], read
    row = read["targets"][0]["target"]
    set_row = live.cmd("set_wavetable_modulation", target=row, source=1, amount=0.5, **sel)
    assert set_row["targets"][0]["amounts"][1] == 0.5
    device = live.cmd("get_device_chain", track_index=sel["track_index"])["devices"][out["device_path"][0]]
    rows = [t["target"] for t in read["targets"]]
    candidate = next(p for p in device["parameters"] if p["name"] not in rows and any(k in p["name"] for k in ("Res", "Pos", "Freq", "Drive")))
    added = live.cmd("set_wavetable_modulation", parameter_index=candidate["parameter_index"], parameter_id=candidate["parameter_id"], source=0, amount=-0.3, **sel)
    assert added["added_target"] is True and abs(added["targets"][added["row"]]["amounts"][0] + 0.3) < 1e-4
