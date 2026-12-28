# Документация `sa-home-telegram`

Инженерная документация внешнего плагина `bot` (`sa_home_telegram`) для ядра роя [`sa-home-node`](https://github.com/sevboa/sa-home-node).

## Оглавление

- [bot.md](bot.md) — обзорный хаб оболочки Telegram-бота и её интеграции с ядром `sa-home-node`.
- [architecture.md](architecture.md) — регистрация плагина, ленивый импорт `aiogram`, цикл запуска и останова (`AsyncExitStack`), роли трёх `ServiceLink`, схема SQLite, стек middleware, порядок роутеров, жизненный цикл и обработка `409 Conflict`.
- [authorization.md](authorization.md) — `SilenceGate`, `CommandRewriteMiddleware`, авторизация сообщений и кнопок, `SubscriptionBook`, модель прав, `RightsCatalog`, приглашения Crockford, `AttemptLimiter`, сателлит `.guests` и интерфейс `/guests`.
- [ui.md](ui.md) — реестр встроенных команд, персональные меню Telegram, `/start` и `build_help`, кликабельные `/node_*` и `/svc_*`, динамические умения `apps`, контракт `callback_data`, панель роя, карточки нод/служб/монитора, само-рестарт и лимитер `/scan_now`.
- [delivery.md](delivery.md) — `send_with_retry`, разбиение на чанки, `Notifier` и `AttachMixin`, очередь `outbox` и `OutboxFlusher`, диспетчер тревог монитора `AlertDispatcher`, события роя `nodeevents` и функции рассылки.
- [egress.md](egress.md) — маршрутизация до Telegram (`fixed`/`auto`), подбор маршрута при старте, `TroubleDetector`, алгоритм `choose_route`, `EgressManager`, схема кандидатов от плагинов, `egress.json` и антиспам `SwitchNotices`.
- [plugins.md](plugins.md) — API расширений `Plugin.bot` (`BotSpec`, `BotContext`, `dp.workflow_data`, зоны `RouterSpec`), рабочий пример плагина и хелперы `ui.py` и `typing.py`.
- [config.md](config.md) — секция `[bot]` (`BotServiceConfig`), пакет экземпляра, сателлит `.guests`, правила слияния `load_bot_config`, схема всех секций конфигурации и секреты стенда.

## Карта модулей `src/sa_home_telegram/`

### Точка входа, конфигурация и запуск

| Модуль | Назначение |
|---|---|
| `plugin.py` | Объявление `PLUGIN` (`name="bot"`, `ServiceSpec("telegram-bot", ...)`, `stand_secrets=("token",)`, `sections`), ленивый импорт в `run_telegram_bot` |
| `config.py` | Pydantic-модели (`BotServiceConfig`, `BotConfig`, `TelegramConfig`, `InvitesConfig`, `WakeConfig`, `SubscriptionConfig`, `GuestSubscriptionConfig`), трёхстороннее слияние `load_bot_config` |
| `run.py` | Оркестрация запуска и остановки `run_bot` через `AsyncExitStack`, связывание линков, flusher, `EgressManager`, хуков плагинов и polling |
| `setup.py` | `build_bot` (`ParseMode.HTML`, прокси) и `build_dispatcher` (`workflow_data`, middleware, строго упорядоченные роутеры) |
| `context.py` | Dataclass `BotContext` (21 поле), типы `GuestUsage`, `OnAdmitted`, заглушка `no_guest_usage` |
| `spec.py` | Контракт расширений плагинов: `BotSpec` (15 полей), `RouterSpec`, `EventRoute` |
| `lifecycle.py` | Объявления старта/останова (`announce_startup`, `announce_shutdown`) и восстановления связи (`render_link_restored`), флаг штатного останова в `AppState` |
| `linkwatch.py` | Session request middleware `LinkWatchMiddleware` — учёт длительности офлайна Telegram (`OFFLINE_THRESHOLD_S = 60.0`) |
| `retry.py` | `call_with_network_retry` (`REQUEST_TIMEOUT_S = 10.0`) для стартовых вызовов `get_me` и `get_chat` |

### Хранилища и схема SQLite

| Модуль | Назначение |
|---|---|
| `schema.sql` | Схема 5 таблиц БД бота: `app_state`, `outbox`, `invites`, `swarm_events`, `health_notifications` |
| `db.py` | `open_bot_db` (применяет базовую и плагинные схемы) и key-value обёртка `AppState` (`get`, `set`, `delete`, `keys`, `compare_and_set`) |
| `store_events.py` | `EventStore`: журнал `swarm_events` (`record_swarm_event`, `recent_swarm_events`, `prune_swarm_events`) и связывание тревог/отбоев в `health_notifications` |
| `store_invites.py` | `InviteStore`: создание, атомарное погашение, поиск, выборка открытых и отзыв кодов в таблице `invites` |
| `store_outbox.py` | `OutboxStore`: постановка с дедупликацией, выборка актуальных записей, инкремент попыток и протухание по TTL видов |

### Барьеры, права, приглашения и гости

| Модуль | Назначение |
|---|---|
| `middlewares.py` | `SilenceGate`, `CommandRewriteMiddleware`, `AuthorizationMiddleware`, `CallbackAuthorizationMiddleware`, разбор и переписывание команд (`split_command_name`, `rewrite_command_text`) |
| `subs.py` | Иммутабельный `Subscription` и проверки `accepts_event`, `allows_command`, `allows_action`, `is_guest`, `is_owner` |
| `book.py` | `SubscriptionBook`, приоритет владельческих подписок над гостевыми, `RETIRED_RIGHTS`, стартовая проверка `validate_on_startup` |
| `rights.py` | `GuestRight`, `RightGroup` (с флагом `fine`) и `RightsCatalog` для управления гостевыми правами |
| `gate.py` | Алфавит Crockford Base32 (`generate_code`, `format_code`, `normalize`), `AttemptLimiter`, `Admission` и `Gatekeeper` |
| `gateguests.py` | Атомарные операции над правами и отзывом гостей (`revoke_guest`, `set_guest_rights`, `add_guest_right`, `remove_guest_right`) |
| `guestfile.py` | `GuestStore` — атомарная перезапись сателлита `.guests` в формате TOML (`[[guest_subscriptions]]`) |
| `guestsview.py` | Построители экранов и пагинации для `/guests` (список гостей, открытые коды, карточка гостя, права, подтверждение отзыва) |
| `handlers_invites.py` | Роутер `invites`: `/invite`, `/guests`, `st:g_*`, фильтры `CodeFromInsider` и `JustAdmitted` |

### Команды, меню, панель роя и карточки

| Модуль | Назначение |
|---|---|
| `commands.py` | `Command`, 11 встроенных `_CORE_COMMANDS`, `_CODE_MAP`, `Registry`, билдеры и парсеры `panel_callback`, `action_callback`, `wake_callback` |
| `menu.py` | Персональные меню Telegram (`BotCommandScopeChat`): `build_menu_commands`, `refresh_chat_menu`, `set_bot_commands` |
| `handlers_basic.py` | Роутер `basic`: `/start` (`build_help`), `/ping` и динамический диспетчер умений `apps` |
| `nodelinks.py` | Роутер `node_links`: нормализация и обработка кликабельных `/node_<id>` и `/svc_<node>_<service>` |
| `swarmpanel.py` | Роутер `swarm_panel`: `/swarm`, `/nodes`, `st:sw_*`, сводка роя, постраничные списки нод/умений и проверка обновлений |
| `swarmview.py` | Сортировка нод по здоровью (`order_by_health`), форматирование строк нод, агрегация версий и последнего сбоя, WoL-кнопки |
| `nodeview.py` | Карточка ноды, постраничный список служб и карточка службы, сегмент локальной ноды `OWN_NODE_SEGMENT = "-"` |
| `statusview.py` | Запросы к монитору через `node_link` (сводка, подробный статус, статистика сканера, постраничный `downtime`) |
| `handlers_status.py` | Роутер `status`: `/status`, `/status_full`, `/stats`, `/downtime`, `/scan_now` и обработчик `st:*` |
| `handlers_node.py` | Роутер `node`: обработка `act:*` для `node`, `apps`, `monitor`, защита от цикла само-рестарта (`self_restart_cb`) |
| `handlers_wake.py` | Роутер `wake`: `/wake` (ручной WoL из `[wake]`) и `st:wake[:node]` (пробуждение нод роя через `wake_swarm_node_core`) |
| `actions.py` | Поиск и запуск действий служб по протоколу роя, раскладка кнопок, рендер карточек приложений `apps` |
| `scanlimit.py` | Лимитер ручных прогонов `/scan_now` (интервал 60 с, до 5 в сутки) с хранением отметок в `AppState` |
| `wakestate.py` | `StateWakeCache` — кэш WoL-параметров нод роя в `AppState` |
| `monitor_parse.py` | Разбор сырых словарей протокола монитора в модели `sa_home_node.monitor` |
| `render_status.py` | HTML-рендер сводки датчиков (мультисокетные CPU, GPU, диски, хост-метрики), подробного статуса, статистики и `downtime` |
| `render_alerts.py` | HTML-рендер тревог перегрева/отбоя, хост-событий, изменений SMART и строк отключений питания |
| `ui.py` | Общие UI-примитивы для оболочки и плагинов: `pack`/`unpack`, `button`/`markup`, `nav_row`, `clamp_offset`, `redraw`, `redraw_rich` |
| `typing.py` | `TypingIndicator` и контекстный менеджер `typing_action` для поддержания статуса «печатает» |

### Доставка, события и маршрутизация до Telegram

| Модуль | Назначение |
|---|---|
| `send.py` | `send_with_retry`, классификация ошибок (`is_parse_error`, `is_permanent_send_error`), разбиение `chunk_text` (4096 символов) |
| `notifier.py` | `Notifier` (наследует `AttachMixin`): `send_direct` с HTML-фоллбэком и постановкой в `outbox`, правки сообщений без `outbox` |
| `attach.py` | `AttachMixin`: отправка документов, фото, альбомов (до 10), голоса и удаление сообщений |
| `outboxflush.py` | `flush_outbox` и фоновый `OutboxFlusher` (интервал 60 с + `kick`, пометка задержки после 60 с) |
| `alerts.py` | `AlertDispatcher` и `build_event_handler` для событий локальной службы `monitor` |
| `nodeevents.py` | `build_node_event_handler`: события жизненного цикла роя, `idle_power_blocked` с кнопкой закрытия SSH, маршрутизация `EventRoute` плагинам |
| `broadcast.py` | Хелперы рассылок: `broadcast`, `admin_subs`, `notify_admins`, `broadcast_system`, `broadcast_all` |
| `egress.py` | `TroubleDetector`, `choose_route`, `normalize_candidates`, `apply_route`, `current_route`, `socks_url` |
| `egressmanager.py` | `EgressManager`, стартовый подбор (`startup_routes`, `pick_startup_route`), хранение `egress.json` и антиспам `SwitchNotices` |
