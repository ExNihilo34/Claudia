"""4.68.0: before a setting is saved, the window says what it was and what it becomes."""

from claudia_desktop.settings_files import FIELDS

from .conftest import settle


def _page(window):
    window.go("settings")
    settle()
    return window.pages["settings"]


def test_one_change_is_told_with_both_values_and_can_go_back_alone(window):
    p = _page(window)
    cap, hour = p.inputs["limits.job_cap_usd"], p.inputs["schedule.scribe_hour"]
    assert not any(b.isVisible() for b in p.back.values()) and not p.bar.isVisible()
    cap.setValue(12)
    back = p.back["limits.job_cap_usd"]
    assert back.isVisible() and back.text() == "Was $8.00. Put it back" and back.accessibleName() == "One build: Was $8.00. Put it back"
    assert p.changed.text() == "One build: $8.00 becomes $12.00. Not saved yet. Claudia may then spend more." and p.changed.property("tone") == "warn"
    hour.setValue(9)
    back.click()
    assert cap.value() == 8 and back.isHidden() and set(p.changes()) == {"schedule.scribe_hour"}
    assert p.changed.text() == "Hour to read the break room: 6 becomes 9. Not saved yet." and not p.changed.property("tone")
    p.back["schedule.scribe_hour"].click()
    assert not p.bar.isVisible() and not p.changes()


def test_a_lower_limit_is_no_warning_and_of_many_changes_money_comes_first(window):
    p = _page(window)
    p.inputs["limits.job_cap_usd"].setValue(5)
    assert not p.changed.property("tone") and "spend more" not in p.changed.text()
    p.inputs["model.name"].setText("")
    p.inputs["evolve.auto_approve_tier0"].setChecked(True)
    p.inputs["schedule.quiet_from"].setCurrentIndex(p.inputs["schedule.quiet_from"].findData("22"))
    assert p.back["evolve.auto_approve_tier0"].text() == "Was off. Put it back" and p.back["schedule.quiet_from"].text() == "Was Never quiet. Put it back"
    assert p.changed.text() == "4 changes not saved yet: One build, Build cosmetic changes without asking, Claude model for answers and 1 more."
    p.inputs["limits.weekly_evolve_budget_usd"].setValue(40)
    assert p.changed.text() == "5 changes not saved yet. Claudia may then spend more. All builds in a week: $15.00 becomes $40.00." and p.changed.property("tone") == "warn"
    p.load()
    assert not p.changes() and not any(b.isVisible() for b in p.back.values())


def test_a_new_key_is_never_shown_and_can_be_dropped(window):
    p, where = _page(window), "env:OPENAI_API_KEY"
    for had, words in ((False, "Drop the new key"), (True, "Keep the old key")):
        p.had[where] = had
        p.secrets[where] = "sk-pretend-value"
        p._set(FIELDS[where], True)
        p._touch()
        assert p.back[where].text() == words and p.changed.text() == "OpenAI key: a new key. Not saved yet."
        p.back[where].click()
        assert not p.secrets and not p.changes() and p.inputs[where].text() == ("Set. Replace…" if had else "Not set. Add…")


def test_the_question_before_leaving_says_the_same(window, monkeypatch):
    from claudia_desktop.pages import settings
    p, seen = _page(window), []

    class Ask(settings.Sheet):
        def exec(self):
            seen.append(self.findChildren(settings.QWidget) and [x.text() for x in self.findChildren(type(p.changed))])
            return 0

    monkeypatch.setattr(settings, "Sheet", Ask)
    p.inputs["limits.job_cap_usd"].setValue(9)
    assert type(p).leave_ok(p) is False and any("One build: $8.00 becomes $9.00. Not saved yet." in t for t in seen[0])
