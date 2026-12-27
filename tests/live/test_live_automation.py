"""Live checks of automation overrides."""

def test_automation_overrides_listing(live):
    out = live.cmd("get_automation_overrides")
    assert out["overridden_count"] == 0 and "re_enable_automation_enabled" in out
    assert live.cmd("re_enable_automation")["scope"] == "song"
