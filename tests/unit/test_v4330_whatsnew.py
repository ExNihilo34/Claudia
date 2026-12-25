from pathlib import Path

from claudia import whatsnew

SAMPLE = """# Claudia changelog (code folder)

- v2.0.0-public.1 | 2026-01-02 | A new thing. Package version: 2.0.0.
  - It does something useful for you.
  - It is faster too, by a lot, because of a clever trick
    that spans two lines.
  - claudia/thing.py, tests/unit/test_thing.py.

- v1.5.0-public.1 | 2025-12-20 | An older thing. Package version: 1.5.0.
  - It fixed a small mistake.
"""


def test_reading_every_entry_newest_first(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(SAMPLE, encoding="utf-8")
    got = whatsnew.read(p)
    assert [e.version_text for e in got] == ["2.0.0", "1.5.0"]
    assert got[0].title == "A new thing."
    assert got[0].date == "2026-01-02"


def test_the_technical_file_list_is_left_out(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(SAMPLE, encoding="utf-8")
    got = whatsnew.read(p)
    assert not any("tests/unit" in pt or "claudia/thing.py" in pt for pt in got[0].points)
    assert len(got[0].points) == 2


def test_a_wrapped_line_becomes_one_point(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(SAMPLE, encoding="utf-8")
    got = whatsnew.read(p)
    assert any("clever trick" in pt and "two lines" in pt for pt in got[0].points)


def test_since_only_keeps_newer_versions(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text(SAMPLE, encoding="utf-8")
    assert [e.version_text for e in whatsnew.since(p, "1.5.0")] == ["2.0.0"]
    assert [e.version_text for e in whatsnew.since(p, "2.0.0")] == []
    assert len(whatsnew.since(p, "not a version")) == 2


def test_a_missing_file_is_no_news(tmp_path):
    assert whatsnew.read(tmp_path / "nope.md") == []
    assert whatsnew.since(tmp_path / "nope.md", "1.0.0") == []


def test_the_real_changelog_reads(tmp_path):
    here = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
    got = whatsnew.read(here)
    assert len(got) > 10
    assert all(e.title and e.date for e in got[:5])


def test_the_discord_command_answers_in_plain_words(tmp_path):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from claudia import commands
    from claudia_desktop import demo
    home = demo.build(tmp_path / "F")
    ctx = demo.Engine(home).ctx
    said = commands.handle_command("!whatsnew", "1", ctx)
    assert said and "**" in said
    two = commands.handle_command("!whatsnew 2", "1", ctx)
    assert two.count("**") >= 4
    bad = commands.handle_command("!whatsnew banana", "1", ctx)
    assert "number of versions" in bad


def test_words_before_the_first_point_are_kept_and_code_marks_dropped(tmp_path):
    p = tmp_path / "CHANGELOG.md"
    p.write_text("- v4.0.0-public.1 | 2026-12-24 | A window. Package version: 4.0.0.\n  It replaces the page\n  and the app.\n  - Open it with `app.bat`,\n    or not.\n"
                 "- v3.0.0 | 2026-11-01 | Old.\n  - One.\n", encoding="utf-8")
    assert [e.points for e in whatsnew.read(p)] == [["It replaces the page and the app.", "Open it with app.bat, or not."], ["One."]]


def test_a_home_she_has_worked_in_comes_from_before_the_window(tmp_path):
    assert whatsnew.came_from(tmp_path) is None
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "said.jsonl").write_text("{}\n", encoding="utf-8")
    assert whatsnew.parse_version(whatsnew.came_from(tmp_path)) < (4, 0, 0)
