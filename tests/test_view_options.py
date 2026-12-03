"""Remote Script side of 1.12.0: selection and views, device options, Looper,
Wavetable modulation, take lanes, grooves, clip duplication, split-stereo pan
and crossfade. Refusals must change nothing."""

import pytest

from live_fakes import (FakeClip, FakeClipSlot, FakeDevice, FakeParameter, FakeSong, load_script_module,
                        make_script)


# --- fakes ----------------------------------------------------------------

class Proxy(object):
    """Live hands out a new wrapper on every read; only _live_ptr is stable."""

    def __init__(self, target):
        object.__setattr__(self, "_target", target)
        object.__setattr__(self, "_live_ptr", id(target))

    def __getattr__(self, key):
        return getattr(self._target, key)

    def __setattr__(self, key, value):
        setattr(self._target, key, value)


class Ptr(object):
    """Mixin: a stable _live_ptr, as Live's objects have."""

    @property
    def _live_ptr(self):
        return id(self)


class TrackView(object):
    def __init__(self, h, name):
        self.h, self.name = h, name
        self.selected_device = None
        self._collapsed = False

    is_collapsed = property(lambda s: s._collapsed, lambda s, v: (s.h.log("collapse", s.name, v),
                                                                   setattr(s, "_collapsed", v)))


class SongView(object):
    def __init__(self, h, song):
        self.h, self.song = h, song
        self._track = None
        self.selected_scene = song.scenes[0]
        self.detail_clip = None
        self.highlighted_clip_slot = None
        self.selected_parameter = None
        self.selected_chain = None
        self.follow_song = True
        self.draw_mode = False

    @property
    def selected_track(self):
        # A fresh wrapper each read, as in Live.
        return Proxy(self._track) if self._track is not None else None

    @selected_track.setter
    def selected_track(self, t):
        self.h.log("select_track", t.name)
        self._track = getattr(t, "_target", t)

    def select_device(self, dev):
        self.h.log("select_device", dev.name)
        for t in self.song.tracks:
            if dev in t.devices:
                t.view.selected_device = dev


class AppView(object):
    def __init__(self, h):
        self.h = h
        self.visible = {"Session", "Detail", "Detail/DeviceChain"}
        self.focused_document_view = "Session"
        self.browse_mode = False

    def is_view_visible(self, name):
        return name in self.visible

    def show_view(self, name):
        self.h.log("show_view", name)
        self.visible.add(name)

    def focus_view(self, name):
        self.h.log("focus_view", name)
        self.visible.add(name)
        if name in ("Session", "Arranger"):
            self.focused_document_view = name

    def hide_view(self, name):
        self.h.log("hide_view", name)
        self.visible.discard(name)


class App(object):
    def __init__(self, h):
        self.view = AppView(h)


class Wavetable(FakeDevice, Ptr):
    CATS = ["Basics", "Collection", "Complex"]
    TABLES = {0: ["Basic Shapes", "Sine", "Saw"], 1: ["Clipped", "Formant"], 2: ["Harmonics"]}

    def __init__(self, h):
        FakeDevice.__init__(self, "Wavetable", [FakeParameter("Filter 1 Freq", 0.5, history=h),
                                                FakeParameter("Osc 1 Pos", 0.0, history=h)], h,
                            class_name="InstrumentVector", dtype=1)
        self.oscillator_wavetable_categories = list(self.CATS)
        self._cat1 = 0
        self.oscillator_1_wavetable_index = 0
        self.oscillator_2_wavetable_category = 0
        self.oscillator_2_wavetable_index = 0
        self.oscillator_1_effect_mode = 0
        self.oscillator_2_effect_mode = 0
        self.filter_routing = 0
        self.mono_poly = 1
        self.poly_voices = 8
        self.unison_mode = 0
        self.unison_voice_count = 2
        self.targets = ["Osc 1 Pos"]
        self.mods = {}

    # Changing the category rebuilds the wavetable list, as in Live.
    oscillator_1_wavetable_category = property(lambda s: s._cat1, lambda s, v: s._set_cat(v))

    def _set_cat(self, v):
        self._history.log("wavetable", "oscillator_1_wavetable_category", v)
        self._cat1 = v
        self.oscillator_1_wavetable_index = 0

    @property
    def oscillator_1_wavetables(self):
        return self.TABLES[self._cat1]

    @property
    def oscillator_2_wavetables(self):
        return self.TABLES[self.oscillator_2_wavetable_category]

    @property
    def visible_modulation_target_names(self):
        return list(self.targets)

    def is_parameter_modulatable(self, p):
        return p.name != "Device On"

    def add_parameter_to_modulation_matrix(self, p):
        self._history.log("mod.add", p.name)
        self.targets.append(p.name)

    def get_modulation_value(self, t, s):
        if not 0 <= t < len(self.targets) or not 0 <= s < 11:
            raise IndexError("out of range")
        return self.mods.get((t, s), 0.0)

    def set_modulation_value(self, t, s, v):
        self._history.log("mod.set", t, s, v)
        self.mods[(t, s)] = v


class Looper(FakeDevice, Ptr):
    def __init__(self, h, loop_length=0.0):
        FakeDevice.__init__(self, "Looper", [FakeParameter("State", 0.0, history=h)], h, class_name="Looper")
        self.record_length_list = ["x", "1 Bar", "2 Bars", "4 Bars"]
        self.record_length_index = 0
        self.overdub_after_record = True
        self.loop_length = loop_length
        self.tempo = 120.0
        for name in ("record", "overdub", "play", "stop", "clear", "undo", "double_speed", "half_speed",
                     "double_length", "half_length"):
            setattr(self, name, (lambda n: lambda: h.log("looper." + n))(name))

    def export_to_clip_slot(self, slot):
        self._history.log("looper.export")
        slot.clip = FakeClip("loop", self._history)


class Lane(Ptr):
    def __init__(self, h, name):
        self.h, self.name, self.arrangement_clips = h, name, []

    def create_midi_clip(self, start, length):
        self.h.log("lane.create_midi_clip", start, length)
        c = FakeClip("", self.h, audio=False, arrangement=True)
        c.start_time, c.end_time = start, start + length
        self.arrangement_clips.append(c)
        return c


class Groove(Ptr):
    def __init__(self, name):
        self.name, self.base = name, 3
        self.quantization_amount = self.random_amount = self.timing_amount = 0.0
        self.velocity_amount = 0.0


# --- fixtures ---------------------------------------------------------------

@pytest.fixture(scope="module")
def script_module():
    return load_script_module()


@pytest.fixture
def song():
    s = FakeSong()
    h = s.h
    audio, midi = s.tracks
    midi.has_audio_input, midi.has_midi_input = False, True
    for t in s.tracks:
        t.view = TrackView(h, t.name)
        t.take_lanes = []
    midi.clip_slots = [FakeClipSlot(FakeClip("beat", h, audio=False)), FakeClipSlot(), FakeClipSlot()]
    audio.clip_slots = [FakeClipSlot(), FakeClipSlot()]
    for t in s.tracks:
        t._live_ptr = id(t)
        for slot in t.clip_slots:
            slot.canonical_parent = t
            slot._live_ptr = id(slot)
            if slot.clip is not None:
                slot.clip.canonical_parent = slot
                slot.clip._live_ptr = id(slot.clip)
    midi.devices = [Wavetable(h)]
    audio.devices = [Looper(h), FakeDevice("Utility", [FakeParameter("Gain", 0.5, history=h)], h)]

    def duplicate_clip_slot(i):
        h.log("duplicate_clip_slot", i)
        midi.clip_slots[i + 1].clip = FakeClip(midi.clip_slots[i].clip.name, h, audio=False)
    midi.duplicate_clip_slot = duplicate_clip_slot

    def duplicate_clip_to(target, src=midi.clip_slots[0]):
        h.log("duplicate_clip_to")
        target.clip = FakeClip(src.clip.name, h, audio=False)
    midi.clip_slots[0].duplicate_clip_to = duplicate_clip_to

    def create_take_lane():
        h.log("create_take_lane")
        midi.take_lanes.append(Lane(h, ""))
    midi.create_take_lane = create_take_lane

    class Pool(object):
        grooves = [Groove("Swing 16-55")]
    s.groove_pool = Pool()
    s.groove_amount = 1.0
    s.view = SongView(h, s)
    h.events.clear()
    return s


@pytest.fixture
def script(script_module, song):
    inst = make_script(script_module, song)
    app = App(song.h)
    inst.application = lambda: app
    return inst


def run(script, command, **params):
    return script._process_command({"type": command, "params": params})


def ok(script, command, **params):
    reply = run(script, command, **params)
    assert reply["status"] == "success", reply
    return reply["result"]


def err(script, command, **params):
    reply = run(script, command, **params)
    assert reply["status"] == "error", reply
    return reply["message"]


def writes(song):
    return [e for e in song.history if e[0] not in ("begin_undo_step", "end_undo_step")]


# --- view -------------------------------------------------------------------

def test_get_view_finds_selection_through_fresh_wrappers(script, song):
    midi = song.tracks[1]
    song.view._track = midi
    midi.view.selected_device = midi.devices[0]
    song.view.detail_clip = Proxy(midi.clip_slots[0].clip)
    song.view.highlighted_clip_slot = midi.clip_slots[0]
    v = ok(script, "get_view")
    assert v["selected_track"] == {"track_type": "track", "index": 1, "name": "2-MIDI"}
    assert v["selected_device"] == {"name": "Wavetable", "device": "0"}
    assert v["detail_clip"]["clip_index"] == 0 and v["detail_clip"]["track"]["index"] == 1
    assert v["highlighted_clip_slot"]["clip_index"] == 0
    assert v["selected_scene"] == {"index": 0, "name": ""}
    assert v["focused_view"] == "Session" and "Detail/DeviceChain" in v["visible_views"]
    assert "unavailable" not in v


def test_set_view_selects_track_clip_device_and_views(script, song):
    r = ok(script, "set_view", track_index=1, clip_index=0, device="0", focus="Arranger", follow_song=False)
    assert ("select_track", "2-MIDI") in song.history
    assert ("select_device", "Wavetable") in song.history
    assert ("focus_view", "Arranger") in song.history
    assert song.view.detail_clip is song.tracks[1].clip_slots[0].clip
    assert song.view.follow_song is False
    assert r["selected_track"]["index"] == 1 and r["focused_view"] == "Arranger"
    assert sorted(r["done"]) == ["clip", "device", "focus", "follow_song", "track"]


@pytest.mark.parametrize("kw,msg", [
    ({}, "Nothing to do"),
    ({"show": "Mixer"}, "show 'Mixer'"),
    ({"clip_index": 0}, "track_index"),
    ({"device": "0"}, "track_index"),
    ({"track_index": 9}, "out of range"),
])
def test_set_view_refusals(script, song, kw, msg):
    assert msg in err(script, "set_view", **kw)
    assert writes(song) == []


def test_set_view_collapse_track(script, song):
    ok(script, "set_view", track_index=0, collapsed=True)
    assert song.tracks[0].view.is_collapsed is True


# --- device options -----------------------------------------------------------

def test_get_device_options_wavetable(script):
    r = ok(script, "get_device_options", track_index=1, device="0")
    assert r["kind"] == "Wavetable"
    o = r["options"]
    assert o["osc1_category"] == {"value": 0, "label": "Basics", "choices": ["Basics", "Collection", "Complex"]}
    assert o["osc1_wavetable"]["choices"] == ["Basic Shapes", "Sine", "Saw"]
    assert o["unison_mode"]["label"] == "None" and o["mono_poly"]["label"] == "Poly"


def test_set_wavetable_category_then_table_from_the_new_list(script, song):
    r = ok(script, "set_device_options", track_index=1, device="0",
           options={"osc1_category": "Collection", "osc1_wavetable": "Formant", "unison_mode": "Shimmer"})
    wt = song.tracks[1].devices[0]
    assert wt.oscillator_1_wavetable_category == 1 and wt.oscillator_1_wavetable_index == 1
    assert wt.unison_mode == 2
    assert r["options"]["osc1_wavetable"]["label"] == "Formant"
    assert r["before"]["osc1_category"]["label"] == "Basics"


@pytest.mark.parametrize("opts,msg", [
    ({"nope": 1}, "Unknown Wavetable option"),
    ({"unison_mode": "Wobble"}, "unison_mode 'Wobble'"),
    ({}, "Give options"),
])
def test_set_device_options_refusals(script, song, opts, msg):
    assert msg in err(script, "set_device_options", track_index=1, device="0", options=opts)
    assert writes(song) == []


def test_device_options_refuse_plain_devices(script):
    assert "no device-specific options" in err(script, "get_device_options", track_index=0, device="1")


# --- Looper -----------------------------------------------------------------

def test_looper_options_and_transport(script, song):
    r = ok(script, "get_device_options", track_index=0, device="0")
    assert r["kind"] == "Looper" and r["options"]["record_length"]["choices"][1] == "1 Bar"
    ok(script, "set_device_options", track_index=0, device="0", options={"record_length": "2 Bars"})
    assert song.tracks[0].devices[0].record_length_index == 2
    assert "read-only" in err(script, "set_device_options", track_index=0, device="0",
                              options={"loop_length": 4})
    for action in ("record", "overdub", "play", "stop"):
        assert ok(script, "looper_transport", track_index=0, device="0", action=action)["action"] == action
    ok(script, "looper_edit", track_index=0, device="0", action="double_speed")
    ok(script, "clear_looper", track_index=0, device="0")
    assert [e[0] for e in writes(song) if e[0].startswith("looper.")] == [
        "looper.record", "looper.overdub", "looper.play", "looper.stop", "looper.double_speed", "looper.clear"]


def test_looper_actions_go_through_their_own_command(script, song):
    assert "action must be one of" in err(script, "looper_transport", track_index=0, device="0", action="clear")
    assert "action must be one of" in err(script, "looper_edit", track_index=0, device="0", action="record")
    assert "not a Looper" in err(script, "looper_transport", track_index=0, device="1", action="play")


def test_looper_export(script, song):
    looper = song.tracks[0].devices[0]
    assert "no audio" in err(script, "looper_edit", track_index=0, device="0", action="export", export_clip_index=0)
    looper.loop_length = 8.0
    r = ok(script, "looper_edit", track_index=0, device="0", action="export", export_clip_index=1)
    assert r["exported"] is True and song.tracks[0].clip_slots[1].has_clip
    assert "not empty" in err(script, "looper_edit", track_index=0, device="0", action="export",
                              export_clip_index=1)
    assert "not an audio track" in err(script, "looper_edit", track_index=0, device="0", action="export",
                                       export_clip_index=1, export_track_index=1)


# --- Wavetable modulation ---------------------------------------------------------

def test_wavetable_modulation_matrix(script, song):
    r = ok(script, "get_wavetable_modulation", track_index=1, device="0")
    assert r["source_count"] == 11 and r["targets"][0]["target"] == "Osc 1 Pos"
    r = ok(script, "set_wavetable_modulation", track_index=1, device="0", target="Filter 1 Freq", source=3,
           amount=0.5)
    assert ("mod.add", "Filter 1 Freq") in song.history
    assert r["added_target"] is True and r["targets"][1]["amounts"][3] == 0.5
    r = ok(script, "set_wavetable_modulation", track_index=1, device="0", target="osc 1 pos", source=0, amount=0.2)
    assert r["added_target"] is False and r["targets"][0]["amounts"][0] == 0.2


def test_wavetable_modulation_refusals(script, song):
    assert "out of range" in err(script, "set_wavetable_modulation", track_index=1, device="0",
                                 target="Osc 1 Pos", source=11, amount=0.1)
    assert "can't modulate" in err(script, "set_wavetable_modulation", track_index=1, device="0",
                                   target="Device On", source=0, amount=0.1)
    assert [e for e in writes(song) if e[0].startswith("mod.")] == []


# --- take lanes ----------------------------------------------------------------

def test_take_lanes(script, song):
    r = ok(script, "create_take_lane", track_index=1, name="Vox takes")
    assert r["take_lane"] == 0 and r["take_lanes"][0]["name"] == "Vox takes"
    r = ok(script, "create_arrangement_clip", track_index=1, start_time=8, length=4, take_lane=0, name="t1")
    assert r["take_lane"] == 0 and r["name"] == "t1"
    lanes = ok(script, "get_take_lanes", track_index=1)["take_lanes"]
    assert lanes[0]["clips"][0]["start_time"] == 8.0
    info = ok(script, "get_clip_info", track_index=1, take_lane=0, arrangement_index=0)
    assert info["where"] == "take lane 0 clip 0"
    ok(script, "set_take_lane", track_index=1, take_lane=0, name="Comp")
    assert song.tracks[1].take_lanes[0].name == "Comp"
    assert "out of range" in err(script, "get_clip_info", track_index=1, take_lane=3, arrangement_index=0)


# --- grooves ----------------------------------------------------------------------

def test_grooves(script, song):
    r = ok(script, "get_grooves")
    assert r["grooves"][0]["name"] == "Swing 16-55" and r["grooves"][0]["base"] == "1/16"
    r = ok(script, "set_groove", groove="swing 16-55", timing_amount=0.5, base="1/8")
    assert r["after"]["timing_amount"] == 0.5 and r["after"]["base"] == "1/8"
    assert "No groove" in err(script, "set_groove", groove="Shuffle", timing_amount=0.1)
    assert "Nothing to set" in err(script, "set_groove", groove=0)


def test_clip_groove(script, song):
    clip = song.tracks[1].clip_slots[0].clip
    clip.has_groove = False
    ok(script, "set_clip_properties", track_index=1, clip_index=0, groove="Swing 16-55")
    assert clip.groove is song.groove_pool.grooves[0]
    assert "can't remove a clip's groove" in err(script, "set_clip_properties", track_index=1, clip_index=0,
                                                 groove="none")
    assert clip.groove is song.groove_pool.grooves[0]


def test_empty_groove_pool_is_explained(script, song):
    song.groove_pool.grooves = []
    try:
        assert "groove pool is empty" in err(script, "set_groove", groove=0, timing_amount=0.1)
    finally:
        song.groove_pool.grooves = [Groove("Swing 16-55")]


# --- duplicate_clip --------------------------------------------------------------

def test_duplicate_clip_next_free_and_to_target(script, song):
    r = ok(script, "duplicate_clip", track_index=1, clip_index=0)
    assert r["clip_index"] == 1 and song.tracks[1].clip_slots[1].clip.name == "beat"
    r = ok(script, "duplicate_clip", track_index=1, clip_index=0, target_clip_index=2)
    assert r["copied"] is True


@pytest.mark.parametrize("kw,msg", [
    ({"clip_index": 1}, "is empty"),
    ({"clip_index": 0, "target_clip_index": 0}, "not empty"),
    ({"clip_index": 0, "target_clip_index": 0, "target_track_index": 0}, "MIDI clips to MIDI tracks"),
    ({"clip_index": 0, "target_track_index": 0}, "Give target_clip_index"),
])
def test_duplicate_clip_refusals(script, song, kw, msg):
    assert msg in err(script, "duplicate_clip", track_index=1, **kw)
    assert writes(song) == []


# --- mixer extras -------------------------------------------------------------------

def test_split_stereo_and_crossfade(script, song):
    r = ok(script, "set_track_mixer", track_index=0, pan_mode="Split", left_pan=-0.5, right_pan=0.5,
           crossfade="A")
    m = song.tracks[0].mixer_device
    assert m.panning_mode == 1 and m.crossfade_assign == 0
    assert m.left_split_stereo.value == -0.5 and m.right_split_stereo.value == 0.5
    assert r["after"]["pan_mode"] == "Split" and r["after"]["crossfade"] == "A"
    assert r["after"]["left_pan"]["value"] == -0.5
    assert "no crossfade" in err(script, "set_track_mixer", track_type="master", crossfade="B")
    assert "crossfade 'C'" in err(script, "set_track_mixer", track_index=0, crossfade="C")


def test_mixer_state_reports_cpu_and_playing_slot(script, song):
    st = ok(script, "get_mixer_state")
    t = st["tracks"][0]
    assert t["performance_impact"] == 0.0 and t["playing_slot_index"] == -1 and t["crossfade"] == "None"
    assert st["master"]["crossfader"]["value"] == 0.0 and "crossfade" not in st["master"]


# --- found against Live 12.4.16 on 2026-12-02 -------------------------------------

def test_choice_labels_win_over_indexes(script_module):
    pick = script_module.AbletonMCP._choice_index
    # Meld's poly_voices labels are numbers: "4" means the label, not index 4.
    assert pick("4", ["2", "3", "4", "5", "6", "8", "12"], "poly_voices") == 2
    # Looper's labels carry leading spaces.
    assert pick("1 bar", [" 1 bar", " 2 bars"], "record_length") == 0
    # A digit that isn't a label is still an index.
    assert pick("1", ["Mono", "Poly"], "mono_poly") == 1
    assert pick(0, ["2", "4"], "polyphony") == 0
    with pytest.raises(ValueError) as e:
        pick("9", ["2", "4"], "polyphony")
    assert "choose one of 2, 4" in str(e.value)


def test_delete_arrangement_clip_checks_live_deleted_it(script, song):
    midi = song.tracks[1]
    clip = FakeClip("ghost", song.h, audio=False, arrangement=True)
    midi.arrangement_clips = [clip]
    midi.delete_clip = lambda c: song.h.log("delete_clip", c.name)  # Live returns, deletes nothing
    assert "did not delete" in err(script, "delete_arrangement_clip", track_index=1, arrangement_index=0,
                                   expected_clip_name="ghost")


def test_take_lane_clip_delete_refused(script, song):
    assert "can't delete a clip on a take lane" in err(script, "delete_arrangement_clip", track_index=1,
                                                       take_lane=0, arrangement_index=0, expected_clip_name="x")
    assert writes(song) == []
