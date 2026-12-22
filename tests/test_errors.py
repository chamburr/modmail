from __future__ import annotations

from typing import Any

from conftest import (
    BOT_ROLE,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    MOD_ID,
    TICKET_CH,
    USER_ID,
    field,
    http_error,
)

VIEW_CHANNEL = 0x400
SEND_MESSAGES = 0x800
EMBED_LINKS = 0x4000
ADD_REACTIONS = 0x40


async def test_missing_required_argument(h: Any) -> None:
    await h.dm_message("=send")

    embed = h.find_embed(title="Invalid Arguments", channel=DM_CH)
    assert "`=support`" in embed["description"]
    assert field(embed, "Usage") == "```=send <server ID> <message>```"
    assert embed["color"] == 0xFF0000


async def test_bad_argument(h: Any) -> None:
    await h.dm_message("=send notaserver hello")
    assert field(h.find_embed(title="Invalid Arguments"), "Usage") == (
        "```=send <server ID> <message>```"
    )


async def test_usage_shows_server_prefix(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, prefix="?")
    await h.guild_message("?snippetadd", author=MOD_ID)
    assert field(h.find_embed(title="Invalid Arguments"), "Usage") == (
        "```?snippetadd <name> <content>```"
    )


async def test_guild_only_command_in_dm(h: Any) -> None:
    await h.dm_message("=setup")

    embed = h.find_embed(title="Command Unavailable", channel=DM_CH)
    assert embed["description"] == "This command cannot be used in direct message."


async def test_dm_only_command_in_guild(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=confirmation")

    embed = h.find_embed(title="Command Unavailable", channel=GENERAL_CH)
    assert embed["description"] == "This command can only be used in direct message."


async def test_user_missing_permissions(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=permissions", author=USER_ID)

    embed = h.find_embed(title="Permission Denied")
    assert embed["description"] == (
        "You do not have permission to use this command. Permissions needed: Administrator."
    )


async def test_bot_missing_permissions(h: Any) -> None:
    h.setup_guild(configured=False)
    h.add_role(
        GUILD_ID, BOT_ROLE, "ModMail", permissions=VIEW_CHANNEL | SEND_MESSAGES | EMBED_LINKS
    )
    await h.guild_message("=setup")

    embed = h.find_embed(title="Bot Missing Permissions")
    assert embed["description"].startswith(
        "Bot is missing permissions to perform that action. Permissions needed: "
    )
    assert "Manage Channels" in embed["description"]
    assert "Manage Roles" in embed["description"]
    assert "Add Reactions" in embed["description"]
    assert "Send Messages" not in embed["description"]
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")


async def test_bot_missing_add_reactions_for_help(h: Any) -> None:
    h.setup_guild()
    h.add_role(
        GUILD_ID, BOT_ROLE, "ModMail", permissions=VIEW_CHANNEL | SEND_MESSAGES | EMBED_LINKS
    )
    await h.guild_message("=help")
    assert "Add Reactions" in h.find_embed(title="Bot Missing Permissions")["description"]


async def test_bot_missing_embed_links(h: Any) -> None:
    h.setup_guild()
    h.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=VIEW_CHANNEL | SEND_MESSAGES)
    await h.guild_message("=invite")

    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    assert sent[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Embed Links."
    )
    assert sent[0].embeds == []


async def test_bot_missing_embed_links_and_more(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=VIEW_CHANNEL | SEND_MESSAGES)
    await h.guild_message("=close", author=MOD_ID, channel=TICKET_CH)

    sent = h.http.sent(TICKET_CH)
    assert len(sent) == 1
    assert sent[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Embed Links, "
        "Manage Channels."
    )
    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")

    h.http.calls.clear()
    await h.guild_message("=reply hello", author=MOD_ID, channel=TICKET_CH)
    assert h.http.sent(TICKET_CH)[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Embed Links."
    )

    h.http.calls.clear()
    h.db.data.clear()
    await h.guild_message("=setup")
    assert h.http.sent(GENERAL_CH)[0].content == (
        "Bot is missing permissions to perform that action. Permissions needed: Embed Links, "
        "Manage Channels, Manage Roles, Attach Files, Add Reactions."
    )


async def test_bot_cannot_send_messages(h: Any) -> None:
    h.setup_guild()
    h.add_role(GUILD_ID, GUILD_ID, "@everyone", permissions=VIEW_CHANNEL)
    h.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=VIEW_CHANNEL)
    await h.guild_message("=invite")
    assert h.http.calls == []


async def test_owner_commands_are_restricted(h: Any) -> None:
    h.setup_guild()
    for command in ("eval 1", "sql SELECT 1", "bash ls", f"banuser {USER_ID}", "restart"):
        h.http.calls.clear()
        await h.guild_message(f"={command}", author=MOD_ID)
        embed = h.find_embed(title="Permission Denied")
        assert embed["description"] == "You do not have permission to use this command."
    assert h.db.ban == set()
    assert h.session.posts == []


async def test_unexpected_exception(h: Any) -> None:
    h.expected_errors = True
    h.setup_guild()

    fetch = h.db.fetch

    async def boom(query: str, *args: Any) -> Any:
        if query.startswith("SELECT * FROM data"):
            raise RuntimeError("database is down")
        return await fetch(query, *args)

    h.db.fetch = boom
    await h.guild_message("=viewconfig")

    embed = h.find_embed(title="Unknown Error")
    assert "RuntimeError: database is down" in embed["description"]
    assert h.errors == []


async def test_discord_api_failure_inside_command(h: Any) -> None:
    h.expected_errors = True
    h.setup_guild(configured=False)
    h.http.fail("POST", "/guilds/", http_error(500, "Internal Server Error"))
    await h.guild_message("=setup")

    assert h.has_embed(title="Unknown Error") or h.has_embed(title="Unknown HTTP Exception")
    assert h.errors == []


async def test_banned_user_cannot_use_commands(h: Any) -> None:
    h.setup_guild()
    await h.bot.state.sadd("banned_users", USER_ID)

    await h.guild_message("=invite", author=USER_ID)
    assert [x.embed["description"] for x in h.http.sent(GENERAL_CH)] == [
        "You are banned from the bot."
    ]

    h.http.calls.clear()
    await h.dm_message("=invite")
    assert [x.embed["description"] for x in h.http.sent(DM_CH)] == ["You are banned from the bot."]


async def test_bot_leaves_banned_server(h: Any) -> None:
    h.setup_guild()
    await h.bot.state.sadd("banned_guilds", GUILD_ID)
    await h.guild_message("=invite")

    assert h.http.find("DELETE", rf"^/users/@me/guilds/{GUILD_ID}$")
    assert not h.http.sent()
