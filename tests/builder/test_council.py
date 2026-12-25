from triumvirate.attachments import AttachmentSet
from triumvirate.council import Council, version_tuple
from triumvirate.runtime import make_router
from triumvirate.ui import ScriptedUI
from triumvirate.usage import Budget


def _council(cfg, tmp_path, answers, attachments=None):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "run", run_id="c1", use_cache=False)
    ui = ScriptedUI(answers)
    return Council(router, ui, attachments=attachments, budget=Budget(1.0), specs_dir=tmp_path / "specs"), ui


def test_conversation_to_approved_spec(cfg, tmp_path):
    council, ui = _council(cfg, tmp_path, ["I need a word counter", "/cost", "/spec", "/done", "none", "y"])
    result = council.run()
    assert result.approved and result.spec.name == "WordCount"
    assert result.spec_path.exists() and result.conversation_usd > 0
    text = ui.text
    assert "Triumvirate> " in text and "PROPOSED AGENT: WordCount" in text
    assert "ESTIMATED COST OF THIS BUILD" in text and "WEEKLY LIMITS" in text
    assert "R-SAFE-1" in text  # safety requirements added and shown


def test_decline_and_quit(cfg, tmp_path):
    council, _ = _council(cfg, tmp_path, ["word counter", "/done", "none", "n"])
    r = council.run()
    assert r.spec is not None and not r.approved
    council, _ = _council(cfg, tmp_path, ["/quit"])
    assert council.run().spec is None


def test_attach_command_and_upgrade_version_bump(cfg, tmp_path):
    import json

    agent = tmp_path / "Old"
    (agent / "wordcount_agent").mkdir(parents=True)
    (agent / "wordcount_agent" / "__init__.py").write_text("")
    (agent / "docs").mkdir()
    (agent / "docs" / "spec.json").write_text(json.dumps({"name": "WordCount", "version": "1.4.2",
                                                          "package": "wordcount_agent"}))
    council, ui = _council(cfg, tmp_path, [f"/attach {agent}", "/files", "add json output", "/done", "none", "y"])
    result = council.run()
    assert "Detected an existing agent" in ui.text and "WHAT I FOUND IN YOUR FILES" in ui.text
    assert result.spec.version == "1.5.0"
    assert result.attachments.base is not None


def test_attach_bad_path_is_reported(cfg, tmp_path):
    council, ui = _council(cfg, tmp_path, ["/attach C:/nope/missing", "/quit"])
    council.run()
    assert "Not found" in ui.text


def test_version_tuple():
    assert version_tuple("1.10.0") > version_tuple("1.9.9")
    assert version_tuple("2.0.0-beta") == (2, 0, 0)


def test_preattached_files_are_analysed_once(cfg, tmp_path):
    doc = tmp_path / "rules.md"
    doc.write_text("Never post after 10pm.")
    atts = AttachmentSet()
    atts.add(doc)
    council, ui = _council(cfg, tmp_path, ["bot", "/done", "none", "n"], attachments=atts)
    council.run()
    analyst_calls = [c for c in council.router.ledger.calls() if c.role == "attachment_analyst"]
    assert len(analyst_calls) == 1


def test_tier_answer_matches_whole_words_and_respects_none(cfg, tmp_path):
    cases = {
        "none - it only reads stock fundamentals and sorts them in order": 0,
        "no, it just summarizes postgres tables": 0,
        "it reads my repayment schedule": 0,
        "it sorts records in order of date": 0,
        "none": 0,
        "no.": 0,
        "money, it trades": 2,
        "it sends emails": 1,
        # A side effect named after a leading "no"/"none" still raises the tier.
        "no money, but it places orders": 2,
        "none, but it emails me": 1,
        "no, but it sends messages": 1,
        # Other word forms count as well.
        "yes, ordering groceries": 2,
        "it traded stocks": 2,
        "it's a crypto trader": 2,
        "funding transfers": 2,
        "it makes payouts": 2,
        "it posted to discord": 1,
        "it emailed people": 1,
    }
    for i, (answer, tier) in enumerate(cases.items()):
        council, _ = _council(cfg, tmp_path / str(i), ["I need a word counter", "/done", answer, "n"])
        result = council.run()
        assert result.spec.side_effect_tier == tier, answer
