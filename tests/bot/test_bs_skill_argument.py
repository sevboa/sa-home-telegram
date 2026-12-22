from __future__ import annotations

import pytest
from sa_home_node.proto.describe import ActionSpec

from sa_home_telegram import handlers_basic
from sa_home_telegram.subs import Subscription


@pytest.fixture
def subscription():
    return Subscription(name="t", chat_id=1, allowed_commands=frozenset({"silent", "scan_now"}))


class FakeMessage:
    def __init__(self, text):
        self.text = text
        self.answered = []

    async def answer(self, *args, **kwargs):
        self.answered.append((args, kwargs))


class FakeAppsLink:
    def __init__(self, actions):
        self._actions = actions
        self.connected = True
        self.display_name = "apps"
        self.commands = []

    async def actions(self):
        return self._actions

    async def command(self, action_id, args, dst=None):
        self.commands.append((action_id, args))
        return {"id": action_id, "title": action_id, "status": "active"}


def action(action_id):
    return ActionSpec(id=action_id, title=action_id, params=[])


@pytest.fixture
def captured(monkeypatch):
    calls = []

    async def fake_run_app_skill(apps_link, sub, action_id, value=None):
        calls.append((action_id, value))
        return "ok", None

    monkeypatch.setattr(handlers_basic, "run_app_skill", fake_run_app_skill)
    return calls


@pytest.mark.parametrize(
    "text,expected_value",
    [
        ("/silent off", "off"),
        ("/silent_off", "off"),
        ("/silent off now", "off now"),
        ("/silent@bot off", "off"),
        ("/silent", None),
    ],
)
async def test_cmd_skill_passes_tail_argument(captured, subscription, text, expected_value):
    link = FakeAppsLink([action("silent"), action("scan_now")])
    await handlers_basic.cmd_skill(FakeMessage(text), link, subscription)
    assert captured == [("silent", expected_value)]


async def test_spaced_and_underscore_forms_pass_same_argument(captured, subscription):
    link = FakeAppsLink([action("silent")])
    await handlers_basic.cmd_skill(FakeMessage("/silent off"), link, subscription)
    spaced = list(captured)
    captured.clear()
    await handlers_basic.cmd_skill(FakeMessage("/silent_off"), link, subscription)
    assert spaced == list(captured)


async def test_registered_underscore_name_not_split(captured, subscription):
    link = FakeAppsLink([action("silent"), action("scan_now")])
    await handlers_basic.cmd_skill(FakeMessage("/scan_now"), link, subscription)
    assert captured == [("scan_now", None)]
