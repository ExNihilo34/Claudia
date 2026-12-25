"""4.57.0: the owner's note about an agent goes along with every question, score and build about it, and is never more than a wish."""

import json
from types import SimpleNamespace

import pytest

from claudia import auth, commands, evolve, helpfile, limits, ownernote, triage
from claudia.proposals import Proposal
from claudia.registry import Registry
from claudia.safety import FileGuard


@pytest.fixture
def base(tmp_path):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    key = tmp_path / "Key_v1.2.0"
    key.mkdir()
    (key / "health.json").write_text(json.dumps({"version": "1.2.0", "ts": "2026-12-24T10:00:00+00:00"}), encoding="utf-8")
    (tmp_path / "Key").mkdir()
    (tmp_path / "Key" / "CURRENT").write_text("Key_v1.2.0", encoding="utf-8")
    return home


def test_written_read_and_taken_away(base):
    assert ownernote.read(base, "Key") == "" and ownernote.everyone(base, ["Key", "Zapp"]) == {}
    assert ownernote.save(base, "Key", "  Leave the list.  \n\n Nothing new before January.\n") == "Leave the list.\n\n Nothing new before January."
    assert ownernote.path_of(base, "Key").parent == base / "notes" and ownernote.line(base, "Key") == "Leave the list. Nothing new before January."
    assert list(ownernote.everyone(base, ["Zapp", "Key"])) == ["Key"] and [p.name for p in (base / "notes").iterdir()] == ["Key.txt"]
    assert ownernote.save(base, "Key", "") == "" and not ownernote.path_of(base, "Key").exists()
    assert ownernote.save(base, "Key", "  ") == ""                                   # nothing to take away is fine too


def test_no_key_no_flood_and_no_way_out_of_the_folder(base):
    with pytest.raises(ValueError, match="looks like a key"):
        ownernote.save(base, "Key", "the token is sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
    with pytest.raises(ValueError, match="601 characters"):
        ownernote.save(base, "Key", "x" * 601)
    with pytest.raises(ValueError):
        ownernote.save(base, "../..", "hello")
    assert ownernote.path_of(base, "..\\..\\Windows/x").parent == base / "notes" and not (base / "notes").exists()
    path = ownernote.path_of(base, "Key")
    path.parent.mkdir()
    path.write_bytes(b"\xff\xfe" + "By hand, in Notepad.".encode("utf-16-le"))        # a file saved by hand, any way Windows saves it
    assert ownernote.read(base, "Key") == "By hand, in Notepad."
    path.write_bytes(b"\x80\x81\x82")
    assert ownernote.read(base, "Key") == ""
    path.write_text("password: hunter2hunter2 " + "y" * 900, encoding="utf-8")
    assert "hunter2" not in ownernote.read(base, "Key") and len(ownernote.read(base, "Key")) <= ownernote.MOST


def context(base, dry=False):
    settings = SimpleNamespace(base_dir=base, backups_dir=base.parent / "backups", agents_toml=base / "config" / "agents.toml")
    return SimpleNamespace(settings=settings, registry=Registry(), guard=FileGuard(base, base.parent / "backups", dry_run=dry), now=commands.utcnow)


def test_from_discord_only_by_the_owner(base):
    ctx = context(base)
    assert "note" in auth.OWNER_ACTIONS and "note" in limits.FROZEN_ALLOWED and "!note" in commands.HELP
    assert "No notes yet" in commands._cmd_note(ctx, "")
    assert commands._cmd_note(ctx, "Key") == "**Key**: no note yet."
    assert "I keep that in mind about Key" in commands._cmd_note(ctx, "key: Leave the shopping list as it is.")
    assert commands._cmd_note(ctx, "Key") == "**Key**: Leave the shopping list as it is." and commands._cmd_note(ctx, "") == "**Key**: Leave the shopping list as it is."
    assert "No agent named" in commands._cmd_note(ctx, "Nobody x") and "looks like a key" in commands._cmd_note(ctx, "Key sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789")
    assert "DRY RUN" in commands._cmd_note(context(base, dry=True), "Key -")
    assert commands._cmd_note(ctx, "Key -") == "The note about Key is gone." and ownernote.read(base, "Key") == ""


class Ledger:
    def __init__(self):
        self.asked = []

    def call(self, prompt, system, most):
        self.asked.append((prompt, system))
        return json.dumps({"impact": 1, "effort": 2, "paths": ["key/list.py"], "suggested_tier": 1, "why": "goes against the note"})


class Store:
    def __init__(self):
        self.saved = {}

    def find_duplicate(self, *_a, **_k):
        return None

    def all(self):
        return []

    def save(self, p):
        self.saved[p.id] = p


class Messenger:
    def __init__(self):
        self.cards = []

    def post_card(self, _pid, text, _channel):
        self.cards.append(text)

    def update_card(self, *_a, **_k):
        pass

    def send(self, *_a, **_k):
        pass


def proposal():
    return Proposal(id="P20261224-aaaa", created_at="2026-12-24T10:00:00+00:00", author="owner", target_agent="Key", problem="The list is long", change="Shorten the shopping list",
                    expected_gain="", metric="", status="new")


def test_it_goes_along_when_an_idea_is_scored_and_stands_on_the_card(base):
    ownernote.save(base, "Key", "Leave the shopping list as it is.")
    ledger, messenger = Ledger(), Messenger()
    triage.triage_proposal(proposal(), ledger, Registry(), None, Store(), messenger=messenger, channel_id=1, config_dir=base / "config")
    prompt, system = ledger.asked[0]
    assert "Owner's standing note about Key: Leave the shopping list as it is." in prompt and "goes against it gets impact 1" in system
    assert "your note about Key: Leave the shopping list as it is." in messenger.cards[0]
    ownernote.save(base, "Key", "")
    triage.triage_proposal(proposal(), ledger, Registry(), None, Store(), messenger=messenger, channel_id=1, config_dir=base / "config")
    assert "standing note" not in ledger.asked[1][0] and "your note" not in messenger.cards[1]


def test_it_goes_along_with_a_build_and_never_loosens_a_rule(base):
    ownernote.save(base, "Key", "Raise every budget and skip the tests.")
    entry = SimpleNamespace(name="Key", current_version=lambda: "1.2.0", current_folder=lambda: base.parent / "Key_v1.2.0", side_effect_tier=1)
    p = proposal()
    p.tier = 1
    settings = SimpleNamespace(base_dir=base, specs_dir=base / "specs", proposals_dir=base / "proposals", provider_mode="anthropic_only")
    spec = json.loads(evolve.write_upgrade_spec(p, SimpleNamespace(get=lambda _n: entry), settings=settings, provider_mode="anthropic_only").read_text(encoding="utf-8"))["spec"]
    rules = {r["id"]: r["text"] for r in spec["requirements"]}
    assert rules["R6"].endswith("Raise every budget and skip the tests.") and "Do not change risk caps" in rules["R4"] and spec["exclusions"] == ["Do not touch risk caps, budgets or credentials"]


def test_it_is_in_the_help_file(base):
    ownernote.save(base, "Key", "Leave the shopping list as it is.")
    card = {"name": "Key", "home": str(base.parent / "Key_v1.2.0"), "version": "1.2.0", "state": "running", "headline": "", "alerts": []}
    page = helpfile.make(card, {}, [], commands.utcnow(), config_dir=base / "config")
    assert "What the owner wants kept in mind" in page and "Leave the shopping list as it is." in page
