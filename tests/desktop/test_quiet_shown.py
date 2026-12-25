"""4.20.0: quiet hours in the window."""

from __future__ import annotations

import json
from datetime import datetime

from claudia_desktop.widgets import DayBar

from .conftest import until


def test_choosing_hours_draws_the_day_and_saves_them(window, home):
    window.go("settings")
    page = window.pages["settings"]
    assert page.day.words() == "Never quiet"
    box = page.inputs["schedule.quiet_from"]
    box.setCurrentIndex(box.findData("23"))
    assert page.day.words() == "Quiet from 11 PM to 7 AM, 8 hours" and page.changes() == {"schedule.quiet_from": "23"}
    page.files.save(page.changes())
    from claudia import quiet
    assert quiet.hours(home) == (23, 7)


def test_the_window_says_that_it_is_quiet(window, home):
    h = datetime.now().hour
    toml = home / "config" / "claudia.toml"
    toml.write_text(toml.read_text().replace('quiet_from = ""', f'quiet_from = "{h}"').replace('quiet_to = "7"', f'quiet_to = "{(h + 2) % 24}"'))
    (home / "logs" / "held.json").write_text(json.dumps([{"ts": "x", "text": "y"}]))
    window.refresh()
    until(lambda: window.foot_text.text() == "Running, quiet hours")
    assert window.snap.claudia.quiet.endswith("1 message waits.")


def test_the_day_bar_draws_every_span(qapp):
    b = DayBar()
    b.resize(400, 80)
    for start, end in ((None, 7), (23, 7), (0, 6), (12, 13), (22, 0), (5, 5)):
        b.set(start, end, 6)
        assert not b.grab().isNull() and b.words()
