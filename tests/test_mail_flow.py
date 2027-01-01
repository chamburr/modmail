from __future__ import annotations

import re

from typing import Any

import pytest

from conftest import (
    BASE_URI,
    BOT_ID,
    CATEGORY_CH,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    LOG_CH,
    MOD_ID,
    OTHER_GUILD_ID,
    OWNER_ID,
    PING_ROLE,
    TICKET_CH,
    USER_ID,
    USERS,
    custom_ids,
    field,
    http_error,
)

TOPIC = f"ModMail Channel {USER_ID} {DM_CH} (Please do not change this)"
FUTURE = "2099-01-01T00:00:00+00:00"
PAST = "2020-01-01T00:00:00+00:00"


def bot_embed_message(channel: int, message_id: int, **embed: Any) -> dict[str, Any]:
    return {
        "id": str(message_id),
        "channel_id": str(channel),
        "author": USERS[BOT_ID],
        "content": "",
        "timestamp": "2024-01-01T00:00:00.000000+00:00",
        "edited_timestamp": None,
        "tts": False,
        "mention_everyone": False,
        "mentions": [],
        "mention_roles": [],
        "attachments": [],
        "embeds": [dict(embed, type="rich")],
        "pinned": False,
        "type": 0,
    }


def previous_conversation(h: Any, guild: int = GUILD_ID, name: str = "Test Server") -> None:
    h.http.history[DM_CH] = [
        bot_embed_message(
            DM_CH,
            900,
            title="Message Sent",
            description="earlier",
            footer={"text": f"{name} | {guild}"},
        )
    ]


def new_ticket_channel(h: Any) -> int:
    created = h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert len(created) == 1, h.http.calls
    assert created[0].body["topic"] == TOPIC
    return h.db.data and int(
        [
            k.split(":")[1]
            for k, v in h.redis.kv.items()
            if k.startswith("channel:") and TOPIC.encode() in v
        ][0]
    )


async def test_first_dm_shows_server_selection(h: Any) -> None:
    h.setup_guild()
    h.add_guild(OTHER_GUILD_ID, name="Other Server")
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID), str(OTHER_GUILD_ID), "5"])
    await h.dm_message("I need help")

    assert h.http.sent(DM_CH)[0].embed["description"] == "Loading servers..."
    menu_id = h.last_message_id(DM_CH)

    edit = h.http.edits(DM_CH)[0]
    assert edit.embed["title"] == "Select Server"
    select = edit.body["components"][0]["components"][0]
    assert select["type"] == 3
    assert select["custom_id"] == "selection:choose"
    assert [x["label"] for x in select["options"]] == ["Test Server", "Other Server"]
    assert select["options"][0]["value"] == str(GUILD_ID)
    assert select["options"][0]["description"] == "Create a new ticket."
    assert len(edit.body["components"]) == 1
    assert h.http.reactions(DM_CH) == []

    menu = h.menu(DM_CH, menu_id)
    assert menu["kind"] == "selection"
    assert menu["data"]["msg"]["content"] == "I need help"
    assert not h.http.find("POST", "/guilds/")


async def test_server_selection_marks_existing_ticket(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID)])
    await h.dm_message("hello again")

    select = h.http.edits(DM_CH)[0].body["components"][0]["components"][0]
    assert select["options"][0]["description"] == "Existing ticket."


async def test_selecting_a_server_creates_the_ticket(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, pingrole=[GUILD_ID, -1, PING_ROLE])
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID)])
    await h.dm_message("I need help")
    menu_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    data = await h.component(
        "selection:choose", menu_id, DM_CH, user=USER_ID, guild=None, values=[str(GUILD_ID)]
    )

    assert h.callbacks(data)[0].body == {"type": 6}
    assert h.http.find("DELETE", rf"^/channels/{DM_CH}/messages/{menu_id}$")
    assert h.menu(DM_CH, menu_id) is None
    assert h.redis.members("menu_keys") == set()

    created = h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert len(created) == 1
    assert created[0].body["name"] == "alice"
    assert created[0].body["type"] == 0
    assert int(created[0].body["parent_id"]) == CATEGORY_CH
    assert created[0].body["topic"] == TOPIC
    ticket = new_ticket_channel(h)

    log = h.http.sent(LOG_CH)
    assert len(log) == 1
    assert log[0].embed["title"] == "New Ticket"
    assert log[0].embed["footer"]["text"] == f"alice | {USER_ID}"

    opened, received = h.http.sent(ticket)
    assert opened.content == f"@everyone @here <@&{PING_ROLE}>"
    assert opened.embed["title"] == "New Ticket"
    assert custom_ids(opened) == ["ticket:close", "ticket:aclose", "ticket:blacklist"]
    assert "`=close [reason]`" in opened.embed["description"]
    assert field(opened.embed, "User") == f"<@{USER_ID}> ({USER_ID})"
    assert field(opened.embed, "Roles") == "*None*"

    assert received.embed["title"] == "Message Received"
    assert received.embed["description"] == "I need help"
    assert received.embed["footer"]["text"] == f"alice | {USER_ID}"
    assert "cdn.discordapp.com" in received.embed["footer"]["icon_url"]
    assert received.embed["color"] == 0x00FF00
    assert "timestamp" in received.embed

    confirmation = h.http.sent(DM_CH)
    assert len(confirmation) == 1
    assert confirmation[0].embed["title"] == "Message Sent"
    assert confirmation[0].embed["description"] == "I need help"
    assert confirmation[0].embed["footer"]["text"] == f"Test Server | {GUILD_ID}"


async def test_unverified_user_is_asked_to_log_in(h: Any) -> None:
    h.setup_guild()
    await h.dm_message("I need help")

    edit = h.http.edits(DM_CH)[0]
    assert "Please verify using the button below." in edit.embed["description"]
    assert custom_ids(edit) == [f"{BASE_URI}/login?redirect=/authorized"]
    pending = h.redis.get_json(f"user_select:{USER_ID}")
    assert pending["message"]["content"] == "I need help"
    assert int(pending["msg"]["id"]) == h.last_message_id(DM_CH)


async def test_server_list_fetched_with_oauth_token(h: Any) -> None:
    h.setup_guild()
    await h.redis.set(f"user_token:{USER_ID}", "access-token")
    h.http.user_guilds = [{"id": str(GUILD_ID), "name": "Test Server"}, {"id": "5", "name": "x"}]
    await h.dm_message("I need help")

    assert h.http.find("GET", r"^/users/@me/guilds$")
    for _, kwargs in h.session.gets:
        assert kwargs["headers"]["Authorization"] == "Bearer access-token"
    assert h.redis.get_json(f"user_guilds:{USER_ID}") == [str(GUILD_ID), "5"]
    edit = h.http.edits(DM_CH)[0]
    assert edit.embed["title"] == "Select Server"
    select = edit.body["components"][0]["components"][0]
    assert [x["label"] for x in select["options"]] == ["Test Server"]


async def test_no_shared_server(h: Any) -> None:
    h.redis.put_json(f"user_guilds:{USER_ID}", ["5"])
    await h.dm_message("I need help")
    assert h.find_embed(contains="No server found.", channel=DM_CH)


async def test_returning_user_gets_confirmation(h: Any) -> None:
    h.setup_guild()
    previous_conversation(h)
    await h.dm_message("me again")

    assert h.http.find("GET", rf"^/channels/{DM_CH}/messages$")
    sent = h.http.sent(DM_CH)
    assert len(sent) == 1
    assert sent[0].embed["title"] == "Confirmation"
    assert f"**Test Server** (ID: {GUILD_ID})" in sent[0].embed["description"]
    assert "=confirmation" in sent[0].embed["footer"]["text"]
    assert custom_ids(sent[0]) == [
        "confirmation:send",
        "confirmation:switch",
        "confirmation:cancel",
        "confirmation:disable",
    ]

    menu = h.menu(DM_CH, h.last_message_id(DM_CH))
    assert menu["kind"] == "confirmation"
    assert menu["data"]["guild"] == GUILD_ID
    assert menu["data"]["msg"]["content"] == "me again"
    assert not h.http.find("POST", "/guilds/")


async def test_confirming_sends_the_message(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    previous_conversation(h)
    await h.dm_message("me again")
    menu_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    await h.component("confirmation:send", menu_id, DM_CH, user=USER_ID, guild=None)

    assert not h.http.find("POST", "/guilds/")
    assert h.http.sent(TICKET_CH)[0].embed["description"] == "me again"
    assert h.http.sent(DM_CH)[0].embed["title"] == "Message Sent"
    assert h.http.find("DELETE", rf"^/channels/{DM_CH}/messages/{menu_id}$")
    assert h.menu(DM_CH, menu_id) is None


async def test_cancelling_confirmation(h: Any) -> None:
    h.setup_guild()
    previous_conversation(h)
    await h.dm_message("me again")
    menu_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    data = await h.component("confirmation:cancel", menu_id, DM_CH, user=USER_ID, guild=None)

    response = h.callbacks(data)[0].body
    assert response["type"] == 7
    assert response["data"]["embeds"][0]["description"] == "Request cancelled successfully."
    assert response["data"]["components"] == []
    assert h.menu(DM_CH, menu_id) is None
    assert not h.http.sent()


async def test_confirming_and_disabling_confirmation(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    previous_conversation(h)
    await h.dm_message("me again")
    menu_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    await h.component("confirmation:disable", menu_id, DM_CH, user=USER_ID, guild=None)

    assert h.db.account[USER_ID]["confirmation"] is False
    assert h.http.sent(TICKET_CH)[0].embed["description"] == "me again"
    assert h.find_embed(contains="Confirmation messages are disabled.", channel=DM_CH)
    assert h.http.find("DELETE", rf"^/channels/{DM_CH}/messages/{menu_id}$")


async def test_switching_server_from_confirmation(h: Any) -> None:
    h.setup_guild()
    previous_conversation(h)
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID)])
    await h.dm_message("me again")
    menu_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    data = await h.component("confirmation:switch", menu_id, DM_CH, user=USER_ID, guild=None)

    response = h.callbacks(data)[0].body
    assert response["data"]["embeds"][0]["description"] == "Loading servers..."
    assert response["data"]["components"] == []
    assert [x.embed["title"] for x in h.http.edits(DM_CH)] == ["Select Server"]
    assert h.menu(DM_CH, menu_id) is None or h.menu(DM_CH, menu_id)["kind"] == "selection"


async def test_confirmation_rejects_unknown_menus(h: Any) -> None:
    h.setup_guild()
    previous_conversation(h)
    await h.dm_message("me again")
    menu_id = h.last_message_id(DM_CH)
    h.http.calls.clear()

    data = await h.component("confirmation:send", 12345, DM_CH, user=USER_ID, guild=None)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert response["data"]["flags"] == 64
    assert response["data"]["embeds"][0]["description"] == "This menu has expired."
    assert len(h.http.calls) == 1
    assert h.menu(DM_CH, menu_id)["kind"] == "confirmation"


async def test_confirmation_disabled_sends_immediately(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    previous_conversation(h)
    h.db.account[USER_ID] = {"confirmation": False, "token": None}
    await h.dm_message("straight through")

    assert h.http.sent(TICKET_CH)[0].embed["description"] == "straight through"
    assert [x.embed["title"] for x in h.http.sent(DM_CH)] == ["Message Sent"]


async def test_default_server(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    await h.dm_message("hello")

    assert not h.http.find("GET", rf"^/channels/{DM_CH}/messages$")
    ticket = new_ticket_channel(h)
    assert [x.embed["title"] for x in h.http.sent(ticket)] == ["New Ticket", "Message Received"]
    assert [x.embed["title"] for x in h.http.sent(DM_CH)] == ["Message Sent"]


async def test_attachments_from_user(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    await h.dm_message("see attached", attachments=["cat.png", "log.txt"])

    dm = h.http.sent(DM_CH)[0]
    assert dm.files == ["cat.png", "log.txt"]
    assert dm.embed["title"] == "Message Sent"

    relayed = h.http.sent(TICKET_CH)[0]
    assert relayed.files == ["cat.png", "log.txt"]
    assert field(relayed.embed, "Attachment 1").endswith("/cat.png")
    assert field(relayed.embed, "Attachment 2").endswith("/log.txt")


async def test_empty_message_with_attachment(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    await h.dm_message("", attachments=["cat.png"])
    assert h.http.sent(TICKET_CH)[0].files == ["cat.png"]


async def test_oversized_attachment_does_not_open_ticket(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    await h.dm_message("big one", attachments={"video.mp4": 20 * 1024 * 1024 + 1})

    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    dm = h.http.sent(DM_CH)
    assert len(dm) == 1
    assert "at most 20 MB" in dm[0].embed["description"]


async def test_oversized_attachment_skips_confirmation(h: Any) -> None:
    h.setup_guild()
    previous_conversation(h)
    await h.dm_message("big one", attachments={"video.mp4": 20 * 1024 * 1024 + 1})

    dm = h.http.sent(DM_CH)
    assert len(dm) == 1
    assert "at most 20 MB" in dm[0].embed["description"]


async def test_oversized_attachment_in_existing_ticket(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    await h.dm_message("", attachments={"ok.png": 4, "video.mp4": 20 * 1024 * 1024 + 1})

    assert not h.http.sent(TICKET_CH)
    assert "at most 20 MB" in h.http.sent(DM_CH)[0].embed["description"]


async def test_payload_too_large_removes_new_ticket(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.http.fail(
        "POST",
        rf"^/channels/{DM_CH}/messages$",
        http_error(413, "Request entity too large", 40005),
        uploads=True,
    )
    await h.dm_message("many files", attachments=["a.png", "b.png"])

    assert len(h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")) == 1
    assert len(h.http.find("DELETE", r"^/channels/\d+$")) == 1
    assert "Message Received" not in [x.get("title") for x in h.http.embeds()]
    assert "too large to send" in h.http.sent(DM_CH)[-1].embed["description"]


async def test_payload_too_large_keeps_existing_ticket(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    h.http.fail(
        "POST",
        rf"^/channels/{DM_CH}/messages$",
        http_error(400, "Request entity too large", 40005),
        uploads=True,
    )
    await h.dm_message("many files", attachments=["a.png", "b.png"])

    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert not h.http.sent(TICKET_CH)
    assert "too large to send" in h.http.sent(DM_CH)[-1].embed["description"]


async def test_reply_type_dm_is_forwarded(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    await h.dm_message(
        "replying", type=19, message_reference={"message_id": "5", "channel_id": str(DM_CH)}
    )
    assert h.http.sent(TICKET_CH)[0].embed["description"] == "replying"


async def test_dm_with_sticker_and_modern_fields(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    await h.dm_message(
        "hi",
        sticker_items=[{"id": "9", "name": "wave", "format_type": 1}],
        channel_type=1,
        position=3,
        nonce="123",
        referenced_message=None,
    )
    assert h.http.sent(TICKET_CH)[0].embed["description"] == "hi"


async def test_stickers_are_relayed(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    await h.dm_message(
        "",
        sticker_items=[
            {"id": "9", "name": "Wave", "format_type": 1},
            {"id": "10", "name": "Dance", "format_type": 4},
        ],
    )

    for call in (h.http.sent(TICKET_CH)[0], h.http.sent(DM_CH)[0]):
        assert [x["value"] for x in call.embed["fields"] if x["name"] == "Sticker"] == [
            "Wave",
            "Dance",
        ]
        assert call.embed["image"]["url"].endswith("/stickers/9.png")

    h.http.calls.clear()
    await h.guild_message(
        "",
        author=MOD_ID,
        channel=TICKET_CH,
        sticker_items=[{"id": "11", "name": "Lottie", "format_type": 3}],
    )
    relayed = h.http.sent(DM_CH)[0].embed
    assert field(relayed, "Sticker") == "Lottie"
    assert "image" not in relayed


async def test_greeting_message(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.db.set_data(GUILD_ID, welcome="Hi {username} ({userid}) {usermention}")
    await h.dm_message("hello")

    greeting, sent = h.http.sent(DM_CH)
    assert greeting.embed["title"] == "Greeting Message"
    assert greeting.embed["description"] == f"Hi alice ({USER_ID}) <@{USER_ID}>"
    assert sent.embed["title"] == "Message Sent"


async def test_command_only_changes_new_ticket_text(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.db.set_data(GUILD_ID, commandonly=True)
    await h.dm_message("hello")
    assert h.find_embed(title="New Ticket", contains="(Command only mode enabled)")


async def test_ticket_channel_named_after_id_when_name_is_unusable(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    USERS[USER_ID]["username"] = "!!!"
    try:
        await h.dm_message("hello")
    finally:
        USERS[USER_ID]["username"] = "alice"
    assert str(h.http.find("POST", "/guilds/")[0].body["name"]) == str(USER_ID)


async def test_user_roles_listed_on_new_ticket(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.http.members[(GUILD_ID, USER_ID)]["roles"] = [str(PING_ROLE)]
    await h.dm_message("hello")
    embed = h.find_embed(title="New Ticket", contains="Type a message in this channel")
    assert field(embed, "Roles") == f"<@&{PING_ROLE}>"


@pytest.mark.parametrize(
    "case, expected",
    [
        ("left", "You are not in that server, and the message is not sent."),
        ("no_category", "A ModMail category is not found."),
        ("blacklisted", "That server has blacklisted you from sending a message there."),
        ("role_blacklisted", "That server has blacklisted you from sending a message there."),
        ("timed_out", "You are timed out in that server and cannot send a message there."),
        ("disabled", "on holiday"),
        ("disabled_no_reason", "No reason was provided."),
        ("channel_limit", "maximum number of active tickets"),
        ("http_error", "An HTTPException error occurred."),
    ],
)
async def test_ticket_cannot_be_created(
    h: Any, monkeypatch: pytest.MonkeyPatch, case: str, expected: str
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()

    if case == "left":
        del h.http.members[(GUILD_ID, USER_ID)]
    elif case == "no_category":
        del h.redis.kv[f"channel:{CATEGORY_CH}"]
    elif case == "blacklisted":
        h.db.set_data(GUILD_ID, blacklist=[USER_ID])
    elif case == "role_blacklisted":
        h.db.set_data(GUILD_ID, blacklistrole=[PING_ROLE])
        h.http.members[(GUILD_ID, USER_ID)]["roles"] = [str(PING_ROLE)]
    elif case == "timed_out":
        h.db.set_data(GUILD_ID, blocktimeout=True)
        h.http.members[(GUILD_ID, USER_ID)]["communication_disabled_until"] = FUTURE
    elif case == "disabled":
        h.db.set_data(GUILD_ID, toggle="on holiday")
    elif case == "disabled_no_reason":
        h.db.set_data(GUILD_ID, toggle="")
    elif case == "channel_limit":
        h.http.fail("POST", "/guilds/", http_error(400, "Maximum number of channels reached"))
    elif case == "http_error":
        h.http.fail("POST", "/guilds/", http_error(400, "Something else"))

    await h.dm_message("hello")

    assert h.find_embed(contains=expected, channel=DM_CH)
    assert not h.has_embed(title="Message Sent")
    assert not h.has_embed(title="Message Received")


async def test_disabled_tickets_still_reach_an_open_ticket(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, toggle="closed")
    await h.dm_message("hello")
    assert h.http.sent(TICKET_CH)[0].embed["title"] == "Message Received"


async def test_default_server_not_found(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", "5")
    h.redis.put_json(f"user_guilds:{USER_ID}", [])
    await h.dm_message("hello")
    assert h.http.sent(DM_CH)


async def test_banned_user_dm(h: Any) -> None:
    h.setup_guild()
    await h.bot.state.sadd("banned_users", USER_ID)
    await h.dm_message("hello")
    assert [x.embed["description"] for x in h.http.sent(DM_CH)] == ["You are banned from this bot."]


async def test_dm_commands(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()

    await h.dm_message(f"=send {GUILD_ID} direct message")
    assert h.http.sent(TICKET_CH)[0].embed["description"] == "direct message"
    assert h.http.sent(DM_CH)[0].embed["title"] == "Message Sent"

    h.http.calls.clear()
    await h.dm_message("=send 5 hello")
    assert h.find_embed(title="Invalid Arguments", channel=DM_CH)


async def test_new_command(h: Any) -> None:
    h.setup_guild()
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID)])
    await h.dm_message("=new a fresh question")

    assert h.http.sent(DM_CH)[0].embed["description"] == "Loading servers..."
    assert h.http.edits(DM_CH)[0].embed["title"] == "Select Server"
    menu_id = h.last_message_id(DM_CH)
    assert h.menu(DM_CH, menu_id)["data"]["msg"]["content"] == "a fresh question"

    h.http.calls.clear()
    await h.component(
        "selection:choose", menu_id, DM_CH, user=USER_ID, guild=None, values=[str(GUILD_ID)]
    )
    assert h.find_embed(title="Message Received")["description"] == "a fresh question"


async def test_confirmation_command(h: Any) -> None:
    await h.dm_message("=confirmation")
    assert h.db.account[USER_ID]["confirmation"] is False
    assert h.find_embed(contains="Confirmation messages are disabled.")
    assert (
        "`=new <message>`"
        in h.find_embed(contains="Confirmation messages are disabled.")["description"]
    )

    await h.dm_message("=confirmation")
    assert h.db.account[USER_ID]["confirmation"] is True
    assert h.find_embed(contains="Confirmation messages are enabled.")


async def test_staff_message_is_relayed(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.guild_message("How can we help?", author=MOD_ID, channel=TICKET_CH)

    assert h.http.find("GET", rf"^/guilds/{GUILD_ID}/members/{USER_ID}$")

    dm = h.http.sent(DM_CH)
    assert len(dm) == 1
    assert dm[0].embed["title"] == "Message Received"
    assert dm[0].embed["description"] == "How can we help?"
    assert dm[0].embed["author"]["name"] == "moderator"
    assert "cdn.discordapp.com" in dm[0].embed["author"]["icon_url"]
    assert dm[0].embed["footer"]["text"] == f"Test Server | {GUILD_ID}"
    assert dm[0].embed["color"] == 0xFF4500

    echo = h.http.sent(TICKET_CH)
    assert len(echo) == 1
    assert echo[0].embed["title"] == "Message Sent"
    assert echo[0].embed["author"]["name"] == "moderator"
    assert echo[0].embed["footer"]["text"] == f"alice | {USER_ID}"

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}/messages/{data['id']}$")


async def test_staff_message_with_attachments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("", author=MOD_ID, channel=TICKET_CH, attachments=["fix.png"])

    assert h.http.sent(DM_CH)[0].files == ["fix.png"]
    echo = h.http.sent(TICKET_CH)[0]
    assert echo.files == ["fix.png"]
    assert field(echo.embed, "Attachment 1").endswith("/fix.png")


async def test_staff_oversized_attachment_is_rejected(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.guild_message(
        "", author=MOD_ID, channel=TICKET_CH, attachments={"video.mp4": 20 * 1024 * 1024 + 1}
    )

    assert not h.http.sent(DM_CH)
    assert "at most 20 MB" in h.http.sent(TICKET_CH)[0].embed["description"]
    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}/messages/{data['id']}$")


async def test_staff_payload_too_large_is_reported(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.http.fail(
        "POST", rf"^/channels/{DM_CH}/messages$", http_error(413, "Request entity too large", 40005)
    )
    await h.guild_message("", author=MOD_ID, channel=TICKET_CH, attachments=["fix.png"])

    echo = h.http.sent(TICKET_CH)
    assert len(echo) == 1
    assert "too large to send" in echo[0].embed["description"]


async def test_anonymous_mode(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, anonymous=True)
    await h.guild_message("hello", author=MOD_ID, channel=TICKET_CH)

    assert "author" not in h.http.sent(DM_CH)[0].embed
    assert h.http.sent(TICKET_CH)[0].embed["author"]["name"] == "moderator (Anonymous)"


async def test_command_only_mode(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, commandonly=True)

    await h.guild_message("staff chatter", author=MOD_ID, channel=TICKET_CH)
    assert h.http.calls == []

    await h.guild_message("=reply hello", author=MOD_ID, channel=TICKET_CH)
    assert h.http.sent(DM_CH)[0].embed["description"] == "hello"


async def test_prefixed_messages_in_ticket_are_not_relayed(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=this is staff discussion", author=MOD_ID, channel=TICKET_CH)
    await h.guild_message(f"<@{BOT_ID}> not a command", author=MOD_ID, channel=TICKET_CH)
    assert h.http.calls == []


async def test_messages_outside_tickets_are_ignored(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("just chatting", author=MOD_ID)
    assert h.http.calls == []


async def test_reply_commands(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()

    await h.guild_message("=reply named", author=MOD_ID, channel=TICKET_CH)
    assert h.http.sent(DM_CH)[0].embed["description"] == "named"
    assert h.http.sent(DM_CH)[0].embed["author"]["name"] == "moderator"

    h.http.calls.clear()
    await h.guild_message("=ar anonymous", author=MOD_ID, channel=TICKET_CH)
    assert h.http.sent(DM_CH)[0].embed["description"] == "anonymous"
    assert "author" not in h.http.sent(DM_CH)[0].embed
    assert h.http.sent(TICKET_CH)[0].embed["author"]["name"] == "moderator (Anonymous)"


async def test_reply_checks(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()

    await h.guild_message("=reply hi", author=MOD_ID)
    assert h.find_embed(contains="This channel is not a ModMail channel.", channel=GENERAL_CH)

    await h.guild_message("=reply hi", author=USER_ID, channel=TICKET_CH)
    assert h.find_embed(contains="You do not have access to this command.", channel=TICKET_CH)
    assert not h.http.sent(DM_CH)

    await h.guild_message("=reply", author=MOD_ID, channel=TICKET_CH)
    assert field(h.find_embed(title="Invalid Arguments"), "Usage") == "```=reply <message>```"


@pytest.mark.parametrize(
    "case, expected",
    [
        ("left", "The user was not found. Use `=close [reason]` to close this channel."),
        ("dms_closed", "The message could not be sent."),
        ("blacklisted", "That user is blacklisted from sending a message here."),
        ("role_blacklisted", "That user has a blacklisted role and cannot be sent a message here."),
    ],
)
async def test_staff_message_cannot_be_delivered(h: Any, case: str, expected: str) -> None:
    h.setup_guild()
    h.add_ticket()

    if case == "left":
        del h.http.members[(GUILD_ID, USER_ID)]
    elif case == "dms_closed":
        h.http.fail(
            "POST", rf"^/channels/{DM_CH}/messages$", http_error(403, "Cannot send messages", 50007)
        )
    elif case == "blacklisted":
        h.db.set_data(GUILD_ID, blacklist=[USER_ID])
    elif case == "role_blacklisted":
        h.db.set_data(GUILD_ID, blacklistrole=[PING_ROLE])
        h.http.members[(GUILD_ID, USER_ID)]["roles"] = [str(PING_ROLE)]

    await h.guild_message("hello", author=MOD_ID, channel=TICKET_CH)

    assert h.find_embed(contains=expected, channel=TICKET_CH)
    assert not h.has_embed(title="Message Sent")


async def test_banned_staff_member(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.bot.state.sadd("banned_users", MOD_ID)
    await h.guild_message("hello", author=MOD_ID, channel=TICKET_CH)
    assert h.find_embed(contains="You are banned from this bot.", channel=TICKET_CH)
    assert not h.http.sent(DM_CH)


async def test_close(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=close all sorted", author=MOD_ID, channel=TICKET_CH)

    assert h.http.sent(TICKET_CH)[0].embed["description"] == "Closing ticket..."
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")

    dm = h.http.sent(DM_CH)
    assert len(dm) == 1
    assert dm[0].embed["title"] == "Ticket Closed"
    assert dm[0].embed["description"] == "all sorted"
    assert dm[0].embed["author"]["name"] == "moderator"
    assert dm[0].embed["footer"]["text"] == f"Test Server | {GUILD_ID}"
    assert dm[0].embed["color"] == 0xFF0000

    log = h.http.sent(LOG_CH)
    assert len(log) == 1
    assert log[0].embed["title"] == "Ticket Closed"
    assert log[0].embed["description"] == "all sorted"
    assert log[0].embed["author"]["name"] == "moderator"
    assert log[0].embed["footer"]["text"] == f"alice | {USER_ID}"
    assert log[0].files == []


async def test_close_without_reason_and_alias(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=c", author=MOD_ID, channel=TICKET_CH)
    assert h.http.sent(DM_CH)[0].embed["description"] == "No reason was provided."


async def test_anonymous_close(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=aclose bye", author=MOD_ID, channel=TICKET_CH)

    assert "author" not in h.http.sent(DM_CH)[0].embed
    assert h.http.sent(LOG_CH)[0].embed["author"]["name"] == "moderator (Anonymous)"


async def test_silent_close(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, goodbye="Bye {username}")
    await h.guild_message("=silentclose spam", author=MOD_ID, channel=TICKET_CH)

    assert h.http.sent(TICKET_CH)[0].embed["description"] == "Closing ticket..."
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert not h.http.sent(DM_CH)

    log = h.http.sent(LOG_CH)
    assert len(log) == 1
    assert log[0].embed["title"] == "Ticket Closed"
    assert log[0].embed["description"] == "spam"
    assert log[0].embed["author"]["name"] == "moderator (Silent)"
    assert log[0].embed["footer"]["text"] == f"alice | {USER_ID}"


async def test_silent_close_with_advanced_logging(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, loggingplus=2)
    h.http.history[TICKET_CH] = [
        bot_embed_message(
            TICKET_CH,
            901,
            title="Message Received",
            description="It is broken",
            footer={"text": f"alice | {USER_ID}"},
        ),
    ]
    await h.guild_message("=silentclose", author=MOD_ID, channel=TICKET_CH)

    assert not h.http.sent(DM_CH)
    log = h.http.sent(LOG_CH)[0]
    assert log.files == [f"modmail_log_{USER_ID}.txt"]
    assert field(h.http.edits(LOG_CH)[0].embed, "Message Logs")


async def test_close_sends_closing_message(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, goodbye="Bye {username}")
    await h.guild_message("=close", author=MOD_ID, channel=TICKET_CH)

    closing, closed = h.http.sent(DM_CH)
    assert closing.embed["title"] == "Closing Message"
    assert closing.embed["description"] == "Bye alice"
    assert closed.embed["title"] == "Ticket Closed"


async def test_close_when_user_left(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    del h.http.members[(GUILD_ID, USER_ID)]
    await h.guild_message("=close", author=MOD_ID, channel=TICKET_CH)

    assert not h.http.sent(DM_CH)
    assert h.http.sent(LOG_CH)[0].embed["footer"]["text"] == f"alice | {USER_ID}"


async def test_close_when_user_has_dms_closed(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.http.fail("POST", rf"^/channels/{DM_CH}/messages$", http_error(403, "Cannot send", 50007))
    await h.guild_message("=close", author=MOD_ID, channel=TICKET_CH)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert h.http.sent(LOG_CH)[0].embed["title"] == "Ticket Closed"


async def test_close_without_logging(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, logging=None)
    await h.guild_message("=close", author=MOD_ID, channel=TICKET_CH)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert not h.http.sent(LOG_CH)


async def test_close_with_advanced_logging(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, loggingplus=2)
    h.http.history[TICKET_CH] = [
        h.message_payload("internal note", MOD_ID, TICKET_CH),
        bot_embed_message(
            TICKET_CH,
            902,
            title="Message Sent",
            description="We are on it",
            author={"name": "moderator (Anonymous)"},
            footer={"text": f"alice | {USER_ID}"},
        ),
        bot_embed_message(
            TICKET_CH,
            901,
            title="Message Received",
            description="It is broken",
            footer={"text": f"alice | {USER_ID}"},
            fields=[{"name": "Attachment 1", "value": "https://cdn.test/a.png", "inline": False}],
        ),
        bot_embed_message(TICKET_CH, 900, title="New Ticket", description="ignored"),
    ]
    await h.guild_message("=close done", author=MOD_ID, channel=TICKET_CH)

    log = h.http.sent(LOG_CH)[0]
    assert log.files == [f"modmail_log_{USER_ID}.txt"]
    assert log.embed["title"] == "Ticket Closed"

    edit = h.http.edits(LOG_CH)[0].embed
    link = field(edit, "Message Logs")
    assert link.startswith(f"{BASE_URI}/logs/{hex(LOG_CH)[2:]}-")
    assert len(link.split("/")[-1].split("-")) == 3
    assert field(edit, "AI Summary") is None


@pytest.mark.parametrize(
    "command, closing",
    [
        ("=close all sorted", "moderator (Action): Closed the ticket: all sorted"),
        ("=aclose", "moderator (Action): Closed the ticket: No reason was provided."),
        ("=silentclose spam", "moderator (Action): Closed the ticket silently: spam"),
    ],
)
async def test_close_adds_closing_line_to_transcript(h: Any, command: str, closing: str) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, loggingplus=1)
    h.bot.ai = object()
    prompts = []

    async def ai_generate(prompt: str) -> str:
        prompts.append(prompt)
        return "A summary."

    h.bot.ai_generate = ai_generate
    h.http.history[TICKET_CH] = [
        bot_embed_message(
            TICKET_CH,
            901,
            title="Message Received",
            description="It is broken",
            footer={"text": f"alice | {USER_ID}"},
        ),
    ]
    await h.guild_message(command, author=MOD_ID, channel=TICKET_CH)

    lines = prompts[0].split("Full transcript:\n")[1].strip().split("\n")
    assert len(lines) == 2
    assert lines[0].endswith("alice (User): It is broken")
    assert lines[1].endswith(closing)
    assert re.match(r"^\[[0-9-]{10} [0-9:]{8}\] [^\n#]* \((User|Staff|Comment|Action)\):", lines[1])
    assert field(h.http.edits(LOG_CH)[0].embed, "AI Summary") == "A summary."


async def test_generate_history(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.http.history[TICKET_CH] = [
        h.message_payload("internal note", MOD_ID, TICKET_CH),
        bot_embed_message(
            TICKET_CH,
            902,
            title="Message Sent",
            description="We are on it",
            author={"name": "moderator (Anonymous)"},
            footer={"text": f"alice | {USER_ID}"},
        ),
        bot_embed_message(
            TICKET_CH,
            901,
            title="Message Received",
            description="It is broken",
            footer={"text": f"alice | {USER_ID}"},
            fields=[{"name": "Attachment 1", "value": "https://cdn.test/a.png", "inline": False}],
        ),
        bot_embed_message(TICKET_CH, 900, title="New Ticket", description="ignored"),
    ]
    channel = await h.bot.get_channel(TICKET_CH)
    history = await h.bot.cogs["Core"].generate_history(channel)
    lines = history.strip().split("\n")

    assert len(lines) == 3
    assert lines[0].endswith("alice (User): It is broken (Attachment: https://cdn.test/a.png)")
    assert lines[1].endswith("moderator (Staff): We are on it")
    assert lines[2].endswith("moderator (Comment): internal note")
    parser = re.compile(
        r"^\[([0-9-]{10} [0-9:]{8})\] ([^\n#]*)#?([0-9]{0,4}) \((User|Staff|Comment|Action)\):"
    )
    assert all(parser.match(line) for line in lines), lines


async def test_closeall(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    second = 1000000000000000034
    h.add_channel(
        GUILD_ID,
        second,
        "bob",
        parent_id=CATEGORY_CH,
        topic=f"ModMail Channel {OWNER_ID} 1000000000000000041 (Please do not change this)",
    )
    await h.guild_message("=closeall spring clean", author=MOD_ID)
    assert h.find_embed(title="Confirmation", channel=GENERAL_CH)
    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    await h.confirm(user=MOD_ID)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert h.http.find("DELETE", rf"^/channels/{second}$")
    assert not h.http.find("DELETE", rf"^/channels/{GENERAL_CH}$")
    assert h.http.sent(DM_CH)[0].embed["description"] == "spring clean"
    assert h.http.sent(1000000000000000041)[0].embed["title"] == "Ticket Closed"
    assert len(h.http.sent(LOG_CH)) == 2
    assert h.find_embed(contains="All tickets are successfully closed.")


async def test_closeall_anonymous(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=closeall anonymous bye for now", author=MOD_ID)

    prompt = h.find_embed(title="Confirmation", channel=GENERAL_CH)
    assert prompt["description"] == "This will close every open ticket in this server anonymously."
    assert field(prompt, "Reason") == "bye for now"
    await h.confirm(user=MOD_ID)

    closed = h.http.sent(DM_CH)[0].embed
    assert "author" not in closed
    assert closed["description"] == "bye for now"
    assert h.http.sent(LOG_CH)[0].embed["author"]["name"] == "moderator (Anonymous)"
    assert h.find_embed(contains="All tickets are successfully closed anonymously.")


async def test_acloseall_alias(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=acloseall silent hours", author=MOD_ID)

    prompt = h.find_embed(title="Confirmation", channel=GENERAL_CH)
    assert prompt["description"] == "This will close every open ticket in this server anonymously."
    assert field(prompt, "Reason") == "silent hours"
    await h.confirm(user=MOD_ID)

    closed = h.http.sent(DM_CH)[0].embed
    assert "author" not in closed
    assert closed["description"] == "silent hours"
    assert h.http.sent(LOG_CH)[0].embed["author"]["name"] == "moderator (Anonymous)"
    assert h.find_embed(contains="All tickets are successfully closed anonymously.")


async def test_closeall_silent(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, goodbye="Bye {username}")
    await h.guild_message("=closeall SILENT raid cleanup", author=MOD_ID)

    prompt = h.find_embed(title="Confirmation", channel=GENERAL_CH)
    assert prompt["description"] == (
        "This will close every open ticket in this server without notifying the users."
    )
    assert field(prompt, "Reason") == "raid cleanup"
    await h.confirm(user=MOD_ID)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert not h.http.sent(DM_CH)
    log = h.http.sent(LOG_CH)[0].embed
    assert log["description"] == "raid cleanup"
    assert log["author"]["name"] == "moderator (Silent)"
    assert h.find_embed(contains="All tickets are successfully closed silently.")


async def test_closeall_silent_without_reason(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=closeall silent", author=MOD_ID)
    assert field(h.find_embed(title="Confirmation"), "Reason") == "No reason was provided."
    await h.confirm(user=MOD_ID)

    assert not h.http.sent(DM_CH)
    assert h.http.sent(LOG_CH)[0].embed["description"] == "No reason was provided."


async def test_closeall_slash_mode(h: Any) -> None:
    from utils import tools

    entry = [x for x in tools.build_slash_commands(h.bot) if x["name"] == "closeall"][0]
    assert [x["name"] for x in entry["options"]] == ["mode", "reason"]
    assert all(x["required"] is False for x in entry["options"])
    assert [x["value"] for x in entry["options"][0]["choices"]] == ["silent", "anonymous"]

    h.setup_guild()
    h.add_ticket()
    await h.interaction("closeall", {"mode": "silent", "reason": "raid cleanup"}, user=MOD_ID)
    await h.component("confirm:yes", h.last_message_id(0), user=MOD_ID)

    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert not h.http.sent(DM_CH)
    assert h.http.sent(LOG_CH)[0].embed["description"] == "raid cleanup"


async def test_close_requires_manage_channels(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.add_role(GUILD_ID, 1000000000000000021, "ModMail", permissions=0x400 | 0x800 | 0x4000)
    await h.guild_message("=close", author=MOD_ID, channel=TICKET_CH)

    assert "Manage Channels" in h.find_embed(title="Bot Missing Permissions")["description"]
    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")


async def test_blacklist_from_ticket(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=blacklist", author=MOD_ID, channel=TICKET_CH)
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]
    embed = h.find_embed(contains="The user is blacklisted successfully.")
    assert embed["title"] == "User Blacklisted"
    assert embed["author"]["name"] == "moderator"

    await h.guild_message("=whitelist", author=MOD_ID, channel=TICKET_CH)
    assert h.db.data[GUILD_ID]["blacklist"] == []
    assert "title" not in h.find_embed(contains="The user is whitelisted successfully.")


async def test_blacklist_of_another_user_from_ticket(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message(f"=blacklist {OWNER_ID}", author=MOD_ID, channel=TICKET_CH)
    assert h.db.data[GUILD_ID]["blacklist"] == [OWNER_ID]
    assert "title" not in h.find_embed(contains="The user is blacklisted successfully.")


async def test_blacklist_is_recorded_in_history(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.http.history[TICKET_CH] = [
        bot_embed_message(
            TICKET_CH,
            903,
            description="The user is whitelisted successfully.",
        ),
        bot_embed_message(
            TICKET_CH,
            902,
            title="User Blacklisted",
            description="The user is blacklisted successfully.",
            author={"name": "moderator"},
        ),
        bot_embed_message(
            TICKET_CH,
            901,
            title="Message Received",
            description="It is broken",
            footer={"text": f"alice | {USER_ID}"},
        ),
    ]
    channel = await h.bot.get_channel(TICKET_CH)
    lines = (await h.bot.cogs["Core"].generate_history(channel)).strip().split("\n")

    assert len(lines) == 2
    assert lines[1].endswith("moderator (Action): Blacklisted the user.")


async def test_blacklist_by_argument(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=block {USER_ID} <@{OWNER_ID}>", author=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID, OWNER_ID]
    assert h.find_embed(contains="The users are blacklisted successfully.")

    await h.guild_message(f"=blacklist {USER_ID}", author=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID, OWNER_ID]
    assert h.find_embed(contains="The user is blacklisted successfully.")

    await h.guild_message(f"=unblock <@!{USER_ID}>", author=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklist"] == [OWNER_ID]

    h.db.set_data(GUILD_ID, blacklistrole=[PING_ROLE])
    await h.guild_message("=blacklistclear users", author=MOD_ID)
    assert h.find_embed(contains="This will remove every user from the blacklist.")
    assert h.db.data[GUILD_ID]["blacklist"] == [OWNER_ID]
    await h.confirm(user=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklist"] == []
    assert h.db.data[GUILD_ID]["blacklistrole"] == [PING_ROLE]
    assert h.find_embed(contains="The blacklisted users are cleared successfully.")


async def test_blacklist_errors(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=blacklist", author=MOD_ID)
    assert h.find_embed(
        contains="You must provide a user or role, or run this command in a ticket."
    )

    await h.guild_message(f"=blacklist {USER_ID} 12345", author=MOD_ID)
    assert h.find_embed(contains="The user or role was not found. Please try again.")
    assert h.db.data[GUILD_ID]["blacklist"] == []

    await h.guild_message(f"=blacklist {GUILD_ID}", author=MOD_ID)
    assert h.find_embed(contains="The everyone role cannot be blacklisted.")
    assert h.db.data[GUILD_ID]["blacklistrole"] == []

    await h.guild_message(f"=blacklist {USER_ID}", author=USER_ID)
    assert h.find_embed(contains="You do not have access to this command.")


async def test_viewblacklist(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=viewblacklist", author=MOD_ID)
    assert h.find_embed(contains="No one is blacklisted.")

    h.db.set_data(GUILD_ID, blacklist=[USER_ID])
    await h.guild_message("=viewblacklist", author=MOD_ID)
    embed = h.find_embed(title="Blacklist")
    assert embed["description"] == f"<@{USER_ID}> ({USER_ID})"

    h.http.calls.clear()
    h.db.set_data(GUILD_ID, blacklist=list(range(100, 130)))
    await h.guild_message("=viewblacklist", author=MOD_ID)
    assert len(custom_ids(h.http.sent(GENERAL_CH)[0])) == 5
    menu = h.menu(GENERAL_CH, h.last_message_id(GENERAL_CH))
    assert len(menu["data"]["all_pages"]) == 2


async def test_blacklist_roles(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=blacklist <@&{PING_ROLE}>", author=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklistrole"] == [PING_ROLE]
    assert h.db.data[GUILD_ID]["blacklist"] == []
    assert h.find_embed(contains="The role is blacklisted successfully.")

    await h.guild_message(f"=blacklist {PING_ROLE} {USER_ID}", author=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklistrole"] == [PING_ROLE]
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]
    assert h.find_embed(contains="The user and role are blacklisted successfully.")

    await h.guild_message("=viewblacklist", author=MOD_ID)
    embed = h.find_embed(title="Blacklist")
    assert embed["description"] == f"<@&{PING_ROLE}> ({PING_ROLE})\n<@{USER_ID}> ({USER_ID})"

    await h.guild_message("=whitelist Pingable", author=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklistrole"] == []
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]
    assert h.find_embed(contains="The role is whitelisted successfully.")

    h.db.set_data(GUILD_ID, blacklistrole=[PING_ROLE])
    await h.guild_message("=blacklistclear roles", author=MOD_ID)
    assert h.find_embed(contains="This will remove every role from the blacklist.")
    await h.confirm(user=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklistrole"] == []
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]
    assert h.find_embed(contains="The blacklisted roles are cleared successfully.")

    h.http.calls.clear()
    await h.guild_message("=blacklistclear everything", author=MOD_ID)
    assert not h.has_embed(title="Confirmation")
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]

    await h.interaction("blacklistclear", {"target": "users"}, user=MOD_ID)
    assert h.find_embed(contains="This will remove every user from the blacklist.")


@pytest.mark.parametrize(
    "enabled, until",
    [(False, FUTURE), (True, PAST), (True, None)],
)
async def test_timeout_does_not_block(
    h: Any, monkeypatch: pytest.MonkeyPatch, enabled: bool, until: str | None
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.db.set_data(GUILD_ID, blocktimeout=enabled)
    h.http.members[(GUILD_ID, USER_ID)]["communication_disabled_until"] = until

    await h.dm_message("hello")

    assert h.has_embed(title="Message Sent")


async def test_timed_out_user_cannot_use_existing_ticket(
    h: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DEFAULT_SERVER", str(GUILD_ID))
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, blocktimeout=True)
    h.http.members[(GUILD_ID, USER_ID)]["communication_disabled_until"] = FUTURE

    await h.dm_message("hello")

    assert h.find_embed(contains="You are timed out in that server")
    assert not h.has_embed(title="Message Sent")
    assert not h.http.sent(TICKET_CH)


async def test_staff_can_reply_to_timed_out_user(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    h.db.set_data(GUILD_ID, blocktimeout=True)
    h.http.members[(GUILD_ID, USER_ID)]["communication_disabled_until"] = FUTURE

    await h.guild_message("hello", author=MOD_ID, channel=TICKET_CH)

    assert h.find_embed(title="Message Received", channel=DM_CH)
