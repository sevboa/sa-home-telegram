# Маршрутизация до Telegram (`egress`, `egressmanager`)

Оболочка поддерживает два режима выхода в Telegram Bot API, задаваемых в `[telegram].proxy_mode`:

- **`fixed`** (по умолчанию) — используется один фиксированный маршрут: прокси из `[telegram].proxy`, либо прямое подключение, если поле пустое. `EgressManager` и `TroubleDetector` не запускаются.
- **`auto`** — стартовый подбор рабочего маршрута и непрерывное адаптивное переключение между прямым подключением (`direct`) и SOCKS-прокси на лету без перезапуска процесса (`sa_home_telegram/egress.py`, `sa_home_telegram/egressmanager.py`).

## Подбор маршрута при старте (`startup_routes`, `pick_startup_route`)

В режиме `auto` до основного `get_me` и запуска polling `run.py` вызывает `pick_startup_route(bot, startup_routes(config.telegram, service.egress_state_path))`.

Порядок кандидатов на старте (с удалением дубликатов):

1. Последний сохранённый маршрут из `egress_state_path` (`./data/egress.json`), если файл читаем и содержит строковое поле `route`.
2. `socks_url(cfg.proxy)` (префикс `socks5://` добавляется, если в строке нет `://`), либо `direct`, если `cfg.proxy` пуст.
3. `direct`.
4. Статические резервные прокси из `cfg.extra_proxies` (каждый нормализуется через `socks_url`).

Для каждого маршрута по очереди вызывается `apply_route(bot.session, route)` и пробный `bot.get_me(request_timeout=10.0)`. Выбирается первый ответивший маршрут. Если не ответил ни один, сессия возвращается на `routes[0]`, после чего запуск продолжается через `call_with_network_retry(get_me)`.

## Детектор сбоев (`TroubleDetector`)

`TroubleDetector` — `BaseRequestMiddleware` на `bot.session`, подключаемый в `EgressManager.start()`. Перехватывает сетевые и прокси-ошибки `_NETWORK_ERRORS`: `TelegramNetworkError`, `aiohttp.ClientError`, `asyncio.TimeoutError`, `ProxyError`, `ProxyTimeoutError`, `ProxyConnectionError`.

- **Переход в состояние беды (`on_trouble`)**: срабатывает, когда число последовательных сбоев достигает `TROUBLE_CONSECUTIVE = 3` **или** с момента последнего успешного ответа прошло `TROUBLE_NO_SUCCESS_S = 60.0` с. Устанавливает `EgressManager._trouble`, прерывая ожидание планового тика для немедленной перестройки маршрута.
- **Восстановление (`on_recovered`)**: первый успешный запрос после состояния беды сбрасывает счётчики и вызывает `OutboxFlusher.kick()`, чтобы накопленные за время обрыва сообщения ушли немедленно.

## Алгоритм выбора маршрута (`choose_route`, `EgressManager`)

```mermaid
flowchart TD
    LOOP["EgressManager loop (sleep TICK_S = 300s or trouble event)"]
    TRB["handle_trouble: mark direct down OR ban current proxy 15m"]
    TCK["tick: probe direct via isolated AiohttpSession (8s timeout)"]
    EVAL["fetch plugin candidates + extra_proxies → choose_route"]
    SW{"Decision.changed?"}
    APPLY["apply_route (in-place) + save egress.json + SwitchNotices"]
    STAY["Keep current route + refresh label/ms"]

    LOOP -- "TroubleDetector event" --> TRB --> EVAL
    LOOP -- "300s timeout" --> TCK --> EVAL
    EVAL --> SW
    SW -- "Yes" --> APPLY --> LOOP
    SW -- "No" --> STAY --> LOOP
```

### Основные константы (`egress.py`, `egressmanager.py`)

| Константа | Значение | Смысл |
|---|---|---|
| `TICK_S` | `300.0` с (5 мин) | Период плановой переоценки маршрута |
| `BAN_S` | `900.0` с (15 мин) | Время бана прокси-маршрута после срабатывания `TroubleDetector` |
| `DIRECT_RETURN_STREAK` | `2` | Сколько успешных проб прямого маршрута подряд нужно для возврата с прокси на `direct` |
| `DIRECT_PROBE_TIMEOUT_S` | `8.0` с | Таймаут `GetMe` в изолированной `AiohttpSession` (внешний `wait_for` = `10.0` с) |
| `SWITCH_GAIN_FACTOR` | `2.0` | Минимальное кратное ускорение для перехода на лучший прокси |
| `SWITCH_GAIN_MS` | `300` мс | Минимальный абсолютный выигрыш по задержке для перехода на лучший прокси |
| `NOTICE_MIN_INTERVAL_S` | `600.0` с (10 мин) | Интервал антиспама уведомлений о смене маршрута (`SwitchNotices`, событие `telegram_route_changed`) |

### Правила `choose_route`

1. `normalize_candidates` объединяет динамических кандидатов от плагинов и статический `extra_proxies` (статическим присваиваются `ms=None, valid=True`), затем сортирует по `(not valid, ms is None, ms)`. В `usable` попадают только валидные и не забаненные (`bans.get(route, 0.0) <= now`).
2. `direct_usable` истинно, если `direct_ok` и либо бот уже на `direct`, либо `direct_streak >= DIRECT_RETURN_STREAK` (`2`).
3. Если `direct_usable` и (`prefer_direct` или текущий маршрут уже `direct`) — остаться на `direct` или вернуться на `direct`.
4. Если бот на прокси и текущий прокси всё ещё в `usable`: переключение на лучшего кандидата `best` происходит **только** если у обоих известна задержка `ms` и одновременно выполняются два условия: `cur.ms > best.ms * 2.0` **и** `cur.ms - best.ms > 300` мс (защита от флаппинга).
5. Если текущий маршрут недоступен, невалиден или в бане — выбирается `best` (за исключением случая `current == direct`, `direct_ok=True`, `prefer_direct=False`, когда бот остаётся на рабочем `direct`). Если прокси-кандидатов нет, но `direct_usable` — переход на `direct`; иначе текущий маршрут сохраняется.

### Переключение на лету (`apply_route`)

Смена маршрута применяется к живой `AiohttpSession` без перезапуска процесса и без разрыва диспетчера:

- при переходе на `direct` выставляются `_connector_type = TCPConnector`, чистый SSL-контекст с `certifi.where()`, `limit = 100`, `ttl_dns_cache = 3600`, `_proxy = None` и `_should_reset_connector = True`;
- при переходе на SOCKS-прокси присваивается `session.proxy = route` (пересозданием коннектора через `aiohttp-socks` управляет `aiogram`).

## Кандидаты от плагинов (`BotSpec.egress_candidates`)

Плагины могут поставлять динамический список прокси-кандидатов через фабрику `BotSpec.egress_candidates(ctx) -> Callable[[], Awaitable[list[dict]]]`. Фабрика вызывается один раз при создании `EgressManager`, а возвращённый источник опрашивается при каждой оценке маршрута.

Точная схема элемента списка, ожидаемая `normalize_candidates` (`egress.py`):

```python
{
    "socks": "192.0.2.10:1080",   # обязателен (или "socks5://..."); пустые элементы пропускаются
    "label": "exit-a",            # опционален; иначе берётся "node", иначе URL маршрута
    "node": "beta",               # опционален; запасная подпись, если нет "label"
    "check": {                    # обязателен для валидности кандидата
        "ok": True,               # bool; должно быть истинно
        "stale": False,           # bool; должно быть ложно
        "ms": 120,                # int | float; приводится к int, при None кандидат невалиден
    },
}
```

Если плагин при опросе бросает исключение, `EgressManager._evaluate` логирует предупреждение и продолжает оценку с пустым динамическим списком (используя `direct` и `extra_proxies`).

## Сохранение состояния (`egress.json`) и уведомления (`SwitchNotices`)

- При каждом переключении `EgressManager` атомарно (`.tmp` + `replace`) записывает `egress_state_path` (`./data/egress.json`) в формате:
  ```json
  {"route": "socks5://192.0.2.10:1080", "label": "exit-a", "ms": 120, "since": 1700000000.0}
  ```
- `SwitchNotices.on_switched` при каждом переключении сразу вызывает `flusher.kick()` и отправляет сводку со статусом и задержкой каждого кандидата через `notify_admins(..., event_type=EVENT_TELEGRAM_ROUTE_CHANGED)` (`"telegram_route_changed"`), поэтому уведомление можно отвести в отдельный чат подпиской или заглушить через `except_event_types`. Частота уведомлений ограничена `NOTICE_MIN_INTERVAL_S = 600` с (10 мин); пропущенные за это время переключения суммируются и указываются при следующем разрешённом оповещении.
