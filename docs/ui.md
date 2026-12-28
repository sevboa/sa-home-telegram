# Команды, меню, `callback_data` и панель роя

Пользовательский интерфейс оболочки объединяет реестр команд (`commands.py`), персональные меню Telegram (`menu.py`), динамические умения службы `apps` (`handlers_basic.py`), кликабельные ссылки на ноды и службы (`nodelinks.py`), панель роя (`swarmpanel.py`, `swarmview.py`), карточки нод и служб (`nodeview.py`), экраны монитора (`statusview.py`, `handlers_status.py`, `monitor_parse.py`, `render_status.py`, `render_alerts.py`) и выполнение действий (`handlers_node.py`, `actions.py`, `handlers_wake.py`, `scanlimit.py`, `wakestate.py`).

## Реестр команд (`commands.py`)

`Registry` объединяет 11 встроенных команд `_CORE_COMMANDS` и команды плагинов `BotSpec.commands`. Плагинная команда с совпадающим `name` полностью заменяет встроенную.

| Команда | Описание | `universal` | `menu` | Требуемое право (`right or name`) |
|---|---|---|---|---|
| `/ping` | проверка живости (`pong`) | `True` | `False` | нет (доступна всем подписанным) |
| `/swarm` | сводка роя | `False` | `False` | `nodes` |
| `/nodes` | сводка роя (алиас `/swarm`) | `False` | `False` | `nodes` |
| `/status` | карточка локальной ноды | `False` | `False` | `status` |
| `/status_full` | подробный статус компонентов | `False` | `False` | `status_full` |
| `/stats` | статистика прогонов сканера | `False` | `False` | `stats` |
| `/scan_now` | форс-скан датчиков и дисков | `False` | `False` | `scan_now` |
| `/downtime` | последние отключения машины | `False` | `False` | `downtime` |
| `/wake` | разбудить домашний ПК (Wake-on-LAN) | `False` | `False` | `wake` |
| `/invite` | выпустить код приглашения | `False` | `False` | `invite` |
| `/guests` | приглашённые и открытые коды | `False` | `False` | `invite` (+ 13 кодов `g_*`) |

**Все 11 встроенных команд имеют `menu=False`.** Это намеренное решение: системные команды администрирования не загромождают кнопку меню Telegram.

## Персональные меню (`menu.py`) и `/start` (`handlers_basic.py`)

### Меню Telegram (`BotCommandScopeChat`)

`set_bot_commands` при старте и каждом (пере)подключении `apps_link` удаляет глобальный список команд (`BotCommandScopeDefault`), а затем вызывает `refresh_chat_menu` для каждой небитой подписки (`not sub.broken`). В меню конкретного чата (`build_menu_commands`) попадают только:

1. действия службы `apps` без параметров (`not action.params`), на которые у подписки есть право `allows_action(action.id, "apps")` (подпись `<title>: состояние и веб-морда`);
2. управляющие команды плагинов с `menu=True`, на которые у подписки есть право;
3. универсальные команды плагинов с `menu=True`.

При отзыве гостя `refresh_chat_menu(..., subscription=None, ...)` вызывает `delete_my_commands` для его чата. Чат без подписки меню не получает.

### Справка по `/start` (`build_help`)

В оболочке **нет встроенной команды `/help`**. Справку по доступным чату командам формирует `/start` для уже подписанных чатов (`handlers_basic.cmd_start` → `build_help`):

1. видимые беспараметрические умения `apps` (`visible_skill_actions`);
2. управляющие команды реестра с `menu=True`, разрешённые подписке;
3. универсальные команды реестра с `menu=True`;
4. строки `BotSpec.help_lines` (`BotContext.help_lines`), переданные плагинами;
5. строка версии `ℹ️ <about_name> v<sa_home_node.__version__>`.

Для неподписанного чата `/start <код>` не доходит до `handlers_basic`: он перехватывается `SilenceGate` и `handlers_invites.on_admitted`.

## Кликабельные команды нод и служб (`nodelinks.py`)

Чтобы быстро открывать карточки из текста сводок и уведомлений, `nodelinks.py` формирует и разбирает динамические слэш-команды:

- `/node_<id>` — открывает карточку ноды (`nodeview.build_node_card_view`), требует право `status`.
- `/svc_<node>_<service>` — открывает карточку службы (`nodeview.build_service_card_view`), требует право `nodes`. Для разбора имён с подчёркиваниями `resolve_svc_candidates` перебирает все известные ноды (локальную и пиров) и сортирует совпадения по минимальной длине хвоста (приоритет более длинного префикса имени ноды).

Нормализация (`normalize`): нижний регистр, замена `-` на `_`, проверка `^[a-z0-9_]+$` и лимита Telegram `_MAX_COMMAND_LEN = 32` символа (без ведущего `/`). Если имя не укладывается в формат или длину, в тексте выводится обычный `<b>...</b>` без ссылки.

## Динамические умения `apps` и синтаксис с подчёркиванием

В `handlers_basic.cmd_skill` (фильтр `F.text.startswith("/")`) любое необработанное выше сообщение со слэшем ищется среди `await apps_link.actions()`:

1. Сначала проверяется точное совпадение `action.id == command_head` (аргумент — хвост после пробела).
2. Если точного совпадения нет, применяется `split_command_name(text)`: `/cmd_arg rest` → `action_id = "cmd"`, `value = "arg rest"`.
3. Если умение найдено, проверяется `subscription.allows_action(action_id, "apps")`, затем вызывается `actions.run_app_skill` (рендер карточки `render_app_card` + кнопки действий выбора `build_choice_keyboard`).
4. Если умение не найдено, обработчик молча возвращает `None` (тем не менее поглощая `/`-сообщение до роутеров с `order >= 900`).

Аналогичная эквивалентность `/cmd_arg` ≡ `/cmd arg` действует для зарегистрированных команд реестра через `CommandRewriteMiddleware` (`middlewares.py`), причём зарегистрированные имена с подчёркиванием (например `/scan_now`, `/status_full`) не делятся.

## Контракт `callback_data`

Кнопки в ранее отправленных сообщениях Telegram остаются активными месяцами, поэтому префиксы и коды `callback_data` являются **стабильным контрактом**: существующие коды нельзя переименовывать или менять их позиционный формат, можно только добавлять новые. Жёсткий лимит Telegram — **64 байта** на строку `callback_data`.

### Три формата `callback_data`

| Формат | Билдер / парсер | Проверка прав |
|---|---|---|
| `st:<code>[:arg...]` | `panel_callback(code, *args)` / `ui.pack("st", ...)` | `Registry.command_for_callback` → право `cmd.right or cmd.name` |
| `act:<service>:<action>[:val[:node]]` | `action_callback` / `parse_action_callback` | `allows_action(action, service)` или `BotSpec.callback_guards` |
| `st:wake[:node]` | `wake_callback` / `parse_wake_callback` | Код `wake` в `_CODE_MAP` → право `wake` |

Нюансы сериализации:

- **`panel_callback` vs `ui.pack`**: `commands.panel_callback(code, *args)` **пропускает** аргументы `None` и `""`, тогда как `ui.pack(prefix, *parts)` сохраняет каждую позицию буквально (используется там, где важен фиксированный индекс поля, например `st:g_poff:<chat_id>:<offset>:<right>`).
- **Пустой 3-й слот в `act:`**: когда передаётся `node` без `value`, `action_callback` вставляет пустой слот (`act:node:restart_node::alpha`), чтобы `parse_action_callback` однозначно отличил `node` (индекс 3) от `value` (индекс 2).
- **Сегмент локальной ноды (`OWN_NODE_SEGMENT = "-"`)**: в позиционных кодах панели `st:sw_node:<seg>`, `st:sw_svcs:<seg>:<offset>`, `st:sw_svc:<seg>:<svc>` локальная нода кодируется дефисом `"-"` (`nodeview.node_segment(None) == "-"`, `node_from_segment("-") is None`).

### Полная таблица `_CODE_MAP` (`commands.py`)

| Код (`st:<code>`) | Команда реестра | Требуемое право | Дополнительная проверка |
|---|---|---|---|
| `full` | `status_full` | `status_full` | — |
| `stats` | `stats` | `stats` | — |
| `downtime` | `downtime` | `downtime` | — |
| `downtime_page` | `downtime` | `downtime` | — |
| `nodes` | `nodes` | `nodes` | — |
| `nodecard` | `status` | `status` | — |
| `svc` | `nodes` | `nodes` | — |
| `wake` | `wake` | `wake` | `BotSpec.wake_guard` (для нод роя) |
| `sw_panel` | `swarm` | `nodes` | — |
| `sw_skills` | `swarm` | `nodes` | — |
| `sw_skill` | `swarm` | `nodes` | `subscription.allows_action(skill_id, "apps")` в `swarmpanel` |
| `sw_nodes` | `swarm` | `nodes` | — |
| `sw_node` | `status` | `status` | — |
| `sw_svcs` | `nodes` | `nodes` | — |
| `sw_svc` | `nodes` | `nodes` | — |
| `sw_update` | `swarm` | `nodes` | — |
| `g_*` (13 кодов) | `guests` | `invite` | перечислены в `Command("guests").callback_codes` |

Обратите внимание: `sw_node` и `nodecard` требуют право **`status`** (чтобы пользователь с правом просмотра статуса мог обновлять и открывать карточку ноды), тогда как остальные навигационные экраны панели (`sw_panel`, `sw_nodes`, `sw_svcs`, `sw_svc`, `sw_skills`, `sw_skill`, `sw_update`, `nodes`, `svc`) требуют право **`nodes`**.

## Панель роя, карточки и поведение перерисовки

### Редактирование на месте vs новое сообщение

Экраны оболочки делятся на две группы по способу отклика на callback-кнопку:

- **Редактируют текущее сообщение на месте (`redraw` / `edit_text`):**
  - все экраны панели роя `st:sw_*` (`swarmpanel.py`: `sw_panel`, `sw_nodes`, `sw_node`, `sw_svcs`, `sw_svc`, `sw_skills`, `sw_skill`, `sw_update`);
  - пагинация отключений `st:downtime_page:<offset>[:<node>]` (`handlers_status.py`);
  - все экраны гостей `st:g_*` (`handlers_invites.py`; при `g_kick` дополнительно шлётся короткое подтверждение новым сообщением);
  - действия `act:apps:*` и большинство `act:node:*` (`handlers_node.py`: после выполнения перерисовывается карточка службы, страница служб при `assign`/`unassign` или карточка ноды).
- **Отправляют новое сообщение (`message.answer`):**
  - `st:nodes`, `st:nodecard`, `st:svc`, `st:full`, `st:stats`, `st:downtime` (`handlers_status.py`);
  - `st:wake[:node]` (`handlers_wake.py`);
  - `act:monitor:*` (`handlers_node.py`), а также `act:node:check_update`, ошибки выполнения и уведомления о само-рестарте / само-останове.

### Экраны и модули отображения

- **Панель роя (`swarmpanel.py`, `swarmview.py`)**: `/swarm` и `/nodes` собирают отчёты нод через `collect_reports(node_link, own_state, with_monitor=True)` и кэшируют WoL-данные пиров в `StateWakeCache`. Сводка показывает число нод (всего / онлайн), выравнивание версий, число уникальных служб и беспараметрических умений `apps`, давность последнего нештатного сбоя. Пагинация: `NODES_PAGE_SIZE = 5` (отсортированы через `order_by_health`: сначала проблемные и пропавшие always-on, затем здоровые онлайн, затем штатно выключенные и спящие non-always-on), `SKILLS_PAGE_SIZE = 6`. Кнопка «Проверить обновления» (`sw_update` → `check_updates_summary`) вызывает `check_update` на локальной ноде и делит пиров на требующих `update`, требующих только `restart_node` (`update.restart_required`) и недоступных.
- **Карточки ноды и служб (`nodeview.py`)**: `build_node_card_view` параллельно (`asyncio.gather`) запрашивает состояние ноды, сводку монитора, `describe` монитора и действия ноды. Если у подписки есть право `nodes`, блок служб свёрнут в счётчик + кнопку `⚙️ Службы (N)` (`SERVICES_PAGE_SIZE = 6`); иначе выводится список служб со ссылками `/svc_*`. Карточка службы показывает статус, PID, время старта, число рестартов, последний код выхода и динамические кнопки действий выбора (`build_choice_keyboard`).
- **Монитор (`statusview.py`, `monitor_parse.py`, `render_status.py`, `render_alerts.py`)**: `statusview` адресует `Address(node=node_id, service="monitor")` через `node_link`. `render_status` поддерживает мультисокетные CPU (`cpu_socket_index`), GPU, диски (HDD/SSD/NVMe/eMMC с температурными порогами и объёмом), блок метрик хоста (`render_host_block`: `steal_pct`, `iowait_pct`, `load_per_core`, `mem_available_pct`, `swap_used_pct`, `disk_used_pct`, `conntrack_pct` + любые алертящие метрики), статистику сканера и историю `downtime` (`DOWNTIME_PAGE_SIZE = 10`).

## Действия служб, само-рестарт, лимиты и WoL

### Само-рестарт и само-останов (`handlers_node.py`, `actions.py`)

`handlers_node._is_self_shutdown` распознаёт действия на локальной ноде (`node_id is None`), которые завершают процесс самого бота: `restart_node` либо `stop`/`restart` службы `telegram-bot`.

1. **Защита от цикла перезапуска (`SELF_RESTART_CB_KEY = "self_restart_cb"`)**: Telegram может повторно доставить не подтверждённый до убийства процесса callback после перезапуска бота. Перед выполнением `_handle_self_shutdown` сравнивает `callback.id` со значением в `AppState` и при совпадении игнорирует повтор; иначе записывает `callback.id` в `AppState`.
2. Затем бот отвечает на callback и отправляет пользователю подтверждение (`🔄 Перезапускаюсь...` или `⏹ Останавливаюсь...`) **до** отправки команды `node_link.command(...)`, подавляя ошибки обрыва соединения. Если `restart_node` вернул `deferred`, пользователю отправляется `restart_deferred_text` с таймаутом ожидания.

Для обычных действий `actions.render_result` проверяет булевы флаги ответа: если все булевы значения `False`, выводится `ALREADY_QUEUED_TEXT` (`⏳ Уже в очереди — дождитесь результата.`), иначе `✅ Принято: <title>`.

### Лимитер `/scan_now` (`scanlimit.py`)

Ручной запуск скана `monitor:scan_now` ограничен в `handlers_status._scan_now` через `scanlimit.decide`:

- минимальный интервал между запусками — `MIN_INTERVAL = 60` с;
- не более `MAX_PER_DAY = 5` запусков в скользящем окне `WINDOW = 1` сутки.

Временные метки хранятся в `AppState` под ключом `action_ticks:monitor:scan_now` (JSON-список ISO-штампов). Если монитор ответил `ALREADY_QUEUED_TEXT`, новый тик не записывается.

### Wake-on-LAN и кэш (`handlers_wake.py`, `wakestate.py`)

- `/wake` и `st:wake` (без аргумента) используют статическую секцию `[wake]` (`wol.ping_host` → `wol.send_magic_packet` → `wol.wait_host_up`).
- `st:wake:<node>` вызывает `sa_home_node.wake.ready.wake_swarm_node_core` с кэшем `StateWakeCache(app_state)` (ключи `<WAKE_KEY_PREFIX><node>` в `AppState`, наполняемые из `state["wake"]` при опросах роя) и опциональным вето плагинов `BotSpec.wake_guard`.
