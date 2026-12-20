"""3.2.1: with the shared room file REVISION 3, Smith's lines in #meeting_room reach Claudia (before, talk_tail
dropped every speaker not in AGENTS). Made by Claude 2026-11-28."""
import time

from claudia import partners


def test_claudia_hears_smith_in_the_meeting_room(tmp_path):
    now = time.time()
    partners.talk_append(tmp_path, "Smith", "Mister Anderson's key file is readable by every user.", now)
    partners.talk_append(tmp_path, "Nobody", "an outsider", now)
    said = [str(line) for line in partners.talk_tail(tmp_path)]
    assert any("Smith" in s and "key file" in s for s in said)
    assert not any("outsider" in s for s in said)


def test_smith_is_a_seat_but_not_a_trader():
    assert "Smith" in partners.AGENTS and "Claudia" in partners.AGENTS
    assert "does not trade" in partners.ROLES["Smith"]
    assert "Smith" in partners.others("Claudia")
