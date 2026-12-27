"""Drum pad guards: overwriting a filled pad is a delete, and a pad_id goes stale when the pad is refilled."""
import types
import pytest
from tests.test_drum_pads import setup  # noqa: F401  (pytest fixture)


def test_overwriting_a_filled_pad_is_a_delete(setup, monkeypatch, tmp_path):
    rs, inst, rack, ids, pads = setup
    off = tmp_path / 'off.json'; off.write_text('{}')
    monkeypatch.setenv('ABLETON_MCP_SAFETY_CONFIG', str(off))
    copy = {'type': 'copy_drum_pad', 'params': dict(ids, source=36, source_id=pads[36], destination=38, destination_id=pads[38], overwrite=True)}
    assert inst._execute_command(copy)['error']['code'] == 'safety_refused'
    assert rack.drum_pads[38].chains[0].name == 'Snare'
    # Copying to an empty pad destroys nothing and stays in the structure category.
    assert inst._execute_command({'type': 'copy_drum_pad', 'params': dict(ids, source=36, source_id=pads[36], destination=40)}).poll()['note'] == 40


def test_refilled_pad_id_is_stale(setup):
    rs, inst, rack, ids, pads = setup
    rack.drum_pads[38].chains = [types.SimpleNamespace(name='Clap')]
    with pytest.raises(rs.CommandFailure, match='changed') as error: inst._cmd_clear_drum_pad(dict(ids, pad=38, pad_id=pads[38]))
    assert error.value.code == 'stale_target' and rack.drum_pads[38].chains[0].name == 'Clap'
    with pytest.raises(rs.CommandFailure, match='changed'):
        inst._cmd_copy_drum_pad(dict(ids, source=36, source_id=pads[36], destination=38, destination_id=pads[38], overwrite=True))
    assert rack.drum_pads[38].chains[0].name == 'Clap'
    # A rename keeps the chain, so the id from before stays valid; a fresh read gives the Clap's id.
    inst._cmd_set_drum_pad(dict(ids, pad=36, pad_id=pads[36], name='Big Kick')).poll()
    fresh = {p['note']: p['target_id'] for p in inst._cmd_get_rack({'device_path': [0]})['drum_pads']}
    assert fresh[36] == pads[36] and fresh[38] != pads[38]
    assert inst._cmd_clear_drum_pad(dict(ids, pad=38, pad_id=fresh[38])).poll()['chains'] == 0


def test_nested_drum_rack_has_no_pads(setup):
    rs, inst, rack, ids, pads = setup
    rack.drum_pads = []
    with pytest.raises(ValueError, match='nested'): inst._cmd_clear_drum_pad(dict(ids, pad=38, pad_id=pads[38]))


def test_pad_identity_key_follows_the_pad_and_its_chains():
    from tests.test_remote_script_bridge import _load_script_module
    rs = _load_script_module()

    class Lom(object):
        def __init__(self, ptr): self._live_ptr = ptr

    class Pad(Lom):
        def __init__(self, ptr, chains): Lom.__init__(self, ptr); self.chains = chains

    filled = rs.identity_key(rs.PadContent(Pad(1, [Lom(10)])))
    assert filled == rs.identity_key(rs.PadContent(Pad(1, [Lom(10)])))
    assert filled != rs.identity_key(rs.PadContent(Pad(1, [Lom(11)])))
    assert rs.identity_key(rs.PadContent(Pad(1, [object()]))) is None
