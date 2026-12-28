# Архитектура оболочки (`plugin`, `run`, `setup`, `db`)

## Регистрация плагина и изоляция зависимостей

Плагин `bot` объявлен в `sa_home_telegram/plugin.py` и регистрируется через точку входа `sa_home_node.plugins` (`bot = "sa_home_telegram.plugin:PLUGIN"` в `pyproject.toml`):

```python
PLUGIN = Plugin(
    name="bot",
    config_model=BotServiceConfig,
    stand_secrets=("token",),
    sections=(("telegram", TelegramConfig),),
    services=(
        ServiceSpec(
            "telegram-bot",
            run_telegram_bot,
            process=True,
            singleton=True,
            instanced=True,
            satellites=(".guests",),
        ),
    ),
)
```

- `process=True` — служба всегда работает отдельным процессом (`sa-home-node service telegram-bot`), без собственного протокольного `endpoint`/`handler`.
- `singleton=True` — аренда ядра удерживает ровно один активный экземпляр слота в рое ([services.md](https://github.com/sevboa/sa-home-node/blob/main/docs/services.md)).
- `instanced=True`, `satellites=(".guests",)` — настройки экземпляра хранятся в `instances/telegram-bot.<instance>.toml`, а гостевой сателлит `instances/telegram-bot.<instance>.guests.toml` реплицируется по рою вместе с основным пакетом.
- `stand_secrets=("token",)` и `sections=(("telegram", TelegramConfig),)` — сообщают ядру, что поле `token` в секции `[telegram]` является секретом стенда ([migrate.md](https://github.com/sevboa/sa-home-node/blob/main/docs/migrate.md)).

### Ленивый импорт `aiogram`

`sa_home_telegram/plugin.py` импортирует только `BotServiceConfig` и `TelegramConfig` (лёгкие Pydantic-модели). Импорт `sa_home_telegram.run` (а вместе с ним `aiogram` и `aiohttp`, суммарно ~140 МБ RSS) происходит только внутри `run_telegram_bot(ctx)` при реальном старте дочернего процесса службы. Родительский демон `sa-home-node` и ноды без пакета `sa-home-telegram` не несут накладных расходов `aiogram`.

Инвариант отсутствия лишнего импорта при загрузке без плагина `bot` проверяется тестом `tests/bot/test_bs_plugin.py::test_aiogram_not_imported_without_bot_plugin` (`load_plugins([])` в чистом подпроцессе).

### Видимость всех плагинов (`PLUGINS_SEEING_ALL_PLUGINS`)

По умолчанию супервизор `sa-home-node` передаёт процессу службы только её плагин-владелец (`load_plugins(..., only=<name>)`). В ядре для плагина `bot` сделано исключение: `PLUGINS_SEEING_ALL_PLUGINS = frozenset({"bot"})` ([plugins.md](https://github.com/sevboa/sa-home-node/blob/main/docs/plugins.md)). Благодаря этому процесс `telegram-bot` получает в `ServiceContext.plugins` все загруженные плагины ноды (и извлекает их `Plugin.bot` / `BotSpec`), а в `ServiceContext.plugin_sections` — валидированные секции их конфигураций (передаются плагинам как `BotContext.sections`).

## Последовательность запуска и останова (`run.py`)

`run_bot(ctx: ServiceContext) -> bool` требует `isinstance(ctx.config, BotServiceConfig)` (`TypeError` иначе) и непустой `ctx.package_path` (`RuntimeError` иначе). Все ресурсы управляются единым `AsyncExitStack`, гарантирующим освобождение в строгом обратном (LIFO) порядке даже при ошибке на любом промежуточном этапе.

```mermaid
flowchart TD
    S1["1. load_bot_config (config + package + .guests)"]
    S2["2. open_bot_db (schema.sql + plugin schemas)"]
    S3["3. build_bot (HTML) + Notifier + OutboxFlusher"]
    S4["4. pick_startup_route (if proxy_mode == auto)"]
    S5["5. get_me via call_with_network_retry"]
    S6["6. SubscriptionBook + LinkWatchMiddleware + Gatekeeper + Registry"]
    S7["7. book.validate_on_startup (get_chat, 2 attempts)"]
    S8["8. Register say_goodbye + create 3 ServiceLinks + BotContext"]
    S9["9. Start links (monitor → node → apps) + flusher + EgressManager"]
    S10["10. build_dispatcher + set_bot_commands + plugin on_start"]
    S11["11. Start polling task + await dp.startup"]
    S12["12. announce_startup + await polling"]

    S1 --> S2 --> S3 --> S4 --> S5 --> S6 --> S7 --> S8 --> S9 --> S10 --> S11 --> S12
```

Точный порядок инициализации внутри `AsyncExitStack` в `sa_home_telegram/run.py`:

1. Открытие SQLite (`open_bot_db`) с применением базовой `schema.sql` и всех `spec.schema`; регистрация `db.close`.
2. Создание `AppState`, `EventStore`, `OutboxStore`.
3. Сборка `Bot` (`build_bot`: `ParseMode.HTML`, `AiohttpSession(proxy=...)` при заданном `proxy`), регистрация `bot.session.close`; создание `Notifier(bot, outbox=outbox)` и `OutboxFlusher`.
4. При `proxy_mode == "auto"` — синхронный подбор стартового маршрута `pick_startup_route(bot, startup_routes(...))`.
5. `bot.get_me(request_timeout=REQUEST_TIMEOUT_S)` через `call_with_network_retry` (`REQUEST_TIMEOUT_S = 10.0`, 3 попытки с паузой `5.0` с при сетевой ошибке и `retry_after + 1` при `429`).
6. Построение `SubscriptionBook.from_config` с тегами от плагинов (`BotSpec.subscription_tags`), установка `LinkWatchMiddleware` на `bot.session`, создание `GuestStore`, `Gatekeeper` и `Registry`.
7. Стартовая валидация чатов `book.validate_on_startup(bot)` (2 попытки `get_chat` с паузой 3 с; недоступные помечаются `broken`).
8. Постановка в стек `say_goodbye` (вызовет `announce_shutdown` при выходе, только если бот успел объявить старт).
9. Создание `monitor_link`, `node_link` (с отложенным обработчиком `LateEvents`), `apps_link`, сборка `BotContext` (21 поле) и привязка `build_node_event_handler` к `node_link`.
10. Запуск линков в порядке `monitor_link` → `node_link` → `apps_link`, регистрация `link.stop` для каждого.
11. Запуск `flusher.start()`, регистрация `flusher.stop`. При `proxy_mode == "auto"` — создание и `egress.start()` (вешает `TroubleDetector` на `bot.session`), регистрация `egress.stop`.
12. `build_dispatcher(bot_ctx, ctx.plugins)` и первичное построение персональных меню `set_bot_commands`.
13. Регистрация `stop_plugins` (`spec.on_stop`), затем последовательный вызов `spec.on_start(bot_ctx)` для всех плагинов.
14. Регистрация `dp.startup` хука (`started.set()`), запуск фоновой задачи `dp.start_polling(bot, handle_signals=False)` и постановка `_cancel(polling)` в стек.
15. Ожидание фактического старта polling (`_wait_started(polling, started)`): только после этого пишется лог `Бот запущен`, выставляется `announced = True` и рассылается `announce_startup`.

**Порядок остановки (LIFO):** отмена `polling` → `spec.on_stop` → `egress.stop` (если `auto`) → `flusher.stop` → `apps_link.stop` → `node_link.stop` → `monitor_link.stop` → `say_goodbye` (пока `bot.session` и `db` ещё открыты) → `bot.session.close` → `db.close`.

## Роли трёх `ServiceLink`

Все три линка создаются с токеном роя `ctx.swarm_token` и самостоятельно переподключаются при обрывах (`sa_home_node.proto.servicelink.ServiceLink`):

| Линк | Адрес сокета | Назначение в оболочке |
|---|---|---|
| `node_link` | `ctx.node_socket` (сокет локальной службы `node`) | **Все** интерактивные запросы по рою и мониторам локальной и удалённых нод: `/status`, `/status_full`, `/stats`, `/scan_now`, `/downtime`, `/swarm`, `/nodes`, `/node_*`, `/svc_*`, действия `act:node:*` и `act:monitor:*`, пробуждение нод `st:wake:<node>`. Для обращений к монитору адресует `Address(node=node_id, service="monitor")`. Также принимает поток событий роя (`build_node_event_handler`). |
| `monitor_link` | `BotServiceConfig.monitor_socket` (по умолчанию `./data/monitor.sock`) | **Только** подписка на события локального монитора (`AlertDispatcher`) и чтение `last_outage` из `get_state()` при нештатном перезапуске бота (`announce_startup`). Интерактивные команды статуса через `monitor_link` не ходят. |
| `apps_link` | `BotServiceConfig.apps_socket` (по умолчанию `./data/apps.sock`) | Обновление персональных меню команд Telegram при каждом (пере)подключении (`on_connected=refresh_menu`), обнаружение и запуск локальных умений `apps` (`/cmd`, `st:sw_skills`, `st:sw_skill`, `act:apps:*`). |

## Схема SQLite (`schema.sql`, `db.py`, `store_events.py`)

`open_bot_db(path, extra_schema)` открывает БД через `sa_home_node.db.Database` (WAL, внешние ключи, `busy_timeout = 5` с) и в одной транзакции применяет `sa_home_telegram/schema.sql` вместе со схемами всех плагинов (`BotSpec.schema`):

| Таблица | Обёртка | Назначение и ключевые индексы |
|---|---|---|
| `app_state` | `AppState` (`db.py`) | Key-value хранилище (`key PRIMARY KEY, value`). Методы: `get`, `set`, `delete`, `keys(prefix)`, `compare_and_set(key, old, new)`. Ключи оболочки: `last_shutdown_clean`, `self_restart_cb`, `action_ticks:<svc>:<act>`, `<WAKE_KEY_PREFIX><node>`. |
| `outbox` | `OutboxStore` (`store_outbox.py`) | Очередь отложенной доставки (`id`, `chat_id`, `kind`, `payload_json`, `created_at`, `attempts`, `dedup_key`, `expires_at`, `message_thread_id`). Индексы: `idx_outbox_created(created_at, id)`, `idx_outbox_dedup(chat_id, dedup_key)`. |
| `invites` | `InviteStore` (`store_invites.py`) | Коды приглашений (`code PRIMARY KEY`, поля выпуска, погашения и отзыва). Частичный индекс `idx_invites_open(expires_at)` для открытых кодов (`redeemed_at IS NULL AND revoked_at IS NULL`). |
| `swarm_events` | `EventStore` (`store_events.py`) | Журнал событий роя (`id`, `event_type`, `node`, `text`, `created_at`), индекс `idx_swarm_events_created(created_at)`. Методы: `record_swarm_event`, `recent_swarm_events(limit, node, event_type)`, `prune_swarm_events(keep_last=500)`. |
| `health_notifications` | `EventStore` (`store_events.py`) | Сопоставление `(component_id, chat_id, kind)` → `message_id`, `sent_at` (`PRIMARY KEY (component_id, chat_id, kind)`). Позволяет отбою перегрева (`cleared`) отвечать (reply) на сообщение тревоги (`alert`). |

## Стек middleware

Middleware работают на двух уровнях `aiogram`:

1. **Session Request Middlewares** (оборачивают исходящие HTTP-вызовы `bot.session`):
   - `LinkWatchMiddleware` (`linkwatch.py`) — отслеживает `TelegramNetworkError`; если связь отсутствовала не менее `OFFLINE_THRESHOLD_S` (`60.0` с), при первом успешном ответе запускает фоновую системную рассылку `render_link_restored(downtime)`.
   - `TroubleDetector` (`egress.py`, только при `proxy_mode == "auto"`) — фиксирует серии сетевых сбоев и паузы без успехов, будит `EgressManager` и вызывает `flusher.kick` при восстановлении.
2. **Dispatcher Middlewares** (`setup.build_dispatcher`, порядок регистрации):
   - `dp.update.outer_middleware`: `SilenceGate` — допуск известных чатов и попытка погашения инвайта для незнакомых; чужие апдейты молча отбрасываются.
   - `dp.message.outer_middleware`: `CommandRewriteMiddleware` — до фильтров роутеров переписывает `/имя_хвост` в `/имя хвост`, если полного имени нет в `Registry`, а префикс `имя` зарегистрирован.
   - `dp.message.middleware`: `AuthorizationMiddleware` — кладёт `subscription` в `data` и проверяет право на управляющие команды из `Registry`.
   - `dp.callback_query.middleware`: `CallbackAuthorizationMiddleware` — кладёт `subscription` в `data`, проверяет `act:...` (`allows_action` или `BotSpec.callback_guards`) и коды `st:...` из `Registry`.
   - Плагинные middleware (`BotSpec.middlewares`) — вешаются через `getattr(dp, name).middleware(factory(ctx))` **после** базовых барьеров, поэтому видят уже авторизованные апдейты.

## Порядок роутеров (`setup.build_dispatcher`)

В `aiogram` срабатывает первый подошедший обработчик, поэтому роутеры подключаются в жёстком порядке (`EARLY_BELOW = 100`, `LATE_FROM = 900`; внутри каждой плагинной зоны роутеры сортируются по возрастанию `RouterSpec.order`):

```mermaid
flowchart TD
    R1["1. handlers_invites (JustAdmitted, CodeFromInsider, /invite, /guests, st:g_*)"]
    R2["2. Plugin routers (order < 100)"]
    R3["3. handlers_wake + swarmpanel (/wake, st:wake*, /swarm, /nodes, st:sw_*)"]
    R4["4. Plugin routers (100 <= order < 900)"]
    R5["5. handlers_status + nodelinks + handlers_node (st:*, /node_*, /svc_*, act:*)"]
    R6["6. handlers_basic (/start, /ping, catch-all F.text.startswith('/'))"]
    R7["7. Plugin routers (order >= 900)"]

    R1 --> R2 --> R3 --> R4 --> R5 --> R6 --> R7
```

Критичные инварианты порядка:

- `handlers_invites` стоит первым, чтобы допуск нового чата (`/start <код>` и голый код через `JustAdmitted()`) и перехват кода от уже подписанного чата (`CodeFromInsider()`) не могли перехватываться ни одним плагином или `/start` из `handlers_basic`.
- `handlers_wake` и `swarmpanel` стоят **до** `handlers_status`, потому что `handlers_status.on_status_action` ловит весь префикс `st:`.
- `handlers_basic` стоит последним среди роутеров оболочки. Его обработчик `cmd_skill` с фильтром `F.text.startswith("/")` перехватывает **любое** оставшееся сообщение со слэшем: если соответствующее умение не найдено в `apps_link.actions()`, он молча возвращает `None`, но событие считается обработанным и до плагинных роутеров с `order >= 900` не доходит. Поэтому роутеры с `order >= 900` предназначены только для свободного текста без ведущего `/`.

## Жизненный цикл и обработка `409 Conflict`

### Штатный и аварийный перезапуск (`lifecycle.py`)

Признак штатного завершения хранится в `AppState` под ключом `last_shutdown_clean`:

- При старте (`announce_startup`): если значение `None` или `"1"`, считается, что прошлый останов был штатным (или это первый запуск), в чат рассылается «Сторож снова на посту». Сразу же в БД записывается `"0"`.
- Если при старте в БД лежит `"0"`, бот читает `last_outage` у локального `monitor_link.get_state()`: при `kind == POWER_UNEXPECTED` к сообщению «восстановился после сбоя» добавляется строка последнего отключения питания.
- При штатном останове (`announce_shutdown`, вызывается из `say_goodbye`): рассылается «Сторож уходит в офлайн», после чего в `AppState` пишется `"1"`.

### Вытеснение по `409 Conflict` (`TelegramConflictError`)

Если одновременно запущены два экземпляра с одним токеном, Telegram Bot API возвращает `TelegramConflictError` (HTTP 409) в polling. В `sa_home_telegram/run.py`:

- исключение перехватывается;
- выставляются `fenced = True` и `announced = False`, поэтому при выходе из `AsyncExitStack` подавляется `announce_shutdown` (чаты не получают ложное «уходит в офлайн» и флаг `last_shutdown_clean` не перезаписывается на `"1"`);
- `run_bot` и `run_telegram_bot` завершают стек и возвращают `True`.

> **Важно про интеграцию с арендой `sa-home-node`:** полноценное вытеснение процессной службы в ядре (код выхода `11`, событие `service_fenced` и пауза аренды `FENCED_HOLDOFF_S = 300` с) срабатывает при выбросе исключения `ServiceFenced` ([plugins.md](https://github.com/sevboa/sa-home-node/blob/main/docs/plugins.md)). В текущей реализации `run_bot` возвращает булево `True` без выброса `ServiceFenced`.
