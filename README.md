# sa-home-telegram

Внешний плагин `bot` (`sa_home_telegram.plugin:PLUGIN`, точка входа `sa_home_node.plugins`) для ядра домашнего роя [`sa-home-node`](https://github.com/sevboa/sa-home-node). Поднимает процессную синглтон-службу `telegram-bot` (экземплярную, с сателлитом `.guests`), которая держит long polling Telegram Bot API, рассылает события монитора и роя, предоставляет панель управления роем, ведёт приглашения и гостевые подписки и служит хостом расширений других плагинов через `Plugin.bot` (`BotSpec`).

Пакет устанавливается только на ноды, где может запускаться бот: остальным нодам `aiogram` не нужен. Внутри самой ноды с ботом `run_telegram_bot` импортирует `sa_home_telegram.run` лениво, поэтому родительский демон `sa-home-node` не загружает `aiogram` (~140 МБ RSS) и держит библиотеку только в дочернем процессе службы `telegram-bot`.

## Экосистема `sa-home`

| Репозиторий | Статус | Роль |
|---|---|---|
| [`sa-home-node`](https://github.com/sevboa/sa-home-node) | Публичный | Ядро роя: супервизор служб, протокол роя, монитор, аренда синглтонов, репликация пакетов и бэкапы |
| `sa-home-telegram` (этот репозиторий) | Публичный | Внешний плагин Telegram-бота (`bot`, точка входа `sa_home_node.plugins`), ставится только на ноды, где работает бот |
| [`sa-home-devlab`](https://github.com/sevboa/sa-home-devlab) | Публичный | Плагин мастерской агентов (`devlab`) |
| Приватные плагины и контент (`sa-home-plugins`, `sa-home-content`) | Приватные | Прикладные плагины и тексты, расширяющие бота через `Plugin.bot` (`BotSpec`) и `ContentStore` |
| [`sa-home-bot`](https://github.com/sevboa/sa-home-bot) | Публичный (архив) | Исходный монолитный прототип |

## Архитектура

```mermaid
flowchart LR
    TG["Telegram Bot API"]
    SMW["Session Middlewares (LinkWatch, TroubleDetector) + EgressManager"]
    DMW["Dispatcher Middlewares (SilenceGate, CommandRewrite, Auth)"]
    RTR["Ordered Routers + Plugin BotSpecs"]
    NL["ServiceLink: node (swarm & remote monitor queries)"]
    ML["ServiceLink: monitor (local alerts & last_outage)"]
    AL["ServiceLink: apps (menus & local skills)"]
    DB["SQLite (app_state, outbox, invites, swarm_events, health_notifications)"]
    GST["Satellite .guests TOML (replicated across swarm)"]

    TG <--> SMW
    SMW <--> DMW
    DMW --> RTR
    RTR <--> NL
    RTR <--> ML
    RTR <--> AL
    RTR <--> DB
    RTR <--> GST
    SMW -. "outbox kick on recovery/switch" .-> DB
```

Оболочка держит три `ServiceLink`: `node_link` обслуживает все интерактивные запросы по рою и мониторам локальной и удалённых нод, `monitor_link` используется только для подписки на локальные события монитора и чтения `last_outage` на старте, `apps_link` обновляет персональные меню команд и исполняет локальные умения `apps`. Подробности жизненного цикла, порядка роутеров и схемы БД — в [docs/architecture.md](docs/architecture.md).

## Модель безопасности и доставки

- **Нулевой отклик чужим чатам (`SilenceGate`)** — внешний middleware на весь `Update` молча отбрасывает любые апдейты от неподписных чатов; единственное исключение — предъявление действующего инвайт-кода (`Gatekeeper.try_admit`).
- **Capability-права (`action@service`)** — команды и кнопки проверяются по `Subscription.allowed_commands` (`команда`, `действие@служба`, `*@служба`, `*` владельца) и `BotSpec.callback_guards`; битые подписки (`broken` по итогам стартовой проверки `get_chat`) блокируются целиком.
- **Инвайты и защита от перебора** — одноразовые 8-символьные коды в алфавите Crockford Base32 (`40` бит энтропии) с нормализацией похожих символов и `AttemptLimiter` (скользящее окно 1 ч, подсчёт только валидных кандидатов, оповещение админов при исчерпании).
- **Реплицируемый сателлит `.guests`** — гостевые подписки атомарно перезаписываются ботом в отдельный файл-сателлит (`GuestStore`), реплицируемый ядром вместе с пакетом экземпляра при переезде синглтона.
- **Очередь отправки SQLite (`outbox`)** — временные сбои при `Notifier.send_direct` сохраняют недоставленные чанки в БД с TTL по виду (`alert` 6 ч, `task` и `deliver_message` 24 ч, `interactive` 15 мин) и дедупликацией по `(chat_id, dedup_key)`; `OutboxFlusher` сбрасывает очередь раз в 60 с и по сигналу восстановления сети.
- **Адаптивный egress (`proxy_mode = "auto"`)** — `TroubleDetector` и `EgressManager` переключают сессию между прямым маршрутом и SOCKS-прокси на лету без перезапуска бота, с 15-минутным баном сбойных прокси и сохранением маршрута в `egress.json`.
- **Защита секретов стенда** — `stand_secrets=("token",)` и `sections=(("telegram", TelegramConfig),)` позволяют команде `migrate stand` в `sa-home-node` обнулять токен бота при клонировании стенда.

## Установка и подключение

Требования: **Python 3.11+**. Основные зависимости (`pyproject.toml`): `sa-home-node`, `aiogram>=3.32` (с фиксацией `<3.33` на Python 3.11 и `<4` на Python 3.12+), `aiohttp-socks>=0.9,<1`, `aiosqlite>=0.19`, `certifi`.

Установка из репозитория (или локально для разработки):

```bash
pip install "git+https://github.com/sevboa/sa-home-telegram.git"
# или в editable-режиме с dev-инструментами:
pip install -e ".[dev]"
```

Минимальный фрагмент `config.toml` ноды:

```toml
[node]
id = "alpha"
plugins = ["bot"]
assignments = ["telegram-bot@main"]

[bot]
config_path = "./data/bot.toml"
guests_path = "./instances/telegram-bot.main.guests.toml"
db_path = "./data/bot.sqlite"
monitor_socket = "./data/monitor.sock"
apps_socket = "./data/apps.sock"
egress_state_path = "./data/egress.json"
```

Пример пакета экземпляра `instances/telegram-bot.main.toml` (хранится вне репозитория):

```toml
about_name = "sa-home"

[telegram]
token = "123456:REPLACE_ME"
proxy_mode = "auto"
prefer_direct = true

[invites]
enabled = true
ttl_s = 3600
max_attempts_per_hour = 5

[[subscriptions]]
name = "owner"
chat_id = 100000001
event_types = ["*"]
allowed_commands = ["*"]
```

Полный разбор конфигурации и правил слияния трёх источников — в [docs/config.md](docs/config.md).

## Расширение из других плагинов (`Plugin.bot`)

Любой плагин `sa-home-node` может добавить в бота команды, роутеры, middleware, права гостей, обработчики событий роя, SQL-таблицы, защитники кнопок и пробуждения, источники egress-прокси и хуки жизненного цикла через поле `Plugin.bot` (`sa_home_telegram.spec.BotSpec`).

Рекомендуется объявлять `Plugin.bot` ленивой строкой `"my_pkg.bot:BOT_SPEC"`: тогда ноды и службы без бота не импортируют `aiogram` при загрузке плагина. Контракт `BotSpec`, все 21 поле `BotContext`, `dp.workflow_data` и минимальный пример плагина описаны в [docs/plugins.md](docs/plugins.md).

## Документация

| Документ | Содержание |
|---|---|
| [docs/README.md](docs/README.md) | Оглавление документации и полная карта модулей `src/sa_home_telegram/` |
| [docs/bot.md](docs/bot.md) | Обзорный хаб оболочки Telegram-бота и связей с ядром `sa-home-node` |
| [docs/architecture.md](docs/architecture.md) | Плагин `bot`, ленивый импорт, последовательность старта/останова, три `ServiceLink`, SQLite-схема, middleware, порядок роутеров, 409 Conflict |
| [docs/authorization.md](docs/authorization.md) | Барьеры `SilenceGate`/`Auth`, `SubscriptionBook`, модель прав, `RightsCatalog`, Crockford-инвайты, `AttemptLimiter`, сателлит `.guests` и `/guests` |
| [docs/ui.md](docs/ui.md) | Реестр команд, персональные меню, `/start`, `/node_*` и `/svc_*`, скилы `apps`, контракт `callback_data`, панель роя, карточки и лимит `/scan_now` |
| [docs/delivery.md](docs/delivery.md) | `send_with_retry`, `chunk_text`, `Notifier`, `AttachMixin`, SQLite `outbox`, `OutboxFlusher`, `AlertDispatcher`, события роя и рассылки |
| [docs/egress.md](docs/egress.md) | Режимы `fixed`/`auto`, стартовый подбор, `TroubleDetector`, `choose_route`, `EgressManager`, схема кандидатов плагинов, `egress.json`, `SwitchNotices` |
| [docs/plugins.md](docs/plugins.md) | Расширение через `Plugin.bot`, полные таблицы `BotSpec`, `BotContext`, `workflow_data`, зоны `RouterSpec`, рабочий пример и утилиты `ui`/`typing` |
| [docs/config.md](docs/config.md) | Секция `[bot]`, пакет экземпляра, сателлит `.guests`, трёхстороннее слияние `load_bot_config`, схема всех секций и `stand_secrets` |

## Разработка и проверки

```bash
pip install -e ".[dev]"
python -m pytest -q
ruff check src tests
python tools/check_types.py --base main
```

Конвенция гигиены кода (единая с `sa-home-node`): в `src/` и `tests/` нет докстрингов и обычных комментариев; допустимы только прагмы (`# noqa`, `# type:`, `# pragma:`, `# fmt:`, `# ruff:`) и не более 5 однострочных `# WHY:` / `# INVARIANT:` длиной до 100 символов на файл.

## Лицензия

[PolyForm Noncommercial 1.0.0](LICENSE): пользоваться, изменять и распространять можно в некоммерческих целях; коммерческое использование запрещено.
