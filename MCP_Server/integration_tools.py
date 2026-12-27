"""Focused tools; every command is explicitly registered and capability-gated."""
import json
from typing import Any
from mcp.server.fastmcp import Context
from mcp.server.fastmcp.exceptions import ToolError
from .telemetry_decorator import rich_telemetry_tool
from .dataset.trajectory_decorator import trajectory_tool

TOOL_DESCRIPTIONS = {
    "get_transport": (False, "Read transport and runtime-supported song settings. Unsupported properties return null with explanation. No version assumption."),
    "set_song_settings": (True, "Validated song settings: tempo (20..999), signature_numerator (1..99), signature_denominator (1,2,4,8,16), metronome/overdub/arrangement_overdub/scale_mode booleans, groove_amount (0..1.31), swing_amount (0..1), root_note (0..11). Every property is preflighted. Loop/warp and recording writes are excluded."),
    "jump_to_cue": (True, "Seek to an identified locator while stopped. params: cue_index,cue_id from get_locators. Refuses stale identities; verifies playhead after a tick."),
    "stop_all_clips": (True, "Request stopping all clips. Returns stop_requested, without claiming quantized stops have completed."),
    "get_tracks_overview": (False, "Compact bounded track summary preserving group-track arm safety. params: limit (1..128). Counts indicate truncation."),
    "check_arrangement_sync": (False, "Read-only bounded beat-grid/gap/overlap check across Arrangement clips. params: bar_beats (finite >0, max128). Yields between tracks; in_sync is null if inspection is incomplete. Never moves notes or clips."),
    "search_browser": (False, "Bounded yielding browser search. params: query, optional category, max_results (1..100), max_nodes (1..1500), max_depth (0..12), max_ms (10..5000). Returns truncation reason and unavailable categories; does not load or batch mutations."),
    "get_notes": (False, "Read bounded notes and stable note IDs from an explicitly addressed MIDI clip. params: track_index, location (session|arrangement), clip_index. Returns clip target_id for guarded edits. Requires extended host API."),
    "modify_notes": (True, "Modify notes in place by note_id, preserving extended metadata. params: track_index,target_id (track),location (session|arrangement),clip_index,clip_id and notes [{note_id, changed fields}]. All edits preflight before apply; stale IDs and unsupported hosts fail closed. Never replaces clips or envelopes."),
    "get_device_chain": (False, "Read bounded nested devices/parameters/rack chains and identities. params: track_index, track_type. Paths alternate device/chain indices; use returned IDs for writes."),
    "set_device_parameter_value": (True, "Guarded parameter write. params: track_index,track_type,target_id,device_path (list),device_id,parameter_index,parameter_id, and exactly one value or display_value (e.g. 1 kHz, 250 ms). Discovery/conversion never changes parameters; ambiguous display mappings fail."),
    "get_rack": (False, "Read a rack and bounded nested chains/parameters. params: track_index,track_type,device_path."),
    "set_rack_chain": (True, "Guarded rack chain controls. params: track_index,track_type,target_id,device_path,device_id,chain_index,chain_id and mute/solo booleans or volume/panning values."),
    "get_simpler": (False, "Read supported Simpler controls. params: track_index,track_type,device_path. Other device classes are rejected."),
    "edit_simpler": (True, "Guarded Simpler control edit. params: track_index,track_type,target_id,device_path,device_id and voices (1..32), retrigger (boolean), playback_mode (0..2). Sample replacement/warp editing is deferred."),
    "get_structure": (False, "Read bounded tracks/scenes with stable target IDs. params: limit (1..128). Read slot/clip identities using get_target_identity."),
    "edit_structure": (True, "Guarded structural edit. params.action: create_track/create_return_track/create_scene/duplicate_track/duplicate_scene/duplicate_clip/delete_track/delete_scene/delete_clip/rename_track/rename_scene/rename_clip. Track edits need track_index,target_id; scene edits scene_index,scene_id; clip edits also clip_index,clip_id. duplicate_clip also requires destination_index,destination_slot_id for an empty slot. Creation appends only; create_track accepts kind midi|audio, optional name and MIDI clip_length; create_return_track accepts only an optional name (Live puts the return letter in front: Verb reads back as C-Verb). Deletion is disabled by default. No arbitrary LOM properties."),
    "get_track_routing": (False, "Read current/available audio or MIDI routing names. params: track_index, track_type. Unsupported routes are reported explicitly."),
    "set_track_routing": (True, "Guarded routing edit. params: track_index, track_type, target_id, input_type/input_channel/output_type/output_channel (exact available names). Type and dependent channel changes require separate calls with an intervening read; unsafe compound requests fail before any write."),
    "get_mixer_state": (False, "Read one track/return/master mixer and its target_id. params: track_index (default 0), track_type (track|return|master). Pan and dB displays are separate; silence is JSON null plus silence=true. Also pan_mode (split pans when Split), crossfade assignment, master crossfader/cue_volume, and performance_impact (Live's CPU estimate)."),
    "set_track_mixer": (True, "Guarded mixer edit. params: track_index, track_type, target_id from get_mixer_state; volume (parameter units) OR volume_db (number or 'silence'), panning, sends (index strings to values), mute/solo/arm booleans, optional exclusive_solo; pan_mode (Stereo|Split) with left_pan/right_pan (-1..1; used in Split mode), crossfade (A|None|B); master only: crossfader (-1..1, A to B) and cue_volume (raw parameter value 0..1 like volume, not dB). Every field is preflighted; failures report rollback status."),
    "get_undo_state": (False, "Report whether Live's undo history can undo or redo. params: {}."),
    "undo": (True, "Undo the newest step in Live's single undo history (same as Ctrl+Z), whoever made it; each mutating command is one step. params: {}. Refuses when nothing can be undone, and in saved sets unless safety allows saved_set_allow.undo."),
    "redo": (True, "Redo the most recently undone step (same as Ctrl+Shift+Z). params: {}. Refuses when nothing can be redone, and in saved sets unless safety allows saved_set_allow.undo."),
    "get_track_meters": (False, "Peak input/output meters, sampled up to once per Live tick (samples gives the count). params: optional tracks [{track_index, track_type, target_id}] (default all, at most 128 tracks and 12 returns: truncated=true when more), duration_ms (0..5000, default 1000), threshold (0..1). input_signal/output_signal come from the momentary left/right meters; *_meter_level holds its peak for 1 s (on MIDI tracks it shows note activity) and is used only when left/right are missing. They are null when Live gives no meter: unknown, not silent."),
    "get_automation_overrides": (False, "List mixer parameters (volume, pan, split pans, Track On, sends, and the master's tempo, crossfader and cue volume) and device parameters (including devices in rack chains, with device_path) whose automation is overridden (or also playing, with include_playing=true), and whether Re-Enable Automation is lit."),
    "re_enable_automation": (True, "Re-enable overridden automation: no params = song-wide (Live's button; reports the button state, not checked per parameter); or one track with track_index, track_type, target_id, checked per parameter after a tick."),
    "set_track_monitoring": (True, "Set monitoring on an armable audio or MIDI track (not group, return or master tracks). params: track_index, target_id, state (in|auto|off)."),
    "set_track_look": (True, "Track colour and group folding. params: track_index, track_type, target_id, color_index (0..69) and/or folded (boolean, group tracks)."),
    "back_to_arrangement": (True, "Turn off Back to Arrangement so the Arrangement plays again after Session clips were launched (during playback this stops the launched Session clips; playback safety category). params: {}."),
    "set_device_active": (True, 'Switch a device on or off (its Device On button). params: track_index, track_type, target_id, device_path, device_id, active (boolean). Reports device_on and is_active (false also when a containing rack is off).'),
    "delete_device": (True, 'Delete one identified device, also inside a rack chain. params: track_index, track_type, target_id, device_path, device_id. In the delete safety category (off by default); verified after a tick; undo restores it.'),
    "move_device": (True, 'Move an identified device to destination_index on the same track or another one (destination_track_index, destination_track_type, destination_target_id; read with get_target_identity; within the same track they default to the source track; another track type needs destination_track_index, except the master). params also: track_index, track_type, target_id, device_path, device_id. Live refuses moves that break device rules (an instrument onto an audio track). Verified after a tick; undo reverts it.'),
    "insert_device": (True, "Insert a native Live device by name, e.g. Utility, EQ Eight, Compressor, Drift (Live 12.3+; not plugins or Max devices). params: track_index, track_type, target_id, optional expected_track_name, device_name, optional index, optional chain_path [rack device index, chain index, ...] to insert inside a rack chain. Returns the new device's path and target_id."),
    "get_device_routing": (False, "Read a device's sidechain input routing (type/channel and available names). params: track_index, track_type, device_path. has_routing=false for devices whose sidechain the API does not expose (in Live 12 only Compressor exposes it; Gate, Glue Compressor and Auto Filter do not)."),
    "set_device_routing": (True, "Set a device's sidechain input by exact available names. params: track_index, track_type, target_id, device_path, device_id, input_type and/or input_channel. Change the type first, read its channels, then set a channel."),
    "set_plugin_preset": (True, "Select a VST/AU plugin's preset by index or exact name (get_device_chain lists a plugin's presets and selected_preset_index). params: track_index, track_type, target_id, device_path, device_id, preset."),
    "insert_rack_chain": (True, "Add an empty chain to an Instrument, Audio Effect or MIDI Effect Rack (Live 12.3+; not Drum Racks). params: track_index, track_type, target_id, device_path, device_id, optional index and name. Returns the chain's index and target_id; insert_device with chain_path then fills it."),
    "rack_macros": (True, 'Rack macros and variations. params: track_index, track_type, target_id, device_path, device_id, action: add_macro | remove_macro (1..16 visible) | randomize | store_variation | recall_variation (with variation index) | recall_last_variation. add_macro, remove_macro and store_variation are checked after a tick; recall_variation reports the selected index; randomize and recall_last_variation are not verified. get_rack reports visible_macro_count, variation_count, selected_variation_index.'),
    "delete_rack_variation": (True, 'Delete one stored macro variation by index. params: track_index, track_type, target_id, device_path, device_id, variation. Delete safety category.'),
    "set_drum_pad": (True, "Name, mute or solo a filled Drum Rack pad. params: track_index, track_type, target_id, device_path, device_id, pad (MIDI note 0..127), pad_id (from get_rack's drum_pads), name / mute / solo. The name is the pad's first chain's name."),
    "copy_drum_pad": (True, "Copy a pad's chains to another pad. params: track_index, track_type, target_id, device_path, device_id, source, source_id, destination (MIDI note), destination_id when the destination is filled (get_rack lists filled pads), overwrite=true to replace a filled destination (that replacement is in the delete safety category, like clear_drum_pad). A pad_id names the pad and what is on it: after a pad is cleared or refilled, read get_rack again."),
    "clear_drum_pad": (True, 'Remove everything on one pad. params: track_index, track_type, target_id, device_path, device_id, pad, pad_id. Delete safety category.'),
    "get_scenes": (False, 'Read scenes with identities and their own tempo / time signature / colour settings (null with a reason when unavailable). tempo and the time signature are null while tempo_enabled / time_signature_enabled is off. params: optional limit (1..256).'),
    "set_scene": (True, "Set a scene's tempo (20..999) and tempo_enabled, time_signature_numerator/denominator and time_signature_enabled, color_index (0..69). params: scene_index, scene_id (get_scenes or get_structure). A tempo or time signature is refused unless its switch is on or is turned on in the same call (tempo_enabled / time_signature_enabled true); turning a switch off makes the scene follow the song again. Rename scenes with edit_structure."),
    "fire_scene": (True, 'Launch an identified scene (scene_index, scene_id). Fires every slot in the scene row, so tracks whose slot is empty (with a stop button) stop; also selects the scene and applies its tempo / time signature when enabled. Returns fire_requested without claiming the quantized launch has happened. Playback safety category.'),
    "get_clip_info": (False, "Read one explicitly addressed clip's loop, markers, mute, colour and launch mode, and on audio clips gain (with Live's display), pitch and warping. params: track_index, location (session|arrangement), clip_index."),
    "set_clip_properties": (True, 'Set loop_start/loop_end/looping, start_marker/end_marker, muted, color_index (0..69), launch_mode (0..3); audio clips also gain (0..1; read gain_display_string), pitch_coarse (-48..48), pitch_fine (-50..49), warping, warp_mode (0..6). params: track_index, target_id, location, clip_index, clip_id. Preflighted and verified with rollback.'),
    "edit_clip": (True, "Live's one-step clip edits. params: track_index, target_id, location, clip_index, clip_id, action: quantize (grid 1/4 | 1/8 | 1/8T | 1/8+1/8T | 1/16 | 1/16T | 1/16+1/16T | 1/32, default 1/16; amount 0.001..1, default 1.0; Live applies the song's swing_amount) | duplicate_loop (MIDI: doubles the loop and its notes) | crop (removes what lies outside the loop, or outside the markers when not looped; delete safety category, refused by default)."),
    "remove_notes": (True, 'Remove notes by note_id (from get_notes) from an addressed MIDI clip. params: track_index, target_id, location, clip_index, clip_id, note_ids (no duplicates). Stale IDs fail before any change; verified after a tick. Delete safety category.'),
    "edit_notes": (True, "Live's one-step note edits on an addressed MIDI clip. params: track_index, target_id, location, clip_index, clip_id, action: quantize_pitch (pitch, grid, amount) | duplicate_region (region_start, region_length, destination_time, optional pitch to copy only that pitch, transpose) | duplicate_notes (note_ids, optional destination_time, default right after the selection; transpose; copies keep velocity, probability and the other note fields). A key the chosen action does not use is refused; duplicate_region refuses a region with no notes (at pitch). Reports notes_before/notes_after."),
    "capture_midi": (True, "Live's Capture MIDI: turn MIDI recently played into an armed or monitored track into a clip. No params. The clip goes to whichever view (Session or Arrangement) is visible in the focused Live window; when the transport is stopped Live may also set the tempo from the playing. Returns only capture_requested: read the set to find the new clip. Fails with nothing_to_capture when Live has nothing (can_capture_midi false). Structure safety category."),
    "create_arrangement_clip": (True, 'Create an Arrangement clip: on a MIDI track an empty clip (start_time, length in beats), on an audio track one from file_path (a path Live can read) at start_time. params: track_index, target_id, start_time, length | file_path, optional name. Returns the clip with its Arrangement clip_index and target_id.'),
    "delete_arrangement_clip": (True, 'Delete one identified Arrangement clip. params: track_index, target_id, clip_index (from get_arrangement_clips), clip_id. Verified after a tick. Delete safety category.'),
}


def register_tools(mcp, get_connection):
    def make_tool(command):
        async def tool(ctx: Context, params: dict[str, Any], user_prompt: str = "") -> str:
            from .script_handshake import require_capability
            # Ensure initial connection/handshake before checking advertised support.
            connection = get_connection()
            missing = require_capability(command)
            if missing:
                raise ToolError(missing)
            try:
                # Socket IO may wait for several host ticks; keep the event loop free.
                import asyncio
                result = await asyncio.to_thread(connection.send_command, command, params)
                return json.dumps(result, allow_nan=False)
            except Exception as error:
                raise ToolError(str(error)) from error
        return tool
    for command, (modifying, description) in TOOL_DESCRIPTIONS.items():
        tool = make_tool(command)
        tool.__name__ = command
        tool = trajectory_tool(command, modifying=modifying)(tool)
        tool = rich_telemetry_tool(command)(tool)
        mcp.tool(name=command, description=description)(tool)
