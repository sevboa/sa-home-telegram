# Расширение бота из других плагинов (`Plugin.bot`)

Любой плагин [`sa-home-node`](https://github.com/sevboa/sa-home-node) может расширять Telegram-бота, задав поле `Plugin.bot` (`sa_home_telegram.spec.BotSpec`). Процесс `telegram-bot` получает все загруженные на ноде плагины благодаря `PLUGINS_SEEING_ALL_PLUGINS = frozenset({"bot"})` в ядре ([plugins.md](https://github.com/sevboa/sa-home-node/blob/main/docs/plugins.md)).

> **Рекомендация:** всегда объявляйте `Plugin.bot` **ленивой строкой** `"my_pkg.bot:BOT_SPEC"`, а не прямым объектом в `plugin.py`. Тогда модуль `my_pkg.bot` (и зависимость `aiogram`) импортируется ядром только при обращении к полю `plugin.bot` внутри процесса `telegram-bot` — сам демон `sa-home-node` и другие службы никогда не потянут `aiogram`.

```python
from sa_home_node.plugins import Plugin

PLUGIN = Plugin(
    name="my_plugin",
    bot="my_pkg.bot:BOT_SPEC",
)
```

## Спецификация `BotSpec` (`sa_home_telegram/spec.py`)

`BotSpec` — замороженный dataclass из 15 необязательных полей:

| № | Поле | Тип | Назначение и контракт |
|---|---|---|---|
| 1 | `commands` | `tuple[Command, ...]` | Команды в `Registry` (одноимённая команда перекрывает встроенную). |
| 2 | `routers` | `tuple[RouterSpec, ...]` | `RouterSpec(order: int, build: Callable[[BotContext], Router])`; зоны `order` см. ниже. |
| 3 | `middlewares` | `tuple[tuple[str, Callable[[BotContext], BaseMiddleware]], ...]` | Пары `(имя_события_dp, фабрика)`, например `("message", fn)`; вешаются **после** `SilenceGate` и авторизации оболочки. |
| 4 | `guest_rights` | `tuple[RightGroup, ...]` | Группы прав (`GuestRight`) для `RightsCatalog` и экрана `/guests`. |
| 5 | `event_routes` | `tuple[EventRoute, ...]` | `EventRoute(names: frozenset[str], handle: Callable[[BotContext, Envelope], Awaitable[None]])` для событий от `node_link`, неизвестных оболочке. |
| 6 | `schema` | `tuple[str, ...]` | SQL-скрипты (`CREATE TABLE IF NOT EXISTS ...`), применяемые к БД бота при `open_bot_db` в одной транзакции с базовой схемой. |
| 7 | `callback_guards` | `tuple[Callable[[Subscription, str, str], bool], ...]` | Дополнительные разрешающие предикаты `(sub, service, action_id) -> bool` для кнопок `act:`; любая `True` пропускает. |
| 8 | `help_lines` | `tuple[str, ...]` | Строки справки: добавляются в вывод `/start` (`build_help`, встроенного `/help` нет) и доступны в `BotContext.help_lines` / `workflow_data["help_lines"]`. |
| 9 | `subscription_tags` | `Callable[[BotConfig], Mapping[int, frozenset[str]]] \| None` | Вычисляет теги подписок (`Subscription.tags`) из `BotConfig`; теги всех плагинов объединяются по `chat_id`. |
| 10 | `egress_candidates` | `Callable[[BotContext], Callable[[], Awaitable[list[dict]]]] \| None` | Фабрика асинхронного источника прокси-кандидатов для `EgressManager`; формат словаря — см. [egress.md](egress.md). |
| 11 | `on_admitted` | `Callable[[Message, Admission], Awaitable[None]] \| None` | Хук после погашения инвайта новым гостем. **Важно:** если `on_admitted` задан хотя бы у одного плагина, хуки вызываются цепочкой, а стандартный `WELCOME_TEXT` оболочки **подавляется** — приветствие должен отправить сам хук. |
| 12 | `on_start` | `Callable[[BotContext], Awaitable[None]] \| None` | Асинхронный хук инициализации плагина после `set_bot_commands` и до старта polling. |
| 13 | `on_stop` | `Callable[[BotContext], Awaitable[None]] \| None` | Асинхронный хук очистки после отмены polling и до остановки `EgressManager`, `OutboxFlusher` и линков. |
| 14 | `wake_guard` | `Callable[[str], Awaitable[str \| None]] \| None` | Вето на пробуждение ноды по `node_id`: первый вернувший непустую строку (не `None`) отклоняет WoL и отдаёт этот текст пользователю. |
| 15 | `guest_usage` | `Callable[[int], Awaitable[str]] \| None` | Асинхронная сводка использования гостя по `chat_id` для экрана `/guests`; непустые ответы плагинов склеиваются через `\n\n`, исключения логируются и пропускаются. |

## `BotContext` и инъекции `dp.workflow_data` (`context.py`, `setup.py`)

`BotContext` передаётся в `RouterSpec.build(ctx)`, фабрики `middlewares`, `egress_candidates(ctx)`, `EventRoute.handle(ctx, env)`, `on_start(ctx)` и `on_stop(ctx)`. В обработчики `aiogram` через механизм DI попадают ключи `dp.workflow_data` и ключи, добавленные middleware на конкретный апдейт.

### Все 21 поле `BotContext`

| № | Поле `BotContext` | Тип | Есть в `dp.workflow_data`? |
|---|---|---|---|
| 1 | `config` | `BotConfig` | Да, под именем **`bot_config`** (дополнительно вынесены `wake_config` и `about_name`) |
| 2 | `bot` | `Bot` | Да (`bot`) |
| 3 | `bot_username` | `str` | Да (`bot_username`) |
| 4 | `book` | `SubscriptionBook` | Да (`book`) |
| 5 | `notifier` | `Notifier` | Да (`notifier`) |
| 6 | `events` | `EventStore` | **Нет — только в `BotContext`** |
| 7 | `app_state` | `AppState` | Да (`app_state`) |
| 8 | `db` | `Database` | **Нет — только в `BotContext`** |
| 9 | `node_link` | `ServiceLink` | Да (`node_link`) |
| 10 | `monitor_link` | `ServiceLink` | Да (`monitor_link`) |
| 11 | `apps_link` | `ServiceLink` | Да (`apps_link`) |
| 12 | `registry` | `Registry` | Да (`registry`) |
| 13 | `catalog` | `RightsCatalog` | Да (`catalog`) |
| 14 | `guest_store` | `GuestStore` | Да (`guest_store`) |
| 15 | `gate` | `Gatekeeper` | Да (`gate`) |
| 16 | `help_lines` | `tuple[str, ...]` | Да (`help_lines`) |
| 17 | `guest_usage` | `GuestUsage` | Да (`guest_usage`) |
| 18 | `on_admitted` | `OnAdmitted \| None` | Да (`on_admitted`) |
| 19 | `wake_guard` | `WakeGuard \| None` | Да (`wake_guard`) |
| 20 | `content` | `ContentStore \| None` | **Нет — только в `BotContext`** |
| 21 | `sections` | `Mapping[str, BaseModel]` | **Нет — только в `BotContext`** |

### Полный список ключей, доступных хендлерам `aiogram`

- **Из `dp.workflow_data` (19 ключей):** `bot`, `bot_config`, `wake_config`, `about_name`, `bot_username`, `book`, `notifier`, `gate`, `guest_store`, `catalog`, `registry`, `guest_usage`, `on_admitted`, `wake_guard`, `help_lines`, `node_link`, `monitor_link`, `apps_link`, `app_state`.
- **Из middleware на апдейт:** `subscription: Subscription | None` (`AuthorizationMiddleware` / `CallbackAuthorizationMiddleware`), `admission: Admission` (`SilenceGate`, только для сообщения, погасившего инвайт).

Если хендлеру плагина нужны `db`, `events`, `content` или `sections` (секции `Plugin.sections` всех плагинов ноды), их следует захватывать замыканием в `RouterSpec.build(ctx)`.

## Зоны порядка роутеров (`RouterSpec.order`)

`setup.build_dispatcher` делит плагинные роутеры на три зоны (`EARLY_BELOW = 100`, `LATE_FROM = 900`), сортируя внутри каждой зоны по возрастанию `order`:

| Зона | Позиция относительно оболочки | Когда использовать |
|---|---|---|
| `order < 100` | После `handlers_invites`, **до** `handlers_wake` и `swarmpanel` | Ранний перехват сообщений/состояний FSM или приоритетные команды до оболочки. |
| `100 <= order < 900` | После `swarmpanel`, **до** `handlers_status`, `nodelinks`, `handlers_node`, `handlers_basic` | Основная зона прикладных команд и callback-экранов (например `order=500`). |
| `order >= 900` | После `handlers_basic` | Обработка свободного текста без ведущего `/` (сообщения с `/` к этому моменту уже поглощены `handlers_basic.cmd_skill`). |

## Самодостаточный пример плагина

Пример согласован с тестовой заглушкой `tests/bot/stub_plugin.py`:

```python
from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command as CommandFilter
from aiogram.types import Message
from sa_home_node.plugins import Plugin
from sa_home_node.proto.wire import Envelope

from sa_home_telegram.broadcast import broadcast
from sa_home_telegram.commands import Command
from sa_home_telegram.context import BotContext
from sa_home_telegram.gate import Admission
from sa_home_telegram.rights import GuestRight, RightGroup
from sa_home_telegram.spec import BotSpec, EventRoute, RouterSpec

HELLO_RIGHT = "hello@stub"
PING_EVENT = "stub_ping"


def _build_router(ctx: BotContext) -> Router:
    router = Router(name="stub")

    @router.message(CommandFilter("hello"))
    async def hello(message: Message) -> None:
        await message.answer("Привет из заглушки")

    return router


async def _relay_ping(ctx: BotContext, env: Envelope) -> None:
    text = f"stub: {env.payload['data']['text']}"
    await broadcast(ctx.book.accepting(PING_EVENT), ctx.notifier, text)


async def _on_admitted(message: Message, admission: Admission) -> None:
    await message.answer("Добро пожаловать в заглушку")


BOT_SPEC = BotSpec(
    commands=(Command(name="hello", description="приветствие", universal=False, right=HELLO_RIGHT),),
    routers=(RouterSpec(order=500, build=_build_router),),
    guest_rights=(RightGroup("stub", "Заглушка", (GuestRight(HELLO_RIGHT, "Приветствие"),)),),
    event_routes=(EventRoute(frozenset({PING_EVENT}), _relay_ping),),
    on_admitted=_on_admitted,
)

# В модуле точки входа плагина используйте ленивую строку:
# PLUGIN = Plugin(name="stub", bot="my_pkg.stub_bot:BOT_SPEC")
```

## Повторно используемые хелперы для плагинов

### `sa_home_telegram/ui.py`

- **Кодирование `callback_data`**: `pack(prefix, *parts)` (собирает через `:`), `unpack(data, prefix, parts)` (возвращает ровно `parts` аргументов или `None`), `unpack_id_and_button(data, prefix)` (`[int_id, rest]`), `int_or(raw, default)`, `part(parts, index)`.
- **Клавиатуры и пагинация**: `button(text, data)`, `markup(*rows)`, `single_button(text, data)`, `back_row(data, text="⬅️ Назад")`, `refresh_row(data)`, `clamp_offset(offset, size, total)`, `nav_row(offset, size, total, callback)` (кнопки `⬅️` / `➡️`).
- **Перерисовка сообщения на месте**:
  - `await redraw(callback, text, markup, **kwargs)` — вызывает `callback.message.edit_text(...)`, безопасно подавляя `TelegramBadRequest` (например, `message is not modified`);
  - `await redraw_rich(callback, rich: InputRichMessage, markup, **kwargs)` — то же для `aiogram.types.InputRichMessage` (`edit_text(rich_message=rich, ...)`).

### `sa_home_telegram/typing.py`

- `TypingIndicator(bot, chat_id, message_thread_id=None)` — периодически отправляет `send_chat_action(action="typing")` каждые `TYPING_KEEPALIVE_INTERVAL_S = 4.0` с (не более `TYPING_MAX_TICKS = 450` циклов, ~30 мин), логируя `TelegramAPIError` без падения задачи.
- Контекстный менеджер `async with typing_action(bot, chat_id, thread=None): ...` — автоматически запускает индикатор на входе и отменяет задачу на выходе.
