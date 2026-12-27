import types
import pytest
from tests.test_remote_script_bridge import _load_script_module, make_instance


class LomScene(object):
    """Follows the LOM: tempo and time signature read -1 while their switch is off."""
    def __init__(self):
        self.name, self.is_empty, self.color_index = 'Verse', True, 2
        self.tempo_enabled = self.time_signature_enabled = False
        self._tempo, self._num, self._den = 120.0, 4, 4
        self.fail = None

    def _get(self, value, switch): return value if switch else -1

    def _check(self, attr):
        if self.fail == attr: raise RuntimeError('refused ' + attr)

    tempo = property(lambda self: self._get(self._tempo, self.tempo_enabled))
    time_signature_numerator = property(lambda self: self._get(self._num, self.time_signature_enabled))
    time_signature_denominator = property(lambda self: self._get(self._den, self.time_signature_enabled))

    @tempo.setter
    def tempo(self, value):
        if not 20 <= value <= 999: raise ValueError('tempo out of range')
        self._tempo = value

    @time_signature_numerator.setter
    def time_signature_numerator(self, value):
        if not 1 <= value <= 99: raise ValueError('numerator out of range')
        self._num = value

    @time_signature_denominator.setter
    def time_signature_denominator(self, value):
        self._check('time_signature_denominator')
        if value not in (1, 2, 4, 8, 16): raise ValueError('denominator out of range')
        self._den = value


@pytest.fixture
def setup():
    rs = _load_script_module(); inst = make_instance(rs)
    scene = LomScene()
    inst._song = types.SimpleNamespace(scenes=[scene])
    sid = inst._cmd_get_scenes({})['scenes'][0]['target_id']
    return rs, inst, scene, dict(scene_index=0, scene_id=sid)


def finish(rs, op):
    out = op.poll()
    while out is rs._WAIT_FOR_TICK: out = op.poll()
    return out


def test_read_and_set_scene_tempo_and_signature(setup):
    rs, inst, scene, sel = setup
    out = finish(rs, inst._cmd_set_scene(dict(sel, tempo=90, tempo_enabled=True, time_signature_numerator=7,
                                          time_signature_denominator=8, time_signature_enabled=True)))
    assert (out['tempo'], out['tempo_enabled'], out['time_signature_numerator'], out['time_signature_denominator']) == (90, True, 7, 8)


def test_disabled_scene_reports_null_not_minus_one(setup):
    rs, inst, scene, sel = setup
    record = inst._cmd_get_scenes({})['scenes'][0]
    assert (record['tempo'], record['time_signature_numerator'], record['time_signature_denominator']) == (None, None, None)
    assert 'unavailable' not in record


def test_value_on_disabled_scene_is_refused_before_any_write(setup):
    rs, inst, scene, sel = setup
    for bad in ({'tempo': 100}, {'tempo': 100, 'tempo_enabled': False}, {'time_signature_numerator': 3},
                {'time_signature_denominator': 8, 'time_signature_enabled': False}):
        with pytest.raises(ValueError, match='enabled'): inst._cmd_set_scene(dict(sel, **bad))
    assert (scene._tempo, scene.tempo_enabled, scene._num, scene._den) == (120.0, False, 4, 4)


def test_value_on_already_enabled_scene_needs_no_switch(setup):
    rs, inst, scene, sel = setup
    scene.tempo_enabled = True
    assert finish(rs, inst._cmd_set_scene(dict(sel, tempo=100)))['tempo'] == 100


def test_rollback_from_disabled_scene_turns_switch_off_without_writing_minus_one(setup):
    rs, inst, scene, sel = setup
    scene.fail = 'time_signature_denominator'
    with pytest.raises(rs.CommandFailure) as caught:
        finish(rs, inst._cmd_set_scene(dict(sel, tempo=100, tempo_enabled=True, time_signature_numerator=7,
                                        time_signature_denominator=8, time_signature_enabled=True)))
    assert caught.value.details['rollback_complete'] is True
    assert (scene.tempo_enabled, scene.time_signature_enabled, scene.tempo) == (False, False, -1)


def test_rollback_after_disabling_restores_switch_then_value(setup):
    rs, inst, scene, sel = setup
    scene.tempo_enabled, scene._tempo = True, 133.0
    op = inst._cmd_set_scene(dict(sel, tempo_enabled=False, color_index=9))
    scene.color_index = 30  # a readback mismatch forces the rollback
    with pytest.raises(rs.CommandFailure) as caught: finish(rs, op)
    assert caught.value.details['rollback_complete'] is True
    assert (scene.tempo_enabled, scene.tempo, scene.color_index) == (True, 133.0, 2)


def test_invalid_scene_values_change_nothing(setup):
    rs, inst, scene, sel = setup
    for bad in ({'tempo': 5, 'tempo_enabled': True}, {'time_signature_denominator': 3, 'time_signature_enabled': True},
                {'color_index': 70}, {'tempo_enabled': 1}, {}, {'name': 'x'}):
        with pytest.raises((ValueError, IndexError)): inst._cmd_set_scene(dict(bad, **sel))
    with pytest.raises(rs.CommandFailure): inst._cmd_set_scene({'scene_index': 0, 'scene_id': 'stale', 'tempo': 90})
    assert (scene._tempo, scene.tempo_enabled, scene.color_index) == (120.0, False, 2)


def test_get_scenes_unknown_field_is_named(setup):
    rs, inst, scene, sel = setup
    with pytest.raises(ValueError, match='Unknown get_scenes field'): inst._cmd_get_scenes({'limt': 5})
    with pytest.raises(ValueError, match='limit must be'): inst._cmd_get_scenes({'limit': 0})
