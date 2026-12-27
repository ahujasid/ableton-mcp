import MCP_Server.server as server
from tests.test_clip_notes import call


class Conn:
    """Live 12's 'drums' folder lists the empty Drum Rack before the kits."""
    def __init__(self): self.loaded = []
    def send_command(self, command, params=None):
        if command == "get_browser_items_at_path":
            return {"items": [
                {"name": "Drum Hits", "is_folder": True, "is_loadable": False, "uri": "query:Drums#Drum%20Hits"},
                {"name": "Drum Rack", "is_folder": False, "is_loadable": True, "uri": "query:Drums#Drum%20Rack"},
                {"name": "Some Device", "is_folder": False, "is_loadable": True, "uri": "query:Drums#Some"},
                {"name": "505 Core Kit.adg", "is_folder": False, "is_loadable": True, "uri": "query:Drums#505"}]}
        self.loaded.append(params["item_uri"])
        return {"loaded": True}


def test_kit_is_a_kit_not_the_rack_again(monkeypatch):
    conn = Conn()
    monkeypatch.setattr(server, "get_ableton_connection", lambda: conn)
    reply = call(server.load_drum_kit, None, track_index=0, rack_uri="query:Drums#Drum%20Rack", kit_path="drums")
    assert conn.loaded == ["query:Drums#Drum%20Rack", "query:Drums#505"]
    assert "505 Core Kit" in reply


def test_a_kit_that_does_not_load_is_not_reported_as_loaded(monkeypatch):
    conn = Conn()
    original = conn.send_command
    def send(command, params=None):
        result = original(command, params)
        return {"loaded": False} if params and params.get("item_uri") == "query:Drums#505" else result
    conn.send_command = send
    monkeypatch.setattr(server, "get_ableton_connection", lambda: conn)
    reply = call(server.load_drum_kit, None, track_index=0, rack_uri="query:Drums#Drum%20Rack", kit_path="drums")
    assert "did not load" in reply
