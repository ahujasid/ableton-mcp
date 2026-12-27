from tests.test_remote_script_bridge import _load_script_module, make_instance


class Pad(object):
    pass


class Other(object):
    compared = 0

    def __eq__(self, other):
        Other.compared += 1
        return False

    __hash__ = object.__hash__


def test_identity_lookup_compares_only_objects_of_the_same_class():
    rs = _load_script_module(); inst = make_instance(rs)
    for _ in range(50): inst._identity_for(Other())
    Other.compared = 0
    pad = Pad()
    token = inst._identity_for(pad)
    assert Other.compared == 0
    assert inst._identity_for(pad) == token


class LomObject(object):
    """Like a Live wrapper: a new Python object per read, one _live_ptr per LOM object."""
    def __init__(self, ptr):
        self._live_ptr = ptr

    def __eq__(self, other):
        return isinstance(other, LomObject) and other._live_ptr == self._live_ptr

    __hash__ = object.__hash__


def test_live_objects_are_found_by_pointer_without_scanning(monkeypatch):
    rs = _load_script_module(); inst = make_instance(rs)
    tokens = [inst._identity_for(LomObject(ptr)) for ptr in range(500)]
    calls = []
    real = rs.same_live_object
    monkeypatch.setattr(rs, 'same_live_object', lambda a, b: calls.append(1) or real(a, b))
    assert inst._identity_for(LomObject(250)) == tokens[250]
    assert len(calls) == 1
    inst._check_identity(LomObject(250), tokens[250], True)


def test_evicted_pointer_gets_a_new_token(monkeypatch):
    rs = _load_script_module(); inst = make_instance(rs)
    monkeypatch.setattr(rs, 'MAX_TARGET_IDENTITIES', 3)
    first = inst._identity_for(LomObject(1))
    for ptr in (2, 3, 4): inst._identity_for(LomObject(ptr))
    assert inst._identity_for(LomObject(1)) != first and len(inst._identity_index) == 3
