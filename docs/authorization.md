# Доступ, права, приглашения и гости

Контроль доступа построен по принципу полного молчания для посторонних и явных capability-прав для подписанных чатов. Реализация сосредоточена в `middlewares.py`, `subs.py`, `book.py`, `rights.py`, `gate.py`, `gateguests.py`, `guestfile.py`, `store_invites.py`, `guestsview.py` и `handlers_invites.py`.

## Конвейер барьеров (`middlewares.py`)

```mermaid
flowchart TD
    UPD["Incoming Telegram Update"]
    SG["SilenceGate (dp.update outer)"]
    KNOWN{"chat_id in SubscriptionBook?"}
    ADMIT{"Gatekeeper.try_admit ok?"}
    DROP["Silent drop (zero response)"]
    CRW["CommandRewriteMiddleware (dp.message outer)"]
    AUTHM["AuthorizationMiddleware (dp.message inner)"]
    AUTHC["CallbackAuthorizationMiddleware (dp.callback_query inner)"]
    HAND["Matched Handler"]

    UPD --> SG --> KNOWN
    KNOWN -- "Message" --> CRW
    KNOWN -- "CallbackQuery" --> AUTHC --> HAND
    KNOWN -- "No" --> ADMIT
    ADMIT -- "Yes (sets admission)" --> CRW
    ADMIT -- "No" --> DROP
    CRW --> AUTHM --> HAND
```

### 1. `SilenceGate` (внешний, `dp.update`)

Извлекает `chat_id` из `message`, `edited_message`, `channel_post`, `edited_channel_post`, `my_chat_member`, `chat_member` или `callback_query.message`. Если `chat_id` не определён — апдейт отбрасывается.

- Чат найден в `SubscriptionBook` — апдейт передаётся дальше без вмешательства.
- Чат неизвестен — из `update.message` извлекается кандидат инвайт-кода (`invite_candidate`: аргумент `/start <код>` либо весь текст сообщения) и передаётся в `Gatekeeper.try_admit(...)`.
- При успехе в `data["admission"]` кладётся `Admission`, и апдейт идёт дальше (его перехватывает `handlers_invites.on_admitted` по фильтру `JustAdmitted()`).
- При неудаче апдейт молча отбрасывается: чужой чат не получает ни отказа, ни реакции.

### 2. `CommandRewriteMiddleware` (внешний, `dp.message`)

Срабатывает до фильтров роутеров и нормализует синтаксис команд с подчёркиванием через `rewrite_command_text(event.text, registry)`:

- `split_command_name` делит команду по первому `_` (отбрасывая `@mention` из имени, но сохраняя его при переписывании): `/cmd_arg rest` → `("cmd", "arg rest")`.
- Переписывание выполняется **только** если исходного целого имени нет в `Registry`, а префикс до `_` в `Registry` есть (`split_unregistered_command_name`).
- Зарегистрированные команды с подчёркиванием (например `/scan_now`, `/status_full`) не разделяются.
- При совпадении создаётся копия сообщения `event.model_copy(update={"text": rewritten})`, поэтому фильтры `Command("cmd")` в плагинах получают уже переписанный текст и аргумент в `command.args`.

### 3. `AuthorizationMiddleware` (`dp.message`)

Кладёт `data["subscription"] = book.for_chat(chat_id)`. Далее извлекает имя команды (`extract_command`, с резервной проверкой `split_unregistered_command_name`):

- Не команда или универсальная команда (`registry.is_universal(cmd)`) — пропускается.
- Управляющая команда (`registry.is_control(cmd)`) — проверяется `subscription.allows_command(registry.required_right(cmd))`. При отказе отправляется `DENIED_TEXT` (`⛔️ Команда недоступна в этом чате.`) и обработка прекращается.
- Команды вне `Registry` (динамические умения `apps`, `/node_*`, `/svc_*`) проходят барьер и проверяют свои права непосредственно в обработчиках.

### 4. `CallbackAuthorizationMiddleware` (`dp.callback_query`)

Кладёт `data["subscription"] = book.for_chat(chat_id)` и проверяет два формата:

1. **`act:<service>:<action>[:value[:node]]`** (`parse_action_callback`): разрешено, если `subscription is not None` и выполняется `subscription.allows_action(action_id, service)` либо любой предикат из `BotSpec.callback_guards(subscription, service, action_id)` вернул `True`.
2. **`st:<code>[:...]`** (`registry.command_for_callback`): если код известен реестру, проверяется `subscription.allows_command(cmd.right or cmd.name)`.
3. Неизвестные префиксы и незарегистрированные коды пропускаются к роутерам (позволяет плагинам использовать собственные префиксы и авторизацию).

При отказе возвращается всплывающее окно `DENIED_ALERT_TEXT` (`⛔️ Недоступно`, `show_alert=True`).

## Подписки и `SubscriptionBook` (`subs.py`, `book.py`)

`Subscription` — замороженный dataclass с полями `name`, `chat_id`, `event_types`, `except_event_types`, `allowed_commands`, `broken`, `source` (`"config"` или `"guest"`), `invited_by_chat_id`, `invited_at`, `invited_user`, `tags`.

- `is_guest`: `source == "guest"`.
- `is_owner`: `not broken and allows_command("*")`.
- `accepts_event(event)`: `False`, если `broken` или `event in except_event_types`; иначе `True` при `"*"` в `event_types` или точном совпадении `event in event_types`.

`SubscriptionBook` управляет книгой подписок в памяти:

- **`from_config(configs, guests, tags)`**: сначала загружает владельческие `[[subscriptions]]`, затем `[[guest_subscriptions]]`. Если `chat_id` гостя уже присутствует в основном конфиге, гостевая запись игнорируется с предупреждением в лог — подписка из основного конфига всегда имеет приоритет.
- **`RETIRED_RIGHTS`** (`book.py`): множество снятых с эксплуатации прав, автоматически вычитаемых из `allowed_commands` гостевых подписок при загрузке из файла.
- **`tags`**: словарь `chat_id → frozenset[str]`, собранный из `BotSpec.subscription_tags(config)` всех плагинов и применяемый к каждой подписке в `book.add()`.
- **`validate_on_startup(bot)`**: для каждой подписки вызывает `bot.get_chat(sub.chat_id, request_timeout=10.0)` через `call_with_network_retry(..., attempts=2, delay_s=3.0)`. При `TelegramAPIError` подписка заменяется на `sub.with_broken()` и возвращается список `ValidationIssue(chat_id, name, reason)`. Помеченная `broken` подписка не получает рассылок, пропускается при сборке меню и получает отказ на все права.

## Модель прав и `RightsCatalog` (`subs.py`, `rights.py`)

Права хранятся в множестве строк `Subscription.allowed_commands`:

| Форма записи | Где применяется |
|---|---|
| `команда` | Команды реестра и привязанные к ним кнопки `st:` (проверяется `cmd.right or cmd.name`, например `/swarm` → `nodes`, `/invite` и `/guests` → `invite`). |
| `действие@служба` | Конкретное действие службы (`allows_action(action_id, service)`), кнопки `act:` и умения `apps`. |
| `*@служба` | Все действия указанной службы. |
| `действие` (голое имя) | Устаревшая совместимость: также засчитывается в `allows_action`. |
| `*` | Права владельца: разрешены все команды и действия; подписка входит в выборку `admin_subs` для служебных оповещений. |

Дополнительное разрешение на `act:` может выдать плагин через `BotSpec.callback_guards` — кортеж функций `(subscription, service, action_id) -> bool`.

### `RightsCatalog` и группы прав

Плагины объявляют выдаваемые гостям права в `BotSpec.guest_rights` через `RightGroup(key, title, members, fine=False)` и `GuestRight(right, title, hint="")`:

- Группы с **`fine=False`** (по умолчанию) отображаются в экране `/guests` как переключаемые группы, попадают в «➕ Добавить право» и формируют `catalog.grantable()` (из результата всегда вычитается `*`). В `catalog.label(right)` форматируются как `"{group.title}: {member.title}"`.
- Группы с **`fine=True`** исключаются из `grantable()` и экрана группового добавления: их участники отображаются и снимаются поштучно, а `catalog.label(right)` возвращает короткий `member.title` без префикса группы. Это позволяет аккуратно отображать и отзывать отдельные точечные права, не давая случайно выдать их целой пачкой.

## Приглашения и `AttemptLimiter` (`gate.py`, `store_invites.py`)

### Формат и нормализация кода

- Алфавит Crockford Base32 (`ALPHABET`): `0123456789ABCDEFGHJKMNPQRSTVWXYZ` (32 символа без `I`, `L`, `O`, `U`), длина `CODE_LENGTH = 8` (`secrets.choice`, 40 бит энтропии).
- При отображении группируется по 4 символа (`format_code`): `XXXX-XXXX`.
- `normalize(text)` отсеивает пустые строки и сырой ввод длиннее `_MAX_RAW_LENGTH = 16`, убирает пробелы, `-`, `_`, `.`, переводит в верхний регистр, заменяет `I`/`L` → `1`, `O` → `0` и проверяет точную длину 8 и принадлежность алфавиту.

### Защита от перебора (`AttemptLimiter`)

`AttemptLimiter` ведёт в памяти счётчик попыток на `chat_id` в скользящем окне `WINDOW_S = 3600.0` с (лимит `invites.max_attempts_per_hour`, по умолчанию 5):

- `Gatekeeper.try_admit` вызывает `normalize(text)` **до** `limiter.register(chat_id)`: обычный произвольный текст от незнакомца не расходует лимит — засчитываются только синтаксически валидные 8-символьные Crockford-кандидаты.
- Пока лимит не превышен, при неверном коде ответа нет.
- В точный момент превышения (`exhausted_now`: `len(hits) == limit + 1`) админам уходит одно предупреждение через `notify_admins`; незнакомец по-прежнему не получает никакого ответа.
- Успешное погашение сбрасывает историю попыток (`limiter.forget(chat_id)`).

### Жизненный цикл инвайта и `Gatekeeper`

- `Gatekeeper.enabled` истинно только когда одновременно `invites.enabled == True` и `guest_store.available` (задан `guests_path`). Без сателлита `.guests` приглашения выключены.
- Выпуск (`/invite [hours]`): требует право `invite`. Необязательный аргумент — положительное число часов (`0 < hours <= 720`, запятая допускается); без аргумента берётся `invites.ttl_s`. Код пишется в таблицу `invites`, пользователю отдаётся сам код и deep link `https://t.me/<bot_username>?start=<code>`.
- Погашение (`InviteStore.redeem`): одно атомарное SQL-обновление `WHERE code = ? AND redeemed_at IS NULL AND revoked_at IS NULL AND expires_at > ?`, исключающее двойное использование.
- Новый гость получает права `invites.grant_commands` и события `invites.grant_events`, добавляется в `SubscriptionBook` и немедленно сохраняется на диск (`guest_store.save`).
- `handlers_invites.on_admitted` (фильтр `JustAdmitted()`): обновляет меню нового чата (включая действия `apps_link`), уведомляет пригласившего через `notifier.send_direct`, затем вызывает цепочку `BotSpec.on_admitted(message, admission)` — либо отправляет стандартный `WELCOME_TEXT`, если ни один плагин не задал `on_admitted`.
- `handlers_invites.on_code_from_insider` (фильтр `CodeFromInsider()`): в личных чатах (группы и супергруппы игнорируются) распознаёт отправку известного кода уже подписанным пользователем, объясняет статус кода (погашен / отозван / предназначен приглашаемому) и предупреждает автора активного кода, если код прислал другой подписчик.

## Сателлит `.guests` и управление гостями (`guestfile.py`, `gateguests.py`, `guestsview.py`)

`GuestStore` (`guestfile.py`) целиком владеет файлом `guests_path` и переписывает его атомарно (`atomic_write_bytes` из `sa_home_node.files`), сортируя записи `[[guest_subscriptions]]` по `chat_id` и предваряя файл предупреждением, что ручные правки не сохраняются. Файл объявлен сателлитом `.guests` службы `telegram-bot` и реплицируется по рою вместе с пакетом экземпляра, поэтому состав и права гостей переживают переезд синглтона на другую ноду.

Мутации в `gateguests.py` (`revoke_guest`, `set_guest_rights`, `add_guest_right`, `remove_guest_right`) синхронно обновляют `SubscriptionBook` и переписывают `.guests`.

Интерфейс `/guests` (право `invite`, коды `st:g_*`, правка сообщения на месте через `redraw`):

- **Список гостей** (`g_list`, по 10 на страницу) и переход к **открытым кодам** (`g_codes`, по 5 на страницу, отзыв по `g_code_off`).
- **Карточка гостя** (`g_card`): `chat_id`, время входа, `invited_user`, число прав и кнопки:
  - **Права** (`g_perms`, по 6 строк на страницу): снятие групп (`g_goff`) и отдельных прав (`g_poff`), добавление групп (`g_padd` → `g_gon`) и одиночное добавление (`g_pon`). После каждой смены прав обновляется меню чата гостя (`refresh_chat_menu`).
  - **Использование** (`g_stats`): агрегированный вывод `BotSpec.guest_usage(chat_id)` всех плагинов (непустые фрагменты склеиваются через пустую строку; ошибки плагина логируются и пропускаются; при отсутствии данных — `Учёт использования не ведётся.`).
  - **Отзыв гостя** (`g_kick_ask` → `g_kick`): подтверждение, удаление из `SubscriptionBook` и `.guests`, очистка меню команд чата (`delete_my_commands`) и текстовое подтверждение в чат администратора.
