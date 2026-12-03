#!/usr/bin/env python3
"""Live test for 1.12.0: selection and views, device options (Wavetable, Drift,
Meld, EQ Eight, Hybrid Reverb, Roar, Spectral Resonator, Shifter, Looper),
Wavetable modulation, Looper record/export, take lanes, grooves, clip
duplication, split-stereo pan, crossfade and per-track CPU.

Runs only against an EMPTY Live set (File > New Live Set). Creates one MIDI
track (mcp-test-view) and one audio track (mcp-test-fx), deleted at the end.
The Looper section records about two seconds of the audio track's input with
the track MUTED, and briefly runs the transport; nothing is heard.

usage: python3 scripts/live_test_view.py [--keep] [--force]
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from live_harness import TEST_PREFIX, check, expect_error, find_track, run, step  # noqa: E402

MIDI = TEST_PREFIX + "-view"
AUDIO = TEST_PREFIX + "-fx"


def new_track(m, kind, name):
    idx = m.tool("get_session_info")["track_count"]
    step("create %s track" % kind, lambda: m.text("create_%s_track" % kind, index=-1))
    step("name it %s" % name, lambda: m.text("set_track_name", track_index=idx, name=name))
    return idx if check("%s exists" % name, find_track(m, name) == idx) else None


def options(m, t, d):
    return step("get_device_options %s" % d, lambda: m.tool("get_device_options", track_index=t, device=d))


def second(opt):
    """A choice other than the current one, or None if there is only one."""
    others = [c for c in opt.get("choices", []) if c != opt.get("label")]
    return others[0] if others else None


def body(m, args):
    t = new_track(m, "midi", MIDI)
    if t is None:
        return
    start_view = m.tool("get_view")

    print("\n[view]")
    step("insert Wavetable", lambda: m.tool("insert_device", track_index=t, device_name="Wavetable"))
    step("session clip in slot 0", lambda: m.text("create_clip", track_index=t, clip_index=0, length=4.0))
    v = step("select track, clip, device", lambda: m.tool("set_view", track_index=t, clip_index=0, device="0",
                                                         show="Detail/Clip"))
    check("selected track found through Live's wrappers", bool(v) and (v["selected_track"] or {}).get("index") == t,
          v and v.get("selected_track"))
    check("detail clip is slot 0", bool(v) and (v.get("detail_clip") or {}).get("clip_index") == 0,
          v and v.get("detail_clip"))
    check("selected device is 0", bool(v) and (v.get("selected_device") or {}).get("device") == "0",
          v and v.get("selected_device"))
    check("Detail/Clip visible", bool(v) and "Detail/Clip" in (v.get("visible_views") or []), v)
    check("no unreadable view fields", bool(v) and "unavailable" not in v, v and v.get("unavailable"))
    follow = bool(start_view.get("follow_song"))
    v = step("toggle Follow", lambda: m.tool("set_view", follow_song=not follow))
    check("Follow toggled", bool(v) and v["follow_song"] is (not follow), v and v.get("follow_song"))
    step("Follow back", lambda: m.tool("set_view", follow_song=follow))
    v = step("collapse the track", lambda: m.tool("set_view", track_index=t, collapsed=True))
    check("collapsed", bool(v) and v.get("selected_track_collapsed") is True, v and v.get("selected_track_collapsed"))
    step("expand it", lambda: m.tool("set_view", track_index=t, collapsed=False))
    expect_error("unknown view refused", lambda: m.tool("set_view", show="Mixer"), "Mixer")

    print("\n[Wavetable options + modulation]")
    o = options(m, t, "0")
    check("kind Wavetable", bool(o) and o["kind"] == "Wavetable", o and o.get("kind"))
    if o:
        oo = o["options"]
        print("    effect modes %s / %s, poly_voices %s, unison %s x%s" % (
            oo["osc1_effect_mode"], oo["osc2_effect_mode"], oo["poly_voices"], oo["unison_mode"],
            oo["unison_voices"]))
        print("    categories %s" % oo["osc1_category"].get("choices"))
        check("no unreadable options", "unavailable" not in oo, oo.get("unavailable"))
        cat = second(oo["osc1_category"])
        r = step("osc1 category %s, unison Shimmer" % cat, lambda: m.tool(
            "set_device_options", track_index=t, device="0",
            options={"osc1_category": cat, "unison_mode": "Shimmer"}))
        check("category and unison set", bool(r) and r["options"]["osc1_category"]["label"] == cat
              and r["options"]["unison_mode"]["label"] == "Shimmer", r and r["options"])
        if r:
            tables = r["options"]["osc1_wavetable"]["choices"]
            want = tables[1] if len(tables) > 1 else tables[0]
            cat2 = second(r["options"]["osc1_category"])
            r = step("category %s + wavetable from its new list in one call" % cat2, lambda: m.tool(
                "set_device_options", track_index=t, device="0",
                options={"osc1_category": cat2, "osc1_wavetable": 1}))
            check("wavetable index 1 of the new category", bool(r) and r["options"]["osc1_wavetable"]["value"] == 1
                  and r["options"]["osc1_category"]["label"] == cat2, r and r["options"]["osc1_wavetable"])
            print("    (first category's table 1 was %s)" % want)
    w = step("get_wavetable_modulation", lambda: m.tool("get_wavetable_modulation", track_index=t, device="0"))
    if w:
        print("    sources %s, targets %s" % (w["source_count"], [x["target"] for x in w["targets"]]))
    chain = m.tool("get_device_chain", track_index=t)
    names = [p["name"] for p in chain["devices"][0].get("parameters", [])]
    target = next((n for n in names if "Filter 1 Freq" in n), None) or next((n for n in names if "Freq" in n), None)
    if target:
        r = step("modulate %s from source 3 by 0.5" % target, lambda: m.tool(
            "set_wavetable_modulation", track_index=t, device="0", target=target, source=3, amount=0.5))
        row = next((x for x in (r or {}).get("targets", []) if x["target"].lower() == target.lower()), None)
        print("    row %s" % row)
        check("amount read back", bool(row) and row["amounts"][3] is not None and abs(row["amounts"][3]) > 0, row)
    else:
        check("a Freq parameter to modulate", False, names[:20])

    print("\n[Drift, Meld]")
    t2 = new_track(m, "midi", MIDI + "-synth")
    if t2 is not None:
        step("insert Drift", lambda: m.tool("insert_device", track_index=t2, device_name="Drift"))
        o = options(m, t2, "0")
        check("kind Drift", bool(o) and o["kind"] == "Drift", o and o.get("kind"))
        if o:
            check("no unreadable options", "unavailable" not in o["options"], o["options"].get("unavailable"))
            vm = second(o["options"]["voice_mode"])
            src = second(o["options"]["mod_source_1"])
            r = step("voice_mode %s, mod_source_1 %s" % (vm, src), lambda: m.tool(
                "set_device_options", track_index=t2, device="0", options={"voice_mode": vm, "mod_source_1": src}))
            check("Drift options set", bool(r) and r["options"]["voice_mode"]["label"] == vm
                  and r["options"]["mod_source_1"]["label"] == src, r and r["options"]["voice_mode"])
        step("delete Drift", lambda: m.tool("delete_device", track_index=t2, device="0", expected_device_name="Drift"))
        r = step("insert Meld", lambda: m.tool("insert_device", track_index=t2, device_name="Meld"))
        if r:
            o = options(m, t2, "0")
            check("kind Meld", bool(o) and o["kind"] == "Meld", o and o.get("kind"))
            r = step("Meld engine B, 4 voices", lambda: m.tool("set_device_options", track_index=t2, device="0",
                                                               options={"selected_engine": "B", "poly_voices": "4"}))
            check("Meld options set", bool(r) and r["options"]["selected_engine"]["label"] == "B"
                  and r["options"]["poly_voices"]["label"] == "4", r and r["options"])

    a = new_track(m, "audio", AUDIO)
    if a is not None:
        print("\n[audio effect options]")
        for dev, opts, check_key in (
                ("EQ Eight", {"global_mode": "M/S", "oversample": True}, "global_mode"),
                ("Hybrid Reverb", None, "ir_category"),
                ("Roar", None, "routing_mode"),
                ("Spectral Resonator", {"mod_mode": "Chorus", "polyphony": "8"}, "mod_mode"),
                ("Shifter", {"pitch_mode": "MIDI"}, "pitch_mode")):
            r = step("insert %s" % dev, lambda dev=dev: m.tool("insert_device", track_index=a, device_name=dev))
            if not r:
                continue
            d = str(len(r["devices"]) - 1)
            o = options(m, a, d)
            check("%s kind" % dev, bool(o) and o["kind"] == dev, o and o.get("kind"))
            if not o:
                continue
            check("%s: no unreadable options" % dev, "unavailable" not in o["options"], o["options"].get("unavailable"))
            if opts is None:
                if dev == "Hybrid Reverb":
                    cat = second(o["options"]["ir_category"])
                    opts = {"ir_category": cat, "ir_file": 0}
                    print("    IR categories %s" % o["options"]["ir_category"]["choices"])
                else:
                    opts = {check_key: second(o["options"][check_key])}
            r = step("%s options %s" % (dev, opts), lambda d=d, opts=opts: m.tool(
                "set_device_options", track_index=a, device=d, options=opts))
            want = opts[check_key]
            got = r and r["options"][check_key]
            check("%s %s = %s" % (dev, check_key, want), bool(r) and (got.get("label") == want or got.get("value") == want),
                  got)
            if dev == "Hybrid Reverb" and r:
                print("    IR file now %s" % r["options"]["ir_file"].get("label"))

        print("\n[Looper]  (track muted; records ~2 s of input)")
        # Looper's default Tempo Control sets the song tempo from the first
        # recording (measured: 120 -> 66.8 BPM), so put it back afterwards.
        tempo = m.tool("get_session_info")["tempo"]
        step("mute the fx track", lambda: m.tool("set_track_mixer", track_index=a, mute=True))
        r = step("insert Looper", lambda: m.tool("insert_device", track_index=a, device_name="Looper"))
        if r:
            d = str(len(r["devices"]) - 1)
            o = options(m, a, d)
            check("kind Looper", bool(o) and o["kind"] == "Looper", o and o.get("kind"))
            if o:
                print("    record lengths %s, state %s" % (o["options"]["record_length"]["choices"], o.get("state")))
                bar = next((c for c in o["options"]["record_length"]["choices"] if c.strip().lower() == "1 bar"), None)
                if bar:
                    step("record length 1 bar, no overdub after", lambda: m.tool(
                        "set_device_options", track_index=a, device=d,
                        options={"record_length": bar, "overdub_after_record": False}))
                check("1 bar choice found (labels trimmed)", bar is not None, o["options"]["record_length"])
                r = step("record", lambda: m.tool("looper", track_index=a, device=d, action="record"))
                print("    state after record: %s" % (r and r.get("state")))
                time.sleep(3.0)
                o = options(m, a, d)
                print("    after 3 s: state %s" % (o and o.get("state")))
                step("stop", lambda: m.tool("looper", track_index=a, device=d, action="stop"))
                # Looper reports loop_length only once recording has ended.
                o = options(m, a, d)
                print("    stopped: loop_length %s, tempo %s" % (o and o["options"]["loop_length"],
                                                                  o and o["options"]["tempo"]))
                check("Looper recorded something", bool(o) and o["options"]["loop_length"]["value"] > 0,
                      o and o["options"]["loop_length"])
                r = step("export to slot 0", lambda: m.tool("looper", track_index=a, device=d, action="export",
                                                            export_clip_index=0))
                check("exported a clip", bool(r) and r.get("exported") is True, r and (r.get("exported"),
                                                                                        r.get("warning")))
                step("double_speed", lambda: m.tool("looper", track_index=a, device=d, action="double_speed"))
                r = step("clear", lambda: m.tool("looper", track_index=a, device=d, action="clear"))
                time.sleep(0.3)
                o = options(m, a, d)
                check("cleared", bool(o) and o["options"]["loop_length"]["value"] == 0,
                      o and o["options"]["loop_length"])
            tr = m.tool("get_transport")
            if tr.get("is_playing"):
                step("stop the transport Looper started", lambda: m.text("stop_playback"))
            step("tempo back to %s" % tempo, lambda: m.text("set_tempo", tempo=tempo))
            check("tempo restored", abs(m.tool("get_session_info")["tempo"] - tempo) < 1e-3)

        print("\n[mixer extras]")
        r = step("split stereo -0.5/+0.5, crossfade A", lambda: m.tool(
            "set_track_mixer", track_index=a, pan_mode="Split", left_pan=-0.5, right_pan=0.5, crossfade="A"))
        after = (r or {}).get("after", {})
        check("pan mode Split", after.get("pan_mode") == "Split", after.get("pan_mode"))
        check("left -0.5", abs((after.get("left_pan") or {}).get("value", 9) + 0.5) < 1e-6, after.get("left_pan"))
        check("crossfade A", after.get("crossfade") == "A", after.get("crossfade"))
        st = m.tool("get_mixer_state", include_routing=False)
        imp = [x.get("performance_impact") for x in st["tracks"] + st["returns"] + [st["master"]]]
        print("    performance_impact %s" % imp)
        check("CPU per track readable", all(x is not None for x in imp), imp)
        check("master crossfader readable", (st["master"].get("crossfader") or {}).get("display") is not None,
              st["master"].get("crossfader"))

    print("\n[take lanes]")
    r = step("create take lane", lambda: m.tool("create_take_lane", track_index=t, name="mcp lane"))
    check("lane named", bool(r) and r["take_lanes"][-1]["name"] == "mcp lane", r)
    if r:
        lane = r["take_lane"]
        c = step("MIDI clip on the lane", lambda: m.tool("create_arrangement_clip", track_index=t, start_time=4,
                                                          length=4, take_lane=lane, name="take 1"))
        check("clip on the lane", bool(c) and c.get("take_lane") == lane and c.get("start_time") == 4.0, c)
        lanes = m.tool("get_take_lanes", track_index=t)["take_lanes"]
        check("get_take_lanes lists it", any(x["name"] == "take 1" for x in lanes[lane]["clips"]), lanes)
        info = step("get_clip_info on the lane clip", lambda: m.tool("get_clip_info", track_index=t,
                                                                     take_lane=lane, arrangement_index=0))
        check("lane clip info", bool(info) and info.get("name") == "take 1", info)
        step("rename the lane", lambda: m.tool("set_take_lane", track_index=t, take_lane=lane, name="mcp comp"))
        lanes = m.tool("get_take_lanes", track_index=t)["take_lanes"]
        check("lane renamed", lanes[lane]["name"] == "mcp comp", lanes)

    print("\n[grooves]")
    g = step("get_grooves", lambda: m.tool("get_grooves"))
    print("    %s" % g)
    if g and not g["grooves"]:
        expect_error("set_groove explains the empty pool", lambda: m.tool("set_groove", groove=0, timing_amount=0.5),
                     "empty")
    elif g:
        g0 = g["grooves"][0]
        r = step("set_groove timing 50", lambda: m.tool("set_groove", groove=g0["name"], timing_amount=50.0))
        check("timing 50", bool(r) and r["after"]["timing_amount"] == 50.0, r)
        step("timing back", lambda: m.tool("set_groove", groove=0, timing_amount=g0["timing_amount"]))
        step("groove on clip slot 0", lambda: m.tool("set_clip_properties", track_index=t, clip_index=0,
                                                     groove=g0["name"]))
        info = m.tool("get_clip_info", track_index=t, clip_index=0)
        check("clip uses the groove", info.get("groove") == g0["name"], info.get("groove"))
        expect_error("removing a groove is refused (the API can't)", lambda: m.tool(
            "set_clip_properties", track_index=t, clip_index=0, groove="none"), "can't remove")

    print("\n[duplicate_clip]")
    r = step("duplicate slot 0 like Live's menu", lambda: m.tool("duplicate_clip", track_index=t, clip_index=0))
    check("copy in slot 1", bool(r) and r.get("clip_index") == 1, r)
    r = step("copy slot 0 to slot 3", lambda: m.tool("duplicate_clip", track_index=t, clip_index=0,
                                                       target_clip_index=3))
    check("copied", bool(r) and r.get("copied") is True, r)
    expect_error("occupied target refused", lambda: m.tool("duplicate_clip", track_index=t, clip_index=0,
                                                           target_clip_index=3), "not empty")

    step("restore Follow", lambda: m.tool("set_view", follow_song=follow))


if __name__ == "__main__":
    run(__doc__, body)
