import json
import zipfile

from triumvirate.attachments import AttachmentSet, is_secret_file, load_attachment, redact


def _agent(tmp_path):
    root = tmp_path / "MyAgent"
    (root / "my_agent").mkdir(parents=True)
    (root / "my_agent" / "__init__.py").write_text("")
    (root / "my_agent" / "core.py").write_text("def run(x: int) -> int:\n    '''Runs.'''\n    return x\n")
    (root / "requirements.txt").write_text("requests>=2\n")
    (root / ".env").write_text("OPENAI_API_KEY=sk-proj-abcdefghijklmnopqrstuvwxyz123456\n")
    (root / ".env.example").write_text("OPENAI_API_KEY=\n")
    (root / "docs").mkdir()
    (root / "docs" / "spec.json").write_text(json.dumps({"name": "MyAgent", "package": "my_agent", "version": "1.2.0"}))
    (root / "evals" / "heldout").mkdir(parents=True)
    (root / "evals" / "heldout" / "test_h.py").write_text("def test_h(): pass\n")
    (root / ".venv").mkdir()
    (root / ".venv" / "x.py").write_text("ignored")
    (root / "config.py").write_text('API_KEY = "abcd1234abcd1234abcd"\n')
    return root


def test_secret_detection_and_redaction():
    from pathlib import Path

    assert is_secret_file(Path(".env")) and is_secret_file(Path("server.pem"))
    assert not is_secret_file(Path(".env.example")) and not is_secret_file(Path("main.py"))
    text = ("key sk-ant-api03-ABCDEFGHIJKLMNOP and AIzaSyA1234567890abcdefghijklmnopqrstu "
            "hook https://discord.com/api/webhooks/123/abc password = 'hunter2hunter2hunter2'")
    out = redact(text)
    assert "sk-ant" not in out and "AIza" not in out and "webhooks/123" not in out and "hunter2" not in out
    assert out.count("[REDACTED]") == 4


def test_agent_folder_detected_without_secrets(tmp_path):
    att = load_attachment(_agent(tmp_path))
    rels = {f.rel for f in att.files}
    assert att.is_agent and att.package == "my_agent" and att.spec["version"] == "1.2.0"
    assert ".env" not in rels and ".env" in att.skipped_secrets and ".env.example" in rels
    assert not any(r.startswith(".venv") for r in rels)
    cfg_file = next(f for f in att.files if f.rel == "config.py")
    assert "abcd1234abcd1234abcd" not in cfg_file.text
    assert att.heldout_dir is not None


def test_single_script_and_documents(tmp_path):
    script = tmp_path / "bot.py"
    script.write_text("def main():\n    pass\n\nif __name__ == '__main__':\n    main()\n")
    assert load_attachment(script).is_agent
    doc = tmp_path / "notes.docx"
    with zipfile.ZipFile(doc, "w") as zf:
        zf.writestr("word/document.xml", "<w:document><w:p><w:t>Use the v2 API</w:t></w:p></w:document>")
    att = load_attachment(doc)
    assert att.files[0].kind == "doc" and "Use the v2 API" in att.files[0].text


def test_attachment_set_views_and_copy(tmp_path):
    agent = _agent(tmp_path)
    data = tmp_path / "prices.csv"
    data.write_text("date,close\n2026-01-01,1\n")
    guide = tmp_path / "api.md"
    guide.write_text("# API\nPOST /orders creates an order.")
    s = AttachmentSet()
    s.add(agent)
    s.add(data)
    s.add(guide)
    assert s.base is s.items[0]
    assert "EXISTING AGENT TO IMPROVE" in s.listing()
    assert "previous spec: MyAgent v1.2.0" in s.digest()
    assert "POST /orders" in s.reference_text() and "my_agent" not in s.reference_text()
    assert [f.rel for f in s.data_files()] == ["prices.csv"]
    full = s.analysis_input()
    assert full.index("MyAgent/") < full.index("api.md")
    dest = tmp_path / "copy"
    copied = s.copy_base_to(dest)
    assert "my_agent/core.py" in copied and not (dest / "docs").exists() and not (dest / ".env").exists()
    restored = AttachmentSet.from_state(s.to_state())
    assert len(restored.items) == 3 and restored.base_index == 0
    s.set_base(None)
    assert s.base is None
    s.remove(0)
    assert len(s.items) == 2


def test_reference_only_choice_survives_a_saved_spec(tmp_path):
    # "/base none" (reference only) must still hold when the build starts later from the saved spec.
    s = AttachmentSet()
    s.add(_agent(tmp_path))
    assert s.base_index == 0
    s.set_base(None)
    restored = AttachmentSet.from_state(s.to_state())
    assert restored.base is None and restored.base_index is None
    assert "my_agent/core.py" in restored.reference_text()  # reference code stays in the context
    # A base that can no longer be loaded is reported, and no other agent silently takes its place.
    other = tmp_path / "other"
    other.mkdir()
    script = other / "bot.py"
    script.write_text("def main():\n    pass\n\nif __name__ == '__main__':\n    main()\n")
    state = {"paths": [str(tmp_path / "missing_agent"), str(script)], "base_index": 0}
    restored = AttachmentSet.from_state(state)
    assert restored.base is None and len(restored.items) == 1
    assert any("could not be loaded" in d for d in restored.dropped)


# ----------------------------------------------------------------------------- keys in settings files
# Regression: keys kept as JSON, YAML, TOML or Python-dict entries (a closing quote before the colon, a prefix such
# as broker_api_key, or an unquoted YAML value) reached all three vendors unredacted, both from an attached folder
# and, in an upgrade, from the old agent's files copied into the new workspace.
# Token-shaped values are joined at run time so the fake strings never sit whole in the source, where secret
# scanners would mistake them for real Discord bot tokens.
SETTINGS_SECRETS = {
    "yaml_key": "live9f8e7d6c5b4a39281706",
    "yaml_discord": ".".join(["MTE5NzA4MTIzNDU2Nzg5MDEyMw", "GhIjKl", "abcdefghijklmnopqrstuvwxyz0123"]),
    "dict_key": "zzzzzzzzzzzzzzzzzzzzzzzz",
    "dict_secret": "s3cr3t-valu3-s3cr3t-valu3",
    "json_key": "live-9f8e7d6c5b4a3928170615",
    "json_token": ".".join(["MTIzNDU2Nzg5MDEyMzQ1Njc4OTA", "XyZ123", "abcdefghijklmnopqrstuvwxyz98765"]),
    "json_pem": "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC",
    "toml_key": "toml9f8e7d6c5b4a39281706",
    "toml_quoted_name": "tq9f8e7d6c5b4a39281706aa",
    "toml_long_name": "longname9f8e7d6c5b4a39281706",
    "ini_key": "ini9f8e7d6c5b4a39281706x",
    "ini_prefixed": "inib9f8e7d6c5b4a3928170x",
    "typed_constant": "typed9f8e7d6c5b4a39281706",
}


def _settings_files(root):
    s = SETTINGS_SECRETS
    root.mkdir(parents=True, exist_ok=True)
    # Windows line endings, an indented block and a trailing comment, as a hand-edited settings.yaml has
    (root / "settings.yaml").write_bytes(
        f"broker:\r\n  broker_api_key: {s['yaml_key']}\r\n  discord_token: {s['yaml_discord']}  # bot\r\n"
        "log_level: INFO\r\n".encode())
    (root / "helper.py").write_text(
        f"config = {{\"api_key\": \"{s['dict_key']}\", 'secret': '{s['dict_secret']}'}}\n"
        f"API_KEY: str = \"{s['typed_constant']}\"\n"            # a typed Python constant
        "self_token = settings.slack_bot_token_value\n")
    (root / "config.json").write_text(json.dumps({
        "broker_api_key": s["json_key"], "discord_bot_token": s["json_token"], "symbol": "SPY",
        "service": {"private_key": f"-----BEGIN PRIVATE KEY-----\n{s['json_pem']}\n-----END PRIVATE KEY-----\n"},
    }, indent=2))
    (root / "settings.toml").write_text(
        f"[broker]\napi_key = \"{s['toml_key']}\"\n\"discord_token\" = \"{s['toml_quoted_name']}\"\n"
        # a long name: more than 40 characters after the key word
        f"api_key_for_the_very_long_named_production_trading_account = \"{s['toml_long_name']}\"\n")
    # an INI file with lower-case names and no quotes
    (root / "broker.ini").write_text(
        f"[broker]\napi_key = {s['ini_key']}\nbroker_api_key={s['ini_prefixed']}\nsymbol = SPY\n")
    return root


def _assert_no_settings_secret(text, where):
    leaked = [name for name, value in SETTINGS_SECRETS.items() if value in text]
    assert not leaked, f"{where} still contains {leaked}"


def test_keys_in_json_yaml_toml_and_dict_attachments_are_redacted_before_any_vendor_call(tmp_path):
    from triumvirate.llm import redact_keys

    folder = _settings_files(tmp_path / "notes")
    s = AttachmentSet()
    att = s.add(folder)
    assert not att.is_agent and {f.rel for f in att.files} >= {"settings.yaml", "helper.py", "config.json",
                                                                "settings.toml", "broker.ini"}
    for f in att.files:           # the attachment reader already redacts what it keeps in memory
        if f.text:
            _assert_no_settings_secret(f.text, f.rel)
    for name, text in (("analysis_input", s.analysis_input()), ("reference_text", s.reference_text()),
                       ("digest", s.digest())):
        _assert_no_settings_secret(text, name)
        _assert_no_settings_secret(redact_keys(text)[0], name)
    ref = s.reference_text()
    # names, plain settings and code are kept, so the model can still read the files
    assert "broker_api_key: [REDACTED]" in ref and "log_level: INFO" in ref and '"api_key": "[REDACTED]"' in ref


def test_keys_in_an_upgraded_agents_settings_files_are_redacted_before_any_vendor_call(cfg, tmp_path, monkeypatch):
    from triumvirate.llm import redact_keys
    from triumvirate.providers.base import Completion, Usage
    from triumvirate.runtime import make_router
    from triumvirate.workspace import Workspace

    agent = _agent(tmp_path)
    _settings_files(agent)
    s = AttachmentSet()
    s.add(agent)
    assert s.base is not None
    dest = tmp_path / "ws"
    copied = s.copy_base_to(dest)
    assert {"settings.yaml", "config.json", "settings.toml", "helper.py", "broker.ini"} <= set(copied)
    rendered = Workspace(dest).render_files(copied)
    assert SETTINGS_SECRETS["json_key"] in rendered      # the copied files themselves are the old agent's own
    out, n = redact_keys(rendered)
    _assert_no_settings_secret(out, "rendered workspace files")
    assert n >= len(SETTINGS_SECRETS)
    assert '"symbol": "SPY"' in out and "self_token = settings.slack_bot_token_value" in out
    assert "api_key = [REDACTED]\nbroker_api_key=[REDACTED]\nsymbol = SPY" in out
    assert 'API_KEY: str = "[REDACTED]"' in out

    # and through the router, which is the only way text reaches a vendor
    seen = {}

    class Spy:
        name = "openai"

        def complete(self, **kw):
            seen.update(kw)
            return Completion(text='{"ok": true}', usage=Usage(1, 1), model=kw["model"])

    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r")
    router.providers["openai"] = Spy()
    router.call("feasibility_checker", "spec_check", stage="conversation", focus="x", spec_json=rendered)
    _assert_no_settings_secret(seen["system"] + seen["context"] + seen["prompt"], "the vendor call")
    assert any(e["kind"] == "key_redacted" for e in router.ledger.events())


def test_redaction_keeps_code_identifiers_and_plain_settings():
    from triumvirate.llm import redact_keys

    code = ("self.token = settings.slack_bot_token_value\n"
            "api_key: str = config.get_api_key_from_vault()\n"
            "    api_key: Optional[str] = None\n"
            "headers[\"token\"] = settings.token_value\n"
            "client = Client(token=settings.discord_token_value)\n"
            "if name == 'token': kind = 'string'\n"
            "max_tokens: 4096\n"
            "token_url: https://auth.example.com/oauth2/token\n"
            # Regression: these names in code were redacted, so the builder saw "max_tokens": [REDACTED], an EDIT
            # copying that line failed with "SEARCH text not found", and the analyst read [REDACTED] = 300.
            "body = {\n    \"model\": model,\n    \"max_tokens\": settings.max_output_tokens\n}\n"
            "class Usage:\n    input_tokens_details: UsageInputTokensDetails\n"
            "    token_provider: TokenProviderProtocol\n"
            "def refresh(token_provider: TokenProviderProtocol) -> None:\n"
            "_lazy = {\n    \"CreateInteractionAuthTokenGlobals\": \".createinteractionauthtoken\",\n}\n"
            "const client = new Client({\n  token: process.env.DISCORD_TOKEN\n})\n"
            "class TokenRefresher:\n    refresh_after_seconds = 300\n"
            "kwargs = dict(max_tokens=settings.max_output_tokens)\n"
            "tokens = tokenizer.encode_plain(text)\n"
            "headers = {\"X-aws-ec2-metadata-token-ttl-seconds\": _IMDSV2_SESSION_TOKEN_TTL_SECONDS\n"
            "decoded_secret = base64.b64decode(secret[6:])\n"
            "    \"subject_token_type\": _X509_SUBJECT_TOKEN_TYPE,\n"
            # a dotted attribute chain is not a Discord bot token
            "x = NotificationServiceClient.config.get_notification_preferences_v2()\n")
    assert redact_keys(code) == (code, 0)
    assert redact(code) == code      # the attachment reader leaves the same code alone


def test_redaction_stays_fast_on_long_runs_of_name_like_text():
    import time

    from triumvirate.llm import redact_keys

    text = "token_" * 60_000 + "\n" + "secret-" * 50_000      # long words full of key-like names, no value
    start = time.monotonic()
    assert redact_keys(text) == (text, 0) and redact(text) == text
    assert time.monotonic() - start < 10      # well under a second here; minutes if the search were quadratic
    markers = "-----BEGIN PRIVATE KEY-----" * 20_000            # BEGIN markers and never an END
    start = time.monotonic()
    assert redact_keys(markers) == (markers, 0) and redact(markers) == markers
    assert time.monotonic() - start < 5       # a tenth of a second here; 20 s if each marker searched 20,000 chars


def test_more_secret_file_names_are_never_read():
    from pathlib import Path

    for name in ("client_secret_1234-abc.apps.googleusercontent.com.json", "api_keys.json", "openai_api_key.txt",
                 ".envrc", "id_ecdsa", "id_dsa"):
        assert is_secret_file(Path(name)), name
    for name in ("config.json", "settings.yaml", "api_keys.json.example", "api_client.py", "tokenizer.json"):
        assert not is_secret_file(Path(name)), name


def test_private_key_markers_kept_as_constants_do_not_hide_the_code_between_them(tmp_path):
    # Regression: the private-key pattern accepted any text between the markers, so a BEGIN marker kept as a
    # constant in one rendered file and an END marker in a later one made everything between them, whole files
    # included, reach the builder as one [REDACTED].
    from triumvirate.llm import redact_keys
    from triumvirate.workspace import Workspace

    keys_py = ('PEM_START = "-----BEGIN PRIVATE KEY-----"\n\n\n'
               "def looks_like_pem(text: str) -> bool:\n    return text.strip().startswith(PEM_START)\n")
    core_py = "from agent.keys import looks_like_pem\n\n\ndef load(path):\n    return path.read_text()\n"
    test_py = ('PEM_END = "-----END PRIVATE KEY-----"\n'
               'FAKE = "-----BEGIN PRIVATE KEY-----\\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\\n-----END PRIVATE KEY-----\\n"\n'
               "\n\ndef test_fake_key_is_pem():\n    assert looks_like_pem(FAKE)\n")
    ws = Workspace(tmp_path / "ws")
    for rel, body in (("agent/keys.py", keys_py), ("agent/core.py", core_py), ("tests/test_keys.py", test_py)):
        ws.write(rel, body)
    out, _ = redact_keys(ws.render_files(["agent/keys.py", "agent/core.py", "tests/test_keys.py"]))
    assert keys_py in out and core_py in out           # every line between the two markers is kept
    assert 'PEM_END = "-----END PRIVATE KEY-----"' in out and "def test_fake_key_is_pem" in out
    assert "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" not in out   # a real key block (here the fake one) is still redacted
    one_file = keys_py + 'PEM_END = "-----END PRIVATE KEY-----"\n'
    assert redact(one_file) == one_file and redact_keys(one_file) == (one_file, 0)
    # the service-account case: a key block inside a JSON string, with \n escapes, is still redacted
    sa = json.dumps({"type": "service_account", "private_key": "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkq"
                     "hkiG9w0BAQEFAASC\n-----END PRIVATE KEY-----\n", "client_id": "1234"})
    for text in (redact(sa), redact_keys(sa)[0]):
        assert "MIIEvQIBADANBgkq" not in text and '"client_id": "1234"' in text
