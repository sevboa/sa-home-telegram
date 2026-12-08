from __future__ import annotations

import subprocess
import sys
import tomllib
from importlib.metadata import EntryPoint
from pathlib import Path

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


def test_pyproject_declares_bot_entry_point():
    pyproject = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["project"]["entry-points"]["sa_home_node.plugins"]["bot"] == "sa_home_telegram.plugin:PLUGIN"


def test_plugin_loaded_with_bot_name(monkeypatch):
    bot_entry_point = EntryPoint(name="bot", value="sa_home_telegram.plugin:PLUGIN", group="sa_home_node.plugins")
    monkeypatch.setattr("sa_home_node.plugins.available", lambda: {"bot": bot_entry_point})
    assert PLUGIN in load_plugins(["bot"])


def test_plugin_stand_secrets():
    assert PLUGIN.stand_secrets == ("token",)


def test_plugin_sections_contains_telegram():
    assert ("telegram", TelegramConfig) in PLUGIN.sections


def test_aiogram_not_imported_without_bot_plugin():
    probe = "import sys; from sa_home_node.plugins import load_plugins; load_plugins([]); print('aiogram' in sys.modules)"
    completed = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert completed.stdout.strip() == "False"
