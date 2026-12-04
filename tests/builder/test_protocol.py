import pytest

from triumvirate.protocol import ProtocolError, apply_pairs, extract_json, normalize_path, parse_output


def test_parses_files_edits_deletes_and_sections():
    text = """intro text
<<<FILE pkg/a.py>>>
print('a')
<<<END>>>
<<<EDIT pkg/b.py>>>
<<<SEARCH>>>
x = 1
<<<REPLACE>>>
x = 2
<<<SEARCH>>>
y = 1
<<<REPLACE>>>
y = 3
<<<END>>>
<<<DELETE old.py>>>
<<<NOTES>>>
- assumed utf-8
<<<END>>>
"""
    out = parse_output(text)
    assert [w.path for w in out.writes] == ["pkg/a.py"]
    assert out.writes[0].content == "print('a')\n"
    assert out.edits[0].pairs == [("x = 1", "x = 2"), ("y = 1", "y = 3")]
    assert out.deletes == ["old.py"]
    assert out.sections["NOTES"] == "- assumed utf-8"
    assert out.incomplete == []


def test_unterminated_block_is_marked_incomplete():
    out = parse_output("<<<FILE a.py>>>\nprint(1)\n<<<FILE b.py>>>\nprint(2)\n<<<END>>>\n")
    assert out.incomplete == ["a.py"]
    assert [w.path for w in out.writes] == ["b.py"]


def test_code_fences_inside_file_are_stripped():
    out = parse_output("<<<FILE a.py>>>\n```python\nx = 1\n```\n<<<END>>>")
    assert out.writes[0].content == "x = 1\n"


@pytest.mark.parametrize("bad", ["../evil.py", "/etc/passwd", "C:/Windows/x.py", "a/../../b.py", ""])
def test_unsafe_paths_rejected(bad):
    with pytest.raises(ProtocolError):
        normalize_path(bad)


def test_windows_separators_normalised():
    assert normalize_path(".\\pkg\\mod.py") == "pkg/mod.py"


def test_apply_pairs_exact_whitespace_tolerant_and_errors():
    src = "a = 1   \nb = 2\nb = 2\n"
    new, errs = apply_pairs(src, [("a = 1", "a = 10")])
    assert new.startswith("a = 10") and not errs
    _, errs = apply_pairs(src, [("b = 2", "b = 3")])
    assert "matches 2 places" in errs[0]
    _, errs = apply_pairs(src, [("zzz", "q")])
    assert "not found" in errs[0]
    new, errs = apply_pairs("def f():\n    return 1  \n", [("def f():\n    return 1", "def f():\n    return 2")])
    assert "return 2" in new and not errs


def test_extract_json_variants():
    assert extract_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('prefix {"a": "x}y", "b": [1, 2]} suffix') == {"a": "x}y", "b": [1, 2]}
    assert extract_json('{"a": [1, 2,],}') == {"a": [1, 2]}
    assert extract_json("[1, 2]") == [1, 2]
    with pytest.raises(ProtocolError):
        extract_json("no json here")
