from __future__ import annotations

import time

from typing import Any

import pytest

from conftest import (
    ADMIN_ID,
    BASE_URI,
    GENERAL_CH,
    GUILD_ID,
    LOG_CH,
    MOD_ID,
    OTHER_GUILD_ID,
    OWNER_ID,
    STRANGER_ID,
    USER_ID,
    field,
)


@pytest.fixture
def premium_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAIN_SERVER", str(OTHER_GUILD_ID))


async def test_ban_and_unban_user(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=banuser {USER_ID}")
    assert h.db.ban == {(USER_ID, 0)}
    assert h.redis.members("banned_users") == {str(USER_ID)}
    assert h.find_embed(contains="Successfully banned that user from the bot.")

    await h.guild_message(f"=unbanuser <@{USER_ID}>")
    assert h.db.ban == set()
    assert h.redis.members("banned_users") == set()
    assert h.find_embed(contains="Successfully unbanned that user from the bot.")

    await h.guild_message(f"=unbanuser {USER_ID}")
    assert h.find_embed(contains="That user is not banned.")

    await h.guild_message("=banuser 12345")
    assert h.find_embed(title="Invalid Arguments")


async def test_ban_and_unban_server(h: Any) -> None:
    h.setup_guild()
    h.add_guild(OTHER_GUILD_ID, name="Other Server")
    await h.guild_message(f"=banserver {OTHER_GUILD_ID}")
    assert h.db.ban == set()
    await h.confirm()
    assert h.db.ban == {(OTHER_GUILD_ID, 1)}
    assert h.redis.members("banned_guilds") == {str(OTHER_GUILD_ID)}

    await h.guild_message(f"=unbanserver {OTHER_GUILD_ID}")
    assert h.db.ban == set()
    assert h.redis.members("banned_guilds") == set()

    await h.guild_message(f"=unbanserver {OTHER_GUILD_ID}")
    assert h.find_embed(contains="That server is not banned.")

    await h.guild_message("=banserver 5")
    await h.confirm()
    assert h.find_embed(title="Invalid Arguments")


async def test_eval(h: Any) -> None:
    h.setup_guild()
    data = await h.guild_message("=eval return 1 + 1")
    assert h.find_embed(contains="```py\n2\n```")
    assert h.http.find("PUT", rf"/messages/{data['id']}/reactions/")

    await h.guild_message("=eval ```py\nprint(guild.name)\nreturn (await bot.real_user()).id\n```")
    assert h.find_embed(contains="Test Server\n1000000000000000001")

    await h.guild_message("=eval raise ValueError('nope')")
    assert h.find_embed(contains="ValueError: nope")

    await h.guild_message("=eval return (")
    assert h.find_embed(contains="SyntaxError")


async def test_sql(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=sql SELECT guild, prefix FROM data")
    assert h.find_embed(contains=str(GUILD_ID))

    h.db.data.clear()
    await h.guild_message("=sql SELECT guild, prefix FROM data")
    assert h.find_embed(contains="No results to fetch.")


async def test_bash(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=bash echo hello")
    assert h.find_embed(contains="```py\nhello\n\n```")

    await h.guild_message("=bash definitely-not-a-command")
    assert h.find_embed(contains="FileNotFoundError")


async def test_invoke_as_another_member(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=invoke {MOD_ID} banuser {USER_ID}")
    assert h.find_embed(title="Permission Denied", channel=GENERAL_CH)
    assert h.db.ban == set()

    h.http.calls.clear()
    await h.guild_message(f"=invoke <#{LOG_CH}> <@{USER_ID}> invite")
    assert h.find_embed(title="Invite Link", channel=LOG_CH)
    assert not h.http.sent(GENERAL_CH)


async def test_echo(h: Any) -> None:
    h.setup_guild()
    data = await h.guild_message("=echo hello world", author=ADMIN_ID)

    assert h.http.find("DELETE", rf"^/channels/{GENERAL_CH}/messages/{data['id']}$")
    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    assert sent[0].content == "hello world"
    assert sent[0].body["allowed_mentions"]["parse"] is not None
    assert "everyone" not in sent[0].body["allowed_mentions"]["parse"]


async def test_echo_to_channel(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=echo <#{LOG_CH}> hello world", author=ADMIN_ID)
    assert h.http.sent(LOG_CH)[0].content == "hello world"
    assert not h.http.sent(GENERAL_CH)


async def test_restart(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=restart", author=ADMIN_ID)
    assert h.session.posts == []
    await h.confirm(user=ADMIN_ID)
    assert h.find_embed(contains="Restarting...")
    assert [x[0] for x in h.session.posts] == ["http://127.0.0.1:6002/restart"]


async def test_console_without_logs(h: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    h.setup_guild()
    await h.guild_message("=console", author=ADMIN_ID)
    assert h.find_embed(contains="No logs were found.")


async def test_console_shows_last_lines(
    h: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "main.log").write_text("first\nsecond\nthird\n")
    h.setup_guild()

    await h.guild_message("=console 2", author=ADMIN_ID)
    assert h.http.sent(GENERAL_CH)[0].embed["description"] == "```\nsecond\nthird\n```"

    await h.guild_message("=console 0", author=ADMIN_ID)
    assert h.find_embed(contains="The number of lines must be between 1 and 1000.")


async def test_console_sends_long_logs_as_file(
    h: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "main.log").write_text(
        "".join(f"line {x} {'x' * 90}\n" for x in range(60))
    )
    h.setup_guild()

    await h.guild_message("=console", author=ADMIN_ID)
    sent = h.http.sent(GENERAL_CH)[0]
    assert sent.embed["description"] == "Here are the last 50 lines of the logs."
    assert sent.files == ["modmail_logs.txt"]


async def test_console_requires_admin(
    h: Any, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "main.log").write_text("secret\n")
    h.setup_guild()

    await h.guild_message("=console", author=MOD_ID)
    assert not [x for x in h.http.embeds() if "secret" in (x.get("description") or "")]


async def test_sharedservers(h: Any) -> None:
    h.setup_guild()
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID), "5"])
    await h.guild_message(f"=sharedservers {USER_ID}", author=ADMIN_ID)

    embed = h.find_embed(title="Shared Servers")
    assert embed["description"] == f"Test Server `{GUILD_ID}` (4 members)"

    h.redis.put_json(f"user_guilds:{USER_ID}", [])
    await h.guild_message(f"=sharedservers {USER_ID}", author=ADMIN_ID)
    assert h.find_embed(contains="No such guild was found.")


async def test_createinvite_uses_existing_invite(h: Any) -> None:
    h.setup_guild()
    h.http.invites[GUILD_ID] = [
        {
            "code": "existing",
            "channel": {"id": str(GENERAL_CH), "name": "general", "type": 0},
            "guild": {"id": str(GUILD_ID), "name": "Test Server"},
            "uses": 1,
            "max_uses": 0,
            "max_age": 0,
            "temporary": False,
            "created_at": "2024-01-01T00:00:00.000000+00:00",
        }
    ]
    await h.guild_message(f"=createinvite {GUILD_ID}", author=ADMIN_ID)
    assert h.find_embed(contains="Here is the invite link: https://discord.gg/existing")


async def test_createinvite_creates_one(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=createinvite {GUILD_ID}", author=ADMIN_ID)

    created = h.http.find("POST", rf"^/channels/{GENERAL_CH}/invites$")
    assert len(created) == 1
    assert created[0].body["max_age"] == 120
    assert h.find_embed(contains="Here is the invite link: https://discord.gg/created")


async def test_givepremium(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    await h.guild_message(f"=givepremium {USER_ID} in 30 days", author=ADMIN_ID)

    assert h.db.premium[USER_ID]["guild"] == []
    assert h.db.premium[USER_ID]["expiry"] > 1700000000000
    assert h.find_embed(contains="Successfully assigned that user premium temporarily.")

    await h.guild_message(f"=givepremium {USER_ID} in 30 days", author=ADMIN_ID)
    assert h.find_embed(contains="That user already has premium.")

    await h.guild_message(f"=givepremium {MOD_ID} gibberish", author=ADMIN_ID)
    assert h.find_embed(title="Invalid Arguments")


async def test_givepremium_without_main_server(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=givepremium {USER_ID} 1 minute ago", author=ADMIN_ID)

    assert h.find_embed(contains="Successfully assigned that user premium temporarily.")
    assert h.db.premium[USER_ID]["expiry"] < 1000 * time.time()


async def test_premium_slots_when_user_is_not_in_main_server(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAIN_SERVER", str(OTHER_GUILD_ID))
    h.setup_guild()
    h.add_guild(OTHER_GUILD_ID, name="Main Server")
    await h.guild_message(f"=givepremium {STRANGER_ID} in 30 days", author=ADMIN_ID)
    assert h.find_embed(contains="Successfully assigned that user premium temporarily.")


async def test_owners_always_count_as_premium(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=givepremium {OWNER_ID} 1 minute ago", author=ADMIN_ID)
    assert h.find_embed(contains="That user already has premium.")
    assert h.db.premium == {}


async def test_wipepremium(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, welcome="hi", goodbye="bye", loggingplus=2, aiprompt="p")
    h.db.premium[USER_ID] = {"guild": [GUILD_ID], "expiry": None}
    h.db.snippet[(GUILD_ID, "a")] = {"guild": GUILD_ID, "name": "a", "content": "b", "author": 1}
    await h.guild_message(f"=wipepremium {USER_ID}", author=ADMIN_ID)
    await h.confirm(user=ADMIN_ID)

    assert h.db.premium == {}
    assert h.db.snippet == {}
    row = h.db.data[GUILD_ID]
    assert (row["welcome"], row["goodbye"], row["loggingplus"], row["aiprompt"]) == (
        None,
        None,
        0,
        None,
    )
    assert h.find_embed(contains="Successfully removed that user's premium.")


async def test_transferpremium(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    h.db.premium[USER_ID] = {"guild": [GUILD_ID], "expiry": None}
    await h.guild_message(f"=transferpremium {USER_ID} {MOD_ID}", author=ADMIN_ID)

    assert list(h.db.premium) == [MOD_ID]
    assert h.find_embed(contains="Successfully transferred that user's premium.")

    await h.guild_message(f"=transferpremium {STRANGER_ID} {MOD_ID}", author=ADMIN_ID)
    assert h.find_embed(contains="That user already has premium.")


async def test_premium_information(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=premium", author=USER_ID)

    embed = h.find_embed(title="Premium")
    assert "Custom greeting and closing messages" in field(embed, "Premium Features")
    assert f"{BASE_URI}/premium" in field(embed, "Get Premium")


async def test_premiumstatus(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    await h.guild_message("=premiumstatus")
    assert h.find_embed(contains="This server does not have premium.")

    h.db.premium[USER_ID] = {"guild": [GUILD_ID], "expiry": None}
    await h.guild_message("=premiumstatus")
    assert h.find_embed(contains=f"This server has premium. Offered by: <@{USER_ID}>.")


async def test_patron_commands_require_premium(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    for command in ("viewpremium", "premiumassign", "premiumremove"):
        h.http.calls.clear()
        await h.guild_message(f"={command}", author=USER_ID)
        assert h.find_embed(contains="This command requires you to be a patron."), command
    assert h.db.premium == {}


async def test_premium_assign_view_and_remove(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, welcome="hi")
    h.db.premium[USER_ID] = {"guild": [], "expiry": None}

    await h.guild_message("=viewpremium", author=USER_ID)
    assert h.find_embed(contains="You have not assigned premium to any server.")

    await h.guild_message("=premiumassign", author=USER_ID)
    assert h.db.premium[USER_ID]["guild"] == [GUILD_ID]
    assert h.find_embed(contains="The server now has premium.")

    await h.guild_message(f"=premiumassign {GUILD_ID}", author=USER_ID)
    assert h.find_embed(contains="The server already has premium.")

    await h.guild_message("=premiumlist", author=USER_ID)
    embed = h.find_embed(title="Premium Servers")
    assert embed["description"] == f"Test Server `{GUILD_ID}`"

    await h.guild_message("=premiumremove 5", author=USER_ID)
    await h.confirm(user=USER_ID)
    assert h.find_embed(contains="You did not assign premium to the server.")

    await h.guild_message(f"=premiumremove {GUILD_ID}", author=USER_ID)
    assert h.db.premium[USER_ID]["guild"] == [GUILD_ID]
    await h.confirm(user=USER_ID)
    assert h.db.premium[USER_ID]["guild"] == []
    assert h.db.data[GUILD_ID]["welcome"] is None
    assert h.find_embed(contains="The server no longer has premium.")


async def test_premium_slot_limit(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    h.db.premium[USER_ID] = {"guild": [5], "expiry": None}

    await h.guild_message("=premiumassign", author=USER_ID)
    assert h.find_embed(contains="You have reached the maximum number of slots")
    assert h.db.premium[USER_ID]["guild"] == [5]


async def test_owner_has_unlimited_premium_slots(h: Any, premium_enabled: None) -> None:
    h.setup_guild()
    await h.guild_message("=premiumassign", author=OWNER_ID)
    assert h.db.premium[OWNER_ID]["guild"] == [GUILD_ID]
