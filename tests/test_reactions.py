from __future__ import annotations

from typing import Any
from urllib.parse import unquote

from conftest import (
    BOT_ID,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    MOD_ID,
    OWNER_ID,
    TICKET_CH,
    USER_ID,
    http_error,
)


async def open_help(h: Any) -> int:
    h.setup_guild()
    await h.guild_message("=help")
    message_id = h.last_message_id(GENERAL_CH)
    h.http.calls.clear()
    return message_id


async def test_paginator_navigation(h: Any) -> None:
    message_id = await open_help(h)

    async def press(emoji: str) -> str:
        h.http.calls.clear()
        await h.react(emoji, message_id, GENERAL_CH, user=OWNER_ID, guild=GUILD_ID)
        edits = h.http.edits(GENERAL_CH)
        assert len(edits) == 1
        removed = h.http.find("DELETE", rf"/reactions/.+/{OWNER_ID}$")
        assert len(removed) == 1
        assert unquote(removed[0].path.split("/reactions/")[1].split("/")[0]) == emoji
        return edits[0].embed["title"]

    assert await press("▶️") == "Configuration"
    assert await press("▶️") == "Core"
    assert h.menu(GENERAL_CH, message_id)["data"]["page"] == 2
    assert await press("◀️") == "Configuration"
    assert await press("⏭️") == "Snippet"
    assert await press("▶️") == "Snippet"
    assert await press("⏮️") == "ModMail Help Menu"
    assert await press("◀️") == "ModMail Help Menu"


async def test_paginator_page_keeps_embed_details(h: Any) -> None:
    message_id = await open_help(h)
    await h.react("▶️", message_id, GENERAL_CH, user=OWNER_ID, guild=GUILD_ID)

    page = h.http.edits(GENERAL_CH)[0].embed
    assert page["footer"]["text"] == "Use the reactions to flip pages. (Page 2/8)"
    assert page["author"]["name"] == "ModMail Help Menu"
    assert page["fields"][0]["name"] == "setup"
    assert page["color"] == 0x1E90FF


async def test_paginator_stop(h: Any) -> None:
    message_id = await open_help(h)
    await h.react("⏹️", message_id, GENERAL_CH, user=OWNER_ID, guild=GUILD_ID)

    assert h.http.find("DELETE", rf"^/channels/{GENERAL_CH}/messages/{message_id}/reactions$")
    assert h.menu(GENERAL_CH, message_id) is None
    assert h.redis.members("reaction_menu_keys") == set()
    assert not h.http.edits()


async def test_paginator_stop_without_manage_messages(h: Any) -> None:
    message_id = await open_help(h)
    h.http.fail("DELETE", r"/reactions$", http_error(403, "Missing Permissions", 50013))
    await h.react("⏹️", message_id, GENERAL_CH, user=OWNER_ID, guild=GUILD_ID)

    assert len(h.http.find("DELETE", rf"/reactions/.+/(@me|{BOT_ID})$")) == 5
    assert h.menu(GENERAL_CH, message_id) is None


async def test_paginator_in_dm(h: Any) -> None:
    await h.dm_message("=help")
    message_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    await h.react("▶️", message_id, DM_CH)
    assert h.http.edits(DM_CH)[0].embed["title"] == "Configuration"


async def test_paginator_ignores_unrelated_reactions(h: Any) -> None:
    message_id = await open_help(h)
    await h.react("👍", message_id, GENERAL_CH, user=OWNER_ID, guild=GUILD_ID)
    await h.react("▶️", 12345, GENERAL_CH, user=OWNER_ID, guild=GUILD_ID)
    assert h.http.calls == []


class FakeAI:
    pass


async def open_ai_reply(h: Any, text: str = "Have you tried turning it off and on again?") -> int:
    h.setup_guild()
    h.add_ticket()
    h.bot.ai = FakeAI()
    prompts = []

    async def ai_generate(prompt: str) -> str:
        prompts.append(prompt)
        return text

    h.bot.ai_generate = ai_generate
    h.prompts = prompts
    h.http.history[TICKET_CH] = [h.message_payload("it is broken", USER_ID, TICKET_CH)]
    await h.guild_message("=aireply be nice", author=MOD_ID, channel=TICKET_CH)
    return h.last_message_id(TICKET_CH)


async def test_aireply_disabled(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=aireply", author=MOD_ID, channel=TICKET_CH)
    assert h.find_embed(contains="AI features are disabled.")


async def test_aireply_prompt(h: Any) -> None:
    message_id = await open_ai_reply(h)

    assert "be nice" in h.prompts[0]
    assert "alice (Comment): it is broken" in h.prompts[0]

    embed = h.find_embed(title="AI Reply", channel=TICKET_CH)
    assert embed["description"] == "Have you tried turning it off and on again?"
    assert h.http.reactions(TICKET_CH) == ["✅", "❌"]

    menu = h.menu(TICKET_CH, message_id)
    assert menu["kind"] == "aireply"
    assert menu["data"] == {"anon": False, "prefix": "=", "author": MOD_ID, "guild": GUILD_ID}


async def test_aireply_accept(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    await h.react("✅", message_id, TICKET_CH, user=MOD_ID, guild=GUILD_ID)

    dm = h.http.sent(DM_CH)[0].embed
    assert dm["title"] == "Message Received"
    assert dm["description"] == "Have you tried turning it off and on again?"
    assert dm["author"]["name"] == "moderator"
    assert h.http.sent(TICKET_CH)[0].embed["title"] == "Message Sent"
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}/messages/{message_id}$")
    assert h.menu(TICKET_CH, message_id) is None


async def test_aireply_reject(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    await h.react("❌", message_id, TICKET_CH, user=MOD_ID, guild=GUILD_ID)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}/messages/{message_id}$")
    assert not h.http.sent(DM_CH)
    assert h.menu(TICKET_CH, message_id) is None


async def test_aireply_failure(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.bot.ai = FakeAI()

    async def ai_generate(prompt: str) -> str:
        raise RuntimeError("model down")

    h.bot.ai_generate = ai_generate
    await h.guild_message("=aireply", author=MOD_ID, channel=TICKET_CH)
    assert h.find_embed(contains="Failed to generate a response.")
