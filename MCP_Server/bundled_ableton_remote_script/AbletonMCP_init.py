# AbletonMCP/init.py
from __future__ import absolute_import, print_function, unicode_literals

from _Framework.ControlSurface import ControlSurface
import os
import socket
import json
import re
import threading
import time
import traceback

# Change queue import for Python 2
try:
    import Queue as queue  # Python 2
except ImportError:
    import queue  # Python 3

# Constants for socket communication
DEFAULT_PORT = 9877
# Loopback, not 0.0.0.0. This socket takes unauthenticated commands that import
# arbitrary absolute paths, load browser items and drive the transport, so
# anything that can reach the port controls the DAW. Binding every interface
# exposed that to the whole local network — and to any network the machine is
# routable from.
#
# Running Live and the MCP server on different machines is the one legitimate
# reason to widen this; set ABLETON_MCP_HOST to do so deliberately, and put it
# behind a trusted network or an explicit relay.
HOST = os.environ.get("ABLETON_MCP_HOST", "127.0.0.1")

# A command that never completes must not grow the buffer without bound.
# Generous enough for a large add_notes_to_clip payload.
MAX_REQUEST_BYTES = 16 * 1024 * 1024

# Bumped whenever the TCP command surface changes; the MCP server compares
# this to EXPECTED_REMOTE_SCRIPT_VERSION.
SCRIPT_VERSION = "1.12.0"
PROTOCOL_VERSION = 1

SCRIPT_CAPABILITIES = [
    "get_session_info",
    "get_track_info",
    "get_script_info",
    "get_clip_notes",
    "get_device_parameters",
    "get_session_snapshot",
    "set_device_parameter",
    "drain_passive_events",
    "create_midi_track",
    "create_audio_track",
    "create_clip",
    "create_audio_clip",
    "add_notes_to_clip",
    "load_instrument_or_effect",
    "get_arrangement_clips",
    "duplicate_session_clip_to_arrangement",
    "create_locator",
    "delete_clip",
    "clear_notes_from_clip",
]

# Commands added by the mixer/routing/editing extension, kept apart from the
# upstream if/elif chain so merges stay small. name -> (handler, main_thread).
# Main-thread handlers change the set; the rest only read it.
EXTENDED_COMMANDS = {
    "get_undo_state": ("_cmd_get_undo_state", False),
    "undo": ("_cmd_undo", True),
    "redo": ("_cmd_redo", True),
    "delete_track": ("_cmd_delete_track", True),
    # Mixer, routing, monitoring, meters
    "get_mixer_state": ("_cmd_get_mixer_state", False),
    "get_track_routing": ("_cmd_get_track_routing", False),
    "get_track_meters": ("_cmd_get_track_meters", False),
    "get_automation_overrides": ("_cmd_get_automation_overrides", False),
    "set_track_routing": ("_cmd_set_track_routing", True),
    "set_track_monitoring": ("_cmd_set_track_monitoring", True),
    "set_track_mixer": ("_cmd_set_track_mixer", True),
    "back_to_arrangement": ("_cmd_back_to_arrangement", True),
    "re_enable_automation": ("_cmd_re_enable_automation", True),
    # Set info, devices, signal path, clips, scenes, structure (1.9.0)
    "get_set_info": ("_cmd_get_set_info", False),
    "get_device_chain": ("_cmd_get_device_chain", False),
    "get_device_routing": ("_cmd_get_device_routing", False),
    "get_signal_path": ("_cmd_get_signal_path", False),
    "get_clip_info": ("_cmd_get_clip_info", False),
    "get_scenes": ("_cmd_get_scenes", False),
    "set_device_parameter_value": ("_cmd_set_device_parameter_value", True),
    "set_device_active": ("_cmd_set_device_active", True),
    "set_device_routing": ("_cmd_set_device_routing", True),
    "delete_device": ("_cmd_delete_device", True),
    "move_device": ("_cmd_move_device", True),
    "set_clip_properties": ("_cmd_set_clip_properties", True),
    "duplicate_track": ("_cmd_duplicate_track", True),
    "create_return_track": ("_cmd_create_return_track", True),
    "create_scene": ("_cmd_create_scene", True),
    "duplicate_scene": ("_cmd_duplicate_scene", True),
    "delete_scene": ("_cmd_delete_scene", True),
    "set_scene": ("_cmd_set_scene", True),
    "fire_scene": ("_cmd_fire_scene", True),
    "set_track_look": ("_cmd_set_track_look", True),
    # Transport and song settings, notes by id (1.10.0)
    "get_transport": ("_cmd_get_transport", False),
    "set_song_settings": ("_cmd_set_song_settings", True),
    "jump_to_cue": ("_cmd_jump_to_cue", True),
    "stop_all_clips": ("_cmd_stop_all_clips", True),
    "capture_midi": ("_cmd_capture_midi", True),
    "get_notes": ("_cmd_get_notes", False),
    "modify_notes": ("_cmd_modify_notes", True),
    "remove_notes": ("_cmd_remove_notes", True),
    "edit_clip": ("_cmd_edit_clip", True),
    # Arrangement clips, note edits, warp markers, clip envelopes (1.11.0)
    # Replaces upstream's create_locator, which created the cue at the old playhead
    "create_locator": ("_cmd_create_locator", True),
    "create_arrangement_clip": ("_cmd_create_arrangement_clip", True),
    "delete_arrangement_clip": ("_cmd_delete_arrangement_clip", True),
    "edit_notes": ("_cmd_edit_notes", True),
    "get_warp_markers": ("_cmd_get_warp_markers", False),
    "edit_warp_markers": ("_cmd_edit_warp_markers", True),
    "get_clip_envelope": ("_cmd_get_clip_envelope", False),
    "set_clip_envelope": ("_cmd_set_clip_envelope", True),
    "clear_clip_envelope": ("_cmd_clear_clip_envelope", True),
    # Devices by name, plugin presets, racks, drum pads, Simpler (1.11.0)
    "insert_device": ("_cmd_insert_device", True),
    "set_plugin_preset": ("_cmd_set_plugin_preset", True),
    "get_rack": ("_cmd_get_rack", False),
    "rack_macros": ("_cmd_rack_macros", True),
    "delete_rack_variation": ("_cmd_delete_rack_variation", True),
    "insert_rack_chain": ("_cmd_insert_rack_chain", True),
    "set_rack_chain": ("_cmd_set_rack_chain", True),
    "set_drum_pad": ("_cmd_set_drum_pad", True),
    "copy_drum_pad": ("_cmd_copy_drum_pad", True),
    "clear_drum_pad": ("_cmd_clear_drum_pad", True),
    "get_simpler": ("_cmd_get_simpler", False),
    "edit_simpler": ("_cmd_edit_simpler", True),
    # Selection and views, device options, Looper, Wavetable modulation, take
    # lanes, grooves, clip duplication (1.12.0)
    "get_view": ("_cmd_get_view", False),
    "set_view": ("_cmd_set_view", True),
    "get_device_options": ("_cmd_get_device_options", False),
    "set_device_options": ("_cmd_set_device_options", True),
    "looper_transport": ("_cmd_looper_transport", True),
    "looper_edit": ("_cmd_looper_edit", True),
    "clear_looper": ("_cmd_clear_looper", True),
    "get_wavetable_modulation": ("_cmd_get_wavetable_modulation", False),
    "set_wavetable_modulation": ("_cmd_set_wavetable_modulation", True),
    "get_take_lanes": ("_cmd_get_take_lanes", False),
    "create_take_lane": ("_cmd_create_take_lane", True),
    "set_take_lane": ("_cmd_set_take_lane", True),
    "get_grooves": ("_cmd_get_grooves", False),
    "set_groove": ("_cmd_set_groove", True),
    "duplicate_clip": ("_cmd_duplicate_clip", True),
}

class Later(object):
    """Returned by a main-thread handler: run fn on Live's next tick (see _run_extended)."""

    def __init__(self, fn):
        self.fn = fn


# SimplerDevice.playback_mode and Sample.slicing_style
SIMPLER_MODES = ["Classic", "One-Shot", "Slicing"]
SLICING_STYLES = ["Transient", "Beat", "Region", "Manual"]

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Application.View.available_main_views
MAIN_VIEWS = ["Session", "Arranger", "Browser", "Detail", "Detail/Clip", "Detail/DeviceChain"]
# Groove.base
GROOVE_BASES = ["1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"]
PAN_MODES = ["Stereo", "Split"]
CROSSFADE_ASSIGN = ["A", "None", "B"]
LOOPER_TRANSPORT = ("record", "overdub", "play", "stop")
LOOPER_EDITS = ("undo", "double_speed", "half_speed", "double_length", "half_length", "export")

# Device-specific options the generic parameter list doesn't show. Each entry:
# (device kind, attribute only that device class has, [options]); an option is
# (name, attribute, kind, extra, depends_on). kind: "list" = index into the
# StringVector attribute named by extra; "enum" = index into the labels in
# extra; "int"/"float" = number, extra = (lo, hi) or None; "bool"; "ro" =
# read-only number. depends_on names an option whose change rebuilds this
# option's list (a wavetable list follows its category). A dotted attribute
# lives on the device's view.
DEVICE_OPTIONS = [
    ("Wavetable", "oscillator_wavetable_categories", [
        ("osc1_category", "oscillator_1_wavetable_category", "list", "oscillator_wavetable_categories", None),
        ("osc1_wavetable", "oscillator_1_wavetable_index", "list", "oscillator_1_wavetables", "osc1_category"),
        ("osc2_category", "oscillator_2_wavetable_category", "list", "oscillator_wavetable_categories", None),
        ("osc2_wavetable", "oscillator_2_wavetable_index", "list", "oscillator_2_wavetables", "osc2_category"),
        ("osc1_effect_mode", "oscillator_1_effect_mode", "int", None, None),
        ("osc2_effect_mode", "oscillator_2_effect_mode", "int", None, None),
        ("filter_routing", "filter_routing", "enum", ["Serial", "Parallel", "Split"], None),
        ("mono_poly", "mono_poly", "enum", ["Mono", "Poly"], None),
        ("poly_voices", "poly_voices", "int", None, None),
        ("unison_mode", "unison_mode", "enum", ["None", "Classic", "Shimmer", "Noise", "Phase Sync",
                                                "Position Spread", "Random Note"], None),
        ("unison_voices", "unison_voice_count", "int", None, None),
    ]),
    ("Drift", "voice_mode_list", [
        ("voice_mode", "voice_mode_index", "list", "voice_mode_list", None),
        ("voice_count", "voice_count_index", "list", "voice_count_list", None),
        ("pitch_bend_range", "pitch_bend_range", "int", (0, 48), None),
        ("mod_filter_source_1", "mod_matrix_filter_source_1_index", "list", "mod_matrix_filter_source_1_list", None),
        ("mod_filter_source_2", "mod_matrix_filter_source_2_index", "list", "mod_matrix_filter_source_2_list", None),
        ("mod_pitch_source_1", "mod_matrix_pitch_source_1_index", "list", "mod_matrix_pitch_source_1_list", None),
        ("mod_pitch_source_2", "mod_matrix_pitch_source_2_index", "list", "mod_matrix_pitch_source_2_list", None),
        ("mod_shape_source", "mod_matrix_shape_source_index", "list", "mod_matrix_shape_source_list", None),
        ("mod_lfo_source", "mod_matrix_lfo_source_index", "list", "mod_matrix_lfo_source_list", None),
        ("mod_source_1", "mod_matrix_source_1_index", "list", "mod_matrix_source_1_list", None),
        ("mod_target_1", "mod_matrix_target_1_index", "list", "mod_matrix_target_1_list", None),
        ("mod_source_2", "mod_matrix_source_2_index", "list", "mod_matrix_source_2_list", None),
        ("mod_target_2", "mod_matrix_target_2_index", "list", "mod_matrix_target_2_list", None),
        ("mod_source_3", "mod_matrix_source_3_index", "list", "mod_matrix_source_3_list", None),
        ("mod_target_3", "mod_matrix_target_3_index", "list", "mod_matrix_target_3_list", None),
    ]),
    ("Meld", "selected_engine", [
        ("selected_engine", "selected_engine", "enum", ["A", "B"], None),
        ("unison_voices", "unison_voices", "enum", ["Off", "2", "3", "4"], None),
        ("mono_poly", "mono_poly", "enum", ["Mono", "Poly"], None),
        ("poly_voices", "poly_voices", "enum", ["2", "3", "4", "5", "6", "8", "12"], None),
    ]),
    ("Roar", "routing_mode_list", [
        ("routing_mode", "routing_mode_index", "list", "routing_mode_list", None),
        ("env_listen", "env_listen", "bool", None, None),
    ]),
    ("Hybrid Reverb", "ir_category_list", [
        ("ir_category", "ir_category_index", "list", "ir_category_list", None),
        ("ir_file", "ir_file_index", "list", "ir_file_list", "ir_category"),
        ("ir_attack_time", "ir_attack_time", "float", None, None),
        ("ir_decay_time", "ir_decay_time", "float", None, None),
        ("ir_size", "ir_size_factor", "float", (0.0, 1.0), None),
        ("ir_time_shaping", "ir_time_shaping_on", "bool", None, None),
    ]),
    ("Spectral Resonator", "frequency_dial_mode", [
        ("frequency_dial_mode", "frequency_dial_mode", "enum", ["Hertz", "MIDI"], None),
        ("midi_gate", "midi_gate", "enum", ["Off", "On"], None),
        ("mod_mode", "mod_mode", "enum", ["None", "Chorus", "Wander", "Granular"], None),
        ("mono_poly", "mono_poly", "enum", ["Mono", "Poly"], None),
        ("pitch_mode", "pitch_mode", "enum", ["Internal", "MIDI"], None),
        ("pitch_bend_range", "pitch_bend_range", "int", (0, 48), None),
        ("polyphony", "polyphony", "enum", ["2", "4", "8", "16"], None),
    ]),
    ("Shifter", "pitch_mode_index", [
        ("pitch_mode", "pitch_mode_index", "enum", ["Internal", "MIDI"], None),
        ("pitch_bend_range", "pitch_bend_range", "int", (0, 48), None),
    ]),
    ("EQ Eight", "oversample", [
        ("global_mode", "global_mode", "enum", ["Stereo", "L/R", "M/S"], None),
        ("edit_mode", "edit_mode", "int", (0, 1), None),
        ("oversample", "oversample", "bool", None, None),
        ("selected_band", "view.selected_band", "int", (0, 7), None),
    ]),
    ("Looper", "record_length_list", [
        ("record_length", "record_length_index", "list", "record_length_list", None),
        ("overdub_after_record", "overdub_after_record", "bool", None, None),
        ("loop_length", "loop_length", "ro", None, None),
        ("tempo", "tempo", "ro", None, None),
    ]),
]
# Song.clip_trigger_quantization
CLIP_QUANTIZATION = ["None", "8 Bars", "4 Bars", "2 Bars", "1 Bar", "1/2", "1/2T", "1/4", "1/4T", "1/8",
                     "1/8T", "1/16", "1/16T", "1/32"]
# Song.midi_recording_quantization and Clip.quantize grid
NOTE_GRIDS = ["None", "1/4", "1/8", "1/8T", "1/8+1/8T", "1/16", "1/16T", "1/16+1/16T", "1/32"]
NOTE_FIELDS = ("note_id", "pitch", "start_time", "duration", "velocity", "mute", "probability",
               "velocity_deviation", "release_velocity")

# Device sidechain input (Compressor, Gate, Auto Filter, Roar, ...)
DEVICE_ROUTING_ATTRS = [
    ("input_type", "input_routing_type", "available_input_routing_types"),
    ("input_channel", "input_routing_channel", "available_input_routing_channels"),
]
DEVICE_TYPES = {0: "undefined", 1: "instrument", 2: "audio_effect", 4: "midi_effect"}
WARP_MODES = {0: "Beats", 1: "Tones", 2: "Texture", 3: "Re-Pitch", 4: "Complex", 5: "REX", 6: "Complex Pro"}
# Parameters get_signal_path reports as level-setting (Utility Output - called Gain before Live 12 -, Drive, Dry/Wet...)
GAIN_PARAM = re.compile(r"gain|volume|output|drive|dry/wet|^mix$|level|makeup|threshold", re.I)


# (direction, part) -> (Track attribute, Track attribute listing the choices)
ROUTING_ATTRS = [
    ("input_type", "input_routing_type", "available_input_routing_types"),
    ("input_channel", "input_routing_channel", "available_input_routing_channels"),
    ("output_type", "output_routing_type", "available_output_routing_types"),
    ("output_channel", "output_routing_channel", "available_output_routing_channels"),
]

# Track.current_monitoring_state values
MONITORING_STATES = ("in", "auto", "off")
# DeviceParameter.automation_state values
AUTOMATION_STATES = ("none", "playing", "overridden")
# Meter sampling limits for get_track_meters
MAX_METER_DURATION_MS = 10000
MIN_METER_INTERVAL_MS = 20
SCRIPT_CAPABILITIES += [c for c in EXTENDED_COMMANDS if c not in SCRIPT_CAPABILITIES]

TRACK_TYPES = ("track", "return", "master")

def create_instance(c_instance):
    """Create and return the AbletonMCP script instance"""
    return AbletonMCP(c_instance)

class AbletonMCP(ControlSurface):
    """AbletonMCP Remote Script for Ableton Live"""
    
    def __init__(self, c_instance):
        """Initialize the control surface"""
        ControlSurface.__init__(self, c_instance)
        self.log_message(
            "AbletonMCP Remote Script initializing... (script v%s)"
            % SCRIPT_VERSION
        )
        
        # Socket server for communication
        self.server = None
        self.client_threads = []
        self.server_thread = None
        self.running = False
        
        # Cache the song reference for easier access
        self._song = self.song()

        # Passive human-UI event queue (drained by MCP → Supabase)
        self._passive_events = []
        self._passive_lock = threading.Lock()
        self._passive_max = 500
        self._passive_track_count = None
        self._passive_track_bindings = []  # (track, [(add_name, callback), ...]) for cleanup
        self._song_passive_callbacks = []
        
        # Start the socket server
        self.start_server()

        # Register LOM listeners for passive capture (after song is ready)
        try:
            self._setup_passive_listeners()
        except Exception as e:
            self.log_message("Passive listener setup failed: " + str(e))
            self.log_message(traceback.format_exc())
        
        self.log_message("AbletonMCP initialized")
        
        # Show a message in Ableton
        self.show_message("AbletonMCP: Listening for commands on port " + str(DEFAULT_PORT))
    
    def disconnect(self):
        """Called when Ableton closes or the control surface is removed"""
        self.log_message("AbletonMCP disconnecting...")
        self.running = False

        try:
            self._teardown_passive_listeners()
        except Exception as e:
            self.log_message("Passive listener teardown error: " + str(e))
        
        # Stop the server
        if self.server:
            try:
                self.server.close()
            except:
                pass
        
        # Wait for the server thread to exit
        if self.server_thread and self.server_thread.is_alive():
            self.server_thread.join(1.0)
            
        # Clean up any client threads
        for client_thread in self.client_threads[:]:
            if client_thread.is_alive():
                # We don't join them as they might be stuck
                self.log_message("Client thread still alive during disconnect")
        
        ControlSurface.disconnect(self)
        self.log_message("AbletonMCP disconnected")
    
    def start_server(self):
        """Start the socket server in a separate thread"""
        try:
            self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server.bind((HOST, DEFAULT_PORT))
            self.server.listen(5)  # Allow up to 5 pending connections
            
            self.running = True
            self.server_thread = threading.Thread(target=self._server_thread)
            self.server_thread.daemon = True
            self.server_thread.start()
            
            self.log_message("Server started on port " + str(DEFAULT_PORT))
        except Exception as e:
            self.log_message("Error starting server: " + str(e))
            self.show_message("AbletonMCP: Error starting server - " + str(e))
    
    def _server_thread(self):
        """Server thread implementation - handles client connections"""
        try:
            self.log_message("Server thread started")
            # Set a timeout to allow regular checking of running flag
            self.server.settimeout(1.0)
            
            while self.running:
                try:
                    # Accept connections with timeout
                    client, address = self.server.accept()
                    self.log_message("Connection accepted from " + str(address))
                    self.show_message("AbletonMCP: Client connected")
                    
                    # Handle client in a separate thread
                    client_thread = threading.Thread(
                        target=self._handle_client,
                        args=(client,)
                    )
                    client_thread.daemon = True
                    client_thread.start()
                    
                    # Keep track of client threads
                    self.client_threads.append(client_thread)
                    
                    # Clean up finished client threads
                    self.client_threads = [t for t in self.client_threads if t.is_alive()]
                    
                except socket.timeout:
                    # No connection yet, just continue
                    continue
                except Exception as e:
                    if self.running:  # Only log if still running
                        self.log_message("Server accept error: " + str(e))
                    time.sleep(0.5)
            
            self.log_message("Server thread stopped")
        except Exception as e:
            self.log_message("Server thread error: " + str(e))
    
    def _handle_client(self, client):
        """Handle communication with a connected client"""
        self.log_message("Client handler started")
        client.settimeout(None)  # No timeout for client socket
        # Accumulate raw bytes, never per-chunk text. A multi-byte UTF-8
        # character (an accented clip name, an emoji) can straddle two recv()
        # boundaries; decoding each chunk on its own raises there, and the old
        # code answered that with an error frame pushed into a stream the
        # client was still reading a real response from — desynchronising the
        # connection for good.
        buffer = b''

        try:
            while self.running:
                try:
                    # Receive data
                    data = client.recv(8192)

                    if not data:
                        # Client disconnected
                        self.log_message("Client disconnected")
                        break

                    buffer += data

                    if len(buffer) > MAX_REQUEST_BYTES:
                        buffer = b''
                        raise ValueError(
                            "Request exceeded %d bytes without a complete JSON command"
                            % MAX_REQUEST_BYTES)

                    try:
                        # Only a fully received command decodes and parses.
                        # Either error means "not all here yet", so wait.
                        command = json.loads(buffer.decode('utf-8'))
                    except (ValueError, UnicodeDecodeError):
                        continue

                    buffer = b''  # Clear buffer after successful parse

                    self.log_message("Received command: " + str(command.get("type", "unknown")))

                    # Process the command and get response
                    response = self._process_command(command)

                    # Send the response with explicit encoding
                    client.sendall(json.dumps(response).encode('utf-8'))

                except Exception as e:
                    self.log_message("Error handling client data: " + str(e))
                    self.log_message(traceback.format_exc())

                    # Every error that reaches here leaves the request/response
                    # stream in an unknown state, so report it and close rather
                    # than carry on out of step with the client.
                    error_response = {
                        "status": "error",
                        "message": str(e)
                    }
                    try:
                        client.sendall(json.dumps(error_response).encode('utf-8'))
                    except Exception:
                        pass
                    break
        except Exception as e:
            self.log_message("Error in client handler: " + str(e))
        finally:
            try:
                client.close()
            except:
                pass
            self.log_message("Client handler stopped")
    
    def _process_command(self, command):
        """Process a command from the client and return a response"""
        command_type = command.get("type", "")
        params = command.get("params", {})
        
        # Initialize response
        response = {
            "status": "success",
            "result": {}
        }
        
        try:
            if command_type in EXTENDED_COMMANDS:
                response["result"] = self._run_extended(command_type, params)
                return response
            # Route the command to the appropriate handler
            if command_type == "get_script_info":
                response["result"] = self._get_script_info()
            elif command_type == "get_session_info":
                response["result"] = self._get_session_info()
            elif command_type == "get_track_info":
                track_index = params.get("track_index", 0)
                response["result"] = self._get_track_info(track_index)
            # Commands that modify Live's state should be scheduled on the main thread
            elif command_type in ["create_midi_track", "create_audio_track", "set_track_name",
                                 "create_clip", "create_audio_clip", "add_notes_to_clip", "set_clip_name",
                                 "set_arrangement_clip_name",
                                 "delete_clip",
                                 "clear_notes_from_clip",
                                 "set_tempo", "fire_clip", "stop_clip",
                                 "start_playback", "stop_playback",
                                 "load_browser_item", "load_instrument_or_effect",
                                 # Arrangement view – must run on the main thread
                                 "switch_to_arrangement_view", "set_current_song_time",
                                 "duplicate_session_clip_to_arrangement",
                                 "map_rack_magnitude", "inspect_rack",
                                 "create_locator"]:
                # Use a thread-safe approach with a response queue
                response_queue = queue.Queue()
                
                # Define a function to execute on the main thread
                def main_thread_task():
                    try:
                        result = None
                        if command_type == "create_midi_track":
                            index = params.get("index", -1)
                            result = self._create_midi_track(index)
                        elif command_type == "create_audio_track":
                            index = params.get("index", -1)
                            result = self._create_audio_track(index)
                        elif command_type == "set_track_name":
                            track_index = params.get("track_index", 0)
                            name = params.get("name", "")
                            result = self._set_track_name(track_index, name)
                        elif command_type == "create_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            length = params.get("length", 4.0)
                            result = self._create_clip(track_index, clip_index, length)
                        elif command_type == "create_audio_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            path = params.get("path", "")
                            result = self._create_audio_clip(track_index, clip_index, path)
                        elif command_type == "add_notes_to_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            notes = params.get("notes", [])
                            result = self._add_notes_to_clip(track_index, clip_index, notes)
                        elif command_type == "clear_notes_from_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._clear_notes_from_clip(track_index, clip_index)
                        elif command_type == "set_clip_name":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            name = params.get("name", "")
                            result = self._set_clip_name(track_index, clip_index, name)
                        elif command_type == "set_arrangement_clip_name":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            name = params.get("name", "")
                            result = self._set_arrangement_clip_name(track_index, clip_index, name)
                        elif command_type == "set_tempo":
                            tempo = params.get("tempo", 120.0)
                            result = self._set_tempo(tempo)
                        elif command_type == "fire_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._fire_clip(track_index, clip_index)
                        elif command_type == "stop_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._stop_clip(track_index, clip_index)
                        elif command_type == "delete_clip":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            result = self._delete_clip(track_index, clip_index)
                        elif command_type == "start_playback":
                            result = self._start_playback()
                        elif command_type == "stop_playback":
                            result = self._stop_playback()
                        elif command_type == "load_instrument_or_effect":
                            track_index = params.get("track_index", 0)
                            uri = params.get("uri", "")
                            result = self._load_instrument_or_effect(track_index, uri)
                        elif command_type == "load_browser_item":
                            track_index = params.get("track_index", 0)
                            item_uri = params.get("item_uri", "")
                            result = self._load_browser_item(track_index, item_uri)
                        # ── Arrangement view commands ──────────────────────────────
                        elif command_type == "switch_to_arrangement_view":
                            result = self._switch_to_arrangement_view()
                        elif command_type == "set_current_song_time":
                            time_val = params.get("time", 0.0)
                            result = self._set_current_song_time(time_val)
                        elif command_type == "duplicate_session_clip_to_arrangement":
                            track_index = params.get("track_index", 0)
                            clip_index = params.get("clip_index", 0)
                            destination_time = params.get("destination_time", 0.0)
                            result = self._duplicate_session_clip_to_arrangement(
                                track_index, clip_index, destination_time)
                        elif command_type == "map_rack_magnitude":
                            track_index = params.get("track_index", 0)
                            device_index = params.get("device_index", 0)
                            macro_name = params.get("macro_name", "Magnitude")
                            result = self._map_rack_magnitude(
                                track_index, device_index, macro_name)
                        elif command_type == "inspect_rack":
                            track_index = params.get("track_index", 0)
                            device_index = params.get("device_index", 0)
                            result = self._inspect_rack(track_index, device_index)
                        elif command_type == "create_locator":
                            name = params.get("name", "")
                            time_val = params.get("time", 0.0)
                            result = self._create_locator(name, time_val)

                        # Put the result in the queue
                        response_queue.put({"status": "success", "result": result})
                    except Exception as e:
                        self.log_message("Error in main thread task: " + str(e))
                        self.log_message(traceback.format_exc())
                        response_queue.put({"status": "error", "message": str(e)})
                
                # Schedule the task to run on the main thread
                try:
                    self.schedule_message(0, main_thread_task)
                except AssertionError:
                    # If we're already on the main thread, execute directly
                    main_thread_task()
                
                # create_audio_clip decodes/imports the file on the main
                # thread and needs more than the default headroom.
                long_running_commands = {"create_audio_clip": 60.0}
                queue_timeout = long_running_commands.get(command_type, 10.0)
                try:
                    task_response = response_queue.get(timeout=queue_timeout)
                    if task_response.get("status") == "error":
                        response["status"] = "error"
                        response["message"] = task_response.get("message", "Unknown error")
                    else:
                        response["result"] = task_response.get("result", {})
                except queue.Empty:
                    response["status"] = "error"
                    response["message"] = "Timeout waiting for operation to complete"
            elif command_type == "get_browser_item":
                uri = params.get("uri", None)
                path = params.get("path", None)
                response["result"] = self._get_browser_item(uri, path)
            elif command_type == "get_browser_categories":
                category_type = params.get("category_type", "all")
                response["result"] = self._get_browser_categories(category_type)
            elif command_type == "get_browser_items":
                path = params.get("path", "")
                item_type = params.get("item_type", "all")
                response["result"] = self._get_browser_items(path, item_type)
            # Add the new browser commands
            elif command_type == "get_browser_tree":
                category_type = params.get("category_type", "all")
                response["result"] = self.get_browser_tree(category_type)
            elif command_type == "get_browser_items_at_path":
                path = params.get("path", "")
                response["result"] = self.get_browser_items_at_path(path)
            # Read-only arrangement command – no main-thread scheduling required
            elif command_type == "get_arrangement_clips":
                track_index = params.get("track_index", 0)
                response["result"] = self._get_arrangement_clips(track_index)
            # Dataset / state-snapshot reads
            elif command_type == "get_clip_notes":
                track_index = params.get("track_index", 0)
                clip_index = params.get("clip_index", 0)
                response["result"] = self._get_clip_notes(track_index, clip_index)
            elif command_type == "get_device_parameters":
                track_index = params.get("track_index", 0)
                device_index = params.get("device_index", 0)
                response["result"] = self._get_device_parameters(track_index, device_index)
            elif command_type == "get_session_snapshot":
                include_notes = params.get("include_notes", True)
                include_params = params.get("include_params", True)
                response["result"] = self._get_session_snapshot(
                    include_notes=include_notes,
                    include_params=include_params,
                )
            elif command_type == "drain_passive_events":
                response["result"] = self._drain_passive_events()
            elif command_type == "set_device_parameter":
                response_queue = queue.Queue()

                def main_thread_task():
                    try:
                        result = self._set_device_parameter(
                            params.get("track_index", 0),
                            params.get("device_index", 0),
                            params.get("parameter_index", 0),
                            params.get("value", 0.0),
                        )
                        response_queue.put({"status": "success", "result": result})
                    except Exception as e:
                        self.log_message("Error in main thread task: " + str(e))
                        self.log_message(traceback.format_exc())
                        response_queue.put({"status": "error", "message": str(e)})

                try:
                    self.schedule_message(0, main_thread_task)
                except AssertionError:
                    main_thread_task()

                try:
                    task_response = response_queue.get(timeout=10.0)
                    if task_response.get("status") == "error":
                        response["status"] = "error"
                        response["message"] = task_response.get("message", "Unknown error")
                    else:
                        response["result"] = task_response.get("result", {})
                except queue.Empty:
                    response["status"] = "error"
                    response["message"] = "Timeout waiting for operation to complete"
            else:
                response["status"] = "error"
                response["message"] = "Unknown command: " + command_type
        except Exception as e:
            self.log_message("Error processing command: " + str(e))
            self.log_message(traceback.format_exc())
            response["status"] = "error"
            response["message"] = str(e)
        
        return response
    
    # Command implementations

    def _get_script_info(self):
        """Handshake payload for MCP server version / capability checks."""
        return {
            "name": "AbletonMCP",
            "script_version": SCRIPT_VERSION,
            "protocol_version": PROTOCOL_VERSION,
            "port": DEFAULT_PORT,
            "capabilities": list(SCRIPT_CAPABILITIES),
            "snapshot_schema": "ableton_mcp_snapshot_v2",
            "passive_listeners": True,
        }
    
    def _safe_song_property(self, attr, cast, default):
        """Read self._song.<attr> with cast, returning default on common failures.
        Catches only narrow exceptions so genuine bugs still surface."""
        try:
            return cast(getattr(self._song, attr))
        except (AttributeError, TypeError, ValueError):
            return default

    def _get_session_info(self):
        """Get information about the current session"""
        try:
            result = {
                "tempo": self._song.tempo,
                "signature_numerator": self._song.signature_numerator,
                "signature_denominator": self._song.signature_denominator,
                "track_count": len(self._song.tracks),
                "return_track_count": len(self._song.return_tracks),
                "master_track": {
                    "name": "Master",
                    "volume": self._song.master_track.mixer_device.volume.value,
                    "panning": self._song.master_track.mixer_device.panning.value
                },
                # Read via _safe_song_property so an attribute missing on a
                # given Live version falls back to its default.
                "is_playing":        self._safe_song_property("is_playing",        bool,  False),
                "current_song_time": self._safe_song_property("current_song_time", float, 0.0),
                "song_length":       self._safe_song_property("song_length",       float, 0.0),
                "loop":              self._safe_song_property("loop",              bool,  False),
                "loop_start":        self._safe_song_property("loop_start",        float, 0.0),
                "loop_length":       self._safe_song_property("loop_length",       float, 0.0),
            }
            return result
        except Exception as e:
            self.log_message("Error getting session info: " + str(e))
            raise
    
    def _get_track_info(self, track_index):
        """Get information about a track"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            # Get clip slots
            clip_slots = []
            for slot_index, slot in enumerate(track.clip_slots):
                clip_info = None
                if slot.has_clip:
                    clip = slot.clip
                    clip_info = {
                        "name": clip.name,
                        "length": clip.length,
                        "is_playing": clip.is_playing,
                        "is_recording": clip.is_recording
                    }
                
                clip_slots.append({
                    "index": slot_index,
                    "has_clip": slot.has_clip,
                    "clip": clip_info
                })
            
            # Get devices
            devices = []
            for device_index, device in enumerate(track.devices):
                devices.append({
                    "index": device_index,
                    "name": device.name,
                    "class_name": device.class_name,
                    "type": self._get_device_type(device)
                })
            
            result = {
                "index": track_index,
                "name": track.name,
                "is_audio_track": track.has_audio_input,
                "is_midi_track": track.has_midi_input,
                "mute": track.mute,
                "solo": track.solo,
                "arm": self._safe_arm(track),
                "volume": track.mixer_device.volume.value,
                "panning": track.mixer_device.panning.value,
                "clip_slots": clip_slots,
                "devices": devices
            }
            return result
        except Exception as e:
            self.log_message("Error getting track info: " + str(e))
            raise
    
    def _safe_arm(self, track):
        """Read track.arm, returning False for tracks that have no arm state.

        Live raises RuntimeError("Master and Return Tracks have no 'Arm'
        state!") for group tracks as well as return and main tracks. A
        `getattr(track, "arm", False)` does not guard this: the attribute
        exists, so getattr's default never applies -- reading it is what
        throws, and the error is a RuntimeError rather than an AttributeError.

        Check can_be_armed first so the common path does not rely on raising,
        and keep a narrow catch for Live versions that do not expose that
        property on every track type.
        """
        try:
            if not getattr(track, "can_be_armed", False):
                return False
            return bool(track.arm)
        except (AttributeError, RuntimeError):
            return False

    def _create_midi_track(self, index):
        """Create a new MIDI track at the specified index"""
        try:
            # Create the track
            self._song.create_midi_track(index)
            
            # Get the new track
            new_track_index = len(self._song.tracks) - 1 if index == -1 else index
            new_track = self._song.tracks[new_track_index]
            
            result = {
                "index": new_track_index,
                "name": new_track.name
            }
            return result
        except Exception as e:
            self.log_message("Error creating MIDI track: " + str(e))
            raise

    def _create_audio_track(self, index):
        """Create a new audio track at the specified index"""
        try:
            # Create the track
            self._song.create_audio_track(index)

            # Get the new track
            new_track_index = len(self._song.tracks) - 1 if index == -1 else index
            new_track = self._song.tracks[new_track_index]

            result = {
                "index": new_track_index,
                "name": new_track.name
            }
            return result
        except Exception as e:
            self.log_message("Error creating audio track: " + str(e))
            raise


    def _set_track_name(self, track_index, name):
        """Set the name of a track"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            # Set the name
            track = self._song.tracks[track_index]
            track.name = name
            
            result = {
                "name": track.name
            }
            return result
        except Exception as e:
            self.log_message("Error setting track name: " + str(e))
            raise
    
    def _create_clip(self, track_index, clip_index, length):
        """Create a new MIDI clip in the specified track and clip slot"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            # Check if the clip slot already has a clip
            if clip_slot.has_clip:
                raise Exception("Clip slot already has a clip")
            
            # Create the clip
            clip_slot.create_clip(length)
            
            result = {
                "name": clip_slot.clip.name,
                "length": clip_slot.clip.length
            }
            return result
        except Exception as e:
            self.log_message("Error creating clip: " + str(e))
            raise

    def _create_audio_clip(self, track_index, clip_index, path):
        """Create an audio clip in the specified audio track clip slot by importing a file.

        Requires Ableton Live 12.0.5 or newer (the underlying
        ClipSlot.create_audio_clip Live API was introduced in 12.0.5 — it is
        not available in earlier 12.0.x releases).
        """
        try:
            if not path:
                raise ValueError("Audio file path is required")

            if not os.path.isabs(path):
                raise ValueError("Audio file path must be absolute (got: %s)" % path)

            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if getattr(track, "has_midi_input", False) or not getattr(track, "has_audio_input", True):
                raise ValueError("Track %d is not an audio track" % track_index)

            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")

            clip_slot = track.clip_slots[clip_index]

            if clip_slot.has_clip:
                raise Exception("Clip slot already has a clip")

            if not hasattr(clip_slot, "create_audio_clip"):
                raise Exception(
                    "ClipSlot.create_audio_clip is unavailable in this Ableton Live "
                    "version. Requires Live 12.0.5 or newer."
                )

            clip_slot.create_audio_clip(path)

            result = {
                "name": clip_slot.clip.name,
                "length": clip_slot.clip.length,
                "is_audio_clip": clip_slot.clip.is_audio_clip
            }
            return result
        except Exception as e:
            self.log_message("Error creating audio clip: " + str(e))
            raise

    def _add_notes_to_clip(self, track_index, clip_index, notes):
        """Add MIDI notes to a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            
            clip = clip_slot.clip
            
            # Convert note data to Live's format
            live_notes = []
            for note in notes:
                pitch = note.get("pitch", 60)
                start_time = note.get("start_time", 0.0)
                duration = note.get("duration", 0.25)
                velocity = note.get("velocity", 100)
                mute = note.get("mute", False)
                
                live_notes.append((pitch, start_time, duration, velocity, mute))
            
            # Add the notes
            clip.set_notes(tuple(live_notes))
            
            result = {
                "note_count": len(notes)
            }
            return result
        except Exception as e:
            self.log_message("Error adding notes to clip: " + str(e))
            raise
    
    def _set_clip_name(self, track_index, clip_index, name):
        """Set the name of a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            
            clip = clip_slot.clip
            clip.name = name
            
            result = {
                "name": clip.name
            }
            return result
        except Exception as e:
            self.log_message("Error setting clip name: " + str(e))
            raise

    def _set_arrangement_clip_name(self, track_index, clip_index, name):
        """Set the name of a clip placed in the Arrangement timeline.

        clip_index indexes into track.arrangement_clips, in the same order
        as returned by _get_arrangement_clips (i.e. ordered by start_time).
        """
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]
            arrangement_clips = list(track.arrangement_clips)

            if clip_index < 0 or clip_index >= len(arrangement_clips):
                raise IndexError("Clip index out of range")

            clip = arrangement_clips[clip_index]
            clip.name = name

            result = {
                "name": clip.name
            }
            return result
        except Exception as e:
            self.log_message("Error setting arrangement clip name: " + str(e))
            raise

    def _set_tempo(self, tempo):
        """Set the tempo of the session"""
        try:
            self._song.tempo = tempo
            
            result = {
                "tempo": self._song.tempo
            }
            return result
        except Exception as e:
            self.log_message("Error setting tempo: " + str(e))
            raise
    
    def _fire_clip(self, track_index, clip_index):
        """Fire a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            if not clip_slot.has_clip:
                raise Exception("No clip in slot")
            
            clip_slot.fire()
            
            result = {
                "fired": True
            }
            return result
        except Exception as e:
            self.log_message("Error firing clip: " + str(e))
            raise
    
    def _stop_clip(self, track_index, clip_index):
        """Stop a clip"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            
            clip_slot = track.clip_slots[clip_index]
            
            clip_slot.stop()
            
            result = {
                "stopped": True
            }
            return result
        except Exception as e:
            self.log_message("Error stopping clip: " + str(e))
            raise

    def _delete_clip(self, track_index, clip_index):
        """Delete the clip in the given clip slot, freeing the slot for reuse."""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")

            clip_slot = track.clip_slots[clip_index]

            if not clip_slot.has_clip:
                return {"deleted": False, "reason": "Clip slot was already empty"}

            clip_slot.delete_clip()

            return {"deleted": True}
        except Exception as e:
            self.log_message("Error deleting clip: " + str(e))
            raise


    def _start_playback(self):
        """Start playing the session"""
        try:
            self._song.start_playing()
            
            result = {
                "playing": self._song.is_playing
            }
            return result
        except Exception as e:
            self.log_message("Error starting playback: " + str(e))
            raise
    
    def _stop_playback(self):
        """Stop playing the session"""
        try:
            self._song.stop_playing()
            
            result = {
                "playing": self._song.is_playing
            }
            return result
        except Exception as e:
            self.log_message("Error stopping playback: " + str(e))
            raise
    
    # ── Arrangement view implementations ──────────────────────────────────────

    def _switch_to_arrangement_view(self):
        """Switch Ableton's main window to the Arrangement view"""
        try:
            self.application().view.show_view("Arranger")
            return {"view": "Arranger"}
        except Exception as e:
            self.log_message("Error switching to arrangement view: " + str(e))
            raise

    def _set_current_song_time(self, time_val):
        """Move the arrangement playhead to a position in beats"""
        try:
            self._song.current_song_time = float(time_val)
            return {"current_song_time": self._song.current_song_time}
        except Exception as e:
            self.log_message("Error setting current song time: " + str(e))
            raise

    def _get_arrangement_clips(self, track_index):
        """Return all clips placed in the Arrangement timeline for a track.

        Each clip dict contains:
          name, start_time, end_time, length, color,
          is_midi_clip, is_audio_clip, is_playing
        """
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]
            clips = []

            # track.arrangement_clips is available in Live 11 / 12
            for clip in track.arrangement_clips:
                clips.append({
                    "name": clip.name,
                    "start_time": clip.start_time,
                    "end_time": clip.end_time,
                    "length": clip.length,
                    "color": clip.color,
                    "is_midi_clip": clip.is_midi_clip,
                    "is_audio_clip": clip.is_audio_clip,
                    "is_playing": clip.is_playing
                })

            return {
                "track_index": track_index,
                "track_name": track.name,
                "clip_count": len(clips),
                "clips": clips
            }
        except Exception as e:
            self.log_message("Error getting arrangement clips: " + str(e))
            raise

    def _clear_notes_from_clip(self, track_index, clip_index):
        """Remove all MIDI notes from a Session clip.

        Pairs with _add_notes_to_clip to make a real replace (clear, then add),
        which the write-only API otherwise can't do. Counts notes first so the
        result can report how many were removed.
        """
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")

            clip_slot = track.clip_slots[clip_index]

            if not clip_slot.has_clip:
                raise Exception("No clip in slot")

            clip = clip_slot.clip

            if not clip.is_midi_clip:
                raise Exception("Clip is not a MIDI clip; no notes to clear")

            length = clip.length

            # Count existing notes for the report (best-effort; never fatal).
            cleared = 0
            try:
                getter = getattr(clip, "get_notes_extended", None)
                if getter is not None:
                    cleared = len(list(getter(0, 128, 0.0, length)))
                else:
                    cleared = len(list(clip.get_notes(0.0, 0, length, 128)))
            except Exception:
                cleared = 0

            # Remove every note across the full pitch/time range. Prefer the
            # modern API (Live 11+); fall back to the legacy signature. Argument
            # order mirrors the get/remove _extended family:
            #   remove_notes_extended(from_pitch, pitch_span, from_time, time_span)
            # vs the legacy remove_notes(from_time, from_pitch, time_span, pitch_span).
            remover = getattr(clip, "remove_notes_extended", None)
            if remover is not None:
                remover(0, 128, 0.0, length)
            else:
                clip.remove_notes(0.0, 0, length, 128)

            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "clip_name": clip.name,
                "cleared_count": cleared,
            }
        except Exception as e:
            self.log_message("Error clearing notes from clip: " + str(e))
            raise

    def _duplicate_session_clip_to_arrangement(self, track_index, clip_index, destination_time):
        """Copy a Session-view clip into the Arrangement timeline.

        Uses the real Live API:
          track.duplicate_clip_to_arrangement(clip, destination_time)

        Available in Live 11 / 12.  destination_time is in beats from the
        start of the arrangement.
        """
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")

            track = self._song.tracks[track_index]

            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip slot index out of range")

            clip_slot = track.clip_slots[clip_index]

            if not clip_slot.has_clip:
                raise Exception(
                    "No clip in slot " + str(clip_index) +
                    " on track " + str(track_index)
                )

            clip = clip_slot.clip

            # Duplicate to arrangement at the requested beat position
            track.duplicate_clip_to_arrangement(clip, float(destination_time))

            return {
                "success": True,
                "track_index": track_index,
                "track_name": track.name,
                "clip_name": clip.name,
                "destination_time": destination_time
            }
        except Exception as e:
            self.log_message("Error duplicating clip to arrangement: " + str(e))
            raise

    def _create_locator(self, name, time_val):
        """Create (or rename) a named locator at the given beat position.

        Uses Live's Song.set_or_delete_cue(), which toggles a cue at the
        current_song_time. We temporarily move the playhead, toggle, then
        restore. If a cue already exists at that time we just rename it
        instead of toggling (which would delete it).
        """
        try:
            song = self._song
            target_time = float(time_val)
            tolerance = 1e-3

            # See if a cue already exists at (or near) the target time
            existing = None
            for cue in song.cue_points:
                if abs(cue.time - target_time) < tolerance:
                    existing = cue
                    break

            original_time = song.current_song_time

            if existing is None:
                # Move playhead, toggle to create, then locate the new cue
                song.current_song_time = target_time
                song.set_or_delete_cue()
                for cue in song.cue_points:
                    if abs(cue.time - target_time) < tolerance:
                        existing = cue
                        break
                # Restore playhead
                try:
                    song.current_song_time = original_time
                except Exception:
                    pass

            if existing is None:
                raise Exception("Failed to create cue at time " + str(target_time))

            if name:
                try:
                    existing.name = str(name)
                except Exception as e:
                    self.log_message("Could not rename locator: " + str(e))

            return {
                "success": True,
                "time": existing.time,
                "name": existing.name,
            }
        except Exception as e:
            self.log_message("Error creating locator: " + str(e))
            raise

    # ── Browser implementations ───────────────────────────────────────────────

    def _get_browser_item(self, uri, path):
        """Get a browser item by URI or path"""
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")
                
            result = {
                "uri": uri,
                "path": path,
                "found": False
            }
            
            # Try to find by URI first if provided
            if uri:
                item = self._find_browser_item_by_uri(app.browser, uri)
                if item:
                    result["found"] = True
                    result["item"] = {
                        "name": item.name,
                        "is_folder": item.is_folder,
                        "is_device": item.is_device,
                        "is_loadable": item.is_loadable,
                        "uri": item.uri
                    }
                    return result
            
            # If URI not provided or not found, try by path
            if path:
                # Parse the path and navigate to the specified item
                path_parts = path.split("/")
                
                # Determine the root based on the first part
                current_item = None
                if path_parts[0].lower() == "instruments":
                    current_item = app.browser.instruments
                elif path_parts[0].lower() == "sounds":
                    current_item = app.browser.sounds
                elif path_parts[0].lower() == "drums":
                    current_item = app.browser.drums
                elif path_parts[0].lower() == "audio_effects":
                    current_item = app.browser.audio_effects
                elif path_parts[0].lower() == "midi_effects":
                    current_item = app.browser.midi_effects
                else:
                    # Default to instruments if not specified
                    current_item = app.browser.instruments
                    # Don't skip the first part in this case
                    path_parts = ["instruments"] + path_parts
                
                # Navigate through the path
                for i in range(1, len(path_parts)):
                    part = path_parts[i]
                    if not part:  # Skip empty parts
                        continue
                    
                    found = False
                    for child in current_item.children:
                        if child.name.lower() == part.lower():
                            current_item = child
                            found = True
                            break
                    
                    if not found:
                        result["error"] = "Path part '{0}' not found".format(part)
                        return result
                
                # Found the item
                result["found"] = True
                result["item"] = {
                    "name": current_item.name,
                    "is_folder": current_item.is_folder,
                    "is_device": current_item.is_device,
                    "is_loadable": current_item.is_loadable,
                    "uri": current_item.uri
                }
            
            return result
        except Exception as e:
            self.log_message("Error getting browser item: " + str(e))
            self.log_message(traceback.format_exc())
            raise   
    
    
    
    def _load_instrument_or_effect(self, track_index, uri):
        """Load an instrument or effect onto a track by its browser URI.

        The command dispatcher above calls this method, but it was never
        defined — and "load_instrument_or_effect" was missing from the list of
        main-thread commands as well, so the command fell through to the final
        "Unknown command" branch. Loading a device is exactly what
        _load_browser_item does, so delegate to it; the only difference is the
        parameter name the MCP server uses ("uri" vs "item_uri").
        """
        return self._load_browser_item(track_index, uri)

    def _load_browser_item(self, track_index, item_uri):
        """Load a browser item onto a track by its URI"""
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            
            track = self._song.tracks[track_index]
            
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            
            # Find the browser item by URI
            item = self._find_browser_item_by_uri(app.browser, item_uri)
            
            if not item:
                raise ValueError("Browser item with URI '{0}' not found".format(item_uri))
            
            # Select the track
            self._song.view.selected_track = track
            
            # Load the item
            app.browser.load_item(item)
            
            result = {
                "loaded": True,
                "item_name": item.name,
                "track_name": track.name,
                "uri": item_uri
            }
            return result
        except Exception as e:
            self.log_message("Error loading browser item: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
    
    # Substring markers that point a URI at a likely root. Unmatched URIs fall
    # back to the default search order.
    _URI_ROOT_HINTS = (
        ('plugins',       ('vst:', 'vst3:', 'au:', 'query:plugins', 'plugin#')),
        ('max_for_live',  ('max for live', 'maxforlive', 'm4l', 'query:max')),
        ('user_library',  ('user library', 'userlibrary', 'query:user library', 'query:user-library')),
        ('packs',         ('query:packs', '/packs/')),
        ('samples',       ('query:samples', 'sample:', '/samples/')),
        ('drums',         ('query:drums', '/drums/')),
        ('instruments',   ('query:instruments', '/instruments/')),
        ('sounds',        ('query:sounds', '/sounds/')),
        ('audio_effects', ('query:audio effects', 'audioeffects', '/audio_effects/')),
        ('midi_effects',  ('query:midi effects', 'midieffects', '/midi_effects/')),
    )

    def _order_roots_by_uri(self, roots, uri):
        """Reorder ``roots`` so the URI's likely root is walked first."""
        if not isinstance(uri, (bytes, str)) or not uri:
            return roots
        lowered = uri.lower()
        for attr, markers in self._URI_ROOT_HINTS:
            if any(m in lowered for m in markers):
                head = [(a, r) for (a, r) in roots if a == attr]
                tail = [(a, r) for (a, r) in roots if a != attr]
                return head + tail
        return roots

    def _find_browser_item_by_uri(self, browser_or_item, uri, max_depth=10, current_depth=0):
        """Find a browser item by its URI.

        Top-level lookups are memoised on ``self._uri_cache`` so repeated
        loads of the same URI don't re-walk the entire browser tree.
        """
        if current_depth == 0:
            cache = getattr(self, '_uri_cache', None)
            if cache is None:
                self._uri_cache = cache = {}
            if uri in cache:
                return cache[uri]
            result = self._walk_browser_for_uri(browser_or_item, uri, max_depth, 0)
            if result is not None:
                cache[uri] = result
            return result
        return self._walk_browser_for_uri(browser_or_item, uri, max_depth, current_depth)

    def _walk_browser_for_uri(self, browser_or_item, uri, max_depth, current_depth):
        """Recursive walk used by :py:meth:`_find_browser_item_by_uri`."""
        try:
            # Check if this is the item we're looking for
            if hasattr(browser_or_item, 'uri') and browser_or_item.uri == uri:
                return browser_or_item

            # Stop recursion if we've reached max depth
            if current_depth >= max_depth:
                return None

            # Check if this is a browser with root categories
            if hasattr(browser_or_item, 'instruments'):
                roots = [
                    ('instruments', browser_or_item.instruments),
                    ('sounds', browser_or_item.sounds),
                    ('drums', browser_or_item.drums),
                    ('audio_effects', browser_or_item.audio_effects),
                    ('midi_effects', browser_or_item.midi_effects),
                ]
                for extra_attr in ('plugins', 'max_for_live', 'user_library', 'packs', 'samples'):
                    if hasattr(browser_or_item, extra_attr):
                        try:
                            roots.append((extra_attr, getattr(browser_or_item, extra_attr)))
                        except (AttributeError, RuntimeError) as e:
                            self.log_message("Could not access browser.{0}: {1}".format(extra_attr, str(e)))

                for _attr, category in self._order_roots_by_uri(roots, uri):
                    item = self._find_browser_item_by_uri(category, uri, max_depth, current_depth + 1)
                    if item:
                        return item

                return None

            # Check if this item has children
            if hasattr(browser_or_item, 'children') and browser_or_item.children:
                for child in browser_or_item.children:
                    item = self._find_browser_item_by_uri(child, uri, max_depth, current_depth + 1)
                    if item:
                        return item

            return None
        except Exception as e:
            self.log_message("Error finding browser item by URI: {0}".format(str(e)))
            return None
    
    # Helper methods

    def _find_blend_parameter(self, device):
        """Find Dry/Wet, Mix, or Amount on a device for Magnitude mapping."""
        preferred = ("Dry/Wet", "Dry Wet", "Mix", "Amount")
        by_name = {}
        for param in device.parameters:
            try:
                by_name[param.name] = param
            except Exception:
                continue
        for name in preferred:
            if name in by_name:
                return by_name[name], name
        # Case-insensitive fallback
        lowered = dict((k.lower(), (v, k)) for k, v in by_name.items())
        for name in preferred:
            hit = lowered.get(name.lower())
            if hit:
                return hit[0], hit[1]
        return None, None

    def _inspect_rack(self, track_index, device_index=0):
        """Inspect a rack's nested devices and blend parameters."""
        if track_index < 0 or track_index >= len(self._song.tracks):
            raise IndexError("Track index out of range")
        track = self._song.tracks[track_index]
        if device_index < 0 or device_index >= len(track.devices):
            raise IndexError("Device index out of range")
        rack = track.devices[device_index]
        if not getattr(rack, "can_have_chains", False):
            raise ValueError("Device '{0}' is not a rack".format(rack.name))

        devices_info = []
        for chain_index, chain in enumerate(rack.chains):
            for nested in chain.devices:
                blend, blend_name = self._find_blend_parameter(nested)
                param_names = []
                try:
                    param_names = [p.name for p in nested.parameters]
                except Exception:
                    pass
                devices_info.append({
                    "chain_index": chain_index,
                    "name": nested.name,
                    "class_name": nested.class_name,
                    "blend_param": blend_name,
                    "parameters": param_names,
                })

        return {
            "track_index": track_index,
            "device_index": device_index,
            "rack_name": rack.name,
            "has_macro_map": hasattr(rack, "macro_map"),
            "has_rename_macro": hasattr(rack, "rename_macro"),
            "macros_mapped": list(getattr(rack, "macros_mapped", [])),
            "devices": devices_info,
        }

    def _map_rack_magnitude(self, track_index, device_index=0, macro_name="Magnitude"):
        """Rename Macro 1 and map nested Dry/Wet (or Mix/Amount) params to it."""
        if track_index < 0 or track_index >= len(self._song.tracks):
            raise IndexError("Track index out of range")
        track = self._song.tracks[track_index]
        if device_index < 0 or device_index >= len(track.devices):
            raise IndexError("Device index out of range")
        rack = track.devices[device_index]
        if not getattr(rack, "can_have_chains", False):
            raise ValueError("Device '{0}' is not a rack".format(rack.name))
        if not hasattr(rack, "macro_map"):
            raise RuntimeError(
                "RackDevice.macro_map is unavailable in this Live version")

        # Ensure at least one macro is visible
        try:
            visible = int(getattr(rack, "visible_macro_count", 1) or 1)
            while visible < 1 and hasattr(rack, "add_macro"):
                rack.add_macro()
                visible = int(rack.visible_macro_count)
        except Exception as e:
            self.log_message("Could not adjust visible macros: {0}".format(e))

        if hasattr(rack, "rename_macro"):
            rack.rename_macro(0, macro_name)
        else:
            # Fallback: Macro 1 is usually parameters[1] (0 = Device On)
            try:
                if len(rack.parameters) > 1:
                    rack.parameters[1].name = macro_name
            except Exception:
                pass

        mapped = []
        skipped = []
        for chain_index, chain in enumerate(rack.chains):
            for nested in chain.devices:
                blend, blend_name = self._find_blend_parameter(nested)
                if not blend:
                    skipped.append({
                        "device": nested.name,
                        "reason": "no Dry/Wet, Mix, or Amount parameter",
                    })
                    continue
                try:
                    rack.macro_map(0, blend)
                    mapped.append({
                        "device": nested.name,
                        "parameter": blend_name,
                        "chain_index": chain_index,
                    })
                except Exception as e:
                    skipped.append({
                        "device": nested.name,
                        "parameter": blend_name,
                        "reason": str(e),
                    })

        return {
            "rack_name": rack.name,
            "macro_name": macro_name,
            "macro_index": 0,
            "mapped": mapped,
            "skipped": skipped,
            "macros_mapped": list(getattr(rack, "macros_mapped", [])),
        }
    
    def _get_device_type(self, device):
        """Get the type of a device"""
        try:
            # Simple heuristic - in a real implementation you'd look at the device class
            if device.can_have_drum_pads:
                return "drum_machine"
            elif device.can_have_chains:
                return "rack"
            elif "instrument" in device.class_display_name.lower():
                return "instrument"
            elif "audio_effect" in device.class_name.lower():
                return "audio_effect"
            elif "midi_effect" in device.class_name.lower():
                return "midi_effect"
            else:
                return "unknown"
        except:
            return "unknown"

    # ── Passive human-UI listeners ──────────────────────────────────────────────

    def _enqueue_passive(self, event_type, detail=None, track_index=None, clip_index=None):
        """Append a coarse human-UI event (capped FIFO)."""
        evt = {
            "type": event_type,
            "ts": time.time(),
            "track_index": track_index,
            "clip_index": clip_index,
            "detail": detail if detail is not None else {},
        }
        with self._passive_lock:
            self._passive_events.append(evt)
            if len(self._passive_events) > self._passive_max:
                self._passive_events = self._passive_events[-self._passive_max:]

    def _drain_passive_events(self):
        """Return and clear the passive event queue (called by MCP poller)."""
        with self._passive_lock:
            events = list(self._passive_events)
            self._passive_events = []
        return {"events": events, "count": len(events)}

    def _safe_add_listener(self, obj, add_name, callback):
        try:
            if obj is not None and hasattr(obj, add_name):
                getattr(obj, add_name)(callback)
                return True
        except Exception as e:
            self.log_message("add listener %s failed: %s" % (add_name, str(e)))
        return False

    def _safe_remove_listener(self, obj, remove_name, callback):
        try:
            if obj is not None and hasattr(obj, remove_name):
                getattr(obj, remove_name)(callback)
        except Exception:
            pass

    def _setup_passive_listeners(self):
        """Register high-signal LOM listeners for Mode C / assisted human edits."""
        song = self._song

        def on_tempo():
            try:
                self._enqueue_passive("tempo_changed", {"tempo": float(song.tempo)})
            except Exception:
                self._enqueue_passive("tempo_changed")

        def on_sig_num():
            try:
                self._enqueue_passive(
                    "time_signature_changed",
                    {
                        "signature_numerator": int(song.signature_numerator),
                        "signature_denominator": int(song.signature_denominator),
                    },
                )
            except Exception:
                self._enqueue_passive("time_signature_changed")

        def on_sig_den():
            on_sig_num()

        def on_is_playing():
            try:
                self._enqueue_passive(
                    "playback_changed",
                    {"is_playing": bool(song.is_playing)},
                )
            except Exception:
                self._enqueue_passive("playback_changed")

        def on_tracks():
            count = len(song.tracks)
            previous = getattr(self, "_passive_track_count", None)
            self._passive_track_count = count
            detail = {"track_count": count}
            if previous is not None:
                detail["previous_count"] = previous
                detail["removed"] = count < previous
                detail["added"] = count > previous
            self._enqueue_passive("tracks_changed", detail)
            try:
                self._rebind_track_listeners()
            except Exception as e:
                self.log_message("rebind track listeners failed: " + str(e))

        self._safe_add_listener(song, "add_tempo_listener", on_tempo)
        self._safe_add_listener(song, "add_signature_numerator_listener", on_sig_num)
        self._safe_add_listener(song, "add_signature_denominator_listener", on_sig_den)
        self._safe_add_listener(song, "add_is_playing_listener", on_is_playing)
        self._safe_add_listener(song, "add_tracks_listener", on_tracks)

        self._song_passive_callbacks = [
            ("tempo_listener", on_tempo),
            ("signature_numerator_listener", on_sig_num),
            ("signature_denominator_listener", on_sig_den),
            ("is_playing_listener", on_is_playing),
            ("tracks_listener", on_tracks),
        ]

        self._rebind_track_listeners()
        self.log_message("Passive LOM listeners registered")

    def _teardown_passive_listeners(self):
        song = getattr(self, "_song", None)
        for suffix, cb in getattr(self, "_song_passive_callbacks", []):
            self._safe_remove_listener(song, "remove_" + suffix, cb)
        self._clear_track_listeners()

    def _clear_track_listeners(self):
        for track, bindings in getattr(self, "_passive_track_bindings", []):
            for add_name, callback in bindings:
                remove_name = "remove_" + add_name[len("add_"):]
                target = getattr(callback, "_passive_target", None)
                if target is not None:
                    self._safe_remove_listener(target, remove_name, callback)
                else:
                    self._safe_remove_listener(track, remove_name, callback)
        self._passive_track_bindings = []

    def _rebind_track_listeners(self):
        self._clear_track_listeners()
        song = self._song
        for track_index, track in enumerate(song.tracks):
            bindings = []

            def make_track_cb(kind, t_index):
                def _cb():
                    detail = {}
                    try:
                        t = song.tracks[t_index]
                        if kind == "name_changed":
                            detail["name"] = t.name
                        elif kind == "mute_changed":
                            detail["mute"] = bool(t.mute)
                        elif kind == "solo_changed":
                            detail["solo"] = bool(t.solo)
                        elif kind == "arm_changed":
                            detail["arm"] = self._safe_arm(t)
                        elif kind == "devices_changed":
                            detail["device_count"] = len(t.devices)
                        elif kind == "volume_changed":
                            detail["volume"] = float(t.mixer_device.volume.value)
                        elif kind == "panning_changed":
                            detail["panning"] = float(t.mixer_device.panning.value)
                    except Exception:
                        pass
                    self._enqueue_passive(kind, detail, track_index=t_index)
                return _cb

            pairs = [
                ("add_name_listener", "name_changed"),
                ("add_mute_listener", "mute_changed"),
                ("add_solo_listener", "solo_changed"),
                ("add_arm_listener", "arm_changed"),
                ("add_devices_listener", "devices_changed"),
            ]
            for add_name, kind in pairs:
                cb = make_track_cb(kind, track_index)
                if self._safe_add_listener(track, add_name, cb):
                    bindings.append((add_name, cb))

            try:
                mixer = track.mixer_device
                vol_cb = make_track_cb("volume_changed", track_index)
                vol_cb._passive_target = mixer.volume
                if self._safe_add_listener(mixer.volume, "add_value_listener", vol_cb):
                    bindings.append(("add_value_listener", vol_cb))
                pan_cb = make_track_cb("panning_changed", track_index)
                pan_cb._passive_target = mixer.panning
                if self._safe_add_listener(mixer.panning, "add_value_listener", pan_cb):
                    bindings.append(("add_value_listener", pan_cb))
            except Exception as e:
                self.log_message("mixer listeners failed on track %d: %s" % (track_index, str(e)))

            try:
                for clip_index, slot in enumerate(track.clip_slots):
                    def make_slot_cb(t_index, c_index):
                        def _cb():
                            has = False
                            try:
                                has = bool(song.tracks[t_index].clip_slots[c_index].has_clip)
                            except Exception:
                                pass
                            self._enqueue_passive(
                                "clip_slot_changed",
                                {"has_clip": has},
                                track_index=t_index,
                                clip_index=c_index,
                            )
                            try:
                                self._bind_clip_listeners(t_index, c_index)
                            except Exception:
                                pass
                        return _cb

                    slot_cb = make_slot_cb(track_index, clip_index)
                    slot_cb._passive_target = slot
                    if self._safe_add_listener(slot, "add_has_clip_listener", slot_cb):
                        bindings.append(("add_has_clip_listener", slot_cb))
                    if slot.has_clip:
                        self._bind_clip_listeners(track_index, clip_index, bindings)
            except Exception as e:
                self.log_message("clip slot listeners failed on track %d: %s" % (track_index, str(e)))

            self._passive_track_bindings.append((track, bindings))

    def _bind_clip_listeners(self, track_index, clip_index, bindings=None):
        try:
            track = self._song.tracks[track_index]
            slot = track.clip_slots[clip_index]
            if not slot.has_clip:
                return
            clip = slot.clip

            def on_name():
                name = ""
                try:
                    name = clip.name
                except Exception:
                    pass
                self._enqueue_passive(
                    "clip_name_changed",
                    {"name": name},
                    track_index=track_index,
                    clip_index=clip_index,
                )

            def on_notes():
                self._enqueue_passive(
                    "clip_notes_changed",
                    {},
                    track_index=track_index,
                    clip_index=clip_index,
                )

            def on_playing():
                playing = False
                try:
                    playing = bool(clip.is_playing)
                except Exception:
                    pass
                self._enqueue_passive(
                    "clip_playing_changed",
                    {"is_playing": playing},
                    track_index=track_index,
                    clip_index=clip_index,
                )

            for add_name, cb in [
                ("add_name_listener", on_name),
                ("add_notes_listener", on_notes),
                ("add_playing_status_listener", on_playing),
            ]:
                cb._passive_target = clip
                if self._safe_add_listener(clip, add_name, cb):
                    if bindings is not None:
                        bindings.append((add_name, cb))
        except Exception as e:
            self.log_message(
                "bind clip listeners %d/%d failed: %s"
                % (track_index, clip_index, str(e))
            )

    # ── Dataset / state snapshot helpers ──────────────────────────────────────

    def _safe_attr(self, obj, attr, cast=None, default=None):
        try:
            val = getattr(obj, attr)
            if callable(val):
                return default
            if cast is not None:
                return cast(val)
            return val
        except Exception:
            return default

    def _notes_from_clip(self, clip):
        """Extract MIDI notes from a clip (incl. MPE/expression when available)."""
        notes = []
        if not clip or not getattr(clip, "is_midi_clip", False):
            return notes

        if hasattr(clip, "get_notes_extended"):
            try:
                raw = clip.get_notes_extended(0, 128, 0.0, float(clip.length) + 1.0)
                for n in raw:
                    entry = {
                        "pitch": int(getattr(n, "pitch", 0)),
                        "start_time": float(getattr(n, "start_time", 0.0)),
                        "duration": float(getattr(n, "duration", 0.0)),
                        "velocity": float(getattr(n, "velocity", 0)),
                        "mute": bool(getattr(n, "mute", False)),
                    }
                    for opt, caster in [
                        ("probability", float),
                        ("velocity_deviation", float),
                        ("release_velocity", float),
                        ("note_id", int),
                    ]:
                        if hasattr(n, opt):
                            try:
                                entry[opt] = caster(getattr(n, opt))
                            except Exception:
                                pass
                    for opt in ("pitch_bend_range", "pressure", "timbre", "slide"):
                        if hasattr(n, opt):
                            try:
                                entry[opt] = float(getattr(n, opt))
                            except Exception:
                                pass
                    notes.append(entry)
                return notes
            except Exception as e:
                self.log_message("get_notes_extended failed, falling back: " + str(e))

        if hasattr(clip, "get_notes"):
            try:
                raw = clip.get_notes(0.0, 0, float(clip.length) + 1.0, 128)
                for n in raw:
                    notes.append({
                        "pitch": int(n[0]),
                        "start_time": float(n[1]),
                        "duration": float(n[2]),
                        "velocity": float(n[3]),
                        "mute": bool(n[4]) if len(n) > 4 else False,
                    })
            except Exception as e:
                self.log_message("get_notes failed: " + str(e))
        return notes

    def _warp_markers_from_clip(self, clip):
        markers = []
        try:
            raw = getattr(clip, "warp_markers", None)
            if not raw:
                return markers
            for m in raw:
                markers.append({
                    "beat_time": float(getattr(m, "beat_time", getattr(m, "time", 0.0))),
                    "sample_time": float(
                        getattr(m, "sample_time", getattr(m, "time", 0.0))
                    ),
                })
        except Exception as e:
            self.log_message("warp_markers read failed: " + str(e))
        return markers

    def _automated_params_for_device(self, device):
        automated = []
        try:
            for param in device.parameters:
                is_auto = False
                try:
                    if hasattr(param, "automation_state"):
                        is_auto = int(param.automation_state) != 0
                    elif hasattr(param, "is_automated"):
                        is_auto = bool(param.is_automated)
                except Exception:
                    continue
                if is_auto:
                    automated.append(param.name)
        except Exception:
            pass
        return automated

    # Racks nest, and a pathological project could nest deeply. Cap the walk so
    # a snapshot can never blow the stack or the payload size.
    _MAX_CHAIN_DEPTH = 4

    def _serialize_device(self, device, device_index, include_params=True, depth=0):
        info = {
            "index": device_index,
            "name": device.name,
            "class_name": device.class_name,
            "type": self._get_device_type(device),
        }
        automated = self._automated_params_for_device(device)
        if automated:
            info["automated_parameters"] = automated
            info["automation_enabled"] = True
        else:
            info["automation_enabled"] = False

        if include_params:
            params = []
            try:
                for p_index, param in enumerate(device.parameters):
                    try:
                        entry = {
                            "index": p_index,
                            "name": param.name,
                            "value": float(param.value),
                            "min": float(param.min),
                            "max": float(param.max),
                            "is_enabled": bool(getattr(param, "is_enabled", True)),
                            "is_quantized": bool(getattr(param, "is_quantized", False)),
                        }
                        if hasattr(param, "value_string"):
                            entry["value_string"] = str(param.value_string)
                        if hasattr(param, "automation_state"):
                            try:
                                entry["automation_state"] = int(param.automation_state)
                            except Exception:
                                pass
                        params.append(entry)
                    except Exception:
                        continue
            except Exception as e:
                self.log_message("Error reading device parameters: " + str(e))
            info["parameters"] = params

        # Devices inside a rack carry the actual sound design — a drum rack's
        # nested Operator, an instrument rack's filter. Without this walk a rack
        # contributes only its 8 macros and the timbral state is invisible.
        if getattr(device, "can_have_chains", False):
            if depth >= self._MAX_CHAIN_DEPTH:
                info["chains_truncated"] = True
            else:
                info["chains"] = self._serialize_chains(
                    device, include_params=include_params, depth=depth
                )
        return info

    def _serialize_chains(self, rack, include_params=True, depth=0):
        chains = []
        try:
            chain_lists = [("chains", getattr(rack, "chains", []))]
            returns = getattr(rack, "return_chains", None)
            if returns:
                chain_lists.append(("return_chains", returns))

            for kind, chain_list in chain_lists:
                for chain_index, chain in enumerate(chain_list):
                    entry = {
                        "index": chain_index,
                        "kind": kind,
                        "chain_name": self._safe_attr(chain, "name", str, ""),
                        "mute": bool(self._safe_attr(chain, "mute", bool, False)),
                        "solo": bool(self._safe_attr(chain, "solo", bool, False)),
                    }
                    try:
                        mixer = chain.mixer_device
                        entry["volume"] = float(mixer.volume.value)
                        entry["panning"] = float(mixer.panning.value)
                    except Exception:
                        pass

                    # Drum racks expose the pad's note, which is what ties a
                    # nested device back to the kick/snare/hat it voices.
                    note = self._safe_attr(chain, "out_note", int, None)
                    if note is not None:
                        entry["out_note"] = note

                    nested = []
                    try:
                        for d_i, dev in enumerate(chain.devices):
                            nested.append(
                                self._serialize_device(
                                    dev,
                                    d_i,
                                    include_params=include_params,
                                    depth=depth + 1,
                                )
                            )
                    except Exception as e:
                        self.log_message("Error reading chain devices: " + str(e))
                    entry["devices"] = nested
                    chains.append(entry)
        except Exception as e:
            self.log_message("Error serializing rack chains: " + str(e))
        return chains

    def _serialize_clip_common(self, clip):
        info = {
            "looping": bool(self._safe_attr(clip, "looping", bool, False)),
            "loop_start": self._safe_attr(clip, "loop_start", float, None),
            "loop_end": self._safe_attr(clip, "loop_end", float, None),
            "warping": bool(self._safe_attr(clip, "warping", bool, False)),
            "warp_mode": self._safe_attr(clip, "warp_mode", int, None),
            "gain": self._safe_attr(clip, "gain", float, None),
            "pitch_coarse": self._safe_attr(clip, "pitch_coarse", int, None),
            "pitch_fine": self._safe_attr(clip, "pitch_fine", int, None),
            "launch_mode": self._safe_attr(clip, "launch_mode", int, None),
        }
        for attr in ("file_path", "file_path_relative"):
            path = self._safe_attr(clip, attr, str, None)
            if path:
                info["file_path"] = path
                break
        markers = self._warp_markers_from_clip(clip)
        if markers:
            info["warp_markers"] = markers
            info["warp_marker_count"] = len(markers)
        return dict((k, v) for k, v in info.items() if v is not None)

    def _serialize_session_clip(self, clip, include_notes=True):
        info = {
            "name": clip.name,
            "length": float(clip.length),
            "is_playing": bool(clip.is_playing),
            "is_recording": bool(getattr(clip, "is_recording", False)),
            "is_midi_clip": bool(getattr(clip, "is_midi_clip", False)),
            "is_audio_clip": bool(getattr(clip, "is_audio_clip", False)),
            "color": int(getattr(clip, "color", 0)),
        }
        info.update(self._serialize_clip_common(clip))
        if include_notes and info["is_midi_clip"]:
            info["notes"] = self._notes_from_clip(clip)
            info["note_count"] = len(info["notes"])
        return info

    def _serialize_arrangement_clip(self, clip, include_notes=True):
        info = {
            "name": clip.name,
            "start_time": float(clip.start_time),
            "end_time": float(clip.end_time),
            "length": float(clip.length),
            "color": int(getattr(clip, "color", 0)),
            "is_midi_clip": bool(getattr(clip, "is_midi_clip", False)),
            "is_audio_clip": bool(getattr(clip, "is_audio_clip", False)),
            "is_playing": bool(getattr(clip, "is_playing", False)),
        }
        info.update(self._serialize_clip_common(clip))
        if include_notes and info["is_midi_clip"]:
            info["notes"] = self._notes_from_clip(clip)
            info["note_count"] = len(info["notes"])
        return info

    def _serialize_sends(self, track):
        sends = []
        try:
            for i, send in enumerate(track.mixer_device.sends):
                sends.append({
                    "index": i,
                    "value": float(send.value),
                    "name": str(getattr(send, "name", "Send %d" % i)),
                })
        except Exception:
            pass
        return sends

    def _serialize_scenes(self):
        scenes = []
        try:
            for i, scene in enumerate(self._song.scenes):
                scenes.append({
                    "index": i,
                    "name": str(scene.name),
                    "tempo": self._safe_attr(scene, "tempo", float, None),
                    "is_triggered": bool(self._safe_attr(scene, "is_triggered", bool, False)),
                })
        except Exception as e:
            self.log_message("scenes serialize failed: " + str(e))
        return scenes

    def _serialize_cue_points(self):
        cues = []
        try:
            for cue in self._song.cue_points:
                cues.append({
                    "name": str(getattr(cue, "name", "")),
                    "time": float(getattr(cue, "time", 0.0)),
                })
        except Exception as e:
            self.log_message("cue_points serialize failed: " + str(e))
        return cues

    def _serialize_return_tracks(self, include_params=True):
        returns = []
        try:
            for i, track in enumerate(self._song.return_tracks):
                devices = []
                for d_i, device in enumerate(track.devices):
                    devices.append(
                        self._serialize_device(device, d_i, include_params=include_params)
                    )
                returns.append({
                    "index": i,
                    "name": track.name,
                    "mute": bool(track.mute),
                    "solo": bool(track.solo),
                    "volume": float(track.mixer_device.volume.value),
                    "panning": float(track.mixer_device.panning.value),
                    "devices": devices,
                })
        except Exception as e:
            self.log_message("return_tracks serialize failed: " + str(e))
        return returns

    def _serialize_master_track(self, include_params=True):
        """Master chain — the bus compressor/limiter that shapes the final sound."""
        try:
            track = self._song.master_track
            devices = []
            for d_i, device in enumerate(track.devices):
                devices.append(
                    self._serialize_device(device, d_i, include_params=include_params)
                )
            return {
                "volume": float(track.mixer_device.volume.value),
                "panning": float(track.mixer_device.panning.value),
                "devices": devices,
            }
        except Exception as e:
            self.log_message("master_track serialize failed: " + str(e))
            return None

    def _get_clip_notes(self, track_index, clip_index):
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            track = self._song.tracks[track_index]
            if clip_index < 0 or clip_index >= len(track.clip_slots):
                raise IndexError("Clip index out of range")
            slot = track.clip_slots[clip_index]
            if not slot.has_clip:
                raise Exception("No clip in slot")
            clip = slot.clip
            if not getattr(clip, "is_midi_clip", False):
                raise Exception("Clip is not a MIDI clip")
            notes = self._notes_from_clip(clip)
            return {
                "track_index": track_index,
                "clip_index": clip_index,
                "clip_name": clip.name,
                "length": float(clip.length),
                "note_count": len(notes),
                "notes": notes,
            }
        except Exception as e:
            self.log_message("Error getting clip notes: " + str(e))
            raise

    def _get_device_parameters(self, track_index, device_index):
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            track = self._song.tracks[track_index]
            if device_index < 0 or device_index >= len(track.devices):
                raise IndexError("Device index out of range")
            device = track.devices[device_index]
            return {
                "track_index": track_index,
                "device": self._serialize_device(device, device_index, include_params=True),
            }
        except Exception as e:
            self.log_message("Error getting device parameters: " + str(e))
            raise

    def _get_session_snapshot(self, include_notes=True, include_params=True):
        """Full v2 project state dump for trajectory dataset recording."""
        try:
            session = self._get_session_info()
            tracks = []
            for track_index, track in enumerate(self._song.tracks):
                clip_slots = []
                for slot_index, slot in enumerate(track.clip_slots):
                    clip_info = None
                    if slot.has_clip:
                        clip_info = self._serialize_session_clip(
                            slot.clip, include_notes=include_notes
                        )
                    clip_slots.append({
                        "index": slot_index,
                        "has_clip": bool(slot.has_clip),
                        "clip": clip_info,
                    })

                devices = []
                for device_index, device in enumerate(track.devices):
                    devices.append(
                        self._serialize_device(
                            device, device_index, include_params=include_params
                        )
                    )

                arrangement_clips = []
                try:
                    for clip in track.arrangement_clips:
                        arrangement_clips.append(
                            self._serialize_arrangement_clip(
                                clip, include_notes=include_notes
                            )
                        )
                except Exception as e:
                    self.log_message(
                        "arrangement_clips unavailable on track %d: %s"
                        % (track_index, str(e))
                    )

                tracks.append({
                    "index": track_index,
                    "name": track.name,
                    "is_audio_track": bool(track.has_audio_input),
                    "is_midi_track": bool(track.has_midi_input),
                    "mute": bool(track.mute),
                    "solo": bool(track.solo),
                    "arm": self._safe_arm(track),
                    "volume": float(track.mixer_device.volume.value),
                    "panning": float(track.mixer_device.panning.value),
                    "sends": self._serialize_sends(track),
                    "clip_slots": clip_slots,
                    "devices": devices,
                    "arrangement_clips": arrangement_clips,
                })

            return {
                "schema": "ableton_mcp_snapshot_v2",
                "session": session,
                "tracks": tracks,
                "scenes": self._serialize_scenes(),
                "return_tracks": self._serialize_return_tracks(
                    include_params=include_params
                ),
                "master_track": self._serialize_master_track(
                    include_params=include_params
                ),
                "cue_points": self._serialize_cue_points(),
                "include_notes": bool(include_notes),
                "include_params": bool(include_params),
            }
        except Exception as e:
            self.log_message("Error getting session snapshot: " + str(e))
            raise

    # ------------------------------------------------------------------
    # Extended commands (see EXTENDED_COMMANDS)
    # ------------------------------------------------------------------

    def _run_extended(self, command_type, params):
        """Run an extended command, on Live's main thread when it writes."""
        handler_name, main_thread = EXTENDED_COMMANDS[command_type]
        handler = getattr(self, handler_name)
        if not main_thread:
            return handler(params or {})
        response_queue = queue.Queue()

        # One Live undo step per command, so undo reverts exactly one tool
        # call. Without it Live merged an API rename and a delete into a single
        # step. undo/redo themselves must not open a step.
        wrap = command_type not in ("undo", "redo") and hasattr(self._song, "begin_undo_step")

        # Live applies some writes (Song.loop, Track.solo, the playhead, new
        # cues, warp markers) only when the current main-thread tick ends;
        # reading them back in the same tick returns the old value. A handler
        # that needs the result returns Later(fn): fn runs on the next tick,
        # and may itself return Later. The undo step spans all the ticks.
        def schedule(fn):
            try:
                self.schedule_message(1, fn)
            except AssertionError:
                fn()

        def step(fn, first):
            def run():
                try:
                    if first and wrap:
                        self._song.begin_undo_step()
                    try:
                        result = fn()
                    except Exception:
                        if wrap:
                            self._song.end_undo_step()
                        raise
                    if isinstance(result, Later):
                        schedule(step(result.fn, False))
                        return
                    if wrap:
                        self._song.end_undo_step()
                    response_queue.put(("ok", result))
                except Exception as e:
                    self.log_message("Error in %s: %s" % (command_type, e))
                    self.log_message(traceback.format_exc())
                    response_queue.put(("error", e))
            return run

        task = step(lambda: handler(params or {}), True)
        try:
            self.schedule_message(0, task)
        except AssertionError:
            task()
        try:
            status, value = response_queue.get(timeout=10.0)
        except queue.Empty:
            raise RuntimeError("Timeout waiting for %s on Live's main thread" % command_type)
        if status == "error":
            raise value
        return value

    def _resolve_track(self, params):
        """Return (track, track_type, index) for track_type track|return|master."""
        track_type = str(params.get("track_type") or "track").lower()
        if track_type not in TRACK_TYPES:
            raise ValueError("track_type must be one of %s, got %r" % (", ".join(TRACK_TYPES), track_type))
        if track_type == "master":
            return self._song.master_track, "master", 0
        index = int(params.get("track_index", 0))
        tracks = self._song.tracks if track_type == "track" else self._song.return_tracks
        if index < 0 or index >= len(tracks):
            raise IndexError("%s index %d out of range (0..%d)" % (track_type, index, len(tracks) - 1))
        return tracks[index], track_type, index

    def _undo_state(self):
        return {"can_undo": bool(self._song.can_undo), "can_redo": bool(self._song.can_redo)}

    def _cmd_get_undo_state(self, params):
        return self._undo_state()

    def _cmd_undo(self, params):
        if not self._song.can_undo:
            raise RuntimeError("Nothing to undo")
        self._song.undo()
        return dict(self._undo_state(), undone=True)

    def _cmd_redo(self, params):
        if not self._song.can_redo:
            raise RuntimeError("Nothing to redo")
        self._song.redo()
        return dict(self._undo_state(), redone=True)

    def _cmd_delete_track(self, params):
        """Delete a track or return track. expected_name must match the
        track's current name, so a stale index can never delete the wrong one."""
        track, track_type, index = self._resolve_track(params)
        if track_type == "master":
            raise ValueError("The master track cannot be deleted")
        expected = params.get("expected_name")
        if expected is None or str(expected) != track.name:
            raise ValueError("expected_name %r does not match %s %d, which is named %r"
                             % (expected, track_type, index, track.name))
        if track_type == "track":
            if len(self._song.tracks) <= 1:
                raise ValueError("Live needs at least one track; refusing to delete the last one")
            self._song.delete_track(index)
            remaining = len(self._song.tracks)
        else:
            self._song.delete_return_track(index)
            remaining = len(self._song.return_tracks)
        return {"deleted": track_type, "index": index, "name": expected, "remaining": remaining}

    # -- mixer / routing helpers -------------------------------------------

    def _all_tracks(self):
        """Yield (track, track_type, index) for every track, return and the master."""
        for i, t in enumerate(self._song.tracks):
            yield t, "track", i
        for i, t in enumerate(self._song.return_tracks):
            yield t, "return", i
        yield self._song.master_track, "master", 0

    @staticmethod
    def _read(track_state, key, fn):
        """Store fn() under key, or None plus an 'unavailable' entry if Live
        refuses (e.g. input routing on the master). A failed read must never
        look like a real value such as 0 or False."""
        try:
            track_state[key] = fn()
        except Exception as e:
            track_state[key] = None
            track_state.setdefault("unavailable", {})[key] = str(e) or e.__class__.__name__

    @staticmethod
    def _param_state(param):
        return {"value": float(param.value), "display": str(param),
                "min": float(param.min), "max": float(param.max)}

    @staticmethod
    def _routing_name(obj):
        return getattr(obj, "display_name", None) if obj is not None else None

    def _routing_state(self, track, include_available=False):
        out = {}
        for key, attr, avail in ROUTING_ATTRS:
            self._read(out, key, lambda a=attr: self._routing_name(getattr(track, a)))
            if include_available:
                self._read(out, "available_" + key,
                           lambda a=avail: [self._routing_name(x) for x in getattr(track, a)])
        return out

    def _track_state(self, track, track_type, index, include_routing=True):
        st = {"track_type": track_type, "index": index}
        self._read(st, "name", lambda: track.name)
        if track_type != "master":
            self._read(st, "mute", lambda: bool(track.mute))
            self._read(st, "solo", lambda: bool(track.solo))
            self._read(st, "muted_via_solo", lambda: bool(track.muted_via_solo))
        if track_type == "track":
            self._read(st, "is_audio_track", lambda: bool(track.has_audio_input))
            self._read(st, "can_be_armed", lambda: bool(track.can_be_armed))
            if st.get("can_be_armed"):
                self._read(st, "arm", lambda: bool(track.arm))
                self._read(st, "monitoring", lambda: MONITORING_STATES[int(track.current_monitoring_state)])
            self._read(st, "is_grouped", lambda: bool(track.is_grouped))
            if st.get("is_grouped"):
                self._read(st, "group_track", lambda: track.group_track.name)
            self._read(st, "is_foldable", lambda: bool(track.is_foldable))
            if st.get("is_foldable"):
                self._read(st, "folded", lambda: bool(track.fold_state))
        if track_type != "master":
            self._read(st, "color_index", lambda: int(track.color_index))
        if track_type == "track":
            self._read(st, "back_to_arranger", lambda: bool(track.back_to_arranger))
        self._read(st, "volume", lambda: self._param_state(track.mixer_device.volume))
        self._read(st, "panning", lambda: self._param_state(track.mixer_device.panning))
        self._read(st, "pan_mode", lambda: PAN_MODES[int(track.mixer_device.panning_mode)])
        if st.get("pan_mode") == "Split":
            self._read(st, "left_pan", lambda: self._param_state(track.mixer_device.left_split_stereo))
            self._read(st, "right_pan", lambda: self._param_state(track.mixer_device.right_split_stereo))
        if track_type == "master":
            self._read(st, "crossfader", lambda: self._param_state(track.mixer_device.crossfader))
            self._read(st, "cue_volume", lambda: self._param_state(track.mixer_device.cue_volume))
        else:
            self._read(st, "crossfade", lambda: CROSSFADE_ASSIGN[int(track.mixer_device.crossfade_assign)])
        # Live's own CPU estimate for this track (0..1), handy when Wine crackles.
        self._read(st, "performance_impact", lambda: float(track.performance_impact))
        if track_type == "track":
            self._read(st, "playing_slot_index", lambda: int(track.playing_slot_index))
            self._read(st, "fired_slot_index", lambda: int(track.fired_slot_index))
        if track_type != "master":
            returns = list(self._song.return_tracks)

            def sends():
                out = []
                for i, p in enumerate(track.mixer_device.sends):
                    d = self._param_state(p)
                    d["index"] = i
                    d["return_name"] = returns[i].name if i < len(returns) else None
                    out.append(d)
                return out
            self._read(st, "sends", sends)
        if include_routing:
            st["routing"] = self._routing_state(track)
        return st

    def _cmd_get_mixer_state(self, params):
        include_routing = bool(params.get("include_routing", True))
        out = {"tracks": [], "returns": [], "master": None}
        self._read(out, "back_to_arranger", lambda: bool(self._song.back_to_arranger))
        self._read(out, "re_enable_automation_enabled", lambda: bool(self._song.re_enable_automation_enabled))
        self._read(out, "exclusive_solo", lambda: bool(self._song.exclusive_solo))
        for track, track_type, index in self._all_tracks():
            st = self._track_state(track, track_type, index, include_routing)
            if track_type == "track":
                out["tracks"].append(st)
            elif track_type == "return":
                out["returns"].append(st)
            else:
                out["master"] = st
        out["soloed"] = [t["name"] for t in out["tracks"] + out["returns"] if t.get("solo")]
        silenced = self._solo_silenced()
        for t in out["tracks"]:
            t["silenced_by_solo"] = t["index"] in silenced
        out["silenced_by_solo"] = [t["name"] for t in out["tracks"] if t["silenced_by_solo"]]
        return out

    def _solo_silenced(self):
        """Indices of regular tracks that solo silences, worked out from the solo
        states. Track.muted_via_solo can't be trusted through the API: it stayed
        False 2 s after a solo (2026-11-20, screen locked; it was True the day
        before), so it is reported raw but not used for this."""
        tracks = list(self._song.tracks)
        any_track = [i for i, t in enumerate(tracks) if t.solo]
        any_return = any(r.solo for r in self._song.return_tracks)
        if not any_track and not any_return:
            return set()

        def ancestors(t):
            names = []
            for _ in range(32):
                try:
                    g = t.group_track if t.is_grouped else None
                except Exception:
                    g = None
                if g is None:
                    break
                names.append(g.name)
                t = g
            return names

        soloed_names = set(tracks[i].name for i in any_track)
        soloed_ancestors = set(n for i in any_track for n in ancestors(tracks[i]))
        silenced = set()
        for i, t in enumerate(tracks):
            if t.solo:
                continue
            if soloed_names.intersection(ancestors(t)):
                continue  # inside a soloed group
            if t.name in soloed_ancestors:
                continue  # a group that holds a soloed track
            silenced.add(i)
        return silenced

    def _cmd_get_track_routing(self, params):
        track, track_type, index = self._resolve_track(params)
        out = {"track_type": track_type, "index": index, "name": track.name}
        out.update(self._routing_state(track, include_available=bool(params.get("include_available", True))))
        if track_type == "track":
            self._read(out, "monitoring", lambda: MONITORING_STATES[int(track.current_monitoring_state)])
        return out

    @staticmethod
    def _match_choice(wanted, options, what):
        """Pick the option whose display_name equals wanted (exactly, then ignoring case)."""
        names = [getattr(o, "display_name", "") for o in options]
        for o, n in zip(options, names):
            if n == wanted:
                return o
        for o, n in zip(options, names):
            if n.lower() == str(wanted).strip().lower():
                return o
        raise ValueError("%s %r is not available. Choices: %s" % (what, wanted, ", ".join(repr(n) for n in names)))

    def _cmd_set_track_routing(self, params):
        """Set any of input_type, input_channel, output_type, output_channel by
        display name. Types are set before channels, since the channel list
        depends on the type."""
        track, track_type, index = self._resolve_track(params)
        before = self._routing_state(track)
        changed = []
        # ROUTING_ATTRS lists each type before its channel.
        for key, attr, avail in ROUTING_ATTRS:
            wanted = params.get(key)
            if wanted is None:
                continue
            choice = self._match_choice(wanted, list(getattr(track, avail)), key.replace("_", " "))
            setattr(track, attr, choice)
            changed.append(key)
        if not changed:
            raise ValueError("Give at least one of input_type, input_channel, output_type, output_channel")
        return {"track_type": track_type, "index": index, "name": track.name, "changed": changed,
                "before": before, "after": self._routing_state(track)}

    def _cmd_set_track_monitoring(self, params):
        track, track_type, index = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Only regular tracks have a monitoring setting")
        state = str(params.get("state", "")).strip().lower()
        if state not in MONITORING_STATES:
            raise ValueError("state must be one of in, auto, off; got %r" % params.get("state"))
        if not track.can_be_armed:
            raise ValueError("Track %r has no monitoring setting (group tracks don't)" % track.name)
        before = MONITORING_STATES[int(track.current_monitoring_state)]
        track.current_monitoring_state = MONITORING_STATES.index(state)
        return {"index": index, "name": track.name, "before": before,
                "monitoring": MONITORING_STATES[int(track.current_monitoring_state)]}

    @staticmethod
    def _db_of(param, value):
        """Parse Live's dB text for value ('-6.0 dB', '-inf dB') into a float."""
        text = param.str_for_value(value)
        m = re.search(r"(-?inf|[-+]?\d+(?:\.\d+)?)\s*dB", text)
        if not m:
            raise ValueError("Cannot read dB from %r" % text)
        return float(m.group(1))

    def _value_for_db(self, param, db):
        """Bisect the parameter's 0..1 range for the value Live displays as db."""
        lo, hi = float(param.min), float(param.max)
        top = self._db_of(param, hi)
        if db > top + 1e-6:
            raise ValueError("%.2f dB is above this fader's maximum of %.2f dB" % (db, top))
        if db == float("-inf"):
            return lo
        for _ in range(60):
            mid = (lo + hi) / 2.0
            if self._db_of(param, mid) < db:
                lo = mid
            else:
                hi = mid
        return hi

    @staticmethod
    def _set_param(param, value, label):
        value = float(value)
        if value < float(param.min) - 1e-9 or value > float(param.max) + 1e-9:
            raise ValueError("%s %.4f is outside %.4f..%.4f" % (label, value, param.min, param.max))
        param.value = value

    def _send_index(self, key, count):
        k = str(key).strip()
        if k.isdigit():
            i = int(k)
        elif len(k) == 1 and k.isalpha():
            i = ord(k.upper()) - ord("A")
        else:
            names = [r.name for r in self._song.return_tracks]
            if k not in names:
                raise ValueError("Send %r: use an index, a letter (A, B, ...) or a return name %s" % (key, names))
            i = names.index(k)
        if i < 0 or i >= count:
            raise IndexError("Send %r out of range (this track has %d sends)" % (key, count))
        return i

    def _cmd_set_track_mixer(self, params):
        """Set any of volume / volume_db, panning, pan_mode (Stereo/Split), left_pan/right_pan,
        crossfade (A/None/B), sends, mute, solo, arm."""
        track, track_type, index = self._resolve_track(params)
        before = self._track_state(track, track_type, index, include_routing=False)
        mixer = track.mixer_device
        changed = []
        notes = []
        # Validate everything before writing anything, so a bad field changes nothing.
        writes = []
        if params.get("volume") is not None and params.get("volume_db") is not None:
            raise ValueError("Give volume or volume_db, not both")
        if params.get("volume") is not None:
            writes.append(("volume", mixer.volume, float(params["volume"])))
        if params.get("volume_db") is not None:
            writes.append(("volume", mixer.volume, self._value_for_db(mixer.volume, float(params["volume_db"]))))
        if params.get("panning") is not None:
            writes.append(("panning", mixer.panning, float(params["panning"])))
        for key, attr in (("left_pan", "left_split_stereo"), ("right_pan", "right_split_stereo")):
            if params.get(key) is not None:
                writes.append((key, getattr(mixer, attr), float(params[key])))
        modes = []
        if params.get("pan_mode") is not None:
            modes.append(("panning_mode", self._choice_index(params["pan_mode"], PAN_MODES, "pan_mode")))
        if params.get("crossfade") is not None:
            if track_type == "master":
                raise ValueError("The master track has no crossfade assignment")
            modes.append(("crossfade_assign", self._choice_index(params["crossfade"], CROSSFADE_ASSIGN,
                                                                 "crossfade")))
        sends = params.get("sends") or {}
        if sends and track_type == "master":
            raise ValueError("The master track has no sends")
        send_params = list(mixer.sends) if sends else []
        for key, value in sends.items():
            i = self._send_index(key, len(send_params))
            writes.append(("send %d" % i, send_params[i], float(value)))
        for label, param, value in writes:
            if value < float(param.min) - 1e-9 or value > float(param.max) + 1e-9:
                raise ValueError("%s %.4f is outside %.4f..%.4f" % (label, value, param.min, param.max))
        flags = [(k, params.get(k)) for k in ("mute", "solo", "arm") if params.get(k) is not None]
        for k, _v in flags:
            if track_type == "master":
                raise ValueError("The master track has no %s" % k)
            if k == "arm" and (track_type != "track" or not track.can_be_armed):
                raise ValueError("Track %r cannot be armed" % track.name)

        for key, value in modes:
            setattr(mixer, key, value)
            changed.append(key)
        for label, param, value in writes:
            self._set_param(param, value, label)
            changed.append(label)
        for k, v in flags:
            setattr(track, k, bool(v))
            changed.append(k)
        if params.get("solo") and params.get("exclusive_solo"):
            for other, ot, oi in self._all_tracks():
                # Live hands out a new wrapper per read: compare positions, not identity.
                if ot != "master" and (ot, oi) != (track_type, index) and other.solo:
                    other.solo = False
                    notes.append("unsoloed %s" % other.name)
        elif params.get("solo"):
            notes.append("solo set without unsoloing other tracks (pass exclusive_solo to do that)")
        if not changed:
            raise ValueError("Nothing to set: give volume, volume_db, panning, pan_mode, left_pan, right_pan, "
                             "crossfade, sends, mute, solo or arm")
        return Later(lambda: {"changed": changed, "notes": notes, "before": before,
                              "after": self._track_state(track, track_type, index, include_routing=False)})

    def _cmd_get_track_meters(self, params):
        """Sample meters for duration_ms and report the peaks per track."""
        duration = min(max(int(params.get("duration_ms", 1000)), 0), MAX_METER_DURATION_MS)
        interval = max(int(params.get("interval_ms", 50)), MIN_METER_INTERVAL_MS)
        threshold = float(params.get("threshold", 0.001))
        wanted = params.get("tracks")
        if wanted:
            targets = [self._resolve_track(w) for w in wanted]
        else:
            targets = list(self._all_tracks())
        fields = ("input_meter_left", "input_meter_right", "input_meter_level",
                  "output_meter_left", "output_meter_right", "output_meter_level")
        peaks = [dict((f, None) for f in fields) for _ in targets]
        errors = [dict() for _ in targets]
        samples = 0
        end = time.time() + duration / 1000.0
        while True:
            for n, (track, _tt, _i) in enumerate(targets):
                for f in fields:
                    if f in errors[n]:
                        continue
                    try:
                        v = float(getattr(track, f))
                    except Exception as e:
                        errors[n][f] = str(e) or e.__class__.__name__
                        continue
                    peaks[n][f] = v if peaks[n][f] is None else max(peaks[n][f], v)
            samples += 1
            if time.time() >= end:
                break
            time.sleep(interval / 1000.0)
        out = []
        for n, (track, track_type, index) in enumerate(targets):
            p = peaks[n]
            entry = {"track_type": track_type, "index": index, "name": track.name, "peaks": p}
            for side in ("input", "output"):
                vals = [p[side + "_meter_" + s] for s in ("left", "right", "level")]
                known = [v for v in vals if v is not None]
                # None = Live gave no meter for this side: unknown, not silent.
                entry[side + "_signal"] = (max(known) > threshold) if known else None
            if errors[n]:
                entry["unavailable"] = errors[n]
            out.append(entry)
        return {"duration_ms": duration, "samples": samples, "threshold": threshold, "tracks": out}

    def _cmd_back_to_arrangement(self, params):
        was = bool(self._song.back_to_arranger)
        if was:
            self._song.back_to_arranger = False
        return {"was_lit": was, "back_to_arranger": bool(self._song.back_to_arranger)}

    def _automatable(self, track, track_type):
        """Yield (where, param) for the mixer and top-level device parameters."""
        mixer = track.mixer_device
        yield "Mixer", mixer.volume
        yield "Mixer", mixer.panning
        if track_type != "master":
            for p in mixer.sends:
                yield "Mixer", p
        for d_i, device in enumerate(track.devices):
            for p in device.parameters:
                yield "%d:%s" % (d_i, device.name), p

    def _cmd_get_automation_overrides(self, params):
        """List parameters whose automation is overridden (state 2), or every
        automated one when include_playing is set."""
        include_playing = bool(params.get("include_playing", False))
        found = []
        for track, track_type, index in self._all_tracks():
            for where, p in self._automatable(track, track_type):
                try:
                    state = int(p.automation_state)
                except Exception:
                    continue
                if state == 2 or (include_playing and state == 1):
                    found.append({"track_type": track_type, "index": index, "track": track.name,
                                  "device": where, "parameter": p.name, "state": AUTOMATION_STATES[state]})
        return {"re_enable_automation_enabled": bool(self._song.re_enable_automation_enabled),
                "overridden_count": sum(1 for f in found if f["state"] == "overridden"),
                "parameters": found}

    def _cmd_re_enable_automation(self, params):
        """Re-enable overridden automation: everywhere (Live's Re-Enable
        Automation button), or only on one track when track_type/track_index given."""
        if params.get("track_index") is None and params.get("track_type") in (None, ""):
            was = bool(self._song.re_enable_automation_enabled)
            self._song.re_enable_automation()
            return {"scope": "song", "was_enabled": was}
        track, track_type, index = self._resolve_track(params)
        done = []
        for where, p in self._automatable(track, track_type):
            try:
                if int(p.automation_state) == 2:
                    p.re_enable_automation()
                    done.append("%s / %s" % (where, p.name))
            except Exception:
                continue
        return {"scope": "track", "track_type": track_type, "index": index, "name": track.name,
                "re_enabled": done}

    # ------------------------------------------------------------------
    # Set info, devices, signal path, clips, structure (1.9.0)
    # ------------------------------------------------------------------

    def _cmd_get_set_info(self, params):
        """Which set is open: a saved set has a file path, a new one doesn't."""
        out = {}
        self._read(out, "file_path", lambda: str(self._song.file_path or ""))
        self._read(out, "name", lambda: str(self._song.name or ""))
        out["is_saved"] = bool(out.get("file_path")) if out.get("file_path") is not None else None
        if out["is_saved"] is None:
            out.pop("is_saved")  # unknown: the safety gate then treats the set as saved
        out["track_count"] = len(self._song.tracks)
        out["return_track_count"] = len(self._song.return_tracks)
        out["scene_count"] = len(self._song.scenes)
        self._read(out, "tempo", lambda: float(self._song.tempo))
        return out

    # --- devices -------------------------------------------------------

    def _device_container(self, track, path):
        """Resolve a device path ("2", "0/1/3": device 0, chain 1, device 3).

        Returns (device, parent, index) where parent (a Track or Chain) owns
        the device list the device sits in."""
        parts = [p for p in str(path).replace(".", "/").split("/") if p != ""]
        if not parts or len(parts) % 2 == 0:
            raise ValueError("device path %r: use 'd' or 'd/chain/d' (e.g. '0' or '0/1/2')" % (path,))
        parent = track
        device = None
        index = None
        for n, part in enumerate(parts):
            try:
                i = int(part)
            except ValueError:
                raise ValueError("device path %r: %r is not a number" % (path, part))
            if n % 2 == 0:
                devices = list(parent.devices)
                if i < 0 or i >= len(devices):
                    raise IndexError("device path %r: device %d out of range (%d devices)" % (path, i, len(devices)))
                device, index = devices[i], i
            else:
                chains = list(getattr(device, "chains", []) or [])
                if i < 0 or i >= len(chains):
                    raise IndexError("device path %r: chain %d out of range (%d chains)" % (path, i, len(chains)))
                parent = chains[i]
        return device, parent, index

    def _resolve_device(self, params):
        track, track_type, tindex = self._resolve_track(params)
        path = params.get("device")
        if path is None:
            path = params.get("device_index")
        if path is None:
            raise ValueError("Give device: an index such as 0, or a rack path such as '0/1/2'")
        device, parent, index = self._device_container(track, path)
        expected = params.get("expected_device_name")
        if expected is not None and str(expected) != device.name:
            raise ValueError("expected_device_name %r does not match device %s, which is %r"
                             % (expected, path, device.name))
        return track, track_type, tindex, device, parent, index, str(path)

    @staticmethod
    def _find_parameter(device, key):
        params = list(device.parameters)
        if isinstance(key, int) or (isinstance(key, str) and key.strip().isdigit()):
            i = int(key)
            if i < 0 or i >= len(params):
                raise IndexError("parameter %d out of range (%d parameters)" % (i, len(params)))
            return i, params[i]
        names = [p.name for p in params]
        for i, n in enumerate(names):
            if n == key:
                return i, params[i]
        for i, n in enumerate(names):
            if n.lower() == str(key).strip().lower():
                return i, params[i]
        for i, p in enumerate(params):
            if str(getattr(p, "original_name", "")).lower() == str(key).strip().lower():
                return i, p
        raise ValueError("No parameter %r on %r. Parameters: %s" % (key, device.name, ", ".join(names)))

    def _parameter_state(self, param, index=None):
        st = {}
        if index is not None:
            st["index"] = index
        self._read(st, "name", lambda: param.name)
        self._read(st, "value", lambda: float(param.value))
        self._read(st, "display", lambda: str(param))
        self._read(st, "min", lambda: float(param.min))
        self._read(st, "max", lambda: float(param.max))
        self._read(st, "is_quantized", lambda: bool(param.is_quantized))
        if st.get("is_quantized"):
            self._read(st, "value_items", lambda: [str(v) for v in param.value_items])
        self._read(st, "automation", lambda: AUTOMATION_STATES[int(param.automation_state)])
        self._read(st, "is_enabled", lambda: bool(param.is_enabled))
        return st

    @staticmethod
    def _device_on_param(device):
        for p in device.parameters:
            if getattr(p, "original_name", p.name) == "Device On" or p.name == "Device On":
                return p
        return None

    def _device_routing_state(self, device, include_available=False):
        """Sidechain / device input routing, for devices that have it (Compressor,
        Gate, Auto Filter, Roar, ...). Empty dict when the device has none."""
        if not hasattr(device, "input_routing_type"):
            return {}
        out = {}
        for key, attr, avail in DEVICE_ROUTING_ATTRS:
            self._read(out, key, lambda a=attr: self._routing_name(getattr(device, a)))
            if include_available:
                self._read(out, "available_" + key,
                           lambda a=avail: [self._routing_name(x) for x in getattr(device, a)])
        return out

    def _device_state(self, device, path, depth, include_parameters, max_parameters):
        st = {"path": path}
        self._read(st, "name", lambda: device.name)
        self._read(st, "class_name", lambda: device.class_name)
        self._read(st, "class_display_name", lambda: device.class_display_name)
        self._read(st, "type", lambda: DEVICE_TYPES.get(int(device.type), "undefined"))
        self._read(st, "is_active", lambda: bool(device.is_active))
        on = self._device_on_param(device)
        st["device_on"] = (float(on.value) >= 0.5) if on is not None else None
        self._read(st, "latency_ms", lambda: float(device.latency_in_ms))
        routing = self._device_routing_state(device)
        if routing:
            st["sidechain"] = routing
        if hasattr(device, "selected_preset_index"):
            presets = []
            self._read(st, "preset_count", lambda: len(list(device.presets)))
            try:
                presets = [str(p) for p in device.presets]
                i = int(device.selected_preset_index)
                st["preset"] = presets[i] if 0 <= i < len(presets) else None
            except Exception:
                st["preset"] = None
        if include_parameters:
            params = list(device.parameters)
            st["parameter_count"] = len(params)
            st["parameters"] = [self._parameter_state(p, i) for i, p in enumerate(params[:max_parameters])]
            if len(params) > max_parameters:
                st["parameters_truncated"] = True
        if getattr(device, "can_have_chains", False):
            chains = []
            for c_i, chain in enumerate(getattr(device, "chains", []) or []):
                c = {"index": c_i}
                self._read(c, "name", lambda: chain.name)
                self._read(c, "mute", lambda: bool(chain.mute))
                self._read(c, "solo", lambda: bool(chain.solo))
                if depth > 0:
                    c["devices"] = [self._device_state(d, "%s/%d/%d" % (path, c_i, d_i), depth - 1,
                                                       include_parameters, max_parameters)
                                    for d_i, d in enumerate(chain.devices)]
                else:
                    c["device_count"] = len(list(chain.devices))
                chains.append(c)
            st["chains"] = chains
        return st

    def _cmd_get_device_chain(self, params):
        """Every device on a track in signal order, with on/off state, each
        parameter's value as Live displays it, automation state, sidechain
        routing, and rack chains down to max_depth."""
        track, track_type, index = self._resolve_track(params)
        include_parameters = bool(params.get("include_parameters", True))
        max_parameters = max(int(params.get("max_parameters", 64)), 0)
        depth = max(int(params.get("max_depth", 2)), 0)
        devices = [self._device_state(d, str(i), depth, include_parameters, max_parameters)
                   for i, d in enumerate(track.devices)]
        return {"track_type": track_type, "index": index, "name": track.name, "devices": devices}

    @staticmethod
    def _number_in(text):
        m = re.search(r"(-?inf|[-+]?\d+(?:\.\d+)?)", str(text))
        if not m:
            raise ValueError("no number in %r" % (text,))
        return float(m.group(1))

    def _value_for_display(self, param, wanted):
        """Raw value whose display text means `wanted` ("+15 dB", "50 %", "On")."""
        if bool(getattr(param, "is_quantized", False)):
            items = [str(v) for v in param.value_items]
            for i, item in enumerate(items):
                if item == str(wanted) or item.lower() == str(wanted).strip().lower():
                    return float(param.min) + i
            raise ValueError("%r is not one of %s" % (wanted, ", ".join(repr(i) for i in items)))
        target = self._number_in(wanted)
        lo, hi = float(param.min), float(param.max)
        at_lo, at_hi = self._number_in(param.str_for_value(lo)), self._number_in(param.str_for_value(hi))
        increasing = at_hi >= at_lo
        low_end, high_end = min(at_lo, at_hi), max(at_lo, at_hi)
        if target < low_end - 1e-6 or target > high_end + 1e-6:
            raise ValueError("%s is outside this parameter's range %s .. %s"
                             % (wanted, param.str_for_value(lo), param.str_for_value(hi)))
        def first_reaching(strict):
            # Bisect for the edge where the displayed number passes target
            # (>= target, or > target when strict), in the parameter's direction.
            a, b = float(param.min), float(param.max)
            for _ in range(60):
                mid = (a + b) / 2.0
                v = self._number_in(param.str_for_value(mid))
                below = (v <= target) if strict else (v < target)
                if below == increasing:
                    a = mid
                else:
                    b = mid
            return b if increasing else a
        # Live rounds what it displays, so a whole range of raw values shows
        # "15.0 dB". Take the middle of that range, not its edge.
        start, stop = first_reaching(False), first_reaching(True)
        mid = (start + stop) / 2.0
        if self._number_in(param.str_for_value(mid)) == self._number_in(param.str_for_value(start)):
            return mid
        return start

    def _cmd_set_device_parameter_value(self, params):
        """Set one device parameter by name or index, to a raw value or to a
        displayed value ("+15 dB", "On"). Reports automation it overrides."""
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        key = params.get("parameter")
        if key is None:
            raise ValueError("Give parameter: a name such as 'Output' (Utility) or an index")
        pindex, param = self._find_parameter(device, key)
        has_value, has_display = params.get("value") is not None, params.get("display_value") is not None
        if has_value == has_display:
            raise ValueError("Give exactly one of value (raw) or display_value (e.g. '+15 dB')")
        if not bool(getattr(param, "is_enabled", True)):
            raise ValueError("Parameter %r is disabled (macro-mapped or locked) and can't be set" % param.name)
        value = float(params["value"]) if has_value else self._value_for_display(param, params["display_value"])
        if value < float(param.min) - 1e-9 or value > float(param.max) + 1e-9:
            raise ValueError("%s %.4f is outside %.4f..%.4f" % (param.name, value, param.min, param.max))
        before = self._parameter_state(param, pindex)
        param.value = value
        after = self._parameter_state(param, pindex)
        notes = []
        if before.get("automation") == "playing":
            notes.append("This parameter is automated: the change overrides its automation (Live shows "
                         "Re-Enable Automation). re_enable_automation brings the automation back; to remove "
                         "the automation, the user deletes it by hand (right-click > Delete Automation).")
        return {"track_type": track_type, "track_index": tindex, "track": track.name, "device": path,
                "device_name": device.name, "before": before, "after": after, "notes": notes}

    def _cmd_set_device_active(self, params):
        """Switch a device on or off (its Device On button)."""
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        if params.get("active") is None:
            raise ValueError("Give active: true or false")
        on = self._device_on_param(device)
        if on is None:
            raise ValueError("Device %r has no Device On parameter" % device.name)
        was = float(on.value) >= 0.5
        on.value = float(on.max) if params["active"] else float(on.min)
        return {"track": track.name, "device": path, "device_name": device.name, "was_on": was,
                "device_on": float(on.value) >= 0.5, "is_active": bool(device.is_active)}

    def _cmd_get_device_routing(self, params):
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        routing = self._device_routing_state(device, include_available=True)
        return {"track": track.name, "device": path, "device_name": device.name,
                "has_routing": bool(routing), "routing": routing}

    def _cmd_set_device_routing(self, params):
        """Set a device's sidechain input by display name (types before channels)."""
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        if not hasattr(device, "input_routing_type"):
            raise ValueError("Device %r has no input (sidechain) routing" % device.name)
        before = self._device_routing_state(device)
        changed = []
        for key, attr, avail in DEVICE_ROUTING_ATTRS:
            wanted = params.get(key)
            if wanted is None:
                continue
            choice = self._match_choice(wanted, list(getattr(device, avail)), "sidechain " + key.replace("_", " "))
            setattr(device, attr, choice)
            changed.append(key)
        if not changed:
            raise ValueError("Give input_type and/or input_channel")
        return {"track": track.name, "device": path, "device_name": device.name, "changed": changed,
                "before": before, "after": self._device_routing_state(device)}

    def _cmd_delete_device(self, params):
        """Delete a device. expected_device_name must match its current name."""
        if params.get("expected_device_name") is None:
            raise ValueError("Give expected_device_name: the device's current name, as a guard against a stale index")
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        name = device.name
        parent.delete_device(dindex)
        return {"track": track.name, "deleted": name, "device": path,
                "remaining": [d.name for d in parent.devices]}

    def _cmd_move_device(self, params):
        """Move a top-level device to position target_index on the same or
        another track (target_track_type / target_track_index)."""
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        if params.get("target_track_index") is None and params.get("target_track_type") is None:
            target = track
        else:
            target, _tt, _ti = self._resolve_track({"track_type": params.get("target_track_type") or "track",
                                                   "track_index": params.get("target_track_index", 0)})
        count = len(list(target.devices))
        pos = int(params.get("target_index", count))
        if pos < 0 or pos > count:
            raise IndexError("target_index %d out of range (0..%d)" % (pos, count))
        new_index = self._song.move_device(device, target, pos)
        return {"device_name": device.name, "from_track": track.name, "to_track": target.name,
                "index": new_index if isinstance(new_index, int) else pos,
                "devices": [d.name for d in target.devices]}

    # --- signal path ----------------------------------------------------

    def _signal_problems(self, st, devices):
        """Plain-language reasons the track could be silent or quiet."""
        problems = []
        if st.get("mute"):
            problems.append("track is muted")
        if st.get("silenced_by_solo"):
            problems.append("track is silenced because another track is soloed")
        vol = st.get("volume") or {}
        if vol and "-inf" in str(vol.get("display", "")):
            problems.append("track fader is at -inf dB")
        r = st.get("routing") or {}
        if r.get("input_type") == "No Input":
            problems.append("input is set to No Input")
        if r.get("output_type") in ("Sends Only", "No Output"):
            problems.append("output is %s, so nothing reaches the master directly" % r.get("output_type"))
        if st.get("monitoring") == "off":
            problems.append("monitoring is Off: live input is not heard")
        if st.get("monitoring") == "auto" and st.get("can_be_armed") and not st.get("arm"):
            problems.append("monitoring is Auto and the track is not armed: live input is only heard "
                            "when the track is armed (or set monitoring to In)")
        for d in devices:
            if d.get("device_on") is False:
                problems.append("device %s %r is switched off" % (d["path"], d.get("name")))
            for p in d.get("gain_parameters", []):
                txt = str(p.get("display", ""))
                if "-inf" in txt:
                    problems.append("%s / %s is at %s" % (d.get("name"), p.get("name"), txt))
                if p.get("automation") in ("playing", "overridden"):
                    problems.append("%s / %s is automated (%s): its value follows the automation, now %s"
                                    % (d.get("name"), p.get("name"), p.get("automation"), txt))
        return problems

    def _cmd_get_signal_path(self, params):
        """Everything between a track's input and where its audio goes, in one
        call, plus plain-language problems and optional meter readings."""
        track, track_type, index = self._resolve_track(params)
        st = self._track_state(track, track_type, index, include_routing=True)
        st["silenced_by_solo"] = track_type == "track" and index in self._solo_silenced()
        devices = []
        for i, d in enumerate(track.devices):
            ds = self._device_state(d, str(i), 0, False, 0)
            gains = []
            for p_i, p in enumerate(d.parameters):
                if GAIN_PARAM.search(str(p.name)):
                    gains.append(self._parameter_state(p, p_i))
            ds["gain_parameters"] = gains
            devices.append(ds)
        listeners = []
        name = track.name
        for other, ot, oi in self._all_tracks():
            if other is track or ot != "track":
                continue
            try:
                src = self._routing_name(other.input_routing_type)
            except Exception:
                continue
            if src == name:
                entry = {"track_index": oi, "name": other.name}
                self._read(entry, "input_channel", lambda o=other: self._routing_name(o.input_routing_channel))
                listeners.append(entry)
        sends_used = [s for s in (st.get("sends") or []) if s.get("value", 0) > 0]
        out = {"track": st, "devices": devices, "fed_to_tracks": listeners, "sends_in_use": sends_used,
               "problems": self._signal_problems(st, devices)}
        duration = int(params.get("meter_ms", 0) or 0)
        if duration > 0:
            targets = [{"track_type": track_type, "track_index": index}]
            targets += [{"track_type": "track", "track_index": l["track_index"]} for l in listeners]
            out["meters"] = self._cmd_get_track_meters({"tracks": targets, "duration_ms": duration,
                                                        "threshold": params.get("threshold", 0.001)})
        out["not_visible_to_the_api"] = [
            "Live's Audio Input/Output Config (Settings > Audio) and the audio interface's own mixer",
            "arrangement automation envelopes (only whether a parameter is automated)",
            "Track Delay", "anything outside the computer: cables, pedals, power",
        ]
        return out

    # --- clips -----------------------------------------------------------

    def _resolve_clip(self, params):
        track, track_type, tindex = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Clips live on regular tracks")
        if params.get("arrangement_index") is not None:
            if params.get("take_lane") is not None:
                lane_i = int(params["take_lane"])
                clips = list(self._take_lane(track, lane_i).arrangement_clips)
                where = "take lane %d clip %%d" % lane_i
            else:
                clips = list(track.arrangement_clips)
                where = "arrangement %d"
            i = int(params["arrangement_index"])
            if i < 0 or i >= len(clips):
                raise IndexError("arrangement clip %d out of range (%d clips)" % (i, len(clips)))
            return track, tindex, clips[i], where % i
        slots = list(track.clip_slots)
        i = int(params.get("clip_index", 0))
        if i < 0 or i >= len(slots):
            raise IndexError("clip slot %d out of range (%d slots)" % (i, len(slots)))
        if not slots[i].has_clip:
            raise ValueError("clip slot %d on %r is empty" % (i, track.name))
        return track, tindex, slots[i].clip, "slot %d" % i

    def _clip_state(self, clip):
        st = {}
        for key, fn in (("name", lambda: clip.name), ("is_audio_clip", lambda: bool(clip.is_audio_clip)),
                        ("length", lambda: float(clip.length)), ("looping", lambda: bool(clip.looping)),
                        ("loop_start", lambda: float(clip.loop_start)), ("loop_end", lambda: float(clip.loop_end)),
                        ("start_marker", lambda: float(clip.start_marker)),
                        ("end_marker", lambda: float(clip.end_marker)), ("muted", lambda: bool(clip.muted)),
                        ("color_index", lambda: int(clip.color_index)),
                        ("launch_mode", lambda: int(clip.launch_mode))):
            self._read(st, key, fn)
        if getattr(clip, "is_arrangement_clip", False):
            self._read(st, "start_time", lambda: float(clip.start_time))
            self._read(st, "end_time", lambda: float(clip.end_time))
        if st.get("is_audio_clip"):
            for key, fn in (("gain", lambda: float(clip.gain)),
                            ("gain_display", lambda: str(clip.gain_display_string)),
                            ("warping", lambda: bool(clip.warping)), ("warp_mode", lambda: int(clip.warp_mode)),
                            ("pitch_coarse", lambda: int(clip.pitch_coarse)),
                            ("pitch_fine", lambda: float(clip.pitch_fine)),
                            ("file_path", lambda: str(clip.file_path)),
                            ("sample_rate", lambda: float(clip.sample_rate))):
                self._read(st, key, fn)
            if st.get("warp_mode") is not None:
                st["warp_mode_name"] = WARP_MODES.get(st["warp_mode"], str(st["warp_mode"]))
        self._read(st, "has_envelopes", lambda: bool(clip.has_envelopes))
        self._read(st, "groove", lambda: clip.groove.name if getattr(clip, "has_groove", False) else None)
        return st

    def _cmd_get_clip_info(self, params):
        """A session clip (clip_index) or arrangement clip (arrangement_index):
        loop, markers, mute, and for audio clips gain, warp and the sample file."""
        track, tindex, clip, where = self._resolve_clip(params)
        return dict(self._clip_state(clip), track=track.name, track_index=tindex, where=where)

    def _cmd_set_clip_properties(self, params):
        """Set loop/markers/mute/gain/pitch/warping/color of one clip.
        Everything is validated before anything is written."""
        track, tindex, clip, where = self._resolve_clip(params)
        before = self._clip_state(clip)
        writes = []
        for key in ("loop_start", "loop_end", "start_marker", "end_marker", "pitch_fine"):
            if params.get(key) is not None:
                writes.append((key, float(params[key])))
        for key in ("looping", "muted", "warping"):
            if params.get(key) is not None:
                writes.append((key, bool(params[key])))
        for key in ("pitch_coarse", "color_index", "launch_mode"):
            if params.get(key) is not None:
                writes.append((key, int(params[key])))
        if params.get("gain") is not None:
            g = float(params["gain"])
            if not 0.0 <= g <= 1.0:
                raise ValueError("gain %.3f is outside 0..1 (use gain_db for dB)" % g)
            writes.append(("gain", g))
        audio_only = ("gain", "pitch_coarse", "pitch_fine", "warping", "gain_db")
        if not before.get("is_audio_clip") and any(k in audio_only for k, _ in writes):
            raise ValueError("gain, pitch and warping only exist on audio clips")
        if params.get("gain_db") is not None:
            if not before.get("is_audio_clip"):
                raise ValueError("gain_db only exists on audio clips")
            writes.append(("gain", self._clip_gain_for_db(clip, float(params["gain_db"]))))
        if params.get("pitch_coarse") is not None and not -48 <= int(params["pitch_coarse"]) <= 48:
            raise ValueError("pitch_coarse must be -48..48 semitones")
        if params.get("groove") is not None:
            g = str(params["groove"]).strip()
            if g.lower() in ("", "none"):
                # Measured 2026-12-02 (Live 12.4.16): the setter takes only a
                # Groove; None fails Boost's C++ signature check.
                raise ValueError("Live's API can't remove a clip's groove: set Groove to None in the clip's "
                                 "Clip View in Live")
            writes.append(("groove", self._find_groove(g)[1]))
        if not writes:
            raise ValueError("Nothing to set")
        # Live refuses loop_start >= loop_end; order the two writes so the
        # interval stays valid on the way.
        new_end = dict(writes).get("loop_end")
        if new_end is not None and before.get("loop_start") is not None and new_end > before["loop_start"]:
            writes.sort(key=lambda kv: 0 if kv[0] == "loop_end" else 1)
        for key, value in writes:
            setattr(clip, key, value)
        return {"track": track.name, "where": where, "changed": [k for k, _ in writes],
                "before": before, "after": self._clip_state(clip)}

    def _clip_gain_for_db(self, clip, db):
        """Bisect clip.gain (0..1) until gain_display_string shows db."""
        old = float(clip.gain)
        lo, hi = 0.0, 1.0
        try:
            def db_at(v):
                clip.gain = v
                return self._number_in(clip.gain_display_string)
            top, bottom = db_at(1.0), db_at(0.0)
            if db > top + 1e-6 or db < bottom - 1e-6:
                raise ValueError("%.1f dB is outside this clip's gain range %.1f .. %.1f dB" % (db, bottom, top))
            for _ in range(40):
                mid = (lo + hi) / 2.0
                if db_at(mid) < db:
                    lo = mid
                else:
                    hi = mid
            return hi
        finally:
            clip.gain = old

    # --- structure ----------------------------------------------------------

    def _cmd_duplicate_track(self, params):
        track, track_type, index = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Only regular tracks can be duplicated")
        self._song.duplicate_track(index)
        new = self._song.tracks[index + 1]
        return {"duplicated": track.name, "new_index": index + 1, "new_name": new.name,
                "track_count": len(self._song.tracks)}

    def _cmd_create_return_track(self, params):
        self._song.create_return_track()
        returns = list(self._song.return_tracks)
        return {"index": len(returns) - 1, "name": returns[-1].name, "return_track_count": len(returns)}

    def _scene_state(self, scene, index):
        st = {"index": index}
        for key, fn in (("name", lambda: scene.name), ("is_empty", lambda: bool(scene.is_empty)),
                        ("tempo", lambda: float(scene.tempo)), ("tempo_enabled", lambda: bool(scene.tempo_enabled)),
                        ("time_signature_numerator", lambda: int(scene.time_signature_numerator)),
                        ("time_signature_denominator", lambda: int(scene.time_signature_denominator)),
                        ("time_signature_enabled", lambda: bool(scene.time_signature_enabled)),
                        ("color_index", lambda: int(scene.color_index))):
            self._read(st, key, fn)
        return st

    def _resolve_scene(self, params):
        scenes = list(self._song.scenes)
        i = int(params.get("scene_index", -1))
        if i < 0 or i >= len(scenes):
            raise IndexError("scene %d out of range (0..%d)" % (i, len(scenes) - 1))
        return scenes[i], i

    def _cmd_get_scenes(self, params):
        return {"scenes": [self._scene_state(s, i) for i, s in enumerate(self._song.scenes)]}

    def _cmd_create_scene(self, params):
        index = int(params.get("index", -1))
        count = len(list(self._song.scenes))
        if index < -1 or index > count:
            raise IndexError("index %d out of range (-1 or 0..%d)" % (index, count))
        self._song.create_scene(index)
        at = count if index == -1 else index
        return dict(self._scene_state(self._song.scenes[at], at), scene_count=len(self._song.scenes))

    def _cmd_duplicate_scene(self, params):
        scene, i = self._resolve_scene(params)
        self._song.duplicate_scene(i)
        return dict(self._scene_state(self._song.scenes[i + 1], i + 1), scene_count=len(self._song.scenes))

    def _cmd_delete_scene(self, params):
        scene, i = self._resolve_scene(params)
        expected = params.get("expected_name")
        if expected is None or str(expected) != scene.name:
            raise ValueError("expected_name %r does not match scene %d, which is named %r"
                             % (expected, i, scene.name))
        if len(self._song.scenes) <= 1:
            raise ValueError("Live needs at least one scene; refusing to delete the last one")
        if not scene.is_empty and not params.get("allow_clips"):
            raise ValueError("Scene %d has clips; pass allow_clips to delete them with it" % i)
        self._song.delete_scene(i)
        return {"deleted": i, "name": expected, "scene_count": len(self._song.scenes)}

    def _cmd_set_scene(self, params):
        scene, i = self._resolve_scene(params)
        writes = []
        if params.get("name") is not None:
            writes.append(("name", str(params["name"])))
        if params.get("tempo") is not None:
            t = float(params["tempo"])
            if not 20.0 <= t <= 999.0:
                raise ValueError("tempo %.2f is outside 20..999 BPM" % t)
            writes.append(("tempo", t))
            writes.append(("tempo_enabled", True))
        if params.get("tempo_enabled") is not None:
            writes = [w for w in writes if w[0] != "tempo_enabled"] + [("tempo_enabled", bool(params["tempo_enabled"]))]
        for key in ("time_signature_numerator", "time_signature_denominator", "color_index"):
            if params.get(key) is not None:
                writes.append((key, int(params[key])))
        if not writes:
            raise ValueError("Nothing to set: give name, tempo, tempo_enabled, time signature or color_index")
        before = self._scene_state(scene, i)
        for key, value in writes:
            setattr(scene, key, value)
        return {"before": before, "after": self._scene_state(scene, i)}

    def _cmd_fire_scene(self, params):
        scene, i = self._resolve_scene(params)
        scene.fire()
        return {"fired": i, "name": scene.name}

    def _cmd_set_track_look(self, params):
        """Track colour (color_index 0..69) and group folding."""
        track, track_type, index = self._resolve_track(params)
        changed = []
        if params.get("color_index") is not None:
            c = int(params["color_index"])
            if not 0 <= c <= 69:
                raise ValueError("color_index must be 0..69")
            changed.append(("color_index", c))
        if params.get("folded") is not None:
            if not getattr(track, "is_foldable", False):
                raise ValueError("Track %r is not a group track, so it can't be folded" % track.name)
            changed.append(("fold_state", 1 if params["folded"] else 0))
        if not changed:
            raise ValueError("Give color_index and/or folded")
        for key, value in changed:
            setattr(track, key, value)
        out = {"name": track.name, "changed": [k for k, _ in changed]}
        self._read(out, "color_index", lambda: int(track.color_index))
        if getattr(track, "is_foldable", False):
            self._read(out, "folded", lambda: bool(track.fold_state))
        return out

    # ------------------------------------------------------------------
    # Transport and song settings, notes by id (1.10.0)
    # ------------------------------------------------------------------

    def _transport_state(self):
        s = self._song
        st = {}
        for key, fn in (("is_playing", lambda: bool(s.is_playing)),
                        ("current_song_time", lambda: float(s.current_song_time)),
                        ("tempo", lambda: float(s.tempo)),
                        ("signature", lambda: "%d/%d" % (s.signature_numerator, s.signature_denominator)),
                        ("loop", lambda: bool(s.loop)), ("loop_start", lambda: float(s.loop_start)),
                        ("loop_length", lambda: float(s.loop_length)), ("metronome", lambda: bool(s.metronome)),
                        ("overdub", lambda: bool(s.overdub)),
                        ("arrangement_overdub", lambda: bool(s.arrangement_overdub)),
                        ("record_mode", lambda: bool(s.record_mode)),
                        ("session_record", lambda: bool(s.session_record)),
                        ("punch_in", lambda: bool(s.punch_in)), ("punch_out", lambda: bool(s.punch_out)),
                        ("count_in_duration", lambda: int(s.count_in_duration)),
                        ("clip_trigger_quantization",
                         lambda: CLIP_QUANTIZATION[int(s.clip_trigger_quantization)]),
                        ("midi_recording_quantization",
                         lambda: NOTE_GRIDS[int(s.midi_recording_quantization)]),
                        ("groove_amount", lambda: float(s.groove_amount)),
                        ("swing_amount", lambda: float(s.swing_amount)),
                        ("root_note", lambda: NOTE_NAMES[int(s.root_note)]),
                        ("scale_name", lambda: str(s.scale_name)), ("scale_mode", lambda: bool(s.scale_mode)),
                        ("song_length", lambda: float(s.song_length))):
            self._read(st, key, fn)

        def cues():
            return [{"index": i, "name": c.name, "time": float(c.time)}
                    for i, c in enumerate(sorted(s.cue_points, key=lambda c: c.time))]
        self._read(st, "cue_points", cues)

        def cpu():
            app = self.application()
            return {"average": float(app.average_process_usage), "peak": float(app.peak_process_usage)}
        self._read(st, "cpu", cpu)
        return st

    def _cmd_get_transport(self, params):
        """Transport, loop, metronome, recording flags, quantization, groove,
        scale, cue points and Live's CPU load."""
        return self._transport_state()

    def _cmd_set_song_settings(self, params):
        """Set loop / metronome / overdub / punch / quantization / groove /
        swing / scale / time signature. Recording itself (record_mode,
        session_record) is deliberately not settable."""
        s = self._song
        writes = []
        for key in ("loop", "metronome", "overdub", "arrangement_overdub", "punch_in", "punch_out", "scale_mode"):
            if params.get(key) is not None:
                writes.append((key, bool(params[key])))
        for key, lo, hi in (("loop_start", 0.0, None), ("loop_length", 0.0, None),
                            ("groove_amount", 0.0, 1.31), ("swing_amount", 0.0, 1.0)):
            if params.get(key) is not None:
                v = float(params[key])
                if v < lo or (hi is not None and v > hi) or (key == "loop_length" and v <= 0):
                    raise ValueError("%s %.3f is out of range" % (key, v))
                writes.append((key, v))
        if params.get("clip_trigger_quantization") is not None:
            writes.append(("clip_trigger_quantization",
                           self._choice_index(params["clip_trigger_quantization"], CLIP_QUANTIZATION,
                                              "clip_trigger_quantization")))
        if params.get("midi_recording_quantization") is not None:
            writes.append(("midi_recording_quantization",
                           self._choice_index(params["midi_recording_quantization"], NOTE_GRIDS,
                                              "midi_recording_quantization")))
        if params.get("root_note") is not None:
            writes.append(("root_note", self._choice_index(params["root_note"], NOTE_NAMES, "root_note")))
        if params.get("scale_name") is not None:
            writes.append(("scale_name", str(params["scale_name"])))
        for key in ("signature_numerator", "signature_denominator"):
            if params.get(key) is not None:
                v = int(params[key])
                if key == "signature_numerator" and not 1 <= v <= 99:
                    raise ValueError("signature_numerator must be 1..99")
                if key == "signature_denominator" and v not in (1, 2, 4, 8, 16):
                    raise ValueError("signature_denominator must be 1, 2, 4, 8 or 16")
                writes.append((key, v))
        if not writes:
            raise ValueError("Nothing to set")
        before = self._transport_state()
        # Loop: length first when moving the start would push the loop past the song end.
        for key, value in writes:
            setattr(s, key, value)
        changed = [k for k, _ in writes]
        return Later(lambda: {"changed": changed, "before": before, "after": self._transport_state()})

    @staticmethod
    def _choice_index(value, choices, what):
        """Index of value in choices: a label first (Meld's voices and Spectral
        Resonator's polyphony have numeric labels such as "4"; Looper's have
        leading spaces), else an index."""
        if not isinstance(value, int):
            want = str(value).strip().lower()
            for i, c in enumerate(choices):
                if str(c).strip().lower() == want:
                    return i
        if isinstance(value, int) or str(value).strip().isdigit():
            i = int(value)
            if 0 <= i < len(choices):
                return i
        raise ValueError("%s %r: choose one of %s" % (what, value, ", ".join(str(c).strip() for c in choices)))

    def _cmd_jump_to_cue(self, params):
        """Move the playhead to a locator, by index (time order) or name."""
        cues = sorted(self._song.cue_points, key=lambda c: c.time)
        if not cues:
            raise ValueError("The set has no locators")
        key = params.get("cue")
        if key is None:
            raise ValueError("Give cue: an index or a locator name")
        if isinstance(key, int) or str(key).strip().isdigit():
            i = int(key)
            if i < 0 or i >= len(cues):
                raise IndexError("locator %d out of range (%d locators)" % (i, len(cues)))
            cue = cues[i]
        else:
            matches = [c for c in cues if c.name == key] or [c for c in cues if c.name.lower() == str(key).lower()]
            if not matches:
                raise ValueError("No locator %r. Locators: %s" % (key, ", ".join(c.name for c in cues)))
            cue = matches[0]
        cue.jump()
        return {"jumped_to": cue.name, "time": float(cue.time)}

    def _cmd_stop_all_clips(self, params):
        self._song.stop_all_clips()
        return {"stopped": True}

    def _cmd_capture_midi(self, params):
        if not bool(getattr(self._song, "can_capture_midi", False)):
            raise ValueError("Nothing to capture: Live has no recently played MIDI")
        self._song.capture_midi()
        return {"captured": True}

    # --- notes by id ------------------------------------------------------

    def _midi_clip(self, params):
        track, tindex, clip, where = self._resolve_clip(params)
        if not getattr(clip, "is_midi_clip", False):
            raise ValueError("%s on %r is not a MIDI clip" % (where, track.name))
        return track, tindex, clip, where

    @staticmethod
    def _all_notes(clip):
        if hasattr(clip, "get_all_notes_extended"):
            return clip.get_all_notes_extended()
        return clip.get_notes_extended(0, 128, -1.0e6, 2.0e6)

    @staticmethod
    def _note_dict(n):
        d = {}
        for f in NOTE_FIELDS:
            if hasattr(n, f):
                v = getattr(n, f)
                d[f] = bool(v) if f == "mute" else (int(v) if f in ("note_id", "pitch") else float(v))
        return d

    def _cmd_get_notes(self, params):
        """All notes of a MIDI clip with their ids, probability and velocity
        deviation, sorted by time then pitch."""
        track, tindex, clip, where = self._midi_clip(params)
        notes = sorted((self._note_dict(n) for n in self._all_notes(clip)),
                       key=lambda d: (d.get("start_time", 0), d.get("pitch", 0)))
        return {"track": track.name, "where": where, "count": len(notes), "notes": notes}

    def _cmd_modify_notes(self, params):
        """Change existing notes in place by note_id (pitch, start_time,
        duration, velocity, mute, probability, velocity_deviation,
        release_velocity). Unknown ids or bad values change nothing."""
        track, tindex, clip, where = self._midi_clip(params)
        changes = params.get("notes") or []
        if not changes:
            raise ValueError("Give notes: [{note_id, field: value, ...}]")
        notes = self._all_notes(clip)
        by_id = dict((int(n.note_id), n) for n in notes)
        plan = []
        for ch in changes:
            if "note_id" not in ch:
                raise ValueError("every entry needs note_id")
            nid = int(ch["note_id"])
            if nid not in by_id:
                raise ValueError("note_id %d is not in this clip" % nid)
            for f, v in ch.items():
                if f == "note_id":
                    continue
                if f not in NOTE_FIELDS:
                    raise ValueError("unknown note field %r (fields: %s)" % (f, ", ".join(NOTE_FIELDS[1:])))
                v = self._check_note_value(f, v)
                plan.append((by_id[nid], f, v))
        for n, f, v in plan:
            setattr(n, f, v)
        clip.apply_note_modifications(notes)
        return {"track": track.name, "where": where, "modified": sorted(set(int(c["note_id"]) for c in changes))}

    @staticmethod
    def _check_note_value(field, v):
        if field == "pitch":
            v = int(v)
            if not 0 <= v <= 127:
                raise ValueError("pitch must be 0..127")
        elif field in ("velocity", "release_velocity"):
            v = float(v)
            if not 0 <= v <= 127:
                raise ValueError("%s must be 0..127" % field)
        elif field == "duration":
            v = float(v)
            if v <= 0:
                raise ValueError("duration must be > 0")
        elif field == "probability":
            v = float(v)
            if not 0 <= v <= 1:
                raise ValueError("probability must be 0..1")
        elif field == "velocity_deviation":
            v = float(v)
            if not -127 <= v <= 127:
                raise ValueError("velocity_deviation must be -127..127")
        elif field == "mute":
            v = bool(v)
        else:
            v = float(v)
        return v

    def _cmd_remove_notes(self, params):
        """Delete notes by note_id."""
        track, tindex, clip, where = self._midi_clip(params)
        ids = [int(i) for i in (params.get("note_ids") or [])]
        if not ids:
            raise ValueError("Give note_ids")
        present = set(int(n.note_id) for n in self._all_notes(clip))
        missing = [i for i in ids if i not in present]
        if missing:
            raise ValueError("note ids not in this clip: %s" % missing)
        clip.remove_notes_by_id(ids)
        return {"track": track.name, "where": where, "removed": ids}

    def _cmd_edit_clip(self, params):
        """quantize (grid + amount), duplicate_loop, or crop one clip."""
        track, tindex, clip, where = self._resolve_clip(params)
        action = str(params.get("action", "")).strip().lower()
        if action == "quantize":
            grid = self._choice_index(params.get("grid", "1/16"), NOTE_GRIDS, "grid")
            if grid == 0:
                raise ValueError("grid 'None' does not quantize")
            amount = float(params.get("amount", 1.0))
            if not 0 < amount <= 1:
                raise ValueError("amount must be in (0, 1]")
            clip.quantize(grid, amount)
        elif action == "duplicate_loop":
            if not getattr(clip, "is_midi_clip", False):
                raise ValueError("duplicate_loop works on MIDI clips only")
            clip.duplicate_loop()
        elif action == "crop":
            clip.crop()
        else:
            raise ValueError("action must be quantize, duplicate_loop or crop")
        return dict(self._clip_state(clip), track=track.name, where=where, action=action)

    def _cmd_create_locator(self, params):
        """Create (or rename) a named locator at a beat position.

        Replaces upstream's version, which moved the playhead and toggled the
        cue in one tick: Live applies the playhead move only when the tick
        ends, so the cue landed at the old position and the lookup failed.
        Here each step gets its own tick: move the playhead, toggle the cue,
        then find, name it and put the playhead back."""
        song = self._song
        target = float(params.get("time", 0.0))
        name = params.get("name")
        if target < 0:
            raise ValueError("time must be >= 0 beats")
        tol = 1e-3

        def find():
            for cue in song.cue_points:
                if abs(float(cue.time) - target) < tol:
                    return cue
            return None

        def finish(cue):
            if name:
                cue.name = str(name)
            return {"success": True, "time": float(cue.time), "name": cue.name}

        existing = find()
        if existing is not None:
            return finish(existing)
        if bool(song.is_playing):
            raise ValueError("Stop playback first: Live drops a locator where the moving playhead is")
        original = float(song.current_song_time)
        song.current_song_time = target

        def toggle():
            if abs(float(song.current_song_time) - target) > tol:
                song.current_song_time = original
                raise RuntimeError("Live did not move the playhead to %g (song length?)" % target)
            song.set_or_delete_cue()
            return Later(locate)

        def locate():
            cue = find()
            song.current_song_time = original
            if cue is None:
                raise RuntimeError("Failed to create cue at time %g" % target)
            return finish(cue)
        return Later(toggle)

    # --- 1.11.0: arrangement clips, clip edits, warp markers, envelopes ----

    def _cmd_create_arrangement_clip(self, params):
        """An empty MIDI clip (start_time + length) or an audio clip from a
        file (file_path + start_time) in the Arrangement."""
        track, track_type, tindex = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Arrangement clips go on regular tracks")
        start = float(params.get("start_time", 0.0))
        if start < 0:
            raise ValueError("start_time must be >= 0 beats")
        lane_i = params.get("take_lane")
        # A take lane has the same create_*_clip calls as its track.
        owner = self._take_lane(track, lane_i) if lane_i is not None else track
        before = len(list(owner.arrangement_clips))
        if params.get("file_path"):
            if not track.has_audio_input:
                raise ValueError("%r is a MIDI track; audio clips need an audio track" % track.name)
            made = owner.create_audio_clip(str(params["file_path"]), start)
            kind = "audio"
        else:
            if not track.has_midi_input:
                raise ValueError("%r is an audio track; give file_path for an audio clip, or use a MIDI track"
                                 % track.name)
            length = float(params.get("length", 4.0))
            if length <= 0:
                raise ValueError("length must be > 0 beats")
            made = owner.create_midi_clip(start, length)
            kind = "midi"
        name = params.get("name")
        if made is not None and name:
            made.name = str(name)

        def report():
            clips = list(owner.arrangement_clips)
            if made is None and len(clips) <= before:
                raise RuntimeError("Live did not create the clip (check the file path and that the spot is free)")
            index = min(range(len(clips)), key=lambda i: abs(float(clips[i].start_time) - start))
            if made is None and name:
                clips[index].name = str(name)
            out = dict(self._clip_state(clips[index]), track=track.name, track_index=tindex, kind=kind,
                       arrangement_index=index)
            if lane_i is not None:
                out["take_lane"] = int(lane_i)
            return out
        return Later(report)

    def _cmd_delete_arrangement_clip(self, params):
        """Delete one arrangement clip. expected_clip_name guards against a
        stale index."""
        if params.get("arrangement_index") is None:
            raise ValueError("Give arrangement_index (get_arrangement_clips lists them)")
        if params.get("expected_clip_name") is None:
            raise ValueError("Give expected_clip_name: the clip's current name, as a guard against a stale index")
        if params.get("take_lane") is not None:
            # Measured 2026-12-02 (Live 12.4.16): Track.delete_clip on a take
            # lane clip returns without error and deletes nothing.
            raise ValueError("Live's API can't delete a clip on a take lane: delete it in Live, or Ctrl+Z "
                             "right after creating it")
        track, tindex, clip, where = self._resolve_clip(params)
        if str(params["expected_clip_name"]) != clip.name:
            raise ValueError("expected_clip_name %r does not match %s, which is %r"
                             % (params["expected_clip_name"], where, clip.name))
        st = self._clip_state(clip)
        before = len(list(track.arrangement_clips))
        track.delete_clip(clip)

        def report():
            remaining = len(list(track.arrangement_clips))
            if remaining >= before:
                raise RuntimeError("Live did not delete %s (%r)" % (where, st.get("name")))
            return {"track": track.name, "deleted": st.get("name"), "start_time": st.get("start_time"),
                    "remaining": remaining}
        return Later(report)

    def _cmd_edit_notes(self, params):
        """Note edits Live does in one step: quantize_pitch, duplicate_region,
        duplicate_notes (by id)."""
        track, tindex, clip, where = self._midi_clip(params)
        action = str(params.get("action", "")).strip().lower()
        before = len(list(self._all_notes(clip)))
        if action == "quantize_pitch":
            pitch = self._check_note_value("pitch", params.get("pitch", -1))
            grid = self._choice_index(params.get("grid", "1/16"), NOTE_GRIDS, "grid")
            if grid == 0:
                raise ValueError("grid 'None' does not quantize")
            amount = float(params.get("amount", 1.0))
            if not 0 < amount <= 1:
                raise ValueError("amount must be in (0, 1]")
            clip.quantize_pitch(pitch, grid, amount)
        elif action == "duplicate_region":
            start, length = float(params.get("region_start", 0.0)), params.get("region_length")
            if length is None or float(length) <= 0:
                raise ValueError("region_length must be > 0 beats")
            if params.get("destination_time") is None:
                raise ValueError("Give destination_time (beats)")
            pitch = int(params.get("pitch", -1))
            if pitch != -1:
                self._check_note_value("pitch", pitch)
            transpose = int(params.get("transpose", 0))
            clip.duplicate_region(start, float(length), float(params["destination_time"]), pitch, transpose)
        elif action == "duplicate_notes":
            ids = [int(i) for i in (params.get("note_ids") or [])]
            if not ids:
                raise ValueError("Give note_ids")
            present = set(int(n.note_id) for n in self._all_notes(clip))
            missing = [i for i in ids if i not in present]
            if missing:
                raise ValueError("note ids not in this clip: %s" % missing)
            spec = {"note_ids": ids}
            if params.get("destination_time") is not None:
                spec["destination_time"] = float(params["destination_time"])
            if params.get("transpose"):
                spec["transposition_amount"] = int(params["transpose"])
            clip.duplicate_notes_by_id(spec)
        else:
            raise ValueError("action must be quantize_pitch, duplicate_region or duplicate_notes")
        return Later(lambda: {"track": track.name, "where": where, "action": action, "notes_before": before,
                              "notes_after": len(list(self._all_notes(clip)))})

    @staticmethod
    def _warp_markers(clip):
        out = []
        for m in clip.warp_markers:
            if isinstance(m, dict):
                out.append({"beat_time": float(m["beat_time"]), "sample_time": float(m["sample_time"])})
            else:
                out.append({"beat_time": float(m.beat_time), "sample_time": float(m.sample_time)})
        return out

    def _audio_clip(self, params):
        track, tindex, clip, where = self._resolve_clip(params)
        if not getattr(clip, "is_audio_clip", False):
            raise ValueError("%s on %r is not an audio clip" % (where, track.name))
        return track, tindex, clip, where

    def _cmd_get_warp_markers(self, params):
        """Warp markers of an audio clip: beat_time (beats) and sample_time
        (seconds into the file)."""
        track, tindex, clip, where = self._audio_clip(params)
        st = {"track": track.name, "where": where}
        self._read(st, "warping", lambda: bool(clip.warping))
        self._read(st, "sample_length_seconds", lambda: float(clip.sample_length) / float(clip.sample_rate))
        self._read(st, "warp_markers", lambda: self._warp_markers(clip))
        return st

    @staticmethod
    def _sample_time_at(markers, beat):
        """Where the audio is at `beat` under the current warping: linear between
        the surrounding markers, the nearest segment extended past the ends."""
        pts = sorted((m["beat_time"], m["sample_time"]) for m in markers)
        if len(pts) < 2:
            raise ValueError("Give sample_time: the clip has fewer than two warp markers to interpolate from")
        for (b0, s0), (b1, s1) in zip(pts, pts[1:]):
            if beat <= b1 or (b1, s1) == pts[-1]:
                if b1 == b0:
                    return s0
                return s0 + (s1 - s0) * (beat - b0) / (b1 - b0)
        return pts[-1][1]

    @staticmethod
    def _make_warp_marker(beat_time, sample_time):
        """Live.Clip.WarpMarker(sample_time, beat_time): positional, both
        required (measured 2026-11-20). Falls back to the Max-style dict
        outside Live."""
        try:
            import Live  # only inside Live
            cls = Live.Clip.WarpMarker
        except Exception:
            cls = None
        if cls is not None:
            return cls(float(sample_time), float(beat_time))
        return {"beat_time": beat_time, "sample_time": sample_time}

    def _cmd_edit_warp_markers(self, params):
        """add (beat_time, optional sample_time), move (beat_time + distance)
        or remove (beat_time) one warp marker of a warped audio clip."""
        track, tindex, clip, where = self._audio_clip(params)
        if not bool(clip.warping):
            raise ValueError("%s is not warped; turn warping on first (set_clip_properties warping=true)" % where)
        action = str(params.get("action", "")).strip().lower()
        if params.get("beat_time") is None:
            raise ValueError("Give beat_time")
        beat = float(params["beat_time"])
        before = self._warp_markers(clip)
        beats = [m["beat_time"] for m in before]
        if action == "add":
            if any(abs(b - beat) < 1e-6 for b in beats):
                raise ValueError("There is already a warp marker at beat %g" % beat)
            sample_time = params.get("sample_time")
            if sample_time is None:
                sample_time = self._sample_time_at(before, beat)  # keep the current timing
            sample_time = float(sample_time)
            # sample_length is in samples; warp marker sample_time is in seconds.
            length = float(clip.sample_length) / float(clip.sample_rate)
            if sample_time < 0 or sample_time > length:
                raise ValueError("sample_time %.3f is outside the sample (0..%.3f)" % (sample_time, length))
            clip.add_warp_marker(self._make_warp_marker(beat, sample_time))
        elif action in ("move", "remove"):
            match = [b for b in beats if abs(b - beat) < 1e-6]
            if not match:
                raise ValueError("No warp marker at beat %g. Markers at: %s" % (beat, ", ".join("%g" % b for b in beats)))
            if action == "move":
                if params.get("distance") is None:
                    raise ValueError("Give distance (beats, negative moves left)")
                clip.move_warp_marker(match[0], float(params["distance"]))
            else:
                clip.remove_warp_marker(match[0])
        else:
            raise ValueError("action must be add, move or remove")
        def report():
            after = self._warp_markers(clip)
            out = {"track": track.name, "where": where, "action": action, "before": before, "after": after}
            if after == before:
                out["warning"] = "Live did not change the warp markers (the position may be invalid)"
            return out
        return Later(report)

    def _envelope_target(self, track, track_type, params):
        """(label, DeviceParameter) for a clip envelope: mixer volume/pan/send,
        or a device parameter (device path + parameter)."""
        mixer = params.get("mixer")
        if mixer is not None:
            key = str(mixer).strip().lower()
            if key == "volume":
                return "Mixer Volume", track.mixer_device.volume
            if key in ("pan", "panning"):
                return "Mixer Pan", track.mixer_device.panning
            if key.startswith("send"):
                sends = list(track.mixer_device.sends)
                i = self._send_index(key[4:].strip(" _") or "0", len(sends))
                return "Send %s" % chr(ord("A") + i), sends[i]
            raise ValueError("mixer must be volume, pan or send A/B/...")
        if params.get("device") is None or params.get("parameter") is None:
            raise ValueError("Give mixer (volume, pan, send A) or device + parameter")
        device, _parent, _i = self._device_container(track, params["device"])
        _pi, param = self._find_parameter(device, params["parameter"])
        return "%s: %s" % (device.name, param.name), param

    def _cmd_get_clip_envelope(self, params):
        """Sample one clip envelope at `points` evenly spaced times across the
        clip's loop (or markers). Session clips only have editable envelopes."""
        track, tindex, clip, where = self._resolve_clip(params)
        label, param = self._envelope_target(track, "track", params)
        env = clip.automation_envelope(param)
        out = {"track": track.name, "where": where, "target": label, "has_envelope": env is not None}
        if env is None:
            return out
        n = min(max(int(params.get("points", 17)), 2), 256)
        start = float(clip.loop_start if clip.looping else clip.start_marker)
        end = float(clip.loop_end if clip.looping else clip.end_marker)
        samples = []
        for k in range(n):
            t = start + (end - start) * k / (n - 1)
            v = float(env.value_at_time(t))
            s = {"time": round(t, 6), "value": v}
            try:
                s["display"] = param.str_for_value(v)
            except Exception:
                pass
            samples.append(s)
        out["samples"] = samples
        return out

    def _cmd_set_clip_envelope(self, params):
        """Write steps into a clip envelope: points [{time, value | display, length}].
        Each step holds its value for `length` beats (default up to the next point)."""
        track, tindex, clip, where = self._resolve_clip(params)
        if getattr(clip, "is_arrangement_clip", False):
            raise ValueError("Arrangement clip envelopes can't be written through the API; use a Session clip")
        label, param = self._envelope_target(track, "track", params)
        points = params.get("points") or []
        if not points:
            raise ValueError("Give points: [{time, value or display, length?}]")
        end = float(clip.loop_end if clip.looping else clip.end_marker)
        plan = []
        for k, p in enumerate(sorted(points, key=lambda p: float(p.get("time", 0)))):
            if p.get("time") is None:
                raise ValueError("every point needs time")
            t = float(p["time"])
            if (p.get("value") is None) == (p.get("display") is None):
                raise ValueError("point at %g: give exactly one of value or display" % t)
            v = float(p["value"]) if p.get("value") is not None else self._value_for_display(param, p["display"])
            if v < float(param.min) - 1e-9 or v > float(param.max) + 1e-9:
                raise ValueError("point at %g: %.4f is outside %.4f..%.4f" % (t, v, param.min, param.max))
            plan.append([t, v, p.get("length")])
        for k, step in enumerate(plan):
            if step[2] is None:
                nxt = plan[k + 1][0] if k + 1 < len(plan) else end
                step[2] = max(nxt - step[0], 1e-3)
            step[2] = float(step[2])
            if step[2] <= 0:
                raise ValueError("point at %g: length must be > 0" % step[0])
        env = clip.automation_envelope(param)
        created = False
        if env is None:
            env = clip.create_automation_envelope(param)
            created = True
        if params.get("clear_first"):
            clip.clear_envelope(param)
            env = clip.create_automation_envelope(param)
        for t, v, length in plan:
            env.insert_step(t, length, v)
        return {"track": track.name, "where": where, "target": label, "created": created,
                "steps": [{"time": t, "length": length, "value": v} for t, v, length in plan]}

    def _cmd_clear_clip_envelope(self, params):
        """Remove one clip envelope (mixer or device + parameter), or all of
        them with all=true."""
        track, tindex, clip, where = self._resolve_clip(params)
        if params.get("all"):
            had = bool(getattr(clip, "has_envelopes", True))
            clip.clear_all_envelopes()
            return {"track": track.name, "where": where, "cleared": "all", "had_envelopes": had}
        label, param = self._envelope_target(track, "track", params)
        if clip.automation_envelope(param) is None:
            raise ValueError("%s has no envelope for %s" % (where, label))
        clip.clear_envelope(param)
        return {"track": track.name, "where": where, "cleared": label}

    # --- 1.11.0: devices by name, plugin presets ------------------------

    def _cmd_insert_device(self, params):
        """Insert a native Live device by its UI name (Utility, EQ Eight,
        Compressor, Drift, ...) on a track or inside a rack chain (chain path
        such as '0/1' = device 0, chain 1). Live 12.3+; no plugins or M4L."""
        track, track_type, tindex = self._resolve_track(params)
        name = str(params.get("device_name") or "").strip()
        if not name:
            raise ValueError("Give device_name as Live shows it, e.g. 'Utility' or 'EQ Eight'")
        target, where = track, track.name
        chain_path = params.get("chain")
        if chain_path not in (None, ""):
            parts = [p for p in str(chain_path).replace(".", "/").split("/") if p != ""]
            if len(parts) % 2 != 0:
                raise ValueError("chain %r: use 'rack/chain', e.g. '0/1' (device 0, chain 1)" % (chain_path,))
            rack, _p, _i = self._device_container(track, "/".join(parts[:-1]))
            chains = list(getattr(rack, "chains", []) or [])
            c = int(parts[-1])
            if c < 0 or c >= len(chains):
                raise IndexError("chain %d out of range (%d chains)" % (c, len(chains)))
            target, where = chains[c], "%s > %s > %s" % (track.name, rack.name, chains[c].name)
        if not hasattr(target, "insert_device"):
            raise RuntimeError("This Live version has no insert_device (needs Live 12.3+)")
        count = len(list(target.devices))
        index = params.get("index")
        if index is None:
            target.insert_device(name)
        else:
            index = int(index)
            if index < 0 or index > count:
                raise IndexError("index %d out of range (0..%d)" % (index, count))
            target.insert_device(name, index)
        return Later(lambda: {"inserted": name, "into": where, "devices": [d.name for d in target.devices]})

    def _cmd_set_plugin_preset(self, params):
        """Select a plugin's preset by index or name (VST/AU presets the
        plugin exposes; get_device_chain lists them)."""
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        presets = [str(p) for p in getattr(device, "presets", None) or []]
        if not hasattr(device, "selected_preset_index"):
            raise ValueError("%r is not a plugin" % device.name)
        if not presets:
            raise ValueError("%r exposes no presets" % device.name)
        want = params.get("preset")
        if want is None:
            raise ValueError("Give preset: an index or a name")
        if isinstance(want, int) or str(want).strip().isdigit():
            i = int(want)
            if i < 0 or i >= len(presets):
                raise IndexError("preset %d out of range (%d presets)" % (i, len(presets)))
        else:
            low = [p.lower() for p in presets]
            if str(want).strip().lower() not in low:
                raise ValueError("No preset %r. Presets: %s" % (want, ", ".join(presets[:50])))
            i = low.index(str(want).strip().lower())
        before = int(device.selected_preset_index)
        device.selected_preset_index = i
        return {"device": path, "device_name": device.name, "before": presets[before] if 0 <= before < len(presets) else None,
                "after": presets[i], "index": i}

    # --- 1.11.0: racks, chains, drum pads --------------------------------

    def _rack(self, params):
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        if not getattr(device, "can_have_chains", False):
            raise ValueError("%r is not a rack" % device.name)
        return track, device, path

    @staticmethod
    def _is_drum_rack(rack):
        """Live raises (not False) when has_drum_pads is read on a non-drum rack
        (measured 2026-11-20: "Only drum racks can have pads!")."""
        try:
            return bool(rack.has_drum_pads)
        except Exception:
            return False

    def _chain_state(self, chain, index, drum=False):
        c = {"index": index}
        self._read(c, "name", lambda: chain.name)
        self._read(c, "mute", lambda: bool(chain.mute))
        self._read(c, "solo", lambda: bool(chain.solo))
        self._read(c, "color_index", lambda: int(chain.color_index))
        self._read(c, "devices", lambda: [d.name for d in chain.devices])
        mixer = getattr(chain, "mixer_device", None)
        if mixer is not None:
            self._read(c, "volume", lambda: str(mixer.volume))
            self._read(c, "pan", lambda: str(mixer.panning))
        if drum:
            for key in ("in_note", "out_note", "choke_group"):
                if hasattr(chain, key):
                    self._read(c, key, lambda k=key: int(getattr(chain, k)))
        return c

    def _cmd_get_rack(self, params):
        """A rack's macros (name, value as shown, mapped or not), variations,
        chains with their mixer, return chains, and Drum Rack pads."""
        track, rack, path = self._rack(params)
        out = {"track": track.name, "device": path, "name": rack.name}
        self._read(out, "visible_macro_count", lambda: int(rack.visible_macro_count))
        self._read(out, "variation_count", lambda: int(rack.variation_count))
        self._read(out, "selected_variation_index", lambda: int(rack.selected_variation_index))
        self._read(out, "has_macro_mappings", lambda: bool(rack.has_macro_mappings))
        visible = out.get("visible_macro_count") or 8
        macros = []
        for i, p in enumerate(list(rack.parameters)[1:1 + visible]):
            m = {"index": i + 1}
            self._read(m, "name", lambda p=p: p.name)
            self._read(m, "display", lambda p=p: str(p))
            self._read(m, "value", lambda p=p: float(p.value))
            m["mapped"] = not str(m.get("name", "")).startswith("Macro ")
            macros.append(m)
        out["macros"] = macros
        drum = self._is_drum_rack(rack)
        out["is_drum_rack"] = drum
        out["chains"] = [self._chain_state(c, i, drum) for i, c in enumerate(rack.chains)]
        out["return_chains"] = [self._chain_state(c, i) for i, c in enumerate(getattr(rack, "return_chains", []) or [])]
        if drum:
            pads = []
            include_empty = bool(params.get("include_empty_pads", False))
            for pad in rack.drum_pads:
                chains = list(pad.chains)
                if not chains and not include_empty:
                    continue
                p = {"note": int(pad.note), "name": pad.name, "mute": bool(pad.mute), "solo": bool(pad.solo),
                     "chain_count": len(chains)}
                if chains:
                    p["devices"] = [d.name for d in chains[0].devices]
                pads.append(p)
            out["drum_pads"] = pads
        return out

    def _cmd_rack_macros(self, params):
        """add_macro, remove_macro, randomize, store_variation,
        recall_variation (variation index) or recall_last_variation."""
        track, rack, path = self._rack(params)
        action = str(params.get("action", "")).strip().lower()
        if action == "add_macro":
            if int(rack.visible_macro_count) >= 16:
                raise ValueError("All 16 macros are already visible")
            rack.add_macro()
        elif action == "remove_macro":
            if int(rack.visible_macro_count) <= 1:
                raise ValueError("Only one macro left")
            rack.remove_macro()
        elif action == "randomize":
            rack.randomize_macros()
        elif action == "store_variation":
            rack.store_variation()
        elif action == "recall_variation":
            i = int(params.get("variation", -1))
            if i < 0 or i >= int(rack.variation_count):
                raise IndexError("variation %d out of range (%d variations)" % (i, int(rack.variation_count)))
            rack.selected_variation_index = i
            rack.recall_selected_variation()
        elif action == "recall_last_variation":
            if int(rack.variation_count) == 0:
                raise ValueError("This rack has no variations")
            rack.recall_last_used_variation()
        else:
            raise ValueError("action must be add_macro, remove_macro, randomize, store_variation, "
                             "recall_variation or recall_last_variation")
        return Later(lambda: {"track": track.name, "device": path, "action": action,
                              "visible_macro_count": int(rack.visible_macro_count),
                              "variation_count": int(rack.variation_count),
                              "selected_variation_index": int(rack.selected_variation_index)})

    def _cmd_delete_rack_variation(self, params):
        """Delete one stored macro variation by index."""
        track, rack, path = self._rack(params)
        i = int(params.get("variation", -1))
        count = int(rack.variation_count)
        if i < 0 or i >= count:
            raise IndexError("variation %d out of range (%d variations)" % (i, count))
        rack.selected_variation_index = i
        rack.delete_selected_variation()
        return Later(lambda: {"track": track.name, "device": path, "deleted": i,
                              "variation_count": int(rack.variation_count)})

    def _cmd_insert_rack_chain(self, params):
        """Add an empty chain to a rack at index (default: the end). Live 12.3+."""
        track, rack, path = self._rack(params)
        if self._is_drum_rack(rack):
            raise ValueError("Drum Rack chains belong to pads; use copy_drum_pad or load onto a pad")
        count = len(list(rack.chains))
        index = params.get("index")
        if index is None:
            rack.insert_chain()
        else:
            index = int(index)
            if index < 0 or index > count:
                raise IndexError("index %d out of range (0..%d)" % (index, count))
            rack.insert_chain(index)
        def report():
            chains = list(rack.chains)
            if len(chains) <= count:
                raise RuntimeError("Live did not add a chain")
            if params.get("name"):
                chains[count if index is None else index].name = str(params["name"])
            return {"track": track.name, "device": path, "chains": [c.name for c in rack.chains]}
        return Later(report)

    def _cmd_set_rack_chain(self, params):
        """Name, mute, solo, color, volume (volume_db), pan of one rack chain;
        in_note/out_note/choke_group on Drum Rack chains."""
        track, rack, path = self._rack(params)
        chains = list(rack.chains)
        if params.get("chain") is None:
            raise ValueError("Give chain (index)")
        c = int(params["chain"])
        if c < 0 or c >= len(chains):
            raise IndexError("chain %d out of range (%d chains)" % (c, len(chains)))
        chain = chains[c]
        drum = self._is_drum_rack(rack)
        before = self._chain_state(chain, c, drum)
        writes = []
        if params.get("name") is not None:
            writes.append(("name", str(params["name"])))
        for key in ("mute", "solo"):
            if params.get(key) is not None:
                writes.append((key, bool(params[key])))
        if params.get("color_index") is not None:
            ci = int(params["color_index"])
            if not 0 <= ci <= 69:
                raise ValueError("color_index must be 0..69")
            writes.append(("color_index", ci))
        for key, lo, hi in (("in_note", 0, 127), ("out_note", 0, 127), ("choke_group", 0, 16)):
            if params.get(key) is not None:
                if not drum or not hasattr(chain, key):
                    raise ValueError("%s only exists on Drum Rack chains" % key)
                v = int(params[key])
                if not lo <= v <= hi:
                    raise ValueError("%s must be %d..%d" % (key, lo, hi))
                writes.append((key, v))
        param_writes = []
        mixer = getattr(chain, "mixer_device", None)
        if mixer is None and (params.get("volume_db") is not None or params.get("pan") is not None):
            raise ValueError("This chain has no mixer")
        if params.get("volume_db") is not None:
            param_writes.append(("volume", mixer.volume, self._value_for_db(mixer.volume, float(params["volume_db"]))))
        if params.get("pan") is not None:
            pan = float(params["pan"])
            if not -1 <= pan <= 1:
                raise ValueError("pan must be -1..1")
            param_writes.append(("pan", mixer.panning, pan))
        if not writes and not param_writes:
            raise ValueError("Nothing to set")
        for key, v in writes:
            setattr(chain, key, v)
        for label, param, v in param_writes:
            self._set_param(param, v, label)
        changed = [k for k, _ in writes] + [k for k, _p, _v in param_writes]
        return Later(lambda: {"track": track.name, "device": path, "chain": c, "changed": changed,
                              "before": before, "after": self._chain_state(chain, c, drum)})

    def _drum_rack(self, params):
        track, rack, path = self._rack(params)
        if not self._is_drum_rack(rack):
            raise ValueError("%r is not a Drum Rack" % rack.name)
        return track, rack, path

    @staticmethod
    def _pad_index(value, what):
        """A pad by MIDI note: 36, or a name such as C1 (Live: C1 = 36)."""
        s = str(value).strip()
        if s.lstrip("-").isdigit():
            n = int(s)
        else:
            m = re.match(r"^([A-Ga-g])([#b]?)(-?\d+)$", s)
            if not m:
                raise ValueError("%s %r: give a MIDI note number (36) or a name (C1)" % (what, value))
            base = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}[m.group(1).upper()]
            base += {"#": 1, "b": -1, "": 0}[m.group(2)]
            n = base + (int(m.group(3)) + 2) * 12
        if not 0 <= n <= 127:
            raise ValueError("%s %r is outside 0..127" % (what, value))
        return n

    def _cmd_set_drum_pad(self, params):
        """Rename, mute or solo one Drum Rack pad (by note: 36 or C1)."""
        track, rack, path = self._drum_rack(params)
        n = self._pad_index(params.get("pad"), "pad")
        pad = list(rack.drum_pads)[n]
        writes = []
        if params.get("name") is not None:
            # DrumPad.name has no setter (measured 2026-11-20); a pad shows its
            # first chain's name, so rename that.
            chains = list(pad.chains)
            if not chains:
                raise ValueError("pad %d is empty; an empty pad has no name to set" % n)
            writes.append((chains[0], "name", str(params["name"])))
        for key in ("mute", "solo"):
            if params.get(key) is not None:
                if not list(pad.chains):
                    # Live ignores mute/solo on an empty pad (measured 2026-11-20).
                    raise ValueError("pad %d is empty; there is nothing to %s" % (n, key))
                writes.append((pad, key, bool(params[key])))
        if not writes:
            raise ValueError("Nothing to set: give name, mute or solo")
        for obj, key, v in writes:
            setattr(obj, key, v)

        def report():
            out = {"track": track.name, "device": path, "pad": n, "name": pad.name,
                   "mute": bool(pad.mute), "solo": bool(pad.solo)}
            off = [k for o, k, v in writes if o is pad and out[k] != v]
            if off:
                out["warning"] = "Live did not apply %s" % ", ".join(off)
            return out
        return Later(report)

    def _cmd_copy_drum_pad(self, params):
        """Copy everything on one Drum Rack pad to another. Refuses to
        overwrite a pad that has content unless overwrite=true."""
        track, rack, path = self._drum_rack(params)
        src = self._pad_index(params.get("source"), "source")
        dst = self._pad_index(params.get("destination"), "destination")
        if src == dst:
            raise ValueError("source and destination are the same pad")
        pads = list(rack.drum_pads)
        if not list(pads[src].chains):
            raise ValueError("source pad %d is empty" % src)
        if list(pads[dst].chains) and not params.get("overwrite"):
            raise ValueError("destination pad %d (%s) has content; pass overwrite=true to replace it"
                             % (dst, pads[dst].name))
        rack.copy_pad(src, dst)
        return Later(lambda: {"track": track.name, "device": path, "source": src, "destination": dst,
                              "destination_name": list(rack.drum_pads)[dst].name})

    def _cmd_clear_drum_pad(self, params):
        """Delete everything on one Drum Rack pad. expected_pad_name guards
        against the wrong note."""
        track, rack, path = self._drum_rack(params)
        n = self._pad_index(params.get("pad"), "pad")
        pad = list(rack.drum_pads)[n]
        if params.get("expected_pad_name") is None:
            raise ValueError("Give expected_pad_name: the pad's current name")
        if str(params["expected_pad_name"]) != pad.name:
            raise ValueError("expected_pad_name %r does not match pad %d, which is %r"
                             % (params["expected_pad_name"], n, pad.name))
        if not list(pad.chains):
            raise ValueError("pad %d is already empty" % n)
        pad.delete_all_chains()
        return {"track": track.name, "device": path, "cleared": n}

    # --- 1.11.0: Simpler --------------------------------------------------

    def _simpler(self, params):
        track, track_type, tindex, device, parent, dindex, path = self._resolve_device(params)
        if getattr(device, "class_name", "") != "OriginalSimpler":
            raise ValueError("%r is not a Simpler" % device.name)
        return track, device, path

    def _simpler_state(self, dev):
        st = {}
        self._read(st, "playback_mode", lambda: SIMPLER_MODES[int(dev.playback_mode)])
        self._read(st, "voices", lambda: int(dev.voices))
        self._read(st, "retrigger", lambda: bool(dev.retrigger))
        self._read(st, "multi_sample_mode", lambda: bool(dev.multi_sample_mode))
        sample = getattr(dev, "sample", None)
        if sample is None:
            st["sample"] = None
            return st
        s = {}
        for key, fn in (("file_path", lambda: str(sample.file_path)), ("length", lambda: int(sample.length)),
                        ("sample_rate", lambda: int(sample.sample_rate)),
                        ("start_marker", lambda: int(sample.start_marker)),
                        ("end_marker", lambda: int(sample.end_marker)),
                        ("gain_display", lambda: str(sample.gain_display_string())),
                        ("warping", lambda: bool(sample.warping)),
                        ("warp_mode", lambda: WARP_MODES.get(int(sample.warp_mode), str(sample.warp_mode))),
                        ("slicing_style", lambda: SLICING_STYLES[int(sample.slicing_style)]),
                        ("slices", lambda: [int(x) for x in sample.slices])):
            self._read(s, key, fn)
        st["sample"] = s
        return st

    def _cmd_get_simpler(self, params):
        """Simpler's mode, voices and sample: file, markers (in samples),
        warping, slicing style and slice positions."""
        track, dev, path = self._simpler(params)
        return dict(self._simpler_state(dev), track=track.name, device=path, name=dev.name)

    def _cmd_edit_simpler(self, params):
        """Simpler actions: set (playback_mode, slicing_style, voices,
        retrigger), crop, reverse, warp_as (beats), warp_double, warp_half,
        replace_sample (file_path), insert_slice / remove_slice (time in
        samples), clear_slices, reset_slices."""
        track, dev, path = self._simpler(params)
        action = str(params.get("action", "")).strip().lower()
        sample = getattr(dev, "sample", None)
        needs_sample = action not in ("set", "replace_sample")
        if needs_sample and sample is None:
            raise ValueError("Simpler has no sample loaded")
        if action == "set":
            writes = []
            if params.get("playback_mode") is not None:
                writes.append((dev, "playback_mode", self._choice_index(params["playback_mode"], SIMPLER_MODES,
                                                                        "playback_mode")))
            if params.get("slicing_style") is not None:
                if sample is None:
                    raise ValueError("Simpler has no sample loaded")
                writes.append((sample, "slicing_style", self._choice_index(params["slicing_style"], SLICING_STYLES,
                                                                           "slicing_style")))
            if params.get("voices") is not None:
                v = int(params["voices"])
                if not 1 <= v <= 32:
                    raise ValueError("voices must be 1..32")
                writes.append((dev, "voices", v))
            if params.get("retrigger") is not None:
                writes.append((dev, "retrigger", bool(params["retrigger"])))
            if not writes:
                raise ValueError("Nothing to set: give playback_mode, slicing_style, voices or retrigger")
            for obj, key, v in writes:
                setattr(obj, key, v)
        elif action in ("crop", "reverse", "warp_double", "warp_half"):
            if action.startswith("warp_") and not bool(getattr(dev, "can_" + action, True)):
                raise ValueError("Live can't %s this sample now" % action.replace("_", " "))
            getattr(dev, action)()
        elif action == "warp_as":
            beats = int(params.get("beats", 0))
            if beats <= 0:
                raise ValueError("Give beats > 0")
            if not bool(getattr(dev, "can_warp_as", True)):
                raise ValueError("Live can't warp this sample as beats now")
            dev.warp_as(beats)
        elif action == "replace_sample":
            fp = str(params.get("file_path") or "")
            if not fp:
                raise ValueError("Give file_path (a Windows path under Wine, e.g. Z:\\home\\...\\kick.wav)")
            dev.replace_sample(fp)
        elif action in ("insert_slice", "remove_slice"):
            if params.get("time") is None:
                raise ValueError("Give time (in samples)")
            t = int(params["time"])
            if not 0 <= t <= int(sample.length):
                raise ValueError("time %d is outside the sample (0..%d)" % (t, int(sample.length)))
            slices = [int(x) for x in sample.slices]
            if action == "remove_slice" and t not in slices:
                raise ValueError("No slice at %d. Slices: %s" % (t, slices[:64]))
            getattr(sample, action)(t)
        elif action in ("clear_slices", "reset_slices"):
            getattr(sample, action)()
        else:
            raise ValueError("action must be set, crop, reverse, warp_as, warp_double, warp_half, replace_sample, "
                             "insert_slice, remove_slice, clear_slices or reset_slices")
        return Later(lambda: dict(self._simpler_state(dev), track=track.name, device=path, action=action))

    # ---- 1.12.0: selection and views --------------------------------------

    @staticmethod
    def _same(a, b):
        """Live hands out a new wrapper per read, so `is` never matches. Compare
        the underlying object pointer when Live exposes it, else equality."""
        if a is None or b is None:
            return False
        pa, pb = getattr(a, "_live_ptr", None), getattr(b, "_live_ptr", None)
        if pa is not None and pb is not None:
            return pa == pb
        return a == b

    def _locate_track(self, track):
        if track is None:
            return None
        for t, tt, i in self._all_tracks():
            if self._same(t, track):
                return {"track_type": tt, "index": i, "name": t.name}
        return {"name": getattr(track, "name", None)}

    def _device_path(self, container, device, prefix=""):
        """The rack path ("0/1/2") of device inside a track or chain, or None."""
        for i, d in enumerate(container.devices):
            p = prefix + str(i)
            if self._same(d, device):
                return p
            try:
                chains = list(getattr(d, "chains", []) or [])
            except Exception:
                chains = []
            for ci, ch in enumerate(chains):
                found = self._device_path(ch, device, "%s/%d/" % (p, ci))
                if found:
                    return found
        return None

    def _locate_clip(self, clip):
        if clip is None:
            return None
        out = {"name": clip.name}
        is_arr = bool(getattr(clip, "is_arrangement_clip", False))
        parent = getattr(clip, "canonical_parent", None)
        track = parent if is_arr else getattr(parent, "canonical_parent", None)
        loc = self._locate_track(track)
        if loc:
            out["track"] = loc
        if loc and loc.get("track_type") == "track":
            t = self._song.tracks[loc["index"]]
            if is_arr:
                for i, c in enumerate(t.arrangement_clips):
                    if self._same(c, clip):
                        out["arrangement_index"] = i
                        break
                else:
                    for li, lane in enumerate(getattr(t, "take_lanes", []) or []):
                        for i, c in enumerate(lane.arrangement_clips):
                            if self._same(c, clip):
                                out["take_lane"], out["arrangement_index"] = li, i
            else:
                for i, s in enumerate(t.clip_slots):
                    if self._same(s, parent):
                        out["clip_index"] = i
                        break
        return out

    def _locate_slot(self, slot):
        if slot is None:
            return None
        loc = self._locate_track(getattr(slot, "canonical_parent", None))
        out = {"track": loc, "has_clip": bool(slot.has_clip)}
        if loc and loc.get("track_type") == "track":
            for i, s in enumerate(self._song.tracks[loc["index"]].clip_slots):
                if self._same(s, slot):
                    out["clip_index"] = i
        return out

    def _view_state(self):
        v = self._song.view
        st = {}
        sel = getattr(v, "selected_track", None)
        self._read(st, "selected_track", lambda: self._locate_track(sel))

        def scene():
            s = v.selected_scene
            for i, x in enumerate(self._song.scenes):
                if self._same(x, s):
                    return {"index": i, "name": x.name}
            return None
        self._read(st, "selected_scene", scene)
        self._read(st, "detail_clip", lambda: self._locate_clip(v.detail_clip))
        self._read(st, "highlighted_clip_slot", lambda: self._locate_slot(v.highlighted_clip_slot))

        def device():
            d = sel.view.selected_device if sel is not None else None
            if d is None:
                return None
            return {"name": d.name, "device": self._device_path(sel, d)}
        self._read(st, "selected_device", device)

        def parameter():
            p = v.selected_parameter
            if p is None:
                return None
            return {"name": p.name, "device": getattr(p.canonical_parent, "name", None), "display": str(p)}
        self._read(st, "selected_parameter", parameter)
        self._read(st, "selected_chain", lambda: v.selected_chain.name if v.selected_chain is not None else None)
        self._read(st, "follow_song", lambda: bool(v.follow_song))
        self._read(st, "draw_mode", lambda: bool(v.draw_mode))
        if sel is not None:
            self._read(st, "selected_track_collapsed", lambda: bool(sel.view.is_collapsed))
        app_view = self.application().view
        self._read(st, "focused_view", lambda: str(app_view.focused_document_view))
        self._read(st, "visible_views", lambda: [n for n in MAIN_VIEWS if app_view.is_view_visible(n)])
        self._read(st, "hot_swap", lambda: bool(app_view.browse_mode))
        return st

    def _cmd_get_view(self, params):
        """What Live shows and has selected: track, scene, clip in Detail View,
        highlighted slot, device, parameter, chain; Follow and Draw Mode; which
        main views are visible."""
        return self._view_state()

    def _cmd_set_view(self, params):
        """Select a track, scene, clip or device, show/focus/hide a view, set
        Follow, Draw Mode, and collapse a track or device. Nothing in the set
        changes; Jeremy's selection does."""
        v = self._song.view
        app_view = self.application().view
        done = []
        track = None
        for key in ("show", "focus", "hide"):
            if params.get(key) is not None:
                self._choice_index(params[key], MAIN_VIEWS, key)
        if params.get("track_index") is not None or params.get("track_type") == "master":
            track, _track_type, _tindex = self._resolve_track(params)
        if params.get("scene_index") is not None:
            scenes = list(self._song.scenes)
            i = int(params["scene_index"])
            if not 0 <= i < len(scenes):
                raise IndexError("scene %d out of range (%d scenes)" % (i, len(scenes)))
            v.selected_scene = scenes[i]
            done.append("scene")
        if track is not None:
            v.selected_track = track
            done.append("track")
        if params.get("clip_index") is not None or params.get("arrangement_index") is not None:
            if track is None:
                raise ValueError("Give track_index with clip_index or arrangement_index")
            if params.get("arrangement_index") is not None:
                _t, _i, clip, where = self._resolve_clip(params)
                v.detail_clip = clip
            else:
                slots = list(track.clip_slots)
                i = int(params["clip_index"])
                if not 0 <= i < len(slots):
                    raise IndexError("clip slot %d out of range (%d slots)" % (i, len(slots)))
                v.highlighted_clip_slot = slots[i]
                if slots[i].has_clip:
                    v.detail_clip = slots[i].clip
            done.append("clip")
        if params.get("device") is not None:
            if track is None:
                raise ValueError("Give track_index with device")
            _t, _tt, _ti, dev, _p, _di, path = self._resolve_device(params)
            v.select_device(dev)
            done.append("device")
            if params.get("device_collapsed") is not None:
                dev.view.is_collapsed = bool(params["device_collapsed"])
                done.append("device_collapsed")
        elif params.get("device_collapsed") is not None:
            raise ValueError("Give device with device_collapsed")
        if params.get("collapsed") is not None:
            if track is None:
                raise ValueError("Give track_index with collapsed")
            track.view.is_collapsed = bool(params["collapsed"])
            done.append("collapsed")
        for key in ("follow_song", "draw_mode"):
            if params.get(key) is not None:
                setattr(v, key, bool(params[key]))
                done.append(key)
        for key, fn in (("hide", app_view.hide_view), ("show", app_view.show_view), ("focus", app_view.focus_view)):
            if params.get(key) is not None:
                fn(MAIN_VIEWS[self._choice_index(params[key], MAIN_VIEWS, key)])
                done.append(key)
        if not done:
            raise ValueError("Nothing to do: give track_index, scene_index, clip_index/arrangement_index, device, "
                             "show, focus, hide, follow_song, draw_mode, collapsed or device_collapsed")
        return Later(lambda: dict(self._view_state(), done=done))

    # ---- 1.12.0: device options, Looper, Wavetable modulation --------------

    @staticmethod
    def _device_kind(dev):
        for kind, sentinel, options in DEVICE_OPTIONS:
            try:
                if hasattr(dev, sentinel):
                    return kind, options
            except Exception:
                pass
        return None, None

    @staticmethod
    def _opt_get(dev, attr):
        obj = dev
        parts = attr.split(".")
        for p in parts[:-1]:
            obj = getattr(obj, p)
        return obj, parts[-1]

    def _option_state(self, dev, spec):
        name, attr, kind, extra, _dep = spec
        obj, key = self._opt_get(dev, attr)
        raw = getattr(obj, key)
        if kind == "bool":
            return {"value": bool(raw)}
        if kind in ("float", "ro"):
            out = {"value": float(raw)}
            if extra:
                out["range"] = list(extra)
            return out
        v = int(raw)
        out = {"value": v}
        if kind == "list":
            choices = [str(c).strip() for c in getattr(dev, extra)]
            out["label"] = choices[v] if 0 <= v < len(choices) else None
            out["choices"] = choices
        elif kind == "enum":
            out["label"] = extra[v] if 0 <= v < len(extra) else None
            out["choices"] = list(extra)
        elif extra:
            out["range"] = list(extra)
        return out

    def _device_options_state(self, dev):
        kind, options = self._device_kind(dev)
        st = {"kind": kind, "options": {}}
        for spec in options or []:
            self._read(st["options"], spec[0], lambda spec=spec: self._option_state(dev, spec))
        return st

    def _option_value(self, dev, spec, value):
        """The raw value to write for one option, validated."""
        name, attr, kind, extra, _dep = spec
        if kind == "ro":
            raise ValueError("%s is read-only" % name)
        if kind == "bool":
            if isinstance(value, str):
                if value.strip().lower() in ("1", "true", "on", "yes"):
                    return True
                if value.strip().lower() in ("0", "false", "off", "no"):
                    return False
                raise ValueError("%s: give true or false" % name)
            return bool(value)
        if kind == "list":
            return self._choice_index(value, [str(c).strip() for c in getattr(dev, extra)], name)
        if kind == "enum":
            return self._choice_index(value, extra, name)
        num = float(value) if kind == "float" else int(value)
        if extra and not extra[0] <= num <= extra[1]:
            raise ValueError("%s %s is outside %s..%s" % (name, num, extra[0], extra[1]))
        return num

    def _cmd_get_device_options(self, params):
        """Device-specific settings the parameter list doesn't show: Wavetable
        wavetables, unison and voices; Drift voice mode and mod matrix; Meld
        engine and voices; Roar routing; Hybrid Reverb impulse response;
        Spectral Resonator modes; Shifter pitch mode; EQ Eight mode and
        oversampling; Looper record length and loop length."""
        track, _tt, _ti, dev, _p, _di, path = self._resolve_device(params)
        st = self._device_options_state(dev)
        if st["kind"] is None:
            raise ValueError("%r has no device-specific options here (kinds: %s). Use get_device_parameters."
                             % (dev.name, ", ".join(k for k, _s, _o in DEVICE_OPTIONS)))
        if st["kind"] == "Looper":
            self._read(st, "state", lambda: str(self._find_parameter(dev, "State")[1]))
        return dict(st, track=track.name, device=path, name=dev.name)

    def _cmd_set_device_options(self, params):
        """Set device-specific options by name: options={"unison_mode": "Shimmer",
        "osc1_category": "Basics", "osc1_wavetable": "Sine"}. Values are a label
        from choices or an index. A list that depends on another option set in
        the same call (a wavetable after its category) is set on the next tick."""
        track, _tt, _ti, dev, _p, _di, path = self._resolve_device(params)
        kind, options = self._device_kind(dev)
        if kind is None:
            raise ValueError("%r has no device-specific options here" % dev.name)
        wanted = params.get("options") or {}
        if not isinstance(wanted, dict) or not wanted:
            raise ValueError("Give options: {name: value}. %s options: %s" % (kind, ", ".join(s[0] for s in options)))
        by_name = dict((s[0], s) for s in options)
        unknown = [k for k in wanted if k not in by_name]
        if unknown:
            raise ValueError("Unknown %s option(s) %s. Options: %s" % (kind, ", ".join(unknown),
                                                                     ", ".join(s[0] for s in options)))
        before = self._device_options_state(dev)
        now, later = [], []
        for spec in options:
            if spec[0] not in wanted:
                continue
            if spec[4] is not None and spec[4] in wanted:
                later.append(spec)
            else:
                now.append((spec, self._option_value(dev, spec, wanted[spec[0]])))
        for spec, value in now:
            obj, key = self._opt_get(dev, spec[1])
            setattr(obj, key, value)

        def report():
            return dict(self._device_options_state(dev), track=track.name, device=path, before=before["options"],
                        changed=sorted(wanted))

        def dependents():
            for spec in later:
                obj, key = self._opt_get(dev, spec[1])
                setattr(obj, key, self._option_value(dev, spec, wanted[spec[0]]))
            return Later(report)
        return Later(dependents if later else report)

    def _looper(self, params):
        track, _tt, _ti, dev, _p, _di, path = self._resolve_device(params)
        if self._device_kind(dev)[0] != "Looper":
            raise ValueError("%r is not a Looper" % dev.name)
        return track, dev, path

    def _looper_report(self, track, dev, path, action):
        st = self._device_options_state(dev)
        self._read(st, "state", lambda: str(self._find_parameter(dev, "State")[1]))
        return dict(st, track=track.name, device=path, action=action)

    def _cmd_looper_transport(self, params):
        """Looper record, overdub, play or stop (makes sound)."""
        track, dev, path = self._looper(params)
        action = str(params.get("action", "")).strip().lower()
        if action not in LOOPER_TRANSPORT:
            raise ValueError("action must be one of %s" % ", ".join(LOOPER_TRANSPORT))
        getattr(dev, action)()
        return Later(lambda: self._looper_report(track, dev, path, action))

    def _cmd_looper_edit(self, params):
        """Looper undo (since the last overdub), double/half speed, double/half
        length, or export the loop to an empty clip slot on an audio track."""
        track, dev, path = self._looper(params)
        action = str(params.get("action", "")).strip().lower()
        if action not in LOOPER_EDITS:
            raise ValueError("action must be one of %s" % ", ".join(LOOPER_EDITS))
        if action == "export":
            if params.get("export_clip_index") is None:
                raise ValueError("Give export_clip_index: an empty slot on an audio track "
                                 "(export_track_index, default the Looper's own track)")
            tracks = list(self._song.tracks)
            ti = params.get("export_track_index")
            target = tracks[int(ti)] if ti is not None else track
            if ti is not None and not 0 <= int(ti) < len(tracks):
                raise IndexError("export_track_index %s out of range" % ti)
            if not target.has_audio_input:
                raise ValueError("%r is not an audio track" % target.name)
            slots = list(target.clip_slots)
            ci = int(params["export_clip_index"])
            if not 0 <= ci < len(slots):
                raise IndexError("export_clip_index %d out of range (%d slots)" % (ci, len(slots)))
            if slots[ci].has_clip:
                raise ValueError("slot %d on %r is not empty" % (ci, target.name))
            if float(dev.loop_length) <= 0:
                raise ValueError("Looper holds no audio to export")
            dev.export_to_clip_slot(slots[ci])

            def exported():
                rep = self._looper_report(track, dev, path, action)
                rep["exported"] = bool(slots[ci].has_clip)
                if not rep["exported"]:
                    rep["warning"] = ("Live made no clip: the audio engine must be on, Looper must hold audio "
                                      "of fixed length and must not be recording")
                return rep
            return Later(exported)
        getattr(dev, action)()
        return Later(lambda: self._looper_report(track, dev, path, action))

    def _cmd_clear_looper(self, params):
        """Erase everything Looper has recorded."""
        track, dev, path = self._looper(params)
        dev.clear()
        return Later(lambda: self._looper_report(track, dev, path, "clear"))

    def _wavetable(self, params):
        track, _tt, _ti, dev, _p, _di, path = self._resolve_device(params)
        if self._device_kind(dev)[0] != "Wavetable":
            raise ValueError("%r is not a Wavetable" % dev.name)
        return track, dev, path

    @staticmethod
    def _mod_sources(dev, targets):
        """How many modulation sources the matrix has: the API doesn't say, so
        probe get_modulation_value until Live refuses."""
        if not targets:
            return 0
        n = 0
        while n < 64:
            try:
                dev.get_modulation_value(0, n)
            except Exception:
                break
            n += 1
        return n

    def _wavetable_mod_state(self, dev):
        targets = [str(t) for t in dev.visible_modulation_target_names]
        n = self._mod_sources(dev, targets)
        rows = []
        for ti, name in enumerate(targets):
            amounts = []
            for si in range(n):
                try:
                    amounts.append(float(dev.get_modulation_value(ti, si)))
                except Exception:
                    amounts.append(None)
            rows.append({"index": ti, "target": name, "amounts": amounts})
        return {"source_count": n, "targets": rows}

    def _cmd_get_wavetable_modulation(self, params):
        """Wavetable's modulation matrix: each visible target and its amount
        from each source (sources by column index, as in Live's matrix)."""
        track, dev, path = self._wavetable(params)
        return dict(self._wavetable_mod_state(dev), track=track.name, device=path)

    def _cmd_set_wavetable_modulation(self, params):
        """Set the amount from one source to one target in Wavetable's matrix.
        A target not yet in the matrix is added first (if Live can modulate it)."""
        track, dev, path = self._wavetable(params)
        target = params.get("target")
        if target is None or params.get("source") is None or params.get("amount") is None:
            raise ValueError("Give target (parameter name), source (column index) and amount")
        source = int(params["source"])
        amount = float(params["amount"])
        targets = [str(t) for t in dev.visible_modulation_target_names]
        lower = [t.lower() for t in targets]
        added = False
        if str(target).lower() not in lower:
            _i, param = self._find_parameter(dev, target)
            if not dev.is_parameter_modulatable(param):
                raise ValueError("Wavetable can't modulate %r" % param.name)
            dev.add_parameter_to_modulation_matrix(param)
            added = True

        def apply():
            names = [str(t).lower() for t in dev.visible_modulation_target_names]
            want = str(target).lower()
            if want not in names:
                raise RuntimeError("%r did not appear in the modulation matrix (targets: %s)"
                                   % (target, list(dev.visible_modulation_target_names)))
            ti = names.index(want)
            n = self._mod_sources(dev, names)
            if not 0 <= source < n:
                raise IndexError("source %d out of range (%d sources)" % (source, n))
            dev.set_modulation_value(ti, source, amount)
            return Later(lambda: dict(self._wavetable_mod_state(dev), track=track.name, device=path,
                                      added_target=added, target_index=ti))
        return Later(apply) if added else apply()

    # ---- 1.12.0: take lanes, grooves, clip duplication ---------------------

    def _take_lane(self, track, index):
        lanes = list(getattr(track, "take_lanes", []) or [])
        i = int(index)
        if not 0 <= i < len(lanes):
            raise IndexError("take lane %d out of range (%d lanes on %r)" % (i, len(lanes), track.name))
        return lanes[i]

    def _take_lanes_state(self, track):
        out = []
        for li, lane in enumerate(getattr(track, "take_lanes", []) or []):
            clips = []
            for ci, c in enumerate(lane.arrangement_clips):
                clips.append({"arrangement_index": ci, "name": c.name, "start_time": float(c.start_time),
                              "end_time": float(c.end_time), "is_audio_clip": bool(c.is_audio_clip)})
            out.append({"index": li, "name": lane.name, "clips": clips})
        return out

    def _cmd_get_take_lanes(self, params):
        """A track's take lanes (Arrangement comping) and the clips on each."""
        track, track_type, tindex = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Take lanes are on regular tracks")
        return {"track": track.name, "track_index": tindex, "take_lanes": self._take_lanes_state(track)}

    def _cmd_create_take_lane(self, params):
        """Add a take lane to a track, optionally named."""
        track, track_type, tindex = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Take lanes are on regular tracks")
        before = len(list(track.take_lanes))
        track.create_take_lane()
        name = params.get("name")

        def named():
            lanes = list(track.take_lanes)
            if len(lanes) <= before:
                raise RuntimeError("Live did not add a take lane")
            if name:
                lanes[-1].name = str(name)
            return Later(lambda: {"track": track.name, "track_index": tindex, "take_lane": len(lanes) - 1,
                                  "take_lanes": self._take_lanes_state(track)})
        return Later(named)

    def _cmd_set_take_lane(self, params):
        """Rename a take lane."""
        track, track_type, tindex = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Take lanes are on regular tracks")
        lane = self._take_lane(track, params.get("take_lane", 0))
        if not params.get("name"):
            raise ValueError("Give name")
        lane.name = str(params["name"])
        return Later(lambda: {"track": track.name, "take_lanes": self._take_lanes_state(track)})

    def _groove_state(self, g, index):
        st = {"index": index}
        self._read(st, "name", lambda: g.name)
        self._read(st, "base", lambda: GROOVE_BASES[int(g.base)])
        for key in ("quantization_amount", "random_amount", "timing_amount", "velocity_amount"):
            self._read(st, key, lambda key=key: float(getattr(g, key)))
        return st

    def _grooves(self):
        return list(self._song.groove_pool.grooves)

    def _find_groove(self, key):
        grooves = self._grooves()
        if not grooves:
            raise ValueError("The groove pool is empty: drag a groove in from Live's browser (Grooves) first")
        if isinstance(key, int) or str(key).strip().isdigit():
            i = int(key)
            if 0 <= i < len(grooves):
                return i, grooves[i]
            raise IndexError("groove %d out of range (%d grooves)" % (i, len(grooves)))
        for i, g in enumerate(grooves):
            if g.name.lower() == str(key).strip().lower():
                return i, g
        raise ValueError("No groove %r. Grooves: %s" % (key, ", ".join(g.name for g in grooves)))

    def _cmd_get_grooves(self, params):
        """The groove pool: each groove's base grid and amounts, plus the set's
        global groove amount."""
        out = {"grooves": [self._groove_state(g, i) for i, g in enumerate(self._grooves())]}
        self._read(out, "groove_amount", lambda: float(self._song.groove_amount))
        return out

    def _cmd_set_groove(self, params):
        """Change one groove in the pool: name, base (1/4 .. 1/32), quantization,
        random, timing, velocity amounts."""
        if params.get("groove") is None:
            raise ValueError("Give groove: its index or name (get_grooves)")
        i, g = self._find_groove(params["groove"])
        before = self._groove_state(g, i)
        writes = []
        if params.get("base") is not None:
            writes.append(("base", self._choice_index(params["base"], GROOVE_BASES, "base")))
        for key in ("quantization_amount", "random_amount", "timing_amount", "velocity_amount"):
            if params.get(key) is not None:
                writes.append((key, float(params[key])))
        if params.get("name"):
            writes.append(("name", str(params["name"])))
        if not writes:
            raise ValueError("Nothing to set: give name, base or an amount")
        for key, value in writes:
            setattr(g, key, value)
        return Later(lambda: {"before": before, "after": self._groove_state(g, i)})

    def _cmd_duplicate_clip(self, params):
        """Copy a session clip to an empty slot (target_clip_index, on
        target_track_index or the same track), or with no target like
        Duplicate in Live's menu (the next free slot below)."""
        track, track_type, tindex = self._resolve_track(params)
        if track_type != "track":
            raise ValueError("Session clips live on regular tracks")
        slots = list(track.clip_slots)
        ci = int(params.get("clip_index", 0))
        if not 0 <= ci < len(slots):
            raise IndexError("clip slot %d out of range (%d slots)" % (ci, len(slots)))
        if not slots[ci].has_clip:
            raise ValueError("slot %d on %r is empty" % (ci, track.name))
        name = slots[ci].clip.name
        if params.get("target_clip_index") is None:
            if params.get("target_track_index") is not None:
                raise ValueError("Give target_clip_index with target_track_index")
            had = [s.has_clip for s in slots]
            track.duplicate_clip_slot(ci)

            def found():
                now = list(track.clip_slots)
                new = [i for i, s in enumerate(now) if s.has_clip and (i >= len(had) or not had[i])]
                return {"track": track.name, "source": ci, "clip_index": new[0] if new else None, "name": name}
            return Later(found)
        tracks = list(self._song.tracks)
        tt = int(params.get("target_track_index", tindex))
        if not 0 <= tt < len(tracks):
            raise IndexError("target_track_index %d out of range" % tt)
        target = tracks[tt]
        if bool(target.has_audio_input) != bool(track.has_audio_input):
            raise ValueError("Copy MIDI clips to MIDI tracks and audio clips to audio tracks")
        tslots = list(target.clip_slots)
        tc = int(params["target_clip_index"])
        if not 0 <= tc < len(tslots):
            raise IndexError("target_clip_index %d out of range (%d slots)" % (tc, len(tslots)))
        if tslots[tc].has_clip:
            raise ValueError("target slot %d on %r is not empty: delete that clip first if you mean to replace it"
                             % (tc, target.name))
        slots[ci].duplicate_clip_to(tslots[tc])
        return Later(lambda: {"track": track.name, "source": ci, "target_track": target.name,
                              "clip_index": tc, "copied": bool(tslots[tc].has_clip), "name": name})

    def _set_device_parameter(self, track_index, device_index, parameter_index, value):
        try:
            if track_index < 0 or track_index >= len(self._song.tracks):
                raise IndexError("Track index out of range")
            track = self._song.tracks[track_index]
            if device_index < 0 or device_index >= len(track.devices):
                raise IndexError("Device index out of range")
            device = track.devices[device_index]
            if parameter_index < 0 or parameter_index >= len(device.parameters):
                raise IndexError("Parameter index out of range")
            param = device.parameters[parameter_index]
            old = float(param.value)
            param.value = float(value)
            return {
                "track_index": track_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
                "name": param.name,
                "old_value": old,
                "value": float(param.value),
                "min": float(param.min),
                "max": float(param.max),
            }
        except Exception as e:
            self.log_message("Error setting device parameter: " + str(e))
            raise

    def get_browser_tree(self, category_type="all"):
        """
        Get a simplified tree of browser categories.
        
        Args:
            category_type: Type of categories to get ('all', 'instruments', 'sounds', etc.)
            
        Returns:
            Dictionary with the browser tree structure
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")
                
            # Check if browser is available
            if not hasattr(app, 'browser') or app.browser is None:
                raise RuntimeError("Browser is not available in the Live application")
            
            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith('_')]
            self.log_message("Available browser attributes: {0}".format(browser_attrs))
            
            result = {
                "type": category_type,
                "categories": [],
                "available_categories": browser_attrs
            }
            
            # The full browser is far too large to serialise, so descend one
            # level and mark anything deeper with has_more. The MCP server
            # renders that as "[...]" and get_browser_items_at_path walks on
            # from there.
            max_depth = 1
            max_children = 64
            folder_count = [0]

            def process_item(item, depth=0):
                if not item:
                    return None

                children = getattr(item, 'children', None) or []
                is_folder = bool(children)
                if is_folder:
                    folder_count[0] += 1

                node = {
                    "name": item.name if hasattr(item, 'name') else "Unknown",
                    "is_folder": is_folder,
                    "is_device": hasattr(item, 'is_device') and item.is_device,
                    "is_loadable": hasattr(item, 'is_loadable') and item.is_loadable,
                    "uri": item.uri if hasattr(item, 'uri') else None,
                    "children": []
                }

                if is_folder and depth >= max_depth:
                    node["has_more"] = True
                    return node

                for child in children[:max_children]:
                    try:
                        processed = process_item(child, depth + 1)
                    except Exception as e:
                        self.log_message("Error processing browser child: {0}".format(str(e)))
                        continue
                    if processed:
                        node["children"].append(processed)
                if len(children) > max_children:
                    node["has_more"] = True

                return node

            # Process based on category type and available attributes
            if (category_type == "all" or category_type == "instruments") and hasattr(app.browser, 'instruments'):
                try:
                    instruments = process_item(app.browser.instruments)
                    if instruments:
                        instruments["name"] = "Instruments"  # Ensure consistent naming
                        result["categories"].append(instruments)
                except Exception as e:
                    self.log_message("Error processing instruments: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "sounds") and hasattr(app.browser, 'sounds'):
                try:
                    sounds = process_item(app.browser.sounds)
                    if sounds:
                        sounds["name"] = "Sounds"  # Ensure consistent naming
                        result["categories"].append(sounds)
                except Exception as e:
                    self.log_message("Error processing sounds: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "drums") and hasattr(app.browser, 'drums'):
                try:
                    drums = process_item(app.browser.drums)
                    if drums:
                        drums["name"] = "Drums"  # Ensure consistent naming
                        result["categories"].append(drums)
                except Exception as e:
                    self.log_message("Error processing drums: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "audio_effects") and hasattr(app.browser, 'audio_effects'):
                try:
                    audio_effects = process_item(app.browser.audio_effects)
                    if audio_effects:
                        audio_effects["name"] = "Audio Effects"  # Ensure consistent naming
                        result["categories"].append(audio_effects)
                except Exception as e:
                    self.log_message("Error processing audio_effects: {0}".format(str(e)))
            
            if (category_type == "all" or category_type == "midi_effects") and hasattr(app.browser, 'midi_effects'):
                try:
                    midi_effects = process_item(app.browser.midi_effects)
                    if midi_effects:
                        midi_effects["name"] = "MIDI Effects"
                        result["categories"].append(midi_effects)
                except Exception as e:
                    self.log_message("Error processing midi_effects: {0}".format(str(e)))
            
            # Try to process other potentially available categories
            for attr in browser_attrs:
                if attr not in ['instruments', 'sounds', 'drums', 'audio_effects', 'midi_effects'] and \
                   (category_type == "all" or category_type == attr):
                    try:
                        item = getattr(app.browser, attr)
                        if hasattr(item, 'children') or hasattr(item, 'name'):
                            category = process_item(item)
                            if category:
                                category["name"] = attr.capitalize()
                                result["categories"].append(category)
                    except Exception as e:
                        self.log_message("Error processing {0}: {1}".format(attr, str(e)))
            
            # The MCP server reports this back to the caller; without it the
            # header always claimed zero folders.
            result["total_folders"] = folder_count[0]

            self.log_message("Browser tree generated for {0} with {1} root categories".format(
                category_type, len(result['categories'])))
            return result
            
        except Exception as e:
            self.log_message("Error getting browser tree: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
    
    def get_browser_items_at_path(self, path):
        """
        Get browser items at a specific path.
        
        Args:
            path: Path in the format "category/folder/subfolder"
                 where category is one of: instruments, sounds, drums, audio_effects, midi_effects
                 or any other available browser category
                 
        Returns:
            Dictionary with items at the specified path
        """
        try:
            # Access the application's browser instance instead of creating a new one
            app = self.application()
            if not app:
                raise RuntimeError("Could not access Live application")
                
            # Check if browser is available
            if not hasattr(app, 'browser') or app.browser is None:
                raise RuntimeError("Browser is not available in the Live application")
            
            # Log available browser attributes to help diagnose issues
            browser_attrs = [attr for attr in dir(app.browser) if not attr.startswith('_')]
            self.log_message("Available browser attributes: {0}".format(browser_attrs))
                
            # Parse the path
            path_parts = path.split("/")
            if not path_parts:
                raise ValueError("Invalid path")
            
            # Determine the root category
            root_category = path_parts[0].lower()
            current_item = None
            
            # Check standard categories first
            if root_category == "instruments" and hasattr(app.browser, 'instruments'):
                current_item = app.browser.instruments
            elif root_category == "sounds" and hasattr(app.browser, 'sounds'):
                current_item = app.browser.sounds
            elif root_category == "drums" and hasattr(app.browser, 'drums'):
                current_item = app.browser.drums
            elif root_category == "audio_effects" and hasattr(app.browser, 'audio_effects'):
                current_item = app.browser.audio_effects
            elif root_category == "midi_effects" and hasattr(app.browser, 'midi_effects'):
                current_item = app.browser.midi_effects
            else:
                # Try to find the category in other browser attributes
                found = False
                for attr in browser_attrs:
                    if attr.lower() == root_category:
                        try:
                            current_item = getattr(app.browser, attr)
                            found = True
                            break
                        except Exception as e:
                            self.log_message("Error accessing browser attribute {0}: {1}".format(attr, str(e)))
                
                if not found:
                    # If we still haven't found the category, return available categories
                    return {
                        "path": path,
                        "error": "Unknown or unavailable category: {0}".format(root_category),
                        "available_categories": browser_attrs,
                        "items": []
                    }
            
            # Navigate through the path
            for i in range(1, len(path_parts)):
                part = path_parts[i]
                if not part:  # Skip empty parts
                    continue
                
                if not hasattr(current_item, 'children'):
                    return {
                        "path": path,
                        "error": "Item at '{0}' has no children".format('/'.join(path_parts[:i])),
                        "items": []
                    }
                
                found = False
                for child in current_item.children:
                    if hasattr(child, 'name') and child.name.lower() == part.lower():
                        current_item = child
                        found = True
                        break
                
                if not found:
                    return {
                        "path": path,
                        "error": "Path part '{0}' not found".format(part),
                        "items": []
                    }
            
            # Get items at the current path
            items = []
            if hasattr(current_item, 'children'):
                for child in current_item.children:
                    item_info = {
                        "name": child.name if hasattr(child, 'name') else "Unknown",
                        "is_folder": hasattr(child, 'children') and bool(child.children),
                        "is_device": hasattr(child, 'is_device') and child.is_device,
                        "is_loadable": hasattr(child, 'is_loadable') and child.is_loadable,
                        "uri": child.uri if hasattr(child, 'uri') else None
                    }
                    items.append(item_info)
            
            result = {
                "path": path,
                "name": current_item.name if hasattr(current_item, 'name') else "Unknown",
                "uri": current_item.uri if hasattr(current_item, 'uri') else None,
                "is_folder": hasattr(current_item, 'children') and bool(current_item.children),
                "is_device": hasattr(current_item, 'is_device') and current_item.is_device,
                "is_loadable": hasattr(current_item, 'is_loadable') and current_item.is_loadable,
                "items": items
            }
            
            self.log_message("Retrieved {0} items at path: {1}".format(len(items), path))
            return result
            
        except Exception as e:
            self.log_message("Error getting browser items at path: {0}".format(str(e)))
            self.log_message(traceback.format_exc())
            raise
