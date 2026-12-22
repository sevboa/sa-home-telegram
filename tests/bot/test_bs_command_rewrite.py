from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from aiogram import Router
from aiogram.filters import Command as CommandFilter
from aiogram.filters.command import CommandObject
from aiogram.types import Message, Update
from botfix import load
from drivers_w2a import message_dict, user_dict
from drivers_w3d import W3Bot
from fakelink import FakeLink
from sa_home_node.plugins import Plugin

from sa_home_telegram.book import SubscriptionBook
from sa_home_telegram.commands import Command, Registry
from sa_home_telegram.config import BotConfig
from sa_home_telegram.context import BotContext
from sa_home_telegram.db import AppState, open_bot_db
from sa_home_telegram.gate import Gatekeeper
from sa_home_telegram.guestfile import GuestStore
from sa_home_telegram.middlewares import DENIED_TEXT
from sa_home_telegram.notifier import Notifier
from sa_home_telegram.rights import RightsCatalog
from sa_home_telegram.setup import build_dispatcher
from sa_home_telegram.spec import BotSpec, RouterSpec
from sa_home_telegram.store_events import EventStore
from sa_home_telegram.store_invites import InviteStore
from sa_home_telegram.store_outbox import OutboxStore
from sa_home_telegram.subs import Subscription

SCENARIO = load("wiring/scenario.json")
CHAT_ID = 4242
BOT_USERNAME = "fakebot"
SILENT_RIGHT = "silent"
SPLIT_NAME = "head_cmd"


class CommandRewriteBot(W3Bot):
    id = 1

    async def usernames(self) -> list[str]:
        return [BOT_USERNAME]


def record(recorded: list[dict[str, Any]], message: Message, command: CommandObject | None) -> None:
    recorded.append(
        {
            "text": message.text,
            "command": command.command if command else None,
            "args": command.args if command else None,
        }
    )


def commands_plugin(recorded: list[dict[str, Any]]) -> Plugin:
    router = Router(name="commands")

    @router.message(CommandFilter("silent"))
    async def silent(message: Message, command: CommandObject) -> None:
        record(recorded, message, command)

    @router.message(CommandFilter(SPLIT_NAME))
    async def split(message: Message, command: CommandObject) -> None:
        record(recorded, message, command)

    @router.message()
    async def unmatched(message: Message) -> None:
        record(recorded, message, None)

    return Plugin(
        name="commands",
        bot=BotSpec(
            commands=(
                Command(name="silent", description="тишина", universal=False, right=SILENT_RIGHT),
                Command(name=SPLIT_NAME, description="составное имя", universal=False, right=SPLIT_NAME),
            ),
            routers=(RouterSpec(order=500, build=lambda ctx: router),),
        ),
    )


class Rig:
    def __init__(self, tmp_path: Path, allowed: tuple[str, ...]) -> None:
        self.tmp_path = tmp_path
        self.bot = CommandRewriteBot()
        self.recorded: list[dict[str, Any]] = []
        self.book = SubscriptionBook(
            [Subscription(name="тестовый чат", chat_id=CHAT_ID, allowed_commands=frozenset(allowed))]
        )

    async def open(self) -> None:
        config = BotConfig.model_validate(SCENARIO["config"])
        self.db = await open_bot_db(self.tmp_path / "bot.sqlite")
        link = FakeLink({(None, "actions"): ()})
        guest_store = GuestStore(self.tmp_path / "guests.toml")
        notifier = Notifier(self.bot, outbox=OutboxStore(self.db))
        plugin = commands_plugin(self.recorded)
        self.ctx = BotContext(
            config=config,
            bot=self.bot,
            bot_username=BOT_USERNAME,
            book=self.book,
            notifier=notifier,
            events=EventStore(self.db),
            app_state=AppState(self.db),
            db=self.db,
            node_link=link,
            monitor_link=link,
            apps_link=link,
            registry=Registry(plugin.bot.commands),
            catalog=RightsCatalog(()),
            guest_store=guest_store,
            gate=Gatekeeper(config.invites, InviteStore(self.db), self.book, guest_store, notifier),
            on_admitted=None,
        )
        self.dp = build_dispatcher(self.ctx, [plugin])

    def update(self, text: str) -> Update:
        message = message_dict(
            {"chat": {"id": CHAT_ID}, "user": user_dict({"id": CHAT_ID, "first_name": "Тест"}), "text": text}
        )
        return Update.model_validate({"update_id": 1, "message": message}, context={"bot": self.bot})

    async def play(self, text: str) -> dict[str, Any]:
        self.recorded.clear()
        self.bot.calls.clear()
        await self.dp.feed_update(self.bot, self.update(text))
        return {
            "texts": [item["text"] for item in self.recorded],
            "handled": [
                {"command": item["command"], "args": item["args"]}
                for item in self.recorded
                if item["command"] is not None
            ],
            "sent": [kwargs.get("text") for name, kwargs in self.bot.calls if name == "send_message"],
        }


pytestmark = pytest.mark.usefixtures("detached_routers")


async def open_rig(tmp_path: Path, allowed: tuple[str, ...]) -> Rig:
    rig = Rig(tmp_path, allowed)
    await rig.open()
    return rig


@pytest.fixture
async def rig(tmp_path):
    built = await open_rig(tmp_path, (SILENT_RIGHT, SPLIT_NAME))
    yield built
    await built.db.close()


async def test_spaced_command_reaches_handler_with_args(rig):
    outcome = await rig.play("/silent off")
    assert outcome == {
        "texts": ["/silent off"],
        "handled": [{"command": "silent", "args": "off"}],
        "sent": [],
    }


async def test_underscore_and_spaced_commands_give_same_args(rig):
    spaced = await rig.play("/silent off")
    underscored = await rig.play("/silent_off")
    assert underscored["handled"] == spaced["handled"] == [{"command": "silent", "args": "off"}]


@pytest.mark.parametrize("text", ["/silent_off", "/silent_off@fakebot"])
async def test_underscore_command_is_rewritten_before_router_filters(rig, text):
    outcome = await rig.play(text)
    assert outcome["handled"] == [{"command": "silent", "args": "off"}]


@pytest.mark.parametrize("text", [f"/{SPLIT_NAME}", f"/{SPLIT_NAME} now"])
async def test_registered_underscore_name_is_not_split(rig, text):
    outcome = await rig.play(text)
    assert outcome["texts"] == [text]
    assert outcome["handled"] == [{"command": SPLIT_NAME, "args": "now" if text.endswith(" now") else None}]


async def test_unregistered_underscore_name_is_left_whole(rig):
    outcome = await rig.play("/no_such_x")
    assert outcome == {"texts": ["/no_such_x"], "handled": [], "sent": []}


async def test_denied_without_right_same_as_spaced(tmp_path):
    built = await open_rig(tmp_path, ())
    try:
        spaced = await built.play("/silent off")
        underscored = await built.play("/silent_off")
        assert spaced == {"texts": [], "handled": [], "sent": [DENIED_TEXT]}
        assert underscored["sent"] == spaced["sent"]
        assert underscored["handled"] == []
    finally:
        await built.db.close()
