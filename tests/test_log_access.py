from __future__ import annotations

from typing import Any

import pytest

from conftest import GUILD_ID, LOG_CH, MOD_ID, MOD_ROLE, OWNER_ID, PING_ROLE, STRANGER_ID, USER_ID

from utils import tools


@pytest.mark.parametrize(
    ("user", "allowed"),
    [
        (OWNER_ID, True),
        (MOD_ID, True),
        (USER_ID, False),
        (STRANGER_ID, False),
        (None, False),
    ],
)
async def test_can_view_logs(h: Any, user: int | None, allowed: bool) -> None:
    h.setup_guild()
    assert await tools.can_view_logs(h.bot, LOG_CH, user) is allowed


async def test_can_view_logs_follows_access_roles(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, accessrole=[PING_ROLE])
    assert await tools.can_view_logs(h.bot, LOG_CH, MOD_ID) is False
    assert await tools.can_view_logs(h.bot, LOG_CH, OWNER_ID) is True

    h.db.set_data(GUILD_ID, accessrole=[])
    assert await tools.can_view_logs(h.bot, LOG_CH, MOD_ID) is False

    h.db.set_data(GUILD_ID, accessrole=[MOD_ROLE])
    assert await tools.can_view_logs(h.bot, LOG_CH, MOD_ID) is True


async def test_can_view_logs_unknown_channel(h: Any) -> None:
    h.setup_guild()
    assert await tools.can_view_logs(h.bot, 1, OWNER_ID) is False


async def test_can_view_logs_public(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, publiclogs=True)
    assert await tools.can_view_logs(h.bot, LOG_CH, None) is True
    assert await tools.can_view_logs(h.bot, LOG_CH, USER_ID) is True
