# Конфигурация и пакеты экземпляров (`config.py`, `plugin.py`)

Конфигурация бота разделена на две части: локальные пути службы в `config.toml` ноды (секция `[bot]`) и прикладные настройки экземпляра (токен, прокси, инвайты, подписки), живущие в пакете экземпляра и реплицируемые по рою вместе с гостевым сателлитом `.guests`.

## Секция `[bot]` в `config.toml` (`BotServiceConfig`)

Модель `BotServiceConfig` (`sa_home_telegram/config.py`) передаётся в `run_bot` через `ServiceContext.config`:

| Поле | Тип | По умолчанию | Назначение |
|---|---|---|---|
| `config_path` | `Path` | `./data/bot.toml` | Базовый TOML-файл конфигурации бота (обязан существовать на диске) |
| `guests_path` | `Path \| None` | `None` | Путь к сателлиту гостевых подписок (`.guests`); при `None` приглашения выключены |
| `db_path` | `Path` | `./data/bot.sqlite` | Файл SQLite-БД бота |
| `monitor_socket` | `str` | `./data/monitor.sock` | Сокет локальной службы `monitor` (для `monitor_link`) |
| `apps_socket` | `str` | `./data/apps.sock` | Сокет локальной службы `apps` (для `apps_link`) |
| `egress_state_path` | `Path` | `./data/egress.json` | Файл персистентного состояния маршрута в режиме `proxy_mode = "auto"` |

Адрес сокета службы `node` (`node_link`) в `[bot]` не задаётся — он приходит из ядра в `ServiceContext.node_socket` (`config.socket_path` ноды).

## Пакет экземпляра, сателлит `.guests` и трёхстороннее слияние

Служба `telegram-bot` объявлена с `instanced=True` и `satellites=(".guests",)` ([services.md](https://github.com/sevboa/sa-home-node/blob/main/docs/services.md)):

- Основной пакет экземпляра: `instances/telegram-bot.<instance>.toml` рядом с `config.toml` ноды (передаётся ядром как `ctx.package_path`; при `ctx.package_path is None` `run_bot` выбрасывает `RuntimeError`).
- Сателлит гостей: `instances/telegram-bot.<instance>.guests.toml` (переписывается атомарно `GuestStore`, реплицируется по рою вместе с основным пакетом).

### Семантика `load_bot_config(config_path, package_path, guests_path)`

1. **`config_path`** и **`package_path`** читаются обязательно (отсутствие файла — `FileNotFoundError`).
2. Если в `package` есть ключи верхнего уровня, уже присутствующие в `main`, в лог пишется предупреждение `Пакет перекрывает секции основного конфига: ...`.
3. Слияние `_merge(dst, src)`:
   - вложенные словари (TOML-таблицы) сливаются **рекурсивно** по ключам;
   - все прочие значения — включая **списки** (`[[subscriptions]]`, `extra_proxies`, `grant_commands` и т. д.) — **заменяются целиком**, а не объединяются.
4. **`guests_path`** опционален: если путь задан и файл существует (`Path(guests).is_file()`), он читается третьим и сливается поверх результата.
5. Перед валидацией Pydantic (`BotConfig.model_validate`) отбираются только ключи из `KNOWN_SECTIONS`:
   `("telegram", "invites", "wake", "subscriptions", "guest_subscriptions", "about_name")`.
   Неизвестные секции в слитом конфиге молча игнорируются.

## Схема `BotConfig`

### Корень (`BotConfig`)

| Поле | Тип | По умолчанию | Описание |
|---|---|---|---|
| `about_name` | `str` | `"sa-home-node"` | Имя бота/системы в справке `/start`, тексте приглашений `/invite` и уведомлениях `idle_power_blocked` |

### `[telegram]` (`TelegramConfig`)

| Поле | Тип | По умолчанию | Описание |
|---|---|---|---|
| `token` | `str` | `""` | Токен Telegram Bot API (секрет, хранится только в приватных конфигах) |
| `proxy` | `str` | `""` | Основной прокси (`host:port` или URL со схемой); в режиме `fixed` используется всегда при непустом значении |
| `proxy_mode` | `"fixed" \| "auto"` | `"fixed"` | Режим маршрутизации: фиксированный или адаптивный `EgressManager` ([egress.md](egress.md)) |
| `extra_proxies` | `list[str]` | `[]` | Статические резервные SOCKS-прокси для режима `auto` |
| `prefer_direct` | `bool` | `True` | В режиме `auto` возвращаться на `direct` после `DIRECT_RETURN_STREAK` успешных проб |

### `[invites]` (`InvitesConfig`)

| Поле | Тип | Ограничения / по умолчанию | Описание |
|---|---|---|---|
| `enabled` | `bool` | `True` | Разрешить приём инвайтов (требует также заданного `guests_path`) |
| `ttl_s` | `float` | `> 0`, по умолчанию `3600.0` | Время жизни кода по умолчанию (секунды) |
| `grant_commands` | `list[str]` | `[]` | Стартовые права `allowed_commands` нового гостя |
| `grant_events` | `list[str]` | `[]` | Стартовые события `event_types` нового гостя |
| `max_attempts_per_hour` | `int` | `> 0`, по умолчанию `5` | Лимит валидных Crockford-попыток на чат в скользящем окне 1 ч (`AttemptLimiter`) |

### `[wake]` (`WakeConfig`)

| Поле | Тип | Ограничения / по умолчанию | Описание |
|---|---|---|---|
| `mac` | `str` | `""` | MAC-адрес для ручного `/wake` и кнопки `st:wake` без указания ноды |
| `ip` | `str` | `""` | IP-адрес для проверки ping до и после отправки magic packet |
| `broadcast` | `str` | `"255.255.255.255"` | Broadcast-адрес UDP-пакета WoL |
| `port` | `int` | `1..65535`, по умолчанию `9` | UDP-порт WoL |
| `wait_timeout_s` | `float` | `> 0`, по умолчанию `120.0` | Максимальное время ожидания ответа на ping |

### `[[subscriptions]]` (`SubscriptionConfig`) и `[[guest_subscriptions]]` (`GuestSubscriptionConfig`)

| Поле | Тип | По умолчанию | Описание |
|---|---|---|---|
| `name` | `str` | обязательное | Отображаемое имя чата / владельца |
| `chat_id` | `int` | обязательное | Идентификатор чата Telegram |
| `event_types` | `list[str]` | `["*"]` | Разрешённые типы событий (`"*"` — все; явное указание типа также принимает служебные уведомления `notify_admins` с этим `event_type`) |
| `except_event_types` | `list[str]` | `[]` | Исключённые типы событий (перекрывают `"*"` и действуют в `notify_admins`) |
| `allowed_commands` | `list[str]` | `[]` | Множество прав (`"*"`, `команда`, `действие@служба`, `*@служба`) |
| `invited_by_chat_id` | `int` | `0` *(только гость)* | `chat_id` пригласившего |
| `invited_at` | `str \| datetime` | `""` *(только гость)* | Временная метка погашения инвайта |
| `invited_user` | `str` | `""` *(только гость)* | Представление пользователя при входе |

Записи `[[guest_subscriptions]]` ведёт исключительно бот в сателлите `.guests`; при совпадении `chat_id` с `[[subscriptions]]` приоритет всегда у владельческой записи из основного конфига.

## Секреты стенда (`stand_secrets`, `sections`)

В `sa_home_telegram/plugin.py` объявлены:

- `stand_secrets=("token",)`
- `sections=(("telegram", TelegramConfig),)`

Благодаря этому команда `sa-home-node migrate stand` ([migrate.md](https://github.com/sevboa/sa-home-node/blob/main/docs/migrate.md)) распознаёт `token` в секции `[telegram]` как секрет и автоматически обнуляет его при переносе конфигурации на тестовый стенд, предотвращая случайный конфликт `409` с боевым экземпляром бота.
