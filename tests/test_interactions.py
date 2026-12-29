from __future__ import annotations

from typing import Any

from conftest import (
    BOT_ID,
    BOT_ROLE,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    MOD_ID,
    OWNER_ID,
    TICKET_CH,
    USER_ID,
    custom_ids,
    direct,
    field,
    http_error,
)

ORIGINAL = rf"^/webhooks/{BOT_ID}/interaction-token/messages/@original$"
FOLLOW_UP = rf"^/webhooks/{BOT_ID}/interaction-token$"


def response_embeds(h: Any) -> list[dict[str, Any]]:
    calls = direct(h) + h.http.find(None, rf"^/webhooks/{BOT_ID}/")
    return [x.embed for x in calls if x.embed]


async def test_simple_command(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("serverinfo")

    responses = h.callbacks(data)
    assert len(responses) == 1
    assert responses[0].body["type"] == 4
    assert responses[0].params == {"with_response": "true"}
    assert responses[0].embed["title"] == "Server Information"
    assert "flags" not in responses[0].payload
    assert h.http.calls == responses


async def test_options_become_arguments(h: Any) -> None:
    h.setup_guild()
    await h.interaction("help", {"command": "reply"})

    embed = direct(h)[0].embed
    assert embed["title"] == "reply"
    assert field(embed, "Usage") == "```/reply <message>```"


async def test_subcommand(h: Any) -> None:
    h.setup_guild()
    await h.interaction("premium", subcommand="info")

    assert direct(h)[0].embed["title"] == "Premium"


async def test_subcommand_options_become_arguments(h: Any) -> None:
    h.setup_guild()
    h.db.premium[USER_ID] = {"guild": [], "expiry": None}
    await h.interaction("premium", {"guild": str(GUILD_ID)}, user=USER_ID, subcommand="assign")

    assert h.db.premium[USER_ID]["guild"] == [GUILD_ID]
    assert direct(h)[0].embed["description"] == "The server now has premium."


async def test_unknown_command_is_ignored(h: Any) -> None:
    h.setup_guild()
    await h.interaction("premium", subcommand="missing")
    await h.interaction("missing")

    assert not h.http.calls


async def test_help_uses_slash_names(h: Any) -> None:
    h.setup_guild()
    await h.interaction("help", {"command": "premium assign"})

    embed = direct(h)[0].embed
    assert embed["title"] == "premiumassign"
    assert field(embed, "Usage") == "```/premium assign [server ID]```"


async def test_hints_use_slash_prefix(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.interaction("viewconfig")

    assert response_embeds(h)[0]["description"] == (
        "Your server has not been set up yet. Use `/setup` first."
    )


async def test_admin_command(h: Any) -> None:
    h.setup_guild()
    await h.interaction("echo", {"content": "hello"})
    assert h.http.sent(GENERAL_CH)[0].content == "hello"

    h.http.calls.clear()
    await h.interaction("echo", {"content": "hello"}, user=USER_ID)
    assert not h.http.sent(GENERAL_CH)
    assert response_embeds(h)[0]["title"] == "Permission Denied"


async def test_invoke_as_another_member(h: Any) -> None:
    h.setup_guild()
    await h.interaction("invoke", {"member": str(MOD_ID), "command": f"banuser {USER_ID}"})

    assert response_embeds(h)[0]["title"] == "Permission Denied"
    assert h.db.ban == set()


async def test_command_that_edits_its_response(h: Any) -> None:
    h.setup_guild()
    await h.interaction("ping")

    assert direct(h)[0].embed["description"] == "Checking latency..."
    edits = h.http.find("PATCH", rf"^/webhooks/{BOT_ID}/interaction-token/messages/\d+$")
    assert len(edits) == 1
    assert edits[0].embed["title"] == "Pong!"
    assert not h.http.edits()


async def test_second_message_is_a_follow_up(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.interaction("setup")

    assert direct(h)[0].embed["description"] == "Setting up..."
    follow_ups = h.http.find("POST", FOLLOW_UP)
    assert len(follow_ups) == 1
    assert follow_ups[0].embed["title"] == "Setup"
    assert h.db.data[GUILD_ID]["category"] is not None


async def test_paginated_command(h: Any) -> None:
    h.setup_guild()
    await h.interaction("help")

    assert direct(h)[0].embed["title"] == "ModMail Help Menu"
    assert len(custom_ids(direct(h)[0])) == 5
    assert not h.http.find("PUT", "/reactions/")


async def test_command_without_visible_reply_is_acknowledged(h: Any) -> None:
    async def silent(*args: Any) -> None:
        return

    h.setup_guild()
    h.bot.get_command("invite").callback = silent
    data = await h.interaction("invite")

    responses = h.callbacks(data)
    assert len(responses) == 1
    assert responses[0].body == {
        "type": 4,
        "data": {"content": "The command was executed.", "flags": 64},
    }


async def test_reply_response_is_the_sent_message(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.modal_submit(
        "command:reply", {"message": "hello"}, user=MOD_ID, channel=TICKET_CH
    )

    assert [x.embed["description"] for x in h.http.sent(DM_CH)] == ["hello"]
    responses = h.http.find(None, r"^/(webhooks|interactions)/")
    assert responses == h.callbacks(data)
    assert len(responses) == 1
    assert responses[0].body["type"] == 4
    assert responses[0].embed["title"] == "Message Sent"
    assert responses[0].embed["description"] == "hello"
    assert "flags" not in responses[0].payload
    assert not h.http.sent(TICKET_CH)


async def test_snippet_response_is_the_sent_message(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.snippet[(GUILD_ID, "hello")] = {
        "guild": GUILD_ID,
        "name": "hello",
        "content": "Hi {username}",
        "author": MOD_ID,
    }
    data = await h.interaction(
        "snippet", {"name": "hello"}, user=MOD_ID, channel=TICKET_CH, subcommand="anonymous"
    )

    assert h.http.sent(DM_CH)[0].embed["description"] == "Hi alice"
    responses = h.http.find(None, r"^/(webhooks|interactions)/")
    assert responses == h.callbacks(data)
    assert len(responses) == 1
    assert responses[0].body["type"] == 4
    assert responses[0].embed["title"] == "Message Sent"
    assert responses[0].embed["description"] == "Hi alice"
    assert responses[0].embed["author"]["name"] == "moderator (Anonymous)"
    assert "flags" not in responses[0].payload
    assert not h.http.sent(TICKET_CH)


async def test_reply_error_is_reported_in_the_response(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.http.fail("POST", rf"/channels/{DM_CH}/messages$", http_error(403, "Cannot send", 50007))
    data = await h.modal_submit(
        "command:reply", {"message": "hello"}, user=MOD_ID, channel=TICKET_CH
    )

    responses = h.http.find(None, r"^/(webhooks|interactions)/")
    assert responses == h.callbacks(data)
    assert len(responses) == 1
    assert "The message could not be sent." in responses[0].embed["description"]
    assert responses[0].payload["flags"] == 64
    assert not h.http.sent(TICKET_CH)


async def test_error_is_reported_in_the_response(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.interaction("viewconfig")

    responses = direct(h)
    assert len(responses) == 1
    assert "has not been set up yet" in responses[0].embed["description"]


async def test_missing_argument(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("snippet", user=MOD_ID, channel=TICKET_CH, subcommand="use")
    assert [x["title"] for x in response_embeds(h)] == ["Invalid Arguments"]
    assert not h.http.sent()


async def test_failed_command_does_not_claim_success(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("snippet", user=MOD_ID, channel=TICKET_CH, subcommand="use")

    responses = direct(h)
    assert len(responses) == 1
    assert responses[0].embed["title"] == "Invalid Arguments"
    assert responses[0].payload["flags"] == 64
    assert not h.http.find(None, rf"^/webhooks/{BOT_ID}/")


async def test_error_after_a_visible_message_is_a_hidden_follow_up(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.http.fail("DELETE", rf"^/channels/{TICKET_CH}$", http_error(403, "Missing Permissions"))
    await h.interaction("close", user=MOD_ID, channel=TICKET_CH)

    assert direct(h)[0].embed["description"] == "Closing ticket..."
    assert not h.http.find("DELETE", ORIGINAL)
    follow_up = h.http.find("POST", FOLLOW_UP)[0]
    assert follow_up.embed["description"] == "Missing permissions to delete this channel."
    assert follow_up.body["flags"] == 64


async def test_success_stays_visible(h: Any) -> None:
    h.setup_guild()
    await h.interaction("blacklist", {"users": str(USER_ID)}, user=MOD_ID)

    response = direct(h)[0]
    assert response.embed["description"] == "The user(s) are blacklisted successfully."
    assert "flags" not in response.payload
    assert not h.http.find("DELETE", ORIGINAL)


async def test_errors_from_prefix_commands_are_unchanged(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=reply hi", author=MOD_ID)

    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    assert sent[0].embed["description"] == "This channel is not a ModMail channel."
    assert "flags" not in sent[0].body


async def test_unreported_error_still_resolves_the_response(h: Any) -> None:
    h.setup_guild()
    h.bot.get_command("invite").add_check(lambda ctx: False)
    await h.interaction("invite")

    responses = direct(h)
    assert len(responses) == 1
    assert responses[0].content == "The command could not be executed."


async def test_dm_interaction(h: Any) -> None:
    await h.interaction("confirmation", user=USER_ID, channel=DM_CH, guild=None)

    assert h.db.account[USER_ID]["confirmation"] is False
    assert "Confirmation messages are disabled." in direct(h)[0].embed["description"]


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
    await h.modal_submit("command:reply", {"message": "hello"}, user=MOD_ID, channel=TICKET_CH)

    responses = direct(h)
    assert len(responses) == 1
    assert responses[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Embed Links."
    )
    assert responses[0].payload["flags"] == 64
    assert not h.http.sent()


async def test_bot_cannot_send_messages(h: Any) -> None:
    h.setup_guild()
    h.add_role(GUILD_ID, GUILD_ID, "@everyone", permissions=0x400)
    h.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=0x400)
    await h.interaction("invite")

    responses = direct(h)
    assert len(responses) == 1
    assert responses[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Send Messages."
    )
    assert responses[0].payload["flags"] == 64
    assert not h.http.sent()


async def test_failed_response_is_not_sent_elsewhere(h: Any) -> None:
    h.setup_guild()
    h.http.fail("POST", "/callback$", http_error(404, "Unknown interaction", 10062))
    h.http.fail("POST", FOLLOW_UP, http_error(404, "Unknown Webhook", 10015))
    h.expected_errors = True
    await h.interaction("invite")

    assert not h.http.sent()
    assert not h.http.find("PATCH")


class FakeAI:
    pass


async def slow_ai_reply(h: Any, monkeypatch: Any, fail: bool = False) -> dict[str, Any]:
    import asyncio

    import classes.context

    monkeypatch.setattr(classes.context, "ACK_DELAY", 0.01)
    h.setup_guild()
    h.add_ticket()
    h.bot.ai = FakeAI()

    async def ai_generate(prompt: str) -> str:
        await asyncio.sleep(0.1)
        if fail:
            raise RuntimeError("model down")
        return "A slow answer"

    h.bot.ai_generate = ai_generate
    return await h.interaction("aireply", user=MOD_ID, channel=TICKET_CH)


async def test_slow_command_is_acknowledged_first(h: Any, monkeypatch: Any) -> None:
    data = await slow_ai_reply(h, monkeypatch)

    callbacks = h.callbacks(data)
    assert len(callbacks) == 1
    assert callbacks[0].body == {"type": 5}
    responses = h.http.find("PATCH", ORIGINAL)
    assert len(responses) == 1
    assert responses[0].embed["title"] == "AI Reply"
    assert h.http.calls.index(callbacks[0]) < h.http.calls.index(responses[0])


async def test_slow_command_error_replaces_the_acknowledgement(h: Any, monkeypatch: Any) -> None:
    data = await slow_ai_reply(h, monkeypatch, fail=True)

    assert h.callbacks(data)[0].body == {"type": 5}
    assert not h.http.find("PATCH", ORIGINAL)
    assert len(h.http.find("DELETE", ORIGINAL)) == 1
    follow_ups = h.http.find("POST", FOLLOW_UP)
    assert len(follow_ups) == 1
    assert follow_ups[0].embed["description"] == "Failed to generate a response."
    assert follow_ups[0].body["flags"] == 64


async def test_fast_command_is_never_acknowledged_separately(h: Any, monkeypatch: Any) -> None:
    import asyncio

    import classes.context

    monkeypatch.setattr(classes.context, "ACK_DELAY", 0.05)
    h.setup_guild()
    data = await h.interaction("serverinfo")
    await asyncio.sleep(0.1)

    assert [x.body["type"] for x in h.callbacks(data)] == [4]
    assert classes.context.ACK_TASKS == {}


async def test_unknown_interaction_types_are_ignored(h: Any) -> None:
    h.setup_guild()
    await h.gateway(
        "INTERACTION_CREATE",
        {"id": "1", "application_id": str(BOT_ID), "type": 1, "token": "t", "data": {}},
    )
    assert h.http.calls == []


async def test_unknown_components_are_ignored(h: Any) -> None:
    h.setup_guild()
    await h.component("nothing:here", 12345)
    assert h.http.calls == []


async def test_banned_user_cannot_use_components(h: Any) -> None:
    h.setup_guild()
    h.redis.sets["banned_users"] = {str(OWNER_ID).encode()}
    data = await h.component("paginator:next", 12345)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert response["data"]["embeds"][0]["description"] == "You are banned from the bot."
