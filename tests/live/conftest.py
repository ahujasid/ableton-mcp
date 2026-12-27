import itertools
import os
import socket
import time

import pytest

from tests.live.harness import PREFIX, LiveMcp, empty_set_problems, snapshot, undo_back_to


def pytest_collection_modifyitems(config, items):
    if os.environ.get("ABLETON_MCP_LIVE") == "1":
        return
    skip = pytest.mark.skip(reason="live test: set ABLETON_MCP_LIVE=1 with Live open on a new empty set")
    for item in items:
        if "tests/live/" in str(item.fspath).replace(os.sep, "/"):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def live():
    try:
        socket.create_connection(("127.0.0.1", 9877), timeout=2).close()
    except OSError:
        pytest.exit("Live is not listening on 127.0.0.1:9877 (is the AbletonMCP control surface on?)", 2)
    client = LiveMcp()
    problems = empty_set_problems(client)
    if problems:
        client.close()
        pytest.exit("Refusing to test in this set: " + "; ".join(problems)
                    + ". Open a new set (File > New Live Set) and run again.", 2)
    start = snapshot(client)
    yield client
    try:
        undone = undo_back_to(client, start)
        print("\nlive tests: undid %d steps; the set is back as it was" % undone)
    finally:
        client.close()


_names = itertools.count(1)


@pytest.fixture
def new_track(live, request):
    """Create a fresh MIDI track for one test; returns its target record."""
    def make(kind="midi", clip_length=None):
        name = "%s-%s-%d-%d" % (PREFIX, request.node.name[5:30], int(time.time()) % 100000, next(_names))
        params = {"action": "create_track", "kind": kind, "name": name}
        if clip_length is not None:
            params["clip_length"] = clip_length
        return live.cmd("edit_structure", **params)
    return make
