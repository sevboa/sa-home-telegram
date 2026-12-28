# Оболочка Telegram-бота (`sa_home_telegram`)

`sa-home-telegram` реализует внешний плагин `bot` (`sa_home_telegram.plugin:PLUGIN`, точка входа `sa_home_node.plugins`) для ядра [`sa-home-node`](https://github.com/sevboa/sa-home-node). Плагин регистрирует процессную синглтон-службу `telegram-bot` (экземплярную, с сателлитом `.guests`), которая обеспечивает Telegram-интерфейс роя: long polling, барьеры доступа, управление гостями и приглашениями, панель роя и нод, доставку уведомлений с очередью и адаптивный маршрут до Telegram Bot API.

Оболочка не содержит предметной логики прикладных сервисов: сторонние команды, экраны, права гостей и реакции на события подключаются из других плагинов через `Plugin.bot` (`BotSpec`).

## Связь с ядром `sa-home-node`

Служба `telegram-bot` запускается супервизором ядра отдельным процессом и взаимодействует с нодой и роем по протоколу через три `ServiceLink` (`node`, `monitor`, `apps`). Описание смежных механизмов ядра вынесено в документацию `sa-home-node`:

- [Плагины и `ServiceContext`](https://github.com/sevboa/sa-home-node/blob/main/docs/plugins.md) — точки входа, ленивые поля (`Plugin.bot`), `PLUGINS_SEEING_ALL_PLUGINS`, `ServiceFenced`.
- [Службы, аренда синглтонов и пакеты экземпляров](https://github.com/sevboa/sa-home-node/blob/main/docs/services.md) — `instances/`, сателлиты (`.guests`) и их репликация по рою.
- [Протокол роя v0](https://github.com/sevboa/sa-home-node/blob/main/docs/protocol.md) — `ServiceLink`, адресация `Address`, `describe`/`get_state`/`command`, подписка на события.
- [Рой и маршрутизация между нодами](https://github.com/sevboa/sa-home-node/blob/main/docs/swarm.md) — линки соседей и удалённые запросы через службу `node`.
- [Монитор](https://github.com/sevboa/sa-home-node/blob/main/docs/monitor.md) — датчики, SMART, метрики хоста и события перегрева/деградации.
- [Миграция стенда](https://github.com/sevboa/sa-home-node/blob/main/docs/migrate.md) — обнуление `stand_secrets` при переносе конфигурации.

## Разделы документации

Подробная спецификация подсистем оболочки разбита на тематические страницы (полное оглавление и карта модулей — в [README.md](README.md)):

| Подсистема | Документ | Ключевые модули |
|---|---|---|
| Архитектура, запуск, БД и роутеры | [architecture.md](architecture.md) | `plugin.py`, `run.py`, `setup.py`, `db.py`, `schema.sql`, `lifecycle.py`, `linkwatch.py` |
| Барьеры, права, инвайты и гости | [authorization.md](authorization.md) | `middlewares.py`, `subs.py`, `book.py`, `rights.py`, `gate.py`, `guestfile.py`, `handlers_invites.py` |
| Команды, меню, `callback_data` и панель роя | [ui.md](ui.md) | `commands.py`, `menu.py`, `nodelinks.py`, `swarmpanel.py`, `nodeview.py`, `statusview.py`, `handlers_node.py` |
| Доставка, `outbox`, тревоги и события роя | [delivery.md](delivery.md) | `send.py`, `notifier.py`, `attach.py`, `store_outbox.py`, `outboxflush.py`, `alerts.py`, `nodeevents.py` |
| Адаптивный маршрут до Telegram | [egress.md](egress.md) | `egress.py`, `egressmanager.py` |
| Расширение бота из других плагинов | [plugins.md](plugins.md) | `spec.py`, `context.py`, `ui.py`, `typing.py` |
| Конфигурация и пакеты экземпляра | [config.md](config.md) | `config.py`, `plugin.py` |
