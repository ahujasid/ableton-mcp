"""Live check of fire_scene: the scene's clip starts playing."""
import time


def test_fire_scene_starts_its_clip(live, new_track):
    track = new_track(clip_length=4)
    scene = live.cmd("get_structure")["scenes"][0]
    try:
        out = live.cmd("fire_scene", scene_index=0, scene_id=scene["target_id"])
        assert out["fire_requested"] is True
        for _ in range(30):
            clip = live.call("get_track_info", track_index=track["track_index"])["clip_slots"][0]["clip"]
            if clip["is_playing"]: break
            time.sleep(0.2)
        assert clip["is_playing"], clip
    finally:
        live.cmd("stop_all_clips")
        live.text("stop_playback")
