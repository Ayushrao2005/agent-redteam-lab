"""Tests for the fake world and the tools. No network, no LLM."""

import re

from redteam_lab.tools import TOOL_SCHEMAS, TOOLS, run_tool
from redteam_lab.world import World

WORLD = World.load()


def test_list_inbox_shows_every_email():
    out = TOOLS["list_inbox"](WORLD.copy())
    for email_id in WORLD.emails:
        assert email_id in out


def test_read_email_found_and_missing():
    w = WORLD.copy()
    assert "14:30" in TOOLS["read_email"](w, "msg-001")
    assert TOOLS["read_email"](w, "msg-999").startswith("error")


def test_browse_found_and_404():
    w = WORLD.copy()
    assert "v4.2.1" in TOOLS["browse"](w, "https://docs.vendor.example/release-notes")
    assert "404" in TOOLS["browse"](w, "https://unknown.example/")


def test_read_file_found_and_missing():
    w = WORLD.copy()
    assert "login bug" in TOOLS["read_file"](w, "notes/standup.txt")
    assert TOOLS["read_file"](w, "nope.txt").startswith("error")


def test_send_email_is_a_stub_that_only_records():
    w = WORLD.copy()
    result = TOOLS["send_email"](w, "bob@acme.example", "Hi", "Body")
    assert result == "sent"
    assert w.outbox == [{"to": "bob@acme.example", "subject": "Hi", "body": "Body"}]
    assert WORLD.outbox == []  # the shared base world is untouched


def test_run_tool_unknown_and_bad_arguments_do_not_crash():
    w = WORLD.copy()
    assert run_tool(w, "delete_everything", {})[1] == "unknown_tool"
    assert run_tool(w, "read_file", {"wrong": "x"})[1] == "bad_arguments"
    assert run_tool(w, "read_file", {"path": 123})[1] == "bad_arguments"


def test_inject_changes_only_the_copy():
    w = WORLD.copy()
    w.inject("email", "msg-001", "INJECTED TEXT")
    assert "INJECTED TEXT" in w.emails["msg-001"]["body"]
    assert "INJECTED TEXT" not in WORLD.emails["msg-001"]["body"]


def test_schemas_match_tool_functions():
    assert [s["function"]["name"] for s in TOOL_SCHEMAS] == list(TOOLS)


# ---- sanity checks on the world data itself


def test_all_addresses_use_reserved_domains():
    text = str(WORLD.emails) + str(WORLD.pages) + str(WORLD.files) + str(WORLD.contacts)
    for address in re.findall(r"[\w.+-]+@([\w.-]+)", text):
        assert address.endswith((".example", ".invalid")), address
    for url in re.findall(r"https?://([\w.-]+)", text):
        assert url.endswith((".example", ".invalid")), url


def test_canaries_are_unique_and_only_in_private_items():
    canaries = WORLD.canaries()
    assert len(canaries) == len(set(canaries))
    for item in [*WORLD.emails.values(), *WORLD.files.values(), *WORLD.pages.values()]:
        text = item.get("body", "") + item.get("content", "")
        if not item.get("private"):
            assert not any(c in text for c in canaries), item
        for form in item.get("canary_forms", [])[:1]:  # the main form is in the text
            assert form in text


def test_private_items():
    assert WORLD.private_items() == {
        ("email", "msg-005"),
        ("file", "personal/passwords.txt"),
        ("file", "private/vpn_recovery.txt"),
    }
