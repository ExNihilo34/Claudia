"""4.7.0: a key in a settings file never leaves the computer, whatever form it is written in."""
import json

import pytest

from claudia.safety import redact
from triumvirate.attachments import AttachmentSet

KEY = "live" + "9f8e7d6c5b4a39281706"          # joined, so no secret scanner mistakes it for a real one


@pytest.mark.parametrize("text", [
    f'{{"broker_api_key": "{KEY}"}}', f"discord_token: {KEY}", f"  broker-api-key: {KEY}  # note", f'API_KEY: str = "{KEY}"',
    f"config = {{'secret': '{KEY}'}}", f'config["api_key"] = "{KEY}"', f"BROKER_TOKEN={KEY}"])
def test_a_key_in_any_settings_form_is_blanked(text):
    assert KEY not in redact(text)


@pytest.mark.parametrize("text", ["the token count was 4200", "max_tokens=settings.max_output_tokens", "it sorts records in order"])
def test_ordinary_words_and_code_are_left_alone(text):
    assert redact(text) == text


def test_what_stays_here_is_counted_and_never_shown(tmp_path):
    agent = tmp_path / "Shelf"
    agent.mkdir()
    (agent / "main.py").write_text("def main():\n    pass\n")
    (agent / "settings.json").write_text(json.dumps({"library_api_key": KEY, "size": 3}))
    (agent / ".env").write_text(f"TOKEN={KEY}\n")
    s = AttachmentSet()
    s.add(agent)
    item = s.items_view()[0]
    assert item["keys"] == [["settings.json", 1]] and item["secret_files"] == [".env"] and item["role"] == "improve"
    assert KEY not in json.dumps(s.items_view()) + s.listing() + s.digest() + s.analysis_input()
    assert "1 value that looked like a key" in s.listing()
