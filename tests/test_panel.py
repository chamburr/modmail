from __future__ import annotations

from typing import Any

from conftest import (
    CATEGORY_CH,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    LOG_CH,
    MOD_ID,
    PING_ROLE,
    USER_ID,
    custom_ids,
    http_error,
)

TOPIC = f"ModMail Channel {USER_ID} {DM_CH} (Please do not change this)"


async def press(h: Any, user: int = USER_ID) -> dict[str, Any]:
    return await h.component("panel:open", 1, user=user)


async def submit(h: Any, message: str = "I need help", user: int = USER_ID) -> dict[str, Any]:
    return await h.modal_submit("panel:create", {"message": message}, user=user)


def followup(h: Any) -> dict[str, Any]:
    edits = h.http.find("PATCH", r"^/webhooks/\d+/[^/]+/messages/@original$")
    assert len(edits) == 1, h.http.calls
    return edits[0].embed


async def test_panel_command_sends_the_button(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=panel")

    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    assert sent[0].embed["title"] == "Create Ticket"
    assert "Click the button below" in sent[0].embed["description"]
    assert custom_ids(sent[0]) == ["panel:open"]


async def test_panel_command_uses_custom_message(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=ticketpanel Need a hand? Open a ticket.")

    assert h.http.sent(GENERAL_CH)[0].embed["description"] == "Need a hand? Open a ticket."


async def test_panel_slash_command_posts_publicly(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("panel", {"message": "Contact us"})

    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    assert sent[0].embed["description"] == "Contact us"
    assert "flags" not in sent[0].body
    assert h.callbacks(data)[0].body == {
        "type": 4,
        "data": {"content": "The command was executed.", "flags": 64},
    }


async def test_panel_command_requires_administrator(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=panel", author=MOD_ID)

    assert h.find_embed(title="Permission Denied", channel=GENERAL_CH)
    assert not [x for x in h.http.sent(GENERAL_CH) if custom_ids(x)]


async def test_panel_command_requires_setup(h: Any) -> None:
    h.setup_guild(configured=False)
    await h.guild_message("=panel")

    assert h.find_embed(contains="has not been set up yet", channel=GENERAL_CH)
    assert not [x for x in h.http.sent(GENERAL_CH) if custom_ids(x)]


async def test_button_opens_the_form(h: Any) -> None:
    h.setup_guild()
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["type"] == 9
    assert response["data"]["custom_id"] == "panel:create"
    text = response["data"]["components"][0]["components"][0]
    assert (text["custom_id"], text["style"], text["required"]) == ("message", 2, True)
    upload = response["data"]["components"][1]
    assert upload["type"] == 18
    assert upload["component"] == {
        "type": 19,
        "custom_id": "attachments",
        "min_values": 0,
        "max_values": 10,
        "required": False,
    }


async def test_button_rejects_user_with_open_ticket(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert response["data"]["flags"] == 64
    assert "already have an open ticket" in response["data"]["embeds"][0]["description"]


async def test_button_ignores_tickets_of_other_users(h: Any) -> None:
    h.setup_guild()
    h.add_ticket(user_id=MOD_ID)
    data = await press(h)

    assert h.callbacks(data)[0].body["type"] == 9


async def test_button_rejects_blacklisted_user(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, blacklist=[USER_ID])
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["data"]["flags"] == 64
    assert "blacklisted" in response["data"]["embeds"][0]["description"]


async def test_button_rejects_when_ticket_creation_is_disabled(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, toggle="on holiday")
    data = await press(h)

    embed = h.callbacks(data)[0].body["data"]["embeds"][0]
    assert embed["title"] == "Ticket Creation Disabled"
    assert embed["description"] == "on holiday"


async def test_button_rejects_when_category_is_missing(h: Any) -> None:
    h.setup_guild(configured=False)
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert "category is not found" in response["data"]["embeds"][0]["description"]


async def test_form_creates_the_ticket(h: Any) -> None:
    h.setup_guild()
    data = await submit(h)

    assert h.callbacks(data)[0].body == {"type": 5, "data": {"flags": 64}}
    assert h.http.find("POST", r"^/users/@me/channels$")[0].body == {"recipient_id": USER_ID}

    created = h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert len(created) == 1
    assert created[0].body["name"] == "alice"
    assert int(created[0].body["parent_id"]) == CATEGORY_CH
    assert created[0].body["topic"] == TOPIC
    ticket = int(h.http.find("POST", r"^/channels/\d+/messages$")[-1].path.split("/")[2])

    assert h.http.sent(LOG_CH)[0].embed["title"] == "New Ticket"

    opened, received = h.http.sent(ticket)
    assert opened.embed["title"] == "New Ticket"
    assert custom_ids(opened) == ["ticket:close", "ticket:aclose", "ticket:blacklist"]
    assert received.embed["title"] == "Message Received"
    assert received.embed["description"] == "I need help"
    assert received.embed["footer"]["text"] == f"alice | {USER_ID}"

    notice, confirmation = h.http.sent(DM_CH)
    assert "**Test Server**" in notice.embed["description"]
    assert confirmation.embed["title"] == "Message Sent"
    assert confirmation.embed["description"] == "I need help"
    assert confirmation.embed["footer"]["text"] == f"Test Server | {GUILD_ID}"

    assert "Your ticket has been created." in followup(h)["description"]


async def test_form_rejects_user_with_open_ticket(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await submit(h)

    assert h.callbacks(data)[0].body == {"type": 5, "data": {"flags": 64}}
    assert "already have an open ticket" in followup(h)["description"]
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert not h.http.sent()


async def test_second_submission_is_rejected(h: Any) -> None:
    h.setup_guild()
    await submit(h)
    h.http.calls.clear()
    await submit(h, "again")

    assert "already have an open ticket" in followup(h)["description"]
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")


async def test_form_reports_closed_direct_messages(h: Any) -> None:
    h.setup_guild()
    h.http.fail(
        "POST",
        rf"^/channels/{DM_CH}/messages$",
        http_error(403, "Cannot send messages to this user", 50007),
    )
    await submit(h)

    assert "could not send you a direct message" in followup(h)["description"]
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert not h.http.sent(LOG_CH)


async def test_form_reports_failed_ticket_creation(h: Any) -> None:
    h.setup_guild()
    h.http.fail(
        "POST",
        rf"^/guilds/{GUILD_ID}/channels$",
        http_error(400, "Maximum number of channels in category reached (50)", 30013),
    )
    await submit(h)

    assert h.find_embed(contains="maximum number of active tickets", channel=DM_CH)
    assert "could not be created" in followup(h)["description"]


async def test_banned_user_cannot_use_the_panel(h: Any) -> None:
    h.setup_guild()
    await h.redis.sadd("banned_users", USER_ID)
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["type"] == 4
    assert "banned" in response["data"]["embeds"][0]["description"]


async def test_form_forwards_attachments(h: Any) -> None:
    h.setup_guild()
    await h.modal_submit(
        "panel:create",
        {"message": "see attached"},
        user=USER_ID,
        attachments={"error.png": 4, "log.txt": 4},
    )

    confirmation = h.http.sent(DM_CH)[1]
    assert confirmation.embed["title"] == "Message Sent"
    assert confirmation.files == ["error.png", "log.txt"]

    received = h.http.find("POST", r"^/channels/\d+/messages$")[-1]
    assert received.embed["title"] == "Message Received"
    assert received.files == ["error.png", "log.txt"]
    assert [x["name"] for x in received.embed["fields"]] == ["Attachment 1", "Attachment 2"]
    assert "Your ticket has been created." in followup(h)["description"]


async def test_form_rejects_oversized_attachments(h: Any) -> None:
    h.setup_guild()
    await h.modal_submit(
        "panel:create",
        {"message": "big one"},
        user=USER_ID,
        attachments={"video.mp4": 20 * 1024 * 1024 + 1},
    )

    assert "at most 20 MB" in followup(h)["description"]
    assert not h.http.find("POST", rf"^/guilds/{GUILD_ID}/channels$")
    assert not h.http.sent()


async def test_button_rejects_blacklisted_role(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, blacklistrole=[PING_ROLE])
    h.http.members[(GUILD_ID, USER_ID)]["roles"] = [str(PING_ROLE)]
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["data"]["flags"] == 64
    assert "blacklisted" in response["data"]["embeds"][0]["description"]


async def test_button_rejects_timed_out_member(h: Any) -> None:
    h.setup_guild()
    h.http.members[(GUILD_ID, USER_ID)][
        "communication_disabled_until"
    ] = "2099-01-01T00:00:00+00:00"
    data = await press(h)
    assert h.callbacks(data)[0].body["type"] == 9

    h.db.set_data(GUILD_ID, blocktimeout=True)
    data = await press(h)

    response = h.callbacks(data)[0].body
    assert response["data"]["flags"] == 64
    assert "timed out" in response["data"]["embeds"][0]["description"]
