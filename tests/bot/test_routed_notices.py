from __future__ import annotations

from unittest.mock import AsyncMock, Mock

import pytest

from sa_home_telegram.book import SubscriptionBook
from sa_home_telegram.broadcast import notify_admins
from sa_home_telegram.egressmanager import EVENT_TELEGRAM_ROUTE_CHANGED, SwitchNotices
from sa_home_telegram.subs import WILDCARD, Subscription

OWNER_CHAT = 1
GROUP_CHAT = -2


def book_of(*, excepted: set[str], group_events: set[str]) -> SubscriptionBook:
    return SubscriptionBook(
        [
            Subscription(
                name="owner",
                chat_id=OWNER_CHAT,
                event_types=frozenset({WILDCARD}),
                except_event_types=frozenset(excepted),
                allowed_commands=frozenset({WILDCARD}),
            ),
            Subscription(name="group", chat_id=GROUP_CHAT, event_types=frozenset(group_events)),
        ]
    )


@pytest.mark.parametrize(
    ("excepted", "group_events", "recipients"),
    [
        (set(), set(), [OWNER_CHAT]),
        (set(), {"warp_down"}, [OWNER_CHAT, GROUP_CHAT]),
        ({"warp_down"}, {"warp_down"}, [GROUP_CHAT]),
        ({"warp_down"}, {"warp_recovered"}, []),
    ],
)
async def test_admin_notice_follows_subscriptions(excepted, group_events, recipients):
    notifier = Mock(send_direct=AsyncMock())
    book = book_of(excepted=excepted, group_events=group_events)
    await notify_admins(book, notifier, "текст", event_type="warp_down")
    assert [call.args[0] for call in notifier.send_direct.await_args_list] == recipients


async def test_telegram_route_change_can_be_moved_to_a_group():
    notifier = Mock(send_direct=AsyncMock())
    route_events = {EVENT_TELEGRAM_ROUTE_CHANGED}
    notices = SwitchNotices(book_of(excepted=route_events, group_events=route_events), notifier, Mock())
    await notices.on_switched("direct", "socks5://proxy:1080", "нет связи", [])
    assert [call.args[0] for call in notifier.send_direct.await_args_list] == [GROUP_CHAT]
