from __future__ import annotations

from typing import Any

import pytest

from conftest import (
    BASE_URI,
    BOT_ID,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    MOD_ID,
    MOD_ROLE,
    OWNER_ID,
    TICKET_CH,
    USER_ID,
    custom_ids,
    field,
    http_error,
)


async def test_simple_link_commands(h: Any) -> None:
    h.setup_guild()
    expected = {
        "invite": ("Invite Link", f"{BASE_URI}/invite"),
        "support": ("Support Server", "https://discord.gg/wjWJwJB"),
        "server": ("Support Server", "https://discord.gg/wjWJwJB"),
        "website": ("Website", BASE_URI),
        "source": ("GitHub Repository", "https://github.com/chamburr/modmail"),
        "github": ("GitHub Repository", "https://github.com/chamburr/modmail"),
        "partners": ("Partners", f"{BASE_URI}/partners"),
    }
    for command, (title, description) in expected.items():
        h.http.calls.clear()
        await h.guild_message(f"={command}")
        sent = h.http.sent(GENERAL_CH)
        assert len(sent) == 1, command
        assert sent[0].embed["title"] == title
        assert sent[0].embed["description"] == description
        assert sent[0].embed["color"] == 0x1E90FF


async def test_support_server_is_optional(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SUPPORT_SERVER", "https://discord.gg/custom")
    await h.dm_message("=support")
    assert h.find_embed(title="Support Server")["description"] == "https://discord.gg/custom"
    await h.dm_message("=help")
    assert field(h.find_embed(title="ModMail Help Menu"), "Support Server") == (
        "https://discord.gg/custom"
    )

    h.http.calls.clear()
    monkeypatch.setenv("SUPPORT_SERVER", "")
    await h.dm_message("=support")
    assert h.find_embed(contains="This bot does not have a support server.")

    await h.dm_message("=help")
    page = h.find_embed(title="ModMail Help Menu")
    assert field(page, "Support Server") is None
    assert "support server" not in page["description"]
    assert "with the link below.\n\nTo setup the bot" in page["description"]

    await h.dm_message("=send")
    assert h.find_embed(title="Invalid Arguments")["description"] == "Please check the usage below."


async def test_unknown_error_without_support_server(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SUPPORT_SERVER", "")
    h.expected_errors = True
    h.setup_guild()
    fetch = h.db.fetch

    async def boom(query: str, *args: Any) -> Any:
        if query.startswith("SELECT * FROM data"):
            raise RuntimeError("down")
        return await fetch(query, *args)

    h.db.fetch = boom
    await h.guild_message("=viewconfig")

    embed = h.find_embed(title="Unknown Error")
    assert embed["description"].startswith("Please report this to the bot owner.\n")
    assert h.errors == []


async def test_mention_prefix(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"<@{BOT_ID}> invite")
    await h.guild_message(f"<@!{BOT_ID}> invite")
    assert len(h.http.sent(GENERAL_CH)) == 2


async def test_commands_work_in_dm(h: Any) -> None:
    await h.dm_message("=invite")
    sent = h.http.sent(DM_CH)
    assert len(sent) == 1
    assert sent[0].embed["title"] == "Invite Link"


async def test_ping(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=ping")

    assert h.http.sent(GENERAL_CH)[0].embed["description"] == "Checking latency..."
    edit = h.http.edits(GENERAL_CH)[0].embed
    assert edit["title"] == "Pong!"
    assert "Gateway latency: 42ms." in edit["description"]
    assert "HTTP API latency: " in edit["description"]


async def test_stats(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=stats")

    embed = h.find_embed(title="ModMail Statistics", channel=GENERAL_CH)
    assert f"{BASE_URI}/status" in embed["description"]
    assert field(embed, "Bot Version") == "test"
    assert field(embed, "Clusters") == "1"
    assert field(embed, "Shards") == "1/1"
    assert field(embed, "Servers") == "1"
    assert field(embed, "Uptime").endswith("s")
    assert "cdn.discordapp.com" in embed["thumbnail"]["url"]


async def test_stats_owner_comes_from_config(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await h.dm_message("=stats")
    assert field(h.find_embed(title="ModMail Statistics"), "Owner") == f"<@{OWNER_ID}>"

    h.http.calls.clear()
    monkeypatch.setenv("OWNER_USERS", f"{OWNER_ID},{MOD_ID}")
    await h.dm_message("=stats")
    assert field(h.find_embed(title="ModMail Statistics"), "Owner") == f"<@{OWNER_ID}>, <@{MOD_ID}>"


async def test_stats_in_dm(h: Any) -> None:
    await h.dm_message("=stats")
    assert field(h.find_embed(title="ModMail Statistics"), "Shards") == "0/1"


async def test_help_menu(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=help")

    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    page = sent[0].embed
    assert page["title"] == "ModMail Help Menu"
    assert "run `=setup`" in page["description"]
    assert page["footer"]["text"] == "Use the buttons to flip pages. (Page 1/8)"
    assert field(page, "Invite") == f"{BASE_URI}/invite"
    assert "cdn.discordapp.com" in page["thumbnail"]["url"]

    assert custom_ids(sent[0]) == [
        "paginator:first",
        "paginator:prev",
        "paginator:page",
        "paginator:next",
        "paginator:last",
    ]
    buttons = sent[0].body["components"][0]["components"]
    assert [x.get("disabled", False) for x in buttons] == [True, True, True, False, False]
    assert buttons[2]["label"] == "Page 1/8"
    assert h.http.reactions(GENERAL_CH) == []

    message_id = h.last_message_id(GENERAL_CH)
    menu = h.menu(GENERAL_CH, message_id)
    assert menu["kind"] == "paginator"
    assert menu["data"]["page"] == 0
    titles = [x["title"] for x in menu["data"]["all_pages"]]
    assert titles == [
        "ModMail Help Menu",
        "Configuration",
        "Core",
        "Direct Message",
        "General",
        "Miscellaneous",
        "Premium",
        "Snippet",
    ]
    assert f"menu:{GENERAL_CH}:{message_id}" in h.redis.members("menu_keys")

    core = menu["data"]["all_pages"][2]
    assert field(core, "reply") == "Reply to the ticket."
    assert core["author"]["name"] == "ModMail Help Menu"


async def test_help_for_command(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=help reply")
    embed = h.find_embed(title="reply")
    assert embed["description"] == "Reply to the ticket."
    assert field(embed, "Usage") == "```=reply <message>```"
    assert field(embed, "Alias") == "`r`"

    await h.guild_message("=help HELP")
    assert field(h.find_embed(title="help"), "Aliases") == "`h`, `commands`"

    await h.guild_message("=help nope")
    assert h.find_embed(contains="That command does not exist.")


async def test_help_uses_custom_prefix(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, prefix="!")
    await h.guild_message("!help reply")
    assert field(h.find_embed(title="reply"), "Usage") == "```!reply <message>```"

    h.http.calls.clear()
    await h.guild_message("=help reply")
    assert h.http.calls == []

    await h.guild_message(f"<@{BOT_ID}> help reply")
    assert field(h.find_embed(title="reply"), "Usage") == "```!reply <message>```"


async def test_serverinfo(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=serverinfo")

    embed = h.find_embed(title="Server Information")
    assert field(embed, "Name") == "Test Server"
    assert field(embed, "ID") == str(GUILD_ID)
    assert field(embed, "Owner") == f"<@{OWNER_ID}>"
    assert field(embed, "Icon") == "*Not set*"
    assert field(embed, "Members") == "4"
    assert field(embed, "Channels") == "3"
    assert field(embed, "Roles") == "4"
    assert field(embed, "Server Created").startswith("<t:")
    assert "thumbnail" not in embed


async def test_serverinfo_with_icon(h: Any) -> None:
    h.setup_guild()
    h.add_guild(GUILD_ID, icon="abcdef0123456789abcdef0123456789")
    await h.guild_message("=serverinfo")

    embed = h.find_embed(title="Server Information")
    assert f"/icons/{GUILD_ID}/abcdef0123456789abcdef0123456789.png" in field(embed, "Icon")
    assert f"/icons/{GUILD_ID}/abcdef0123456789abcdef0123456789" in embed["thumbnail"]["url"]


async def test_userinfo_self(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=userinfo", author=MOD_ID)

    embed = h.find_embed(title="User Information")
    assert field(embed, "Name") == "moderator"
    assert field(embed, "ID") == str(MOD_ID)
    assert field(embed, "Nickname") == "*Not set*"
    assert field(embed, "Roles") == f"<@&{MOD_ROLE}>"
    assert field(embed, "Joined Server").startswith("<t:")
    assert field(embed, "Account Created").startswith("<t:")
    assert "cdn.discordapp.com/embed/avatars/" in field(embed, "Avatar")
    assert "cdn.discordapp.com" in embed["thumbnail"]["url"]


async def test_userinfo_other_member(h: Any) -> None:
    h.setup_guild()
    h.http.members[(GUILD_ID, USER_ID)]["user"] = dict(
        h.http.members[(GUILD_ID, USER_ID)]["user"], avatar="0123456789abcdef0123456789abcdef"
    )
    h.http.members[(GUILD_ID, USER_ID)]["nick"] = "Ally"

    for argument in (str(USER_ID), f"<@{USER_ID}>", f"<@!{USER_ID}>"):
        h.http.calls.clear()
        await h.guild_message(f"=userinfo {argument}")
        embed = h.find_embed(title="User Information")
        assert field(embed, "Name") == "alice"
        assert field(embed, "Nickname") == "Ally"
        assert field(embed, "Roles") == "*No roles*"
        assert f"/avatars/{USER_ID}/0123456789abcdef0123456789abcdef.png" in field(embed, "Avatar")


async def test_userinfo_unknown_member(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=userinfo nobody")
    assert h.find_embed(title="Invalid Arguments")
    assert h.http.find("GET", "/members/search")


async def test_permissions(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=permissions")

    embed = h.find_embed(title="Permission Information")
    assert field(embed, "User") == "owner"
    allowed = field(embed, "Allowed").split("\n")
    assert "Administrator" in allowed
    assert "Manage Server" in allowed
    assert "Connect" not in allowed

    h.http.calls.clear()
    await h.guild_message(f"=perms {USER_ID}")
    embed = h.find_embed(title="Permission Information")
    assert field(embed, "User") == "alice"
    assert "Send Messages" in field(embed, "Allowed").split("\n")
    assert "Administrator" in field(embed, "Denied").split("\n")


def notices(h: Any) -> list[dict[str, Any]]:
    return [
        x
        for x in h.http.embeds()
        if (x.get("description") or "").startswith("Prefix commands will be removed")
    ]


async def test_prefix_notice_is_not_sent_when_slash_commands_are_disabled(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SLASH_COMMANDS", "")
    h.setup_guild()
    del h.redis.kv[f"prefix_notice:{GUILD_ID}"]

    await h.guild_message("=invite")
    assert not notices(h)
    assert f"prefix_notice:{GUILD_ID}" not in h.redis.kv


async def test_help_menu_mentions_slash_commands_only_when_enabled(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    h.setup_guild()
    await h.guild_message("=help")
    assert "slash commands" in h.http.sent(GENERAL_CH)[0].embed["description"]

    monkeypatch.setenv("SLASH_COMMANDS", "")
    await h.guild_message("=help")
    description = h.http.sent(GENERAL_CH)[1].embed["description"]
    assert "slash commands" not in description
    assert description.endswith("run `=setup`.")


async def test_prefix_notice_is_sent_once(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"prefix_notice:{GUILD_ID}"]

    await h.guild_message("=invite")
    assert len(notices(h)) == 1
    assert notices(h)[0]["description"].endswith("such as `/invite`.")
    assert h.redis.expiry[f"prefix_notice:{GUILD_ID}"] == 86400

    await h.guild_message("=website")
    assert len(notices(h)) == 1


async def test_prefix_notice_uses_slash_name(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"prefix_notice:{GUILD_ID}"]

    await h.guild_message("=patron")
    assert notices(h)[0]["description"].endswith("such as `/premium info`.")


async def test_prefix_notice_in_dm(h: Any) -> None:
    del h.redis.kv[f"prefix_notice:{USER_ID}"]

    await h.dm_message("=invite")
    await h.dm_message("=invite")
    assert len(notices(h)) == 1


async def test_prefix_notice_is_not_sent_for_slash_commands(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"prefix_notice:{GUILD_ID}"]

    await h.interaction("invite")
    assert not notices(h)
    assert f"prefix_notice:{GUILD_ID}" not in h.redis.kv


async def test_prefix_notice_is_not_sent_for_failed_or_owner_commands(h: Any) -> None:
    h.setup_guild(configured=False)
    del h.redis.kv[f"prefix_notice:{GUILD_ID}"]

    await h.guild_message("=viewconfig")
    await h.guild_message("=echo hello")
    assert not notices(h)
    assert f"prefix_notice:{GUILD_ID}" not in h.redis.kv


async def test_prefix_notice_is_retried_after_a_failure(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    del h.redis.kv[f"prefix_notice:{GUILD_ID}"]
    request = h.http.request

    async def request_then_fail(route: Any, **kwargs: Any) -> Any:
        result = await request(route, **kwargs)
        if route.method == "DELETE" and route.url.endswith(f"/channels/{TICKET_CH}"):
            h.http.fail("POST", rf"^/channels/{TICKET_CH}/messages$", http_error(404))
        return result

    h.http.request = request_then_fail

    await h.guild_message("=close", channel=TICKET_CH)
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert f"prefix_notice:{GUILD_ID}" not in h.redis.kv

    await h.guild_message("=invite")
    assert notices(h)[-1]["description"].endswith("such as `/invite`.")
    assert f"prefix_notice:{GUILD_ID}" in h.redis.kv
