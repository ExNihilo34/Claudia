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
