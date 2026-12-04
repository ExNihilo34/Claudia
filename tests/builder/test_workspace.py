import pytest

from triumvirate.protocol import parse_output
from triumvirate.workspace import LockedPathError, Workspace, list_test_cases, summarize_python


def test_locked_paths_cannot_be_written_or_edited(tmp_path):
    ws = Workspace(tmp_path, locked_prefixes=("tests/acceptance/",))
    ws.write("tests/acceptance/test_a.py", "x = 1\n", force=True)
    with pytest.raises(LockedPathError):
        ws.write("tests/acceptance/test_a.py", "x = 2\n")
    res = ws.apply(parse_output("<<<EDIT tests/acceptance/test_a.py>>>\n<<<SEARCH>>>\nx = 1\n<<<REPLACE>>>\nx = 9\n<<<END>>>"))
    assert res.errors and "locked" in res.errors[0]
    assert ws.read("tests/acceptance/test_a.py") == "x = 1\n"


def test_apply_reports_edit_of_missing_file_and_allowed_prefixes(tmp_path):
    ws = Workspace(tmp_path)
    res = ws.apply(parse_output("<<<EDIT nope.py>>>\n<<<SEARCH>>>\na\n<<<REPLACE>>>\nb\n<<<END>>>"))
    assert "does not exist" in res.errors[0]
    res = ws.apply(parse_output("<<<FILE src/x.py>>>\nx=1\n<<<END>>>"), allowed_prefixes=("tests/",))
    assert "outside" in res.errors[0]


def test_snapshot_diff_and_ignored_dirs(tmp_path):
    ws = Workspace(tmp_path)
    ws.write("pkg/a.py", "a = 1\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "junk.py").write_text("x")
    (tmp_path / "pkg" / "__pycache__").mkdir()
    (tmp_path / "pkg" / "__pycache__" / "a.cpython.pyc").write_text("x")
    assert ws.list_files() == ["pkg/a.py"]
    snap = ws.snapshot()
    ws.write("pkg/a.py", "a = 2\n")
    ws.write("pkg/b.py", "b = 1\n")
    diff = ws.diff_since(snap)
    assert "-a = 1" in diff and "+a = 2" in diff and "b/pkg/b.py" in diff
    assert ws.changed_since(snap) == ["pkg/a.py", "pkg/b.py"]


def test_summaries_and_test_inventory():
    src = '''
CONST = 1
def public(a: int, b: str = "x") -> bool:
    """Checks things."""
    return True
def _private():
    pass
class Thing:
    """A thing."""
    def __init__(self, x): ...
    def run(self) -> None: ...
    def _hidden(self): ...
'''
    s = summarize_python(src)
    assert "def public(a: int, b: str='x') -> bool  # Checks things." in s
    assert "_private" not in s and "_hidden" not in s
    assert "class Thing:" in s and "def run(self) -> None" in s and "CONST = ..." in s
    assert "syntax error" in summarize_python("def (:")
    tests = list_test_cases('def test_a():\n    """R1: does a."""\n\ndef helper(): pass\n')
    assert tests == ["test_a: R1: does a."]


def test_render_files_truncates_with_summary(tmp_path):
    ws = Workspace(tmp_path)
    ws.write("a.py", "def a():\n    return 1\n" * 5)
    ws.write("b.py", "def b():\n    return 2\n" + "# pad\n" * 500)
    text = ws.render_files(["a.py", "b.py"], max_chars=200)
    assert "### FILE: a.py" in text and "omitted to save space" in text and "def b()" in text
