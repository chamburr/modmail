from __future__ import annotations

from typing import Any

from conftest import DM_CH, GENERAL_CH, GUILD_ID, MOD_ID, TICKET_CH, USER_ID, custom_ids


async def open_help(h: Any) -> int:
    h.setup_guild()
    await h.guild_message("=help")
    message_id = h.last_message_id(GENERAL_CH)
    h.http.calls.clear()
    return message_id


async def test_paginator_navigation(h: Any) -> None:
    message_id = await open_help(h)

    async def press(action: str) -> str:
        h.http.calls.clear()
        data = await h.component(f"paginator:{action}", message_id)
        assert len(h.http.calls) == 1
        response = h.callbacks(data)[0].body
        assert response["type"] == 7
        return response["data"]["embeds"][0]["title"]

    assert await press("next") == "Configuration"
    assert await press("next") == "Core"
    assert h.menu(GENERAL_CH, message_id)["data"]["page"] == 2
    assert await press("prev") == "Configuration"
    assert await press("last") == "Snippet"
    assert await press("next") == "Snippet"
    assert await press("first") == "ModMail Help Menu"
    assert await press("prev") == "ModMail Help Menu"


async def test_paginator_page_keeps_embed_details(h: Any) -> None:
    message_id = await open_help(h)
    data = await h.component("paginator:next", message_id)

    response = h.callbacks(data)[0].body["data"]
    page = response["embeds"][0]
    assert page["footer"]["text"] == "Use the buttons to flip pages. (Page 2/8)"
    assert page["author"]["name"] == "ModMail Help Menu"
    assert page["fields"][0]["name"] == "setup"
    assert page["color"] == 0x1E90FF

    buttons = response["components"][0]["components"]
    assert buttons[2]["label"] == "Page 2/8"
    assert [x.get("disabled", False) for x in buttons] == [False, False, True, False, False]


async def test_paginator_last_page_disables_forward_buttons(h: Any) -> None:
    message_id = await open_help(h)
    data = await h.component("paginator:last", message_id)

    buttons = h.callbacks(data)[0].body["data"]["components"][0]["components"]
    assert [x.get("disabled", False) for x in buttons] == [False, False, True, True, True]


async def test_paginator_belongs_to_the_invoker(h: Any) -> None:
    message_id = await open_help(h)
    data = await h.component("paginator:next", message_id, user=MOD_ID)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert response["data"]["flags"] == 64
    assert "person who opened it" in response["data"]["embeds"][0]["description"]
    assert h.menu(GENERAL_CH, message_id)["data"]["page"] == 0


async def test_paginator_in_dm(h: Any) -> None:
    await h.dm_message("=help")
    message_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    data = await h.component("paginator:next", message_id, DM_CH, user=USER_ID, guild=None)
    assert h.callbacks(data)[0].body["data"]["embeds"][0]["title"] == "Configuration"


async def test_expired_paginator(h: Any) -> None:
    h.setup_guild()
    data = await h.component("paginator:next", 12345)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert response["data"]["embeds"][0]["description"] == "This menu has expired."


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
    assert custom_ids(h.http.sent(TICKET_CH)[-1]) == [
        "aireply:send",
        "aireply:anon",
        "aireply:edit",
        "aireply:regenerate",
        "aireply:discard",
    ]
    assert h.http.reactions(TICKET_CH) == []

    menu = h.menu(TICKET_CH, message_id)
    assert menu["kind"] == "aireply"
    assert menu["data"] == {
        "anon": False,
        "prefix": "=",
        "author": MOD_ID,
        "guild": GUILD_ID,
        "instructions": "be nice",
    }


async def test_aireply_send(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    await h.component("aireply:send", message_id, TICKET_CH, user=MOD_ID)

    dm = h.http.sent(DM_CH)[0].embed
    assert dm["title"] == "Message Received"
    assert dm["description"] == "Have you tried turning it off and on again?"
    assert dm["author"]["name"] == "moderator"
    assert h.http.sent(TICKET_CH)[0].embed["title"] == "Message Sent"
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}/messages/{message_id}$")
    assert h.menu(TICKET_CH, message_id) is None


async def test_aireply_send_anonymously(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    await h.component("aireply:anon", message_id, TICKET_CH, user=MOD_ID)

    assert "author" not in h.http.sent(DM_CH)[0].embed
    assert h.http.sent(TICKET_CH)[0].embed["author"]["name"] == "moderator (Anonymous)"


async def test_aireply_discard(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    await h.component("aireply:discard", message_id, TICKET_CH, user=MOD_ID)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}/messages/{message_id}$")
    assert not h.http.sent(DM_CH)
    assert h.menu(TICKET_CH, message_id) is None


async def test_aireply_edit(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    data = await h.component("aireply:edit", message_id, TICKET_CH, user=MOD_ID)

    modal = h.callbacks(data)[0].body
    assert modal["type"] == 9
    assert modal["data"]["custom_id"] == "aireply:edit"
    text = modal["data"]["components"][0]["components"][0]
    assert text["value"] == "Have you tried turning it off and on again?"
    assert text["style"] == 2

    data = await h.modal_submit(
        "aireply:edit", {"content": "Line one\nLine two"}, message_id, TICKET_CH, user=MOD_ID
    )
    response = h.callbacks(data)[0].body
    assert response["type"] == 7
    assert response["data"]["embeds"][0]["description"] == "Line one\nLine two"
    assert h.menu(TICKET_CH, message_id)["kind"] == "aireply"


async def test_aireply_regenerate(h: Any) -> None:
    message_id = await open_ai_reply(h)
    h.http.calls.clear()
    data = await h.component("aireply:regenerate", message_id, TICKET_CH, user=MOD_ID)

    assert h.callbacks(data)[0].body == {"type": 6}
    assert len(h.prompts) == 2
    assert "be nice" in h.prompts[1]
    assert h.http.edits(TICKET_CH)[0].embed["title"] == "AI Reply"
    assert h.menu(TICKET_CH, message_id)["kind"] == "aireply"


async def test_aireply_failure(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.bot.ai = FakeAI()

    async def ai_generate(prompt: str) -> str:
        raise RuntimeError("model down")

    h.bot.ai_generate = ai_generate
    await h.guild_message("=aireply", author=MOD_ID, channel=TICKET_CH)
    assert h.find_embed(contains="Failed to generate a response.")


async def test_expired_menu_can_be_stripped_of_components(h: Any) -> None:
    from utils import tools

    message_id = await open_help(h)
    channel = tools.create_fake_channel(h.bot, GENERAL_CH)
    message = tools.create_fake_message(h.bot, channel, message_id)
    await message.edit(components=[])

    edit = h.http.edits(GENERAL_CH)[0]
    assert edit.body["components"] == []
    assert "embeds" not in edit.body
    assert h.http.messages[(GENERAL_CH, message_id)]["embeds"][0]["title"] == "ModMail Help Menu"
