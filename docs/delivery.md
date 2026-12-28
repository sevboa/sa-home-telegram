# Доставка сообщений, очередь `outbox` и события

Подсистема доставки разделяет синхронные попытки отправки с повторами (`send.py`, `notifier.py`, `attach.py`), персистентную очередь на случай потери связи (`store_outbox.py`, `outboxflush.py`) и маршрутизацию событий от монитора и роя (`alerts.py`, `nodeevents.py`, `broadcast.py`).

## Ретраи и нарезка сообщений (`send.py`)

### `send_with_retry`

Базовая функция отправки в Telegram Bot API с параметрами `MAX_RETRIES = 3` и `TRANSIENT_BACKOFF_S = (0.0, 2.0, 5.0)`:

- **Перманентные ошибки** (`is_permanent_send_error`: `TelegramBadRequest`, `TelegramForbiddenError`, `TelegramNotFound`) — повторы не выполняются, возвращается `None`. Если текст `TelegramBadRequest` содержит `"can't parse entities"` (`is_parse_error`), в переданный словарь `outcome` выставляется `outcome["parse_error"] = True`.
- **Rate limit `429` (`TelegramRetryAfter`)** — ожидание `exc.retry_after + 1` с; каждая такая ошибка **расходует одну из 3 попыток**.
- **Прочие (временные / сетевые) ошибки** — если `attempt < MAX_RETRIES`, выполняется `asyncio.sleep(TRANSIENT_BACKOFF_S[attempt - 1])`. При `MAX_RETRIES = 3` между тремя попытками паузы составляют **`0.0` с** (после 1-й попытки) и **`2.0` с** (после 2-й попытки); третий элемент кортежа (`5.0` с) при `MAX_RETRIES = 3` не достигается. Если все 3 попытки исчерпаны, выставляется `outcome["transient"] = True` и возвращается `None`.

### `chunk_text`

Сообщения длиннее `MAX_LEN = 4096` символов нарезаются по последнему переводу строки `\n` в пределах лимита (либо жёстко по границе 4096, если переносов нет); ведущие `\n` в начале следующего куска обрезаются.

## `Notifier` и вложения (`notifier.py`, `attach.py`)

`Notifier(bot, outbox=...)` наследует `AttachMixin` и предоставляет два разных по гарантиям класса операций:

### 1. `Notifier.send_direct(...) -> int | None` (с HTML-фоллбэком и `outbox`)

- Нарезает текст через `chunk_text`. `reply_parameters` (`allow_sending_without_reply=True`) и `reply_markup` прикрепляются **только к первому куску**.
- **Фоллбэк разметки HTML** реализован внутри `_send_chunk`: если `send_with_retry` завершился с `outcome["parse_error"] == True`, кусок однократно отправляется повторно с `parse_mode=None` (простым текстом).
- **Постановка в `outbox`**: если на каком-то куске `outcome["transient"] == True` и `outbox` подключён, `_enqueue_rest` сохраняет этот и все последующие куски в SQLite. Для многочастного сообщения с `dedup_key` ключи суффиксируются как `f"{dedup_key}#{n}"`; `reply_markup` сериализуется в JSON (`model_dump(mode="json", exclude_none=True)`).
- Возвращает `message_id` первого доставленного куска (или `None`, если первый кусок не ушёл сразу).

### 2. Правки и вложения (без `outbox` и без HTML-фоллбэка)

- `Notifier.edit_text`, `edit_markup`, `edit_caption(photo=True)` — идут через `send_with_retry`, в `outbox` не ставятся (при `photo=False` `edit_caption` делегирует в `edit_text`).
- `AttachMixin` (`attach.py`) — идёт через `send_with_retry` без `outbox`:
  - `send_document` → `(message_id, file_id) | None`;
  - `send_photo` → `message_id | None`;
  - `send_photo_ex` (поддерживает `reply_to_message_id`, `has_spoiler`, `reply_markup`) → `(message_id, largest_file_id) | None`;
  - `send_media_group` (обрезает список до `MAX_GROUP = 10` фото; для 1 фото делегирует в `send_photo`; `caption` с `parse_mode="HTML"` ставится на первое фото) → `list[int] | None`;
  - `send_voice` → `message_id | None`;
  - `delete_message` (подавляет `TelegramAPIError` с записью в лог).

## Очередь `OutboxStore` и `OutboxFlusher` (`store_outbox.py`, `outboxflush.py`)

```mermaid
flowchart LR
    SD["Notifier.send_direct"]
    OK["Delivered (returns message_id)"]
    TR["Transient failure"]
    OB["OutboxStore (SQLite outbox, TTL + dedup)"]
    FL["OutboxFlusher (60s timer + kick on recovery/switch)"]
    TG["bot.send_message"]

    SD --> OK
    SD --> TR --> OB --> FL --> TG
```

### Виды записей, TTL и дедупликация (`store_outbox.py`)

| Константа | Строка `kind` | TTL (`outbox_ttl`) | Типовое применение |
|---|---|---|---|
| `OUTBOX_KIND_ALERT` | `"alert"` | 6 ч | Тревоги и отбои перегрева |
| `OUTBOX_KIND_TASK` | `"task"` | 24 ч | Результаты отложенных задач плагинов |
| `OUTBOX_KIND_DELIVER` | `"deliver_message"` | 24 ч | Отложенная доставка сообщений плагинов |
| `OUTBOX_KIND_INTERACTIVE` | `"interactive"` | 15 мин | Интерактивные и прочие рассылки (значение по умолчанию и фоллбэк для неизвестных `kind`) |

При постановке с непустым `dedup_key` транзакция `enqueue` сначала удаляет прежнюю запись с той же парой `(chat_id, dedup_key)` и вставляет новую — в очереди всегда остаётся только самое свежее состояние по ключу. Выборка `due(now, limit=100)` идёт строго в порядке `(created_at, id)`.

### Разбор очереди (`outboxflush.py`)

- `OutboxFlusher` запускает фоновый цикл с периодом **`60.0` с** и предоставляет немедленный триггер `kick()`, вызываемый при восстановлении связи (`TroubleDetector.on_recovered`) и смене маршрута (`SwitchNotices.on_switched`).
- Параллельные вызовы `flush_outbox` защищены модульной блокировкой `_flush_lock` (`asyncio.Lock`): если проход уже идёт, повторный вызов сразу возвращает `0`.
- В начале прохода просроченные записи удаляются (`outbox.expire`).
- Если запись провела в очереди дольше `LATE_MARK_AFTER = 60` с, к тексту добавляется строка `⏳ с задержкой, HH:MM` (если это не превышает `MAX_LEN = 4096`).
- Отправка выполняется прямым вызовом `notifier.bot.send_message(...)`:
  - **нет HTML-фоллбэка**: `TelegramBadRequest` (включая ошибку разметки) классифицируется `is_permanent_send_error` и **удаляет** запись из очереди;
  - на **`429` (`TelegramRetryAfter`)** допускается до `MAX_RETRY_AFTER = 3` ожиданий (`retry_after + 1` с) на запись; при превышении проход прерывается;
  - при перманентной ошибке запись удаляется и проход переходит к следующей;
  - при сетевой/временной ошибке увеличивается `attempts` (`bump_attempts`) и проход немедленно прерывается до следующего цикла или `kick`.

## События монитора (`alerts.py`)

`monitor_link` подписан на локальный монитор через `build_event_handler(AlertDispatcher(notifier, book, events))`. Невалидные payload (`KeyError`, `ValueError`, `TypeError`) логируются как предупреждение и пропускаются; неизвестные имена событий логируются на уровне `INFO`.

| Событие монитора | Получатели | Поведение доставки и `outbox` |
|---|---|---|
| `overheat_started` | `book.accepting(event.type)` | `notifier.send_direct(..., outbox_kind="alert", dedup_key=f"health:{component_id}")` (TTL **6 ч**, дедупликация по компоненту). При немедленной доставке `message_id` пишется в `EventStore` (`health_notifications`, `kind="alert"`). |
| `overheat_cleared` | `book.accepting(event.type)` | Читает `get_alert_message_id(component_id, chat_id)` для `reply_to_message_id`; шлёт с `outbox_kind="alert"`, `dedup_key=f"health:{component_id}"` (тем самым свежий отбой заменяет в `outbox` недоставленную тревогу по тому же компоненту). Пишет `kind="cleared"`. |
| `smart_degraded`, `smart_recovered`, `host_degraded`, `host_recovered` | `book.accepting(event.type)` | Вызывают внутренний хелпер `_fanout_without_outbox` → `broadcast(subs, notifier, text)`. **Фактическое поведение:** `broadcast` вызывает `notifier.send_direct` со стандартными аргументами, а `Notifier` в `run.py` создан с `outbox=outbox`; поэтому при временном сбое эти события **тоже попадают в `outbox`**, но с параметрами по умолчанию — `outbox_kind="interactive"` (TTL **15 мин**), `dedup_key=None` и без привязки reply в `EventStore`. |

## События роя и рассылки (`nodeevents.py`, `broadcast.py`)

### События от `node_link` (`nodeevents.py`)

`build_node_event_handler(bot_ctx, event_routes, about_name)` обрабатывает три класса событий:

1. **Системные события жизненного цикла роя** (`node_joined`, `node_down`, `node_up`, `node_leaving`, `node_returned`, `singleton_activated`, `singleton_yielded`, `update_finished`, `restart_applied`): форматируются в текст, сохраняются в таблице `swarm_events` (`EventStore.record_swarm_event`) и рассылаются через `broadcast_system`.
2. **`idle_power_blocked`**: дедуплицируется в памяти на `_IDLE_DEDUP_S = 60.0` с по ключу `f"idle:{node_id}:{json.dumps(sessions, sort_keys=True)}"`, пишется в `swarm_events` и уходит через `notify_admins(..., event_type="idle_power_blocked")` с кнопкой `🔌 Закрыть SSH-сессии и выключить` (`act:node:close_ssh_sessions::<node_id>`).
3. **События плагинов (`BotSpec.event_routes`)**: если оболочка не распознала событие, выполняется поиск по точному имени в `route_map` (`EventRoute(names, handle)`) и вызывается `await handler(ctx, env)`. При совпадении имени между плагинами побеждает последний зарегистрированный маршрут.

### Функции рассылки (`broadcast.py`)

| Функция | Получатели | Примечания |
|---|---|---|
| `broadcast(subs, notifier, text, **send_kwargs)` | Переданный итерируемый список `Subscription` | Вызывает `notifier.send_direct`, возвращает число немедленно доставленных чатов. |
| `admin_subs(book)` | Подписки с `"*"` в `allowed_commands` | Все владельческие подписки из `book.all()`. |
| `notify_admins(book, notifier, text, *, reply_markup=None, event_type=None)` | Подписки из `book.all()`, которые входят в `admin_subs(book)` **или** явно содержат `event_type` в `sub.event_types`, за вычетом тех, у кого `event_type in sub.except_event_types` | Позволяет отдельным админам глушить конкретные служебные события через `except_event_types`, а отдельным чатам — принимать их по подписке в `event_types`. |
| `broadcast_system(book, notifier, text)` | `book.accepting(EVENT_SYSTEM)` | Старт/останов бота, восстановление связи, события жизненного цикла роя. |
| `broadcast_all(book, notifier, text)` | Все подписки из `book.all()` с `not sub.broken` | Общая рассылка без фильтра по `event_types`. |
