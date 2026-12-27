"""Live check of loop, punch, launch and record quantization, and scale name. Restores them after."""


def test_loop_punch_quantization_scale(live):
    before = live.cmd("get_transport")
    keys = ("loop", "loop_start", "loop_length", "punch_in", "punch_out", "clip_trigger_quantization", "midi_recording_quantization", "scale_name")
    try:
        out = live.cmd("set_song_settings", loop=True, loop_start=8, loop_length=4, punch_in=True, clip_trigger_quantization="1/4",
                       midi_recording_quantization="1/16", scale_name="Dorian")
        assert (out["loop"], out["loop_start"], out["loop_length"], out["punch_in"]) == (True, 8, 4, True), out
        assert (out["clip_trigger_quantization"], out["midi_recording_quantization"], out["scale_name"]) == ("1/4", "1/16", "Dorian")
    finally:
        live.cmd("set_song_settings", **{k: before[k] for k in keys if before.get(k) is not None})
    assert {k: live.cmd("get_transport")[k] for k in keys} == {k: before[k] for k in keys}
