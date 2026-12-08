from __future__ import annotations

import sys

import pytest
from sa_home_node.plugins import load_plugins

from sa_home_telegram.config import BotServiceConfig, TelegramConfig
from sa_home_telegram.plugin import PLUGIN


async def test_service_is_singleton_instanced_without_endpoint(monkeypatch):
    seen = []

    async def fake_run_bot(ctx):
        seen.append(ctx)
        return True

    monkeypatch.setattr("sa_home_telegram.run.run_bot", fake_run_bot)
    (spec,) = PLUGIN.services
    assert spec.name == "telegram-bot"
    assert await spec.run("ctx") is True
    assert seen == ["ctx"]
    assert spec.process and spec.singleton and spec.instanced
    assert spec.satellites == (".guests",)
    assert spec.endpoint is None
    assert spec.handler is None


def test_service_config_is_bot_service_config():
    assert PLUGIN.config_model is BotServiceConfig
    assert PLUGIN.fixups is None


def test_plugin_not_loaded_with_empty_names():
    plugins = load_plugins([])
    assert PLUGIN not in plugins


@pytest.mark.skipif("sa_home_node.bot" in sys.modules, reason="sa_home_node.bot уже импортирован")
def test_plugin_loaded_with_bot_name():
    plugins = load_plugins(["bot"])
    assert PLUGIN in plugins


def test_plugin_stand_secrets():
    assert PLUGIN.stand_secrets == ("token",)


def test_plugin_sections_contains_telegram():
    assert ("telegram", TelegramConfig) in PLUGIN.sections


@pytest.mark.skipif("sa_home_node.bot" in sys.modules, reason="sa_home_node.bot уже импортирован")
def test_aiogram_not_imported_without_bot_plugin():
    load_plugins([])
    assert "aiogram" not in sys.modules
