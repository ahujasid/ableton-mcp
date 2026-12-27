from tests.track_fakes import setup, finish, make_track


def test_create_return_track_is_owned_and_named(setup):
    rs, inst, track, master, token = setup
    song = inst._song
    song.return_tracks = []
    song.create_return_track = lambda: song.return_tracks.append(make_track('A-Return'))
    song.delete_return_track = lambda i: song.return_tracks.pop(i)
    out = finish(rs, inst._cmd_edit_structure({'action': 'create_return_track', 'name': 'Verb'}))
    assert out['track_type'] == 'return' and out['name'] == 'Verb' and len(song.return_tracks) == 1


def _returns(inst):
    song = inst._song
    song.return_tracks = []
    song.create_return_track = lambda: song.return_tracks.append(make_track('A-Return'))
    song.delete_return_track = lambda i: song.return_tracks.pop(i)
    return song


def test_unused_fields_are_refused_before_anything_is_created(setup):
    import pytest
    rs, inst, *_ = setup
    song = _returns(inst)
    for extra in ({'kind': 'audio'}, {'clip_length': 4}, {'track_index': 0}):
        with pytest.raises(ValueError): inst._cmd_edit_structure(dict(extra, action='create_return_track'))
    assert song.return_tracks == []


def test_a_failed_rename_removes_the_new_return(setup):
    import pytest
    rs, inst, *_ = setup
    song = _returns(inst)
    class Unnameable:
        def __init__(self): self.mixer_device = None
        name = property(lambda self: 'A-Return', lambda self, v: (_ for _ in ()).throw(RuntimeError('no')))
    song.create_return_track = lambda: song.return_tracks.append(Unnameable())
    with pytest.raises(rs.CommandFailure) as failure:
        inst._cmd_edit_structure({'action': 'create_return_track', 'name': 'Verb'})
    assert failure.value.code == 'compound_create_failed' and failure.value.details == {'rollback_requested': True}
    assert song.return_tracks == []


def test_a_vanished_return_is_a_stale_target(setup):
    import pytest
    rs, inst, *_ = setup
    song = _returns(inst)
    op = inst._cmd_edit_structure({'action': 'create_return_track'})
    song.return_tracks.clear()
    with pytest.raises(rs.CommandFailure) as failure: op.poll()
    assert failure.value.code == 'stale_target'
