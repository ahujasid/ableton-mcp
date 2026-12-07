"""Regression tests for running the Remote Script inside Live 10 (Python 2.7).

Live 10 embeds Python 2.7. Each test pins a defect seen on Live 10.1.43:

* the file had non-ASCII characters but no encoding declaration, so Live
  refused to import it (SyntaxError, PEP 263) and the control surface never
  appeared,
* ``isinstance(x, str)`` rejected the ``unicode`` strings Python 2's json
  module returns, so every command failed with "Command requires a string
  type and object params",
* ``str()`` around Live API text raised UnicodeEncodeError on non-ASCII
  values (a "0.00°" display value), breaking get_rack / get_device_chain,
* socket worker threads were starved of the GIL, so replies took 25 s+.

CI runs Python 3, which cannot execute the Python 2 paths, so the first three
are pinned by inspecting the source and the last by checking update_display
yields only on Python 2.
"""

import ast
from pathlib import Path

from tests.test_remote_script_bridge import REPO_SCRIPT, _load_script_module

SOURCE = REPO_SCRIPT.read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)

# Live API attributes that return text (unicode on Python 2).
TEXT_ATTRS = {"name", "str_for_value", "value_string", "class_name", "display_name"}


def test_encoding_declared_for_python2():
    first_two = SOURCE.splitlines()[:2]
    assert any("coding: utf-8" in line for line in first_two)


def test_no_isinstance_checks_against_bare_str():
    """Python 2 json yields unicode, which isinstance(x, str) rejects."""
    offenders = []
    for node in ast.walk(TREE):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "isinstance" and len(node.args) == 2:
            kinds = node.args[1].elts if isinstance(node.args[1], ast.Tuple) else [node.args[1]]
            if any(getattr(k, "id", None) == "str" for k in kinds):
                offenders.append(node.lineno)
    assert offenders == [], "use _STR instead of str at lines %s" % offenders


def test_live_text_is_not_converted_with_str():
    """str(u"0.00°") raises UnicodeEncodeError on Python 2; use _text()."""
    offenders = []
    for node in ast.walk(TREE):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "str" and node.args:
            arg = node.args[0]
            target = arg.func if isinstance(arg, ast.Call) else arg
            if isinstance(target, ast.Attribute) and target.attr in TEXT_ATTRS:
                offenders.append(node.lineno)
    assert offenders == [], "use _text() for Live text at lines %s" % offenders


class _DegreeParam(object):
    value = 0.0
    min = -180.0
    max = 180.0

    def str_for_value(self, value):
        return u"0.00°"


def test_parameter_report_keeps_non_ascii_display():
    module = _load_script_module()
    surface = module.AbletonMCP.__new__(module.AbletonMCP)
    assert surface._parameter_report(_DegreeParam())["display"] == u"0.00°"


def _update_display_sleeps(module, monkeypatch, py2):
    calls = []
    monkeypatch.setattr(module, "_PY2", py2)
    monkeypatch.setattr(module.time, "sleep", lambda seconds: calls.append(seconds))
    surface = module.AbletonMCP.__new__(module.AbletonMCP)
    surface._drain_commands = lambda: None
    surface.update_display()
    return calls


def test_update_display_yields_gil_only_on_python2(monkeypatch):
    module = _load_script_module()
    assert _update_display_sleeps(module, monkeypatch, py2=True) == [0.002]
    assert _update_display_sleeps(module, monkeypatch, py2=False) == []
