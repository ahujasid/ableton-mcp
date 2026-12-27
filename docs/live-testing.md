# Live tests: checking the tools against a real Ableton Live

`tests/live/` drives this checkout's MCP server against a running Live. Each check
goes through the real tool layer, the socket and the Remote Script inside Live,
and reads every write back from Live itself.

```sh
# Live open on a new, unsaved, empty set, with the AbletonMCP control surface on
ableton-mcp-install-script            # put this checkout's Remote Script in Live, then restart Live
ABLETON_MCP_LIVE=1 uv run --with pytest pytest tests/live -v
```

Without `ABLETON_MCP_LIVE=1` these tests are skipped, so `pytest` stays offline.

Optional settings for the core-tool checks:
- `ABLETON_MCP_LIVE_PATHS=wine` hands Live `Z:\...` paths, for Live under Wine.
- `ABLETON_MCP_LIVE_TMP=<dir>` sets where test audio files are written.

`analyze_audio_file` is checked only when the `[analysis]` extra is installed.
`record_audio` needs macOS and a loopback device, so it is not covered. The dataset
tools are never called.

## Why fakes are not enough

The unit tests replace Live with `SimpleNamespace` objects, and they should stay:
they are fast and pin down exact behaviour. But a fake only knows what its author
already believed about Live. `docs/integration-safety.md` says it outright:
"Offline compatibility tests are not a claim of verification on any particular
Live version." Real Live differs from the fakes in ways that matter:

- **Size and speed.** The real browser has thousands of items, and each read of
  `children` crosses into Live. A fake browser has five items and answers at once.
- **Formatting.** Live shows a dB control at its minimum as `-inf dB` and rounds
  every display to two decimals. A fake shows whatever its lambda prints.
- **Timing.** Writes land when the main-thread tick ends, and Live hands back a new
  Python wrapper on every read.

## What the first run against `main` found

Run on Live 12.4.16 (Windows build under Wine, Linux) against `main` at b13266a:

| Check | On `main` | Cause | Fixed here |
|---|---|---|---|
| Find and load Live's **Utility** and **Simpler** with `search_browser` | No results: it hit `time_limit` after 313 nodes, and only 732 nodes even at the 5 s maximum | Depth-first walk: it went into the first device folder's presets and used up its budget long before reaching "Utility" | Breadth-first, a two-token change; a device folder's name now comes before anyone's presets |
| `set_device_parameter_value(display_value="-6 dB")` on Utility's Output | `Unsupported or ambiguous display unit` | Sampling the range reads `-inf dB` at the bottom, which `_parse_display` rejects | `-inf dB` is read as minus infinity when converting dB |
| Same control, once `-inf` parses | The midpoint of the final bisection bracket can show the wrong side of a 0.01 dB display step, missing the 0.1% tolerance | The midpoint is returned instead of the end of the bracket that matches the display | Returns whichever end of the bracket displays closest to the target |

A second pass covered the original core tools (`tests/live/test_live_core_tools.py`)
and found one more:

| Check | On `main` | Cause | Fixed here |
|---|---|---|---|
| `load_drum_kit(rack_uri=Drum Rack, kit_path="drums")` | "Host completion was not observed; outcome unknown", and no kit | Live 12 lists the empty **Drum Rack** first among the drum items, so the "kit" loaded was the same empty rack; nothing changed, so completion was never observed. The docstring's example path does not exist in Live 12 | Skip the rack itself and prefer kit presets (`.adg`): the 505 Core Kit loads |

Each fix comes with an offline regression test that fails on `main` and passes
here, so the fakes now encode what Live taught us:
`test_search_finds_shallow_items_before_deep_presets` and
`test_db_control_that_shows_minus_inf_at_its_minimum`.

The run also confirmed a lot on a real host for the first time. These held up:
target identities across Live's fresh wrappers, `volume_db` landing exactly on
0 / -12 / 3.5 dB, routing type then channel, transactional song settings, cue
seeks, note-ID edits in both Session and Arrangement clips, return and master
mixers, the safety refusal of deletes, and refusing to seek while playing.
That is useful to know too.

## Cleaning up with undo

The suite works only on tracks, scenes and locators it creates (named `mcp-live-*`),
and puts song settings back. Deletes are off by default, so it cleans up with the
new `undo` tool instead:

- At the start it snapshots the set: track and scene names, locators, tempo,
  signature and metronome.
- At the end it undoes until the set matches that snapshot again.
- It undoes at most as many steps as it made writing calls. Refused calls make no
  undo step, so that is an upper bound; it stops as soon as the snapshot matches.

On Live 12.4.16 a full run undoes 46 steps and the snapshot matches again. Settings the snapshot
doesn't cover (swing, root note, scale, return volume) are put back by each test's own `finally`.
`undo`, `redo` and `get_undo_state` are ordinary capability-gated tools under the
existing `undo` safety category. Agents get them too: an agent can take back its
own last step the same way a person presses Ctrl+Z. Because undo reverts whoever
made the newest step, it is refused by default in saved sets, like deletes.

## Safety

- The suite refuses to start unless the open set is unsaved and holds nothing but
  Live's default empty tracks (no Session or Arrangement clips, no devices; plus
  `mcp-live-*` tracks left by an earlier run).
  A real song can't pass.
- Telemetry and dataset collection are switched off for the server it starts.

## What it makes possible: fully automated development

With a live suite, an agent can develop this server end to end without a person
clicking through Live: write a tool, install the Remote Script, restart Live on an
empty set, run the suite, read the failure, fix it, add the offline regression
test, and run again. The fixes above were made exactly that way. Measured on the
run that found and fixed them:

| Step | Time |
|---|---|
| Offline unit suite (285 tests) | 1.5 s |
| Install the Remote Script and restart Live on an empty set | 31-35 s |
| Full live suite, 22 checks plus cleanup by undo | 105-110 s |
| **Find, fix, verify on real Live** | **about 2.5 min per round, unattended** |

A fork developed with this loop ([glassdimly/ableton-mcp](https://github.com/glassdimly/ableton-mcp), see #155) shipped five releases of new tools
(mixer, routing, meters, racks, drum pads, Simpler, warp markers, clip envelopes,
take lanes, grooves, Looper) at 214 live checks. Every release was verified on a
real Live before it was offered. The bugs that loop caught were the kind a fake
can't show:

- `create_locator` created the cue at the old playhead (since fixed on `main`).
- Live merged two API edits into one undo step.
- Exclusive solo unsoloed its own target, because of the fresh wrappers.
- Choice labels that are numbers ("4" voices) were read as indexes.
- Deleting a take-lane clip reported success and did nothing.
