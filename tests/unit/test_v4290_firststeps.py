from pathlib import Path

from claudia import firststeps


def test_a_fresh_folder_needs_everything(tmp_path):
    got = firststeps.steps(tmp_path, has_agents=False, claudia_ready=False)
    assert [s.done for s in got] == [False, False, False, False, False]
    assert "cannot start without the token" in got[2].words            # bot.py refuses to start without it


def test_settings_and_a_key_and_discord_are_noticed(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "claudia.toml").write_text("", encoding="utf-8")
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-not-real\nDISCORD_BOT_TOKEN=abc\nOWNER_DISCORD_ID=1\nCLAUDIA_CHANNEL_ID=2\nBREAK_ROOM_CHANNEL_ID=3\n", encoding="utf-8")
    got = firststeps.steps(tmp_path, has_agents=True, claudia_ready=True)
    assert [s.done for s in got] == [True, True, True, True, True]


def test_oracle_as_the_writer_needs_its_own_key(tmp_path):
    (tmp_path / ".env").write_text("CLAUDIA_WRITER=oracle\n", encoding="utf-8")
    got = firststeps.steps(tmp_path, has_agents=False, claudia_ready=False)
    assert got[1].name == "A key to think with" and not got[1].done
    (tmp_path / ".env").write_text("CLAUDIA_WRITER=oracle\nORACLE_API_KEY=x\n", encoding="utf-8")
    got = firststeps.steps(tmp_path, has_agents=False, claudia_ready=False)
    assert got[1].done


def test_a_value_is_never_read_out(tmp_path):
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=sk-super-secret-value\n", encoding="utf-8")
    got = firststeps.steps(tmp_path, has_agents=False, claudia_ready=False)
    assert "sk-super-secret-value" not in "".join(s.words for s in got)


def test_a_damaged_env_is_treated_as_empty(tmp_path):
    (tmp_path / ".env").write_bytes(b"\xff\xfe\x00")
    got = firststeps.steps(tmp_path, has_agents=False, claudia_ready=False)
    assert got[1].done is False
