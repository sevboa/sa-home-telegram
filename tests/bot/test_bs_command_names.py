from __future__ import annotations

from types import SimpleNamespace

import pytest

from sa_home_telegram.book import SubscriptionBook
from sa_home_telegram.commands import Command, Registry
from sa_home_telegram.middlewares import (
    AuthorizationMiddleware,
    extract_command,
    split_command_name,
)
from sa_home_telegram.subs import Subscription

SILENT = Command(name="silent", description="тишина", universal=False)
REGISTRY = Registry((SILENT,))


@pytest.mark.parametrize(
    "text,expected",
    [
        ("/silent off", "silent"),
        ("/silent_off", "silent_off"),
        ("/silent_off now", "silent_off"),
        ("/silent_off@bot", "silent_off"),
        ("/scan_now", "scan_now"),
        ("/status_full", "status_full"),
        ("/node_n1", "node_n1"),
        ("/ping", "ping"),
        ("/ping@fake_bot", "ping"),
        (None, None),
        ("", None),
        ("silent off", None),
    ],
)
def test_extract_command_keeps_name_as_written(text, expected):
    assert extract_command(text) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("/silent_off", ("silent", "off")),
        ("/silent_off now", ("silent", "off now")),
        ("/silent_off@bot", ("silent", "off")),
        ("/silent_off@bot now", ("silent", "off now")),
        ("/silent_off a b", ("silent", "off a b")),
        ("/scan_now", ("scan", "now")),
        ("/silent", None),
        ("/silent off", None),
        ("/_off", None),
        ("/", None),
        (None, None),
        ("silent_off", None),
    ],
)
def test_split_command_name(text, expected):
    assert split_command_name(text) == expected


def sub_of(chat_id, rights):
    return Subscription(name="t", chat_id=chat_id, allowed_commands=frozenset(rights))


def event_of(text, chat_id=1):
    sent = []

    async def answer(denied_text):
        sent.append(denied_text)

    return SimpleNamespace(chat=SimpleNamespace(id=chat_id), text=text, answer=answer), sent


async def outcome_of(text, rights):
    event, sent = event_of(text)
    book = SubscriptionBook([sub_of(1, rights)])
    reached = []

    async def handler(event, data):
        subscription = data["subscription"]
        reached.append(subscription.name if subscription is not None else None)
        return "handled"

    result = await AuthorizationMiddleware(book, REGISTRY)(handler, event, {})
    return {"result": result, "denied": bool(sent), "reached": reached}


@pytest.mark.parametrize("rights", [[], ["silent"]])
async def test_underscore_name_matches_spaced_name(rights):
    assert await outcome_of("/silent_off", rights) == await outcome_of("/silent off", rights)


async def test_underscore_name_denied_without_right():
    assert await outcome_of("/silent_off", []) == {
        "result": None,
        "denied": True,
        "reached": [],
    }


async def test_underscore_name_reaches_handler_with_right():
    assert await outcome_of("/silent_off", ["silent"]) == {
        "result": "handled",
        "denied": False,
        "reached": ["t"],
    }


@pytest.mark.parametrize("text", ["/scan_now", "/status_full"])
async def test_registered_underscore_name_is_not_split(text):
    assert await outcome_of(text, []) == {"result": None, "denied": True, "reached": []}


async def test_unknown_underscore_name_stays_whole():
    assert await outcome_of("/no_such_skill_now", []) == {
        "result": "handled",
        "denied": False,
        "reached": ["t"],
    }
