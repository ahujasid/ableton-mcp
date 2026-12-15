"""Let an audio-capable model hear what Live is playing.

capture_clip() records a short mono 24 kHz WAV from the loopback device (see
audio.py for the BlackHole setup) and keeps it in a clip folder instead of
the temp directory, so it survives analyze_audio and server exit.

critique() hands a clip to GPT-6.3 Astra through the Codex CLI and returns
its written critique. Needs the Codex CLI (>= 0.177) signed in with a ChatGPT
plan that includes Astra (`codex login`). Codex only passes audio to the model
with its experimental `file_backed_tool_audio` feature switched on, so that is
enabled per call here; without it Astra cannot hear the file. The clip is sent
to OpenAI.

Environment overrides:
  ABLETON_MCP_CLIP_DIR         where clips are kept (default ~/.ableton-mcp/clips)
  ABLETON_MCP_LISTEN_MODEL     Codex model (default gpt-6.3-astra)
  ABLETON_MCP_LISTEN_TIMEOUT   seconds to wait for Codex (default 300)
"""

import math
import os
import re
import shutil
import subprocess
import tempfile
import time

from . import audio

MAX_LISTEN_SECONDS = 10.0
LISTEN_RATE = 24000
MAX_KEPT_CLIPS = 50
DEFAULT_MODEL = os.environ.get("ABLETON_MCP_LISTEN_MODEL", "gpt-6.3-astra")
CODEX_AUDIO_FEATURE = "file_backed_tool_audio"
CANNOT_HEAR = "CANNOT_HEAR"

_CLIP_NAME = re.compile(r"^\d{8}-\d{6}-\d{9}_(listen|ref)\.wav$")


def clip_dir() -> str:
    path = os.environ.get("ABLETON_MCP_CLIP_DIR") or os.path.join(os.path.expanduser("~"), ".ableton-mcp", "clips")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _new_clip_path(kind: str) -> str:
    # One clock read, so names sort in creation order.
    now = time.time_ns()
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now // 1_000_000_000))
    return os.path.join(clip_dir(), f"{stamp}-{now % 1_000_000_000:09d}_{kind}.wav")


def _prune():
    """Keep only the newest MAX_KEPT_CLIPS clips this module wrote."""
    folder = clip_dir()
    ours = sorted(name for name in os.listdir(folder) if _CLIP_NAME.match(name))
    for name in ours[:max(0, len(ours) - MAX_KEPT_CLIPS)]:
        try:
            os.unlink(os.path.join(folder, name))
        except FileNotFoundError:
            pass


def capture_clip(seconds: float, device: str = audio.DEFAULT_DEVICE) -> str:
    """Record a short mono 24 kHz clip and keep it. Returns its path."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) \
            or not math.isfinite(seconds) or not 0 < seconds <= MAX_LISTEN_SECONDS:
        raise ValueError(f"seconds must be between 0 and {MAX_LISTEN_SECONDS:g}")
    path = audio.record(seconds, device, out_path=_new_clip_path("listen"),
                        channels=1, rate=LISTEN_RATE, keep=True)
    _prune()
    return path


def is_previous_take(path: str) -> bool:
    """True if path is a clip capture_clip() kept, i.e. an earlier take."""
    if not path:
        return False
    return (os.path.dirname(os.path.realpath(path)) == os.path.realpath(clip_dir())
            and bool(_CLIP_NAME.match(os.path.basename(path)))
            and os.path.basename(path).endswith("_listen.wav")
            and os.path.isfile(path))


def prepare_reference(path: str) -> str:
    """Copy the first MAX_LISTEN_SECONDS of a reference file into the clip
    folder as mono 24 kHz WAV. Any format ffmpeg reads is accepted."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Reference file not found: {path}")
    out = _new_clip_path("ref")
    proc = subprocess.run(
        [audio._ffmpeg(), "-n", "-hide_banner", "-loglevel", "error", "-i", path,
         "-t", f"{MAX_LISTEN_SECONDS:.3f}", "-ac", "1", "-ar", str(LISTEN_RATE), "-c:a", "pcm_s16le", out],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        try:
            os.unlink(out)
        except FileNotFoundError:
            pass
        raise RuntimeError(f"ffmpeg could not read the reference: {proc.stderr.strip() or 'no output'}")
    _prune()
    return out


def build_prompt(clip_name: str, target: str = "", reference_path: str = "",
                 reference_is_previous: bool = False) -> str:
    lines = [
        f"You are an expert sound designer. Listen to `{clip_name}` in the current directory: "
        "a short mono recording of what Ableton Live is playing.",
        f"Open it with `base64 -i {clip_name}` so you can hear it. Judge by ear; do not analyse it with code.",
    ]
    if target:
        lines.append(f"Target sound: {target}")
    if reference_path and reference_is_previous:
        lines.append(
            f"Compare with the previous take, `{reference_path}`: the same sound before the latest changes. "
            "Listen to it the same way, then say what improved, what got worse and what is still off against "
            "the target."
        )
    elif reference_path:
        lines.append(f"Reference: listen to `{reference_path}` the same way and compare the clip against it.")
    lines += [
        "First describe what you hear: pitch or key, timbre, envelope (attack, decay, sustain, release), "
        "brightness and filtering, space and width, level and dynamics, and any problems "
        "(clipping, mud, harshness, noise, silence).",
        "Then list the most important changes to get closer to the target, as concrete parameter moves with "
        "values (cutoff in Hz, envelope times in ms, tuning in semitones, gain in dB), most important first.",
        "Be concise.",
        f"If you cannot actually hear the audio, reply with exactly {CANNOT_HEAR} and nothing else.",
    ]
    return "\n".join(lines)


def critique(clip_path: str, target: str = "", reference_path: str = "", model: str = DEFAULT_MODEL,
             reference_is_previous: bool = False) -> str:
    """Ask Astra (through `codex exec`) to critique a clip. Returns its text."""
    codex = shutil.which("codex")
    if not codex:
        raise RuntimeError("Codex CLI not found. Install it (brew install codex), then run `codex login`.")
    timeout = float(os.environ.get("ABLETON_MCP_LISTEN_TIMEOUT", "300"))
    prompt = build_prompt(os.path.basename(clip_path), target, reference_path, reference_is_previous)
    with tempfile.TemporaryDirectory(prefix="ableton_mcp_listen_") as tmp:
        out = os.path.join(tmp, "critique.txt")
        cmd = [
            codex, "exec", "-m", model,
            "--enable", CODEX_AUDIO_FEATURE,
            "-c", "suppress_unstable_features_warning=true",
            # The user's own Codex config (MCP servers, reasoning effort) is
            # not needed here and only slows each call down.
            "--ignore-user-config",
            "--skip-git-repo-check", "--ephemeral",
            "-s", "read-only",
            "-C", os.path.dirname(os.path.abspath(clip_path)),
            "-o", out, "--color", "never",
            prompt,
        ]
        proc = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-600:]
            raise RuntimeError(f"codex exec failed (exit {proc.returncode}): {detail or 'no output'}. "
                               "If the login expired, run `codex login`.")
        try:
            with open(out, encoding="utf-8") as f:
                text = f.read().strip()
        except FileNotFoundError:
            text = ""
    if not text:
        raise RuntimeError("Codex returned no critique.")
    if text == CANNOT_HEAR or text.startswith(CANNOT_HEAR):
        raise RuntimeError(
            f"{model} could not hear the clip. Check that `codex --version` is 0.177 or newer, that "
            f"`codex debug models` lists {model} with audio input (re-run `codex login` after a plan change), "
            "and that the clip is not silent."
        )
    return text
