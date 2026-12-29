from __future__ import annotations

from typing import Any

import pytest

from conftest import (
    CATEGORY_CH,
    GENERAL_CH,
    GUILD_ID,
    LOG_CH,
    MOD_ID,
    MOD_ROLE,
    OTHER_GUILD_ID,
    OWNER_ID,
    PING_ROLE,
    TICKET_CH,
    USER_ID,
    custom_ids,
    field,
)

VIEW_CHANNEL = 0x400


async def test_setup(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.guild_message("=setup")

    created = h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert len(created) == 2

    category, log = created
    assert category.body["name"] == "ModMail"
    assert category.body["type"] == 4
    overwrites = category.body["permission_overwrites"]
    assert len(overwrites) == 1
    assert int(overwrites[0]["id"]) == GUILD_ID
    assert int(overwrites[0]["deny"]) & VIEW_CHANNEL
    assert int(overwrites[0]["allow"]) == 0

    row = h.db.data[GUILD_ID]
    assert log.body["name"] == "modmail-log"
    assert log.body["type"] == 0
    assert int(log.body["parent_id"]) == row["category"]
    assert row["logging"] is not None and row["logging"] != row["category"]
    assert h.redis.get_json(f"channel:{row['category']}")["type"] == 4

    assert h.http.sent(GENERAL_CH)[0].embed["description"] == "Setting up..."
    assert h.http.edits(GENERAL_CH)[0].embed["title"] == "Premium"
    done = h.find_embed(title="Setup", channel=GENERAL_CH)
    assert "`=accessrole [roles]`" in done["description"]


async def test_setup_grants_existing_access_roles(h: Any) -> None:
    h.setup_guild(configured=False)
    h.db.set_data(GUILD_ID, accessrole=[MOD_ROLE])
    await h.guild_message("=setup")

    overwrites = h.http.find("POST", "/channels$")[0].body["permission_overwrites"]
    by_id = {int(x["id"]): x for x in overwrites}
    assert set(by_id) == {GUILD_ID, MOD_ROLE}
    assert int(by_id[MOD_ROLE]["allow"]) & VIEW_CHANNEL
    assert int(by_id[MOD_ROLE]["type"]) == 0


async def test_setup_twice(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=setup")

    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert h.http.edits(GENERAL_CH)[0].embed["description"] == "The bot has already been set up."


async def test_setup_requires_administrator(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.guild_message("=setup", author=USER_ID)

    embed = h.find_embed(title="Permission Denied")
    assert "Administrator" in embed["description"]
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")


async def test_commands_require_setup(h: Any) -> None:
    h.setup_guild(configured=False)
    for command in ("viewconfig", "anonymous", "commandonly", "closeall", "viewblacklist"):
        h.http.calls.clear()
        await h.guild_message(f"={command}")
        assert h.find_embed(contains="Your server has not been set up yet. Use `=setup` first.")
        assert len(h.http.sent()) == 1, command


async def test_prefix_view(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=prefix", author=USER_ID)
    assert h.find_embed(contains="The prefix for this server is `=`.")


async def test_prefix_change(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=prefix !")

    assert h.find_embed(contains="Successfully changed the prefix to `!`.")
    assert h.db.data[GUILD_ID]["prefix"] == "!"
    assert h.redis.kv[f"prefix:{GUILD_ID}"] == b"!"

    h.http.calls.clear()
    await h.guild_message("=invite")
    assert h.http.calls == []
    await h.guild_message("!invite")
    assert h.find_embed(title="Invite Link")

    await h.guild_message("!setprefix =")
    assert h.find_embed(contains="Successfully changed the prefix to `=`.")
    assert h.db.data[GUILD_ID]["prefix"] is None
    assert h.redis.kv[f"prefix:{GUILD_ID}"] == b""


async def test_prefix_change_validation(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=prefix 12345678901")
    assert h.find_embed(contains="The chosen prefix is too long.")

    await h.guild_message("=prefix !", author=USER_ID)
    assert "Administrator" in h.find_embed(title="Permission Denied")["description"]
    assert h.db.data.get(GUILD_ID, {}).get("prefix") is None


async def test_category(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=category Tickets")
    assert h.find_embed(contains="A ModMail category already exists.")

    del h.redis.kv[f"channel:{CATEGORY_CH}"]
    await h.guild_message("=category Support Tickets")

    created = h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert len(created) == 1
    assert created[0].body["name"] == "Support Tickets"
    assert created[0].body["type"] == 4
    assert {int(x["id"]) for x in created[0].body["permission_overwrites"]} == {
        GUILD_ID,
        MOD_ROLE,
    }
    assert h.db.data[GUILD_ID]["category"] not in (None, CATEGORY_CH)
    assert h.find_embed(contains="Successfully created the category.")


async def test_category_default_name(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"channel:{CATEGORY_CH}"]
    await h.guild_message("=category")
    assert h.http.find("POST", "/channels$")[0].body["name"] == "ModMail"


async def test_category_name_too_long(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"channel:{CATEGORY_CH}"]
    await h.guild_message(f"=category {'a' * 101}")

    assert h.find_embed(contains="The category name cannot be longer than 100 characters")
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")


async def test_category_slash(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"channel:{CATEGORY_CH}"]
    await h.interaction("category", {"name": "Tickets"})

    assert h.http.find("POST", "/channels$")[0].body["name"] == "Tickets"


NEW_CATEGORY_CH = 1000000000000000090
SWAPPED = "New tickets will show up under Support Tickets."


def _fill_category(h: Any, count: int) -> None:
    for index in range(count):
        h.add_channel(
            GUILD_ID, 1000000000000000100 + index, f"filler-{index}", parent_id=NEW_CATEGORY_CH
        )


def _parent(h: Any, channel: int) -> int:
    return int(h.redis.get_json(f"channel:{channel}")["parent_id"])


@pytest.mark.parametrize(
    "argument", [str(NEW_CATEGORY_CH), f"<#{NEW_CATEGORY_CH}>", '"Support Tickets"']
)
async def test_category_replace(h: Any, argument: str) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    h.add_ticket()
    h.add_ticket(user_id=MOD_ID, channel_id=TICKET_CH + 1)
    await h.guild_message(f"=category {argument}")

    assert h.db.data[GUILD_ID]["category"] == NEW_CATEGORY_CH
    assert h.db.data[GUILD_ID]["logging"] == LOG_CH
    for channel in (LOG_CH, TICKET_CH, TICKET_CH + 1):
        assert _parent(h, channel) == NEW_CATEGORY_CH
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert h.find_embed(
        contains=f"Category swapped. Logging channel and all tickets moved. {SWAPPED}"
    )


async def test_category_replace_slash(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    await h.interaction("category", {"category": str(NEW_CATEGORY_CH)})

    assert h.db.data[GUILD_ID]["category"] == NEW_CATEGORY_CH
    assert _parent(h, LOG_CH) == NEW_CATEGORY_CH


async def test_category_replace_leaves_other_channels(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    h.add_channel(GUILD_ID, TICKET_CH, "notes", parent_id=CATEGORY_CH)
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert _parent(h, TICKET_CH) == CATEGORY_CH
    assert _parent(h, LOG_CH) == NEW_CATEGORY_CH


async def test_category_replace_tickets_over_limit(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    _fill_category(h, 48)
    h.add_ticket()
    h.add_ticket(user_id=MOD_ID, channel_id=TICKET_CH + 1)
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert h.db.data[GUILD_ID]["category"] == NEW_CATEGORY_CH
    assert _parent(h, LOG_CH) == NEW_CATEGORY_CH
    assert _parent(h, TICKET_CH) == CATEGORY_CH
    assert _parent(h, TICKET_CH + 1) == CATEGORY_CH
    assert h.find_embed(
        contains="Category swapped, logging channel moved. Old tickets were unable to be moved "
        f"due to the channel limit. {SWAPPED}"
    )


async def test_category_replace_tickets_at_limit(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    _fill_category(h, 48)
    h.add_ticket()
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert _parent(h, TICKET_CH) == NEW_CATEGORY_CH
    assert h.find_embed(contains="Logging channel and all tickets moved.")


async def test_category_replace_full(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    _fill_category(h, 50)
    h.add_ticket()
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert h.db.data[GUILD_ID]["category"] == CATEGORY_CH
    assert not h.http.find("PATCH", r"^/channels/[0-9]+$")
    assert h.find_embed(
        contains="Could not swap the category because it has too many channels to move the "
        "logging channel over. Choose another category or remove some channels."
    )


async def test_category_replace_without_logging(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, logging=None)
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    h.add_ticket()
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert _parent(h, TICKET_CH) == NEW_CATEGORY_CH
    assert _parent(h, LOG_CH) == CATEGORY_CH
    assert h.find_embed(contains=f"Category swapped. All tickets moved. {SWAPPED}")

    h.db.set_data(GUILD_ID, category=CATEGORY_CH)
    h.add_ticket(channel_id=TICKET_CH + 1)
    _fill_category(h, 49)
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert h.db.data[GUILD_ID]["category"] == NEW_CATEGORY_CH
    assert _parent(h, TICKET_CH + 1) == CATEGORY_CH
    assert h.find_embed(
        contains="Category swapped. Old tickets were unable to be moved due to the channel "
        f"limit. {SWAPPED}"
    )


async def test_category_replace_logging_already_inside(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    h.add_channel(GUILD_ID, LOG_CH, "modmail-log", parent_id=NEW_CATEGORY_CH)
    _fill_category(h, 49)
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert h.db.data[GUILD_ID]["category"] == NEW_CATEGORY_CH
    assert not h.http.find("PATCH", r"^/channels/[0-9]+$")
    assert h.find_embed(contains="Logging channel and all tickets moved.")


async def test_category_replace_deleted_category(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"channel:{CATEGORY_CH}"]
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    await h.guild_message(f"=category {NEW_CATEGORY_CH}")

    assert h.db.data[GUILD_ID]["category"] == NEW_CATEGORY_CH
    assert _parent(h, LOG_CH) == NEW_CATEGORY_CH


async def test_category_replace_with_name(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    await h.interaction("category", {"category": str(NEW_CATEGORY_CH), "name": "Tickets"})

    assert h.find_embed(
        contains="Specify either an existing category or a name for a new one, not both."
    )
    assert h.db.data[GUILD_ID]["category"] == CATEGORY_CH
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")


async def test_category_replace_same_category(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=category {CATEGORY_CH}")

    assert h.find_embed(contains="That category is already the ModMail category.")
    assert not h.http.find("PATCH", r"^/channels/[0-9]+$")


async def test_category_replace_requires_administrator(h: Any) -> None:
    h.setup_guild()
    h.add_channel(GUILD_ID, NEW_CATEGORY_CH, "Support Tickets", type=4)
    await h.guild_message(f"=category {NEW_CATEGORY_CH}", author=USER_ID)

    assert "Administrator" in h.find_embed(title="Permission Denied")["description"]
    assert h.db.data[GUILD_ID]["category"] == CATEGORY_CH


@pytest.mark.parametrize("argument", [f"<@&{PING_ROLE}>", str(PING_ROLE), "Pingable"])
async def test_accessrole(h: Any, argument: str) -> None:
    h.setup_guild()
    await h.guild_message(f"=accessrole {argument}")

    assert h.db.data[GUILD_ID]["accessrole"] == [PING_ROLE]
    assert h.http.sent(GENERAL_CH)[0].embed["description"] == "Updating roles..."
    assert (
        h.http.edits(GENERAL_CH)[0].embed["description"] == "The role(s) are updated successfully."
    )

    assert h.http.find("DELETE", rf"^/channels/{CATEGORY_CH}/permissions/{MOD_ROLE}$")
    puts = h.http.find("PUT", rf"^/channels/{CATEGORY_CH}/permissions/")
    assert {int(x.path.split("/")[-1]) for x in puts} == {GUILD_ID, PING_ROLE}
    granted = [x for x in puts if x.path.endswith(str(PING_ROLE))][0]
    assert int(granted.body["allow"]) & VIEW_CHANNEL
    assert int(granted.body["type"]) == 0


async def test_accessrole_multiple_and_clear(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=accessrole {PING_ROLE} Staff")
    assert h.db.data[GUILD_ID]["accessrole"] == [PING_ROLE, MOD_ROLE]

    h.http.calls.clear()
    await h.guild_message("=modrole")
    assert h.db.data[GUILD_ID]["accessrole"] == [PING_ROLE, MOD_ROLE]
    prompt = h.http.sent(GENERAL_CH)[0]
    select = prompt.body["components"][0]["components"][0]
    assert select["type"] == 6
    assert select["custom_id"] == "config:accessrole"
    assert (select["min_values"], select["max_values"]) == (0, 10)
    assert [int(x["id"]) for x in select["default_values"]] == [PING_ROLE, MOD_ROLE]

    data = await h.component("config:accessrole", h.last_message_id(GENERAL_CH), values=[])
    assert h.callbacks(data)[0].body == {"type": 6}
    assert h.db.data[GUILD_ID]["accessrole"] == []
    result = h.http.find("PATCH", r"/messages/@original$")[0]
    assert result.embed["description"] == "The role(s) are updated successfully."
    assert result.body["components"] == []


async def test_accessrole_menu_requires_administrator(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=accessrole")
    data = await h.component(
        "config:accessrole", h.last_message_id(GENERAL_CH), user=MOD_ID, values=[str(PING_ROLE)]
    )

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert response["data"]["embeds"][0]["title"] == "Permission Denied"
    assert h.db.data[GUILD_ID]["accessrole"] == [MOD_ROLE]


async def test_accessrole_not_found(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=accessrole nosuchrole")
    assert h.find_embed(contains="The role(s) are not found. Please try again.")
    assert h.db.data[GUILD_ID]["accessrole"] == [MOD_ROLE]


async def test_accessrole_missing_bot_permission_on_category(h: Any) -> None:
    from conftest import http_error

    h.setup_guild()
    h.http.fail("PUT", "/permissions/", http_error(403, "Missing Permissions", 50013))
    await h.guild_message(f"=accessrole {PING_ROLE}")

    assert h.db.data[GUILD_ID]["accessrole"] == [PING_ROLE]
    assert "failed to be changed" in h.http.edits(GENERAL_CH)[0].embed["description"]


async def test_pingrole(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=pingrole everyone @here <@&{PING_ROLE}>")
    assert h.db.data[GUILD_ID]["pingrole"] == [GUILD_ID, -1, PING_ROLE]
    assert h.find_embed(contains="The role(s) are updated successfully.")

    await h.guild_message("=pingrole nosuchrole")
    assert h.find_embed(contains="The role(s) are not found. Please try again.")
    assert h.db.data[GUILD_ID]["pingrole"] == [GUILD_ID, -1, PING_ROLE]

    h.http.calls.clear()
    await h.guild_message("=mentionrole")
    assert h.db.data[GUILD_ID]["pingrole"] == [GUILD_ID, -1, PING_ROLE]
    prompt = h.http.sent(GENERAL_CH)[0]
    assert custom_ids(prompt) == ["config:pingrole", "config:pingeveryone", "config:pinghere"]
    select = prompt.body["components"][0]["components"][0]
    assert [int(x["id"]) for x in select["default_values"]] == [PING_ROLE]
    assert [x["label"] for x in prompt.body["components"][1]["components"]] == [
        "@everyone: On",
        "@here: On",
    ]

    message_id = h.last_message_id(GENERAL_CH)
    data = await h.component("config:pinghere", message_id)
    assert h.db.data[GUILD_ID]["pingrole"] == [GUILD_ID, PING_ROLE]
    response = h.callbacks(data)[0].body
    assert response["type"] == 7
    assert response["data"]["components"][1]["components"][1]["label"] == "@here: Off"

    await h.component("config:pingrole", message_id, values=[str(MOD_ROLE)])
    assert h.db.data[GUILD_ID]["pingrole"] == [GUILD_ID, MOD_ROLE]

    await h.component("config:pingeveryone", message_id)
    await h.component("config:pingrole", message_id, values=[])
    assert h.db.data[GUILD_ID]["pingrole"] == []


async def test_logging_toggle(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=logging")
    assert h.db.data[GUILD_ID]["logging"] is None
    assert h.find_embed(contains="ModMail logging is disabled.")

    await h.guild_message("=logging")
    created = h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert len(created) == 1
    assert created[0].body["name"] == "modmail-log"
    assert int(created[0].body["parent_id"]) == CATEGORY_CH
    assert h.db.data[GUILD_ID]["logging"] not in (None, LOG_CH)
    assert h.find_embed(contains="ModMail logging is enabled.")


@pytest.mark.parametrize("argument", [f"<#{GENERAL_CH}>", str(GENERAL_CH), "general"])
async def test_logging_existing_channel(h: Any, argument: str) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, logging=None)
    await h.guild_message(f"=logs {argument}")

    assert h.db.data[GUILD_ID]["logging"] == GENERAL_CH
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")


async def test_logging_without_category(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, logging=None)
    del h.redis.kv[f"channel:{CATEGORY_CH}"]
    await h.guild_message("=logging")
    assert h.find_embed(contains="Your server does not have a ModMail category yet.")


async def test_toggles(h: Any) -> None:
    h.setup_guild()

    await h.guild_message("=commandonly")
    assert h.db.data[GUILD_ID]["commandonly"] is True
    assert h.find_embed(contains="Command only mode is enabled.")
    await h.guild_message("=commandrequired")
    assert h.db.data[GUILD_ID]["commandonly"] is False
    assert h.find_embed(contains="Command only mode is disabled.")

    await h.guild_message("=blocktimeout")
    assert h.db.data[GUILD_ID]["blocktimeout"] is True
    assert h.find_embed(contains="Timed out members are blocked from messaging ModMail.")
    await h.guild_message("=timeoutblock")
    assert h.db.data[GUILD_ID]["blocktimeout"] is False
    assert h.find_embed(contains="Timed out members are allowed to continue messaging ModMail.")
    await h.guild_message("=blocktimeout true")
    assert h.db.data[GUILD_ID]["blocktimeout"] is True

    await h.guild_message("=anonymous")
    assert h.db.data[GUILD_ID]["anonymous"] is True
    assert h.find_embed(contains="Anonymous messaging is enabled.")
    await h.guild_message("=anonymous")
    assert h.db.data[GUILD_ID]["anonymous"] is False
    assert h.find_embed(contains="Anonymous messaging is disabled.")

    await h.guild_message("=toggle on holiday")
    assert h.db.data[GUILD_ID]["toggle"] == "on holiday"
    assert h.find_embed(contains="Ticket creation is disabled.")
    await h.guild_message("=enable")
    assert h.db.data[GUILD_ID]["toggle"] is None
    assert h.find_embed(contains="Ticket creation is enabled.")
    await h.guild_message("=disable")
    assert h.db.data[GUILD_ID]["toggle"] == ""


async def test_premium_configuration(h: Any) -> None:
    h.setup_guild()

    await h.guild_message("=greetingmessage Hello {username}!")
    assert h.db.data[GUILD_ID]["welcome"] == "Hello {username}!"
    assert h.find_embed(contains="The greeting message is set successfully.")
    await h.guild_message("=welcomemessage")
    assert h.db.data[GUILD_ID]["welcome"] is None

    await h.guild_message("=closingmessage Bye {usermention}")
    assert h.db.data[GUILD_ID]["goodbye"] == "Bye {usermention}"
    assert h.find_embed(contains="The closing message is set successfully.")

    await h.guild_message("=aiprompt Be brief.")
    assert h.db.data[GUILD_ID]["aiprompt"] == "Be brief."
    assert h.find_embed(contains="The AI prompt is set successfully.")

    await h.guild_message("=loggingplus")
    assert h.db.data[GUILD_ID]["loggingplus"] == 1
    assert h.find_embed(contains="Advanced logging is enabled with AI summary.")
    await h.guild_message("=loggingplus")
    assert h.db.data[GUILD_ID]["loggingplus"] == 2
    assert h.find_embed(contains="Advanced logging is enabled without AI summary.")
    await h.guild_message("=advancedlogs")
    assert h.db.data[GUILD_ID]["loggingplus"] == 0
    assert h.find_embed(contains="Advanced logging is disabled.")


async def test_premium_configuration_is_gated(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAIN_SERVER", str(OTHER_GUILD_ID))
    h.setup_guild()

    await h.guild_message("=greetingmessage Hello")
    assert h.find_embed(contains="This server does not have premium.")
    assert h.db.data[GUILD_ID]["welcome"] is None

    h.db.premium[OWNER_ID] = {"guild": [GUILD_ID], "expiry": None}
    await h.guild_message("=greetingmessage Hello")
    assert h.db.data[GUILD_ID]["welcome"] == "Hello"


async def test_configuration_requires_administrator(h: Any) -> None:
    h.setup_guild()
    for command in ("anonymous", "commandonly", "toggle", "viewconfig", "logging", "pingrole"):
        h.http.calls.clear()
        await h.guild_message(f"={command}", author=MOD_ID)
        assert h.find_embed(title="Permission Denied"), command
    assert h.db.data[GUILD_ID]["anonymous"] is False


async def test_viewconfig(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(
        GUILD_ID,
        pingrole=[-1, GUILD_ID, PING_ROLE],
        loggingplus=2,
        anonymous=True,
        toggle="",
        welcome="Hello",
        aiprompt="p" * 1200,
    )
    await h.guild_message("=viewconfig")

    embed = h.find_embed(title="Server Configurations")
    assert field(embed, "Prefix") == "="
    assert field(embed, "Category") == "ModMail"
    assert field(embed, "Access Roles") == f"<@&{MOD_ROLE}>"
    assert field(embed, "Ping Roles") == f"@here @everyone <@&{PING_ROLE}>"
    assert field(embed, "Logging") == f"<#{LOG_CH}>"
    assert field(embed, "Advanced Logging") == "Enabled without AI summary"
    assert field(embed, "Anonymous Messaging") == "Enabled"
    assert field(embed, "Command Only") == "Disabled"
    assert field(embed, "Block Timed Out Members") == "Disabled"
    assert field(embed, "Ticket Creation") == "Disabled (No reason was provided.)"
    assert field(embed, "Greeting Message") == "Hello"
    assert field(embed, "Closing Message") == "*Not set*"
    assert field(embed, "AI Prompt") == "p" * 997 + "..."
