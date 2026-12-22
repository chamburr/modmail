from __future__ import annotations

from typing import Any

from conftest import (
    BOT_ID,
    BOT_ROLE,
    DM_CH,
    GUILD_ID,
    MOD_ID,
    TICKET_CH,
    USER_ID,
    field,
    http_error,
)

ORIGINAL = rf"^/webhooks/{BOT_ID}/interaction-token/messages/@original$"
FOLLOW_UP = rf"^/webhooks/{BOT_ID}/interaction-token$"


def response_embeds(h: Any) -> list[dict[str, Any]]:
    return [x.embed for x in h.http.find(None, rf"^/webhooks/{BOT_ID}/") if x.embed]


async def test_simple_command(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("invite")

    ack = h.http.find("POST", rf"^/interactions/{data['id']}/interaction-token/callback$")
    assert len(ack) == 1
    assert ack[0].body == {"type": 5}
    assert h.http.calls[0] is ack[0]

    responses = h.http.find("PATCH", ORIGINAL)
    assert len(responses) == 1
    assert responses[0].embed["title"] == "Invite Link"
    assert not h.http.sent()
    assert not h.http.find("POST", FOLLOW_UP)


async def test_options_become_arguments(h: Any) -> None:
    h.setup_guild()
    await h.interaction("help", {"command": "reply"})

    embed = h.http.find("PATCH", ORIGINAL)[0].embed
    assert embed["title"] == "reply"
    assert field(embed, "Usage") == "```=reply <message>```"


async def test_command_that_edits_its_response(h: Any) -> None:
    h.setup_guild()
    await h.interaction("ping")

    assert h.http.find("PATCH", ORIGINAL)[0].embed["description"] == "Checking latency..."
    edits = h.http.find("PATCH", rf"^/webhooks/{BOT_ID}/interaction-token/messages/\d+$")
    assert len(edits) == 1
    assert edits[0].embed["title"] == "Pong!"
    assert not h.http.edits()


async def test_second_message_is_a_follow_up(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.interaction("setup")

    assert h.http.find("PATCH", ORIGINAL)[0].embed["description"] == "Setting up..."
    follow_ups = h.http.find("POST", FOLLOW_UP)
    assert len(follow_ups) == 1
    assert follow_ups[0].embed["title"] == "Setup"
    assert h.db.data[GUILD_ID]["category"] is not None


async def test_paginated_command(h: Any) -> None:
    h.setup_guild()
    await h.interaction("help")

    assert h.http.find("PATCH", ORIGINAL)[0].embed["title"] == "ModMail Help Menu"
    assert len(h.http.find("PUT", "/reactions/")) == 5


async def test_command_without_visible_reply_is_acknowledged(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("reply", {"message": "hello"}, user=MOD_ID, channel=TICKET_CH)

    assert h.http.sent(DM_CH)[0].embed["description"] == "hello"
    responses = h.http.find("PATCH", ORIGINAL)
    assert len(responses) == 1
    assert responses[0].content == "The command was executed."


async def test_error_is_reported_in_the_response(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.interaction("viewconfig")

    responses = h.http.find("PATCH", ORIGINAL)
    assert len(responses) == 1
    assert "has not been set up yet" in responses[0].embed["description"]


async def test_missing_argument(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("reply", user=MOD_ID, channel=TICKET_CH)
    assert [x["title"] for x in response_embeds(h)] == ["Invalid Arguments"]
    assert not h.http.sent()


async def test_failed_command_does_not_claim_success(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("reply", user=MOD_ID, channel=TICKET_CH)

    responses = h.http.find("PATCH", ORIGINAL)
    assert len(responses) == 1
    assert responses[0].embed["title"] == "Invalid Arguments"
    assert not h.http.find("POST", FOLLOW_UP)


async def test_unreported_error_still_resolves_the_response(h: Any) -> None:
    h.setup_guild()
    h.bot.get_command("invite").add_check(lambda ctx: False)
    await h.interaction("invite")

    responses = h.http.find("PATCH", ORIGINAL)
    assert len(responses) == 1
    assert responses[0].content == "The command could not be executed."


async def test_dm_interaction(h: Any) -> None:
    await h.interaction("confirmation", user=USER_ID, channel=DM_CH, guild=None)

    assert h.db.account[USER_ID]["confirmation"] is False
    assert (
        "Confirmation messages are disabled."
        in h.http.find("PATCH", ORIGINAL)[0].embed["description"]
    )


async def test_guild_only_command_in_dm(h: Any) -> None:
    await h.interaction("setup", user=USER_ID, channel=DM_CH, guild=None)
    assert [x["description"] for x in response_embeds(h)] == [
        "This command cannot be used in direct message."
    ]


async def test_permission_checks_apply(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.interaction("setup", user=USER_ID)

    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert [x["title"] for x in response_embeds(h)] == ["Permission Denied"]


async def test_bot_missing_embed_links(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=0x400 | 0x800)
    await h.interaction("reply", {"message": "hello"}, user=MOD_ID, channel=TICKET_CH)

    responses = h.http.find(None, rf"^/webhooks/{BOT_ID}/")
    assert len(responses) == 1
    assert responses[0].method == "PATCH"
    assert responses[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Embed Links."
    )
    assert not h.http.sent()


async def test_bot_cannot_send_messages(h: Any) -> None:
    h.setup_guild()
    h.add_role(GUILD_ID, GUILD_ID, "@everyone", permissions=0x400)
    h.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=0x400)
    await h.interaction("invite")

    responses = h.http.find(None, rf"^/webhooks/{BOT_ID}/")
    assert len(responses) == 1
    assert responses[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Send Messages."
    )
    assert not h.http.sent()


async def test_failed_acknowledgement_stops_the_command(h: Any) -> None:
    h.setup_guild()
    h.http.fail("POST", "/callback$", http_error(404, "Unknown interaction", 10062))
    await h.interaction("invite")

    assert len(h.http.calls) == 1


async def test_non_command_interactions_are_ignored(h: Any) -> None:
    h.setup_guild()
    await h.gateway(
        "INTERACTION_CREATE",
        {"id": "1", "application_id": str(BOT_ID), "type": 3, "token": "t", "data": {}},
    )
    assert h.http.calls == []
