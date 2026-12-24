from __future__ import annotations

from typing import Any

from conftest import GENERAL_CH

EXPECTED_COGS = {
    "Admin",
    "Configuration",
    "Core",
    "Direct Message",
    "ErrorHandler",
    "Events",
    "General",
    "Miscellaneous",
    "ModMailEvents",
    "Owner",
    "Premium",
    "Snippet",
}

EXPECTED_COMMANDS = {
    "accessrole", "aclose", "acloseall", "aiprompt", "aireply", "anonymous", "areply", "asnippet",
    "banserver", "banuser", "bash", "blacklist", "blacklistclear", "category", "close", "closeall",
    "closingmessage", "commandonly", "confirmation", "console", "createinvite", "echo", "eval",
    "givepremium", "greetingmessage", "help", "invite", "invoke", "logging", "loggingplus", "new",
    "partners", "permissions", "ping", "pingrole", "prefix", "premium", "premiumassign",
    "premiumremove", "premiumstatus", "reply", "restart", "send", "serverinfo", "setup",
    "sharedservers", "snippet", "snippetadd", "snippetclear", "snippetremove", "source", "sql",
    "stats", "support", "toggle", "transferpremium", "unbanserver", "unbanuser", "userinfo",
    "viewblacklist", "viewconfig", "viewpremium", "viewsnippet", "website", "whitelist",
    "wipepremium",
}  # fmt: skip


async def test_all_cogs_loaded(h: Any) -> None:
    assert set(h.bot.cogs) == EXPECTED_COGS


async def test_all_commands_registered(h: Any) -> None:
    assert {x.name for x in h.bot.commands} == EXPECTED_COMMANDS


async def test_every_command_has_usage_and_description(h: Any) -> None:
    for command in h.bot.commands:
        assert command.usage, command.name
        assert command.description, command.name


async def test_aliases_resolve(h: Any) -> None:
    for alias, name in [("r", "reply"), ("c", "close"), ("h", "help"), ("vs", "viewsnippet")]:
        assert h.bot.get_command(alias).name == name


async def test_commands_are_case_insensitive(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=INVITE")
    assert h.find_embed(title="Invite Link", channel=GENERAL_CH)


async def test_unknown_command_is_ignored(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=doesnotexist")
    assert h.http.calls == []


async def test_messages_from_bots_are_ignored(h: Any) -> None:
    from conftest import BOT_ID

    h.setup_guild()
    await h.guild_message("=invite", author=BOT_ID)
    assert h.http.calls == []


async def test_slash_commands_are_registered_only_when_changed(h: Any) -> None:
    from discord.ext import commands

    registrations = r"^/applications/\d+/commands$"

    assert await h.bot.sync_slash_commands() is True
    assert len(h.http.find("PUT", registrations)) == 1
    assert len(h.http.find("PUT", registrations)[0].body) == 46

    assert await h.bot.sync_slash_commands() is False
    assert len(h.http.find("PUT", registrations)) == 1

    @commands.command(description="A new command.", usage="brandnew")
    async def brandnew(ctx: Any) -> None:
        pass

    h.bot.add_command(brandnew)
    assert await h.bot.sync_slash_commands() is True
    assert len(h.http.find("PUT", registrations)) == 2

    assert await h.bot.sync_slash_commands(force=True) is True
    assert len(h.http.find("PUT", registrations)) == 3


async def test_slash_command_payload_is_stable(h: Any) -> None:
    from utils import tools

    first = tools.build_slash_commands(h.bot)
    assert [x["name"] for x in first] == sorted(x["name"] for x in first)
    assert first == tools.build_slash_commands(h.bot)


async def test_slash_command_payload_is_valid(h: Any) -> None:
    import re

    from utils import tools

    payload = tools.build_slash_commands(h.bot)
    names = [x["name"] for x in payload]

    assert len(names) == len(set(names))
    assert len(payload) <= 100
    assert "eval" not in names and "restart" not in names

    entries = list(payload)
    for entry in payload:
        subcommands = [x for x in entry.get("options", []) if x["type"] == 1]
        assert not subcommands or len(subcommands) == len(entry["options"]), entry
        entries.extend(subcommands)

    for entry in entries:
        assert re.fullmatch(r"[-_a-z0-9]{1,32}", entry["name"]), entry
        assert 1 <= len(entry["description"]) <= 100, entry
        seen_optional = False
        for option in entry.get("options", []):
            if option["type"] == 1:
                continue
            assert re.fullmatch(r"[-_a-z0-9]{1,32}", option["name"]), entry
            assert 1 <= len(option["description"]) <= 100, entry
            assert not (option["required"] and seen_optional), entry
            seen_optional = seen_optional or not option["required"]

    by_name = {x["name"]: x for x in payload}
    assert by_name["setup"]["contexts"] == [0]
    assert by_name["confirmation"]["contexts"] == [1]
    assert by_name["help"]["contexts"] == [0, 1]
    assert by_name["premium"]["contexts"] == [0, 1]
    assert [x["name"] for x in by_name["premium"]["options"]] == [
        "assign", "info", "remove", "status", "view",
    ]  # fmt: skip
    assert by_name["premium"]["options"][0]["options"] == [
        {"type": 3, "name": "guild", "description": "The guild.", "required": False}
    ]
    assert by_name["category"]["contexts"] == [0]
    assert by_name["category"]["options"] == [
        {
            "type": 7,
            "name": "category",
            "description": "The category.",
            "required": False,
            "channel_types": [4],
        },
        {"type": 3, "name": "name", "description": "The name.", "required": False},
    ]
    for name in ("premiumassign", "premiumremove", "premiumstatus", "viewpremium"):
        assert name not in names


async def test_slash_commands_are_not_registered_when_disabled(h: Any, monkeypatch: Any) -> None:
    monkeypatch.setenv("SLASH_COMMANDS", "")
    monkeypatch.setenv("MAIN_SERVER", "5")

    assert await h.bot.sync_slash_commands() is False
    assert not h.http.find("PUT")
    assert "slash_commands_hash" not in h.redis.kv
    assert "slash_commands_hash:guild" not in h.redis.kv

    assert await h.bot.sync_slash_commands(force=True) is True
    assert len(h.http.find("PUT")) == 2


async def test_restricted_slash_command_payload(h: Any) -> None:
    from utils import tools

    payload = tools.build_slash_commands(h.bot, restricted=True)
    names = [x["name"] for x in payload]

    assert names == sorted(names)
    assert len(names) == 16
    assert "eval" in names and "restart" in names and "setup" not in names

    for entry in payload:
        assert entry["default_member_permissions"] == "0"
        assert "contexts" not in entry


async def test_restricted_slash_commands_are_registered_in_main_server(
    h: Any, monkeypatch: Any
) -> None:
    registrations = r"^/applications/\d+/guilds/\d+/commands$"

    assert await h.bot.sync_slash_commands() is True
    assert not h.http.find("PUT", registrations)

    monkeypatch.setenv("MAIN_SERVER", "5")
    assert await h.bot.sync_slash_commands() is True
    calls = h.http.find("PUT", registrations)
    assert len(calls) == 1
    assert calls[0].path.endswith("/guilds/5/commands")
    assert "eval" in [x["name"] for x in calls[0].body]
    assert len(h.http.find("PUT", r"^/applications/\d+/commands$")) == 1

    assert await h.bot.sync_slash_commands() is False
    assert len(h.http.find("PUT", registrations)) == 1

    monkeypatch.setenv("MAIN_SERVER", "6")
    assert await h.bot.sync_slash_commands() is True
    assert h.http.find("PUT", registrations)[1].path.endswith("/guilds/6/commands")
