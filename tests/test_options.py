from __future__ import annotations

from typing import Any

from conftest import (
    BOT_ID,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    MOD_ID,
    OWNER_ID,
    PING_ROLE,
    TICKET_CH,
    USER_ID,
    custom_ids,
    direct,
    field,
)

ORIGINAL = rf"^/webhooks/{BOT_ID}/interaction-token/messages/@original$"


def slash_options(h: Any, name: str, subcommand: str | None = None) -> dict[str, dict[str, Any]]:
    from utils import tools

    for restricted in (False, True):
        for entry in tools.build_slash_commands(h.bot, restricted=restricted):
            if entry["name"] != name:
                continue
            options = entry.get("options", [])
            if subcommand is not None:
                options = [x for x in options if x["name"] == subcommand][0].get("options", [])
            return {x["name"]: x for x in options}
    raise AssertionError(name)


def add_snippet(h: Any, name: str, content: str) -> None:
    h.db.snippet[(GUILD_ID, name)] = {
        "guild": GUILD_ID,
        "name": name,
        "content": content,
        "author": MOD_ID,
    }


async def test_channel_option(h: Any) -> None:
    option = slash_options(h, "logging")["channel"]
    assert option["type"] == 7
    assert option["channel_types"] == [0, 5]
    assert option["required"] is False
    assert "channel" in option["description"]

    assert slash_options(h, "echo")["channel"]["type"] == 7


async def test_user_options(h: Any) -> None:
    assert slash_options(h, "userinfo")["member"]["type"] == 6
    assert slash_options(h, "permissions")["member"]["type"] == 6
    assert slash_options(h, "blacklist")["target"]["type"] == 9
    assert slash_options(h, "banuser")["user"]["type"] == 6
    assert slash_options(h, "transferpremium")["other"]["type"] == 6


async def test_server_ids_stay_strings(h: Any) -> None:
    assert slash_options(h, "send")["guild"]["type"] == 3
    assert slash_options(h, "premium", "remove")["guild"]["type"] == 3
    assert slash_options(h, "unbanserver")["guild"]["type"] == 3


async def test_role_lists_stay_strings(h: Any) -> None:
    assert slash_options(h, "accessrole")["roles"]["type"] == 3
    assert slash_options(h, "pingrole")["roles"]["type"] == 3


async def test_internal_parameters_are_hidden(h: Any) -> None:
    assert list(slash_options(h, "accessrole")) == ["roles"]
    assert list(slash_options(h, "blacklist")) == ["target"]
    assert list(slash_options(h, "whitelist")) == ["target"]


async def test_choices_booleans_and_limits(h: Any) -> None:
    mode = slash_options(h, "loggingplus")["mode"]
    assert [x["value"] for x in mode["choices"]] == ["disabled", "ai", "plain"]
    assert slash_options(h, "commandonly")["enabled"]["type"] == 5
    assert slash_options(h, "anonymous")["enabled"]["type"] == 5
    assert slash_options(h, "prefix")["prefix"]["max_length"] == 10
    assert slash_options(h, "category")["name"]["max_length"] == 100


async def test_autocomplete_options(h: Any) -> None:
    for name in ("use", "anonymous", "remove", "view", "edit"):
        assert slash_options(h, "snippet", name)["name"]["autocomplete"] is True
    assert slash_options(h, "snippet", "edit")["name"]["required"] is True
    assert slash_options(h, "help")["command"]["autocomplete"] is True
    assert slash_options(h, "whitelist")["target"]["autocomplete"] is True
    assert slash_options(h, "whitelist")["target"]["type"] == 3
    assert slash_options(h, "send")["guild"]["autocomplete"] is True
    assert slash_options(h, "premium", "remove")["guild"]["autocomplete"] is True


async def test_modal_commands_have_no_optional_inputs(h: Any) -> None:
    for name in ("greetingmessage", "closingmessage", "aiprompt"):
        assert slash_options(h, name) == {}
    assert slash_options(h, "snippet", "add") == {}
    assert list(slash_options(h, "snippet", "edit")) == ["name"]


async def test_snippet_subcommands(h: Any) -> None:
    from utils import tools

    payload = {x["name"]: x for x in tools.build_slash_commands(h.bot)}
    assert [x["name"] for x in payload["snippet"]["options"]] == [
        "add",
        "anonymous",
        "clear",
        "edit",
        "remove",
        "use",
        "view",
    ]
    assert all(x["type"] == 1 for x in payload["snippet"]["options"])
    assert payload["snippet"]["contexts"] == [0]
    for name in ("asnippet", "snippetadd", "snippetremove", "snippetclear", "viewsnippet"):
        assert name not in payload


async def test_snippet_subcommand_is_invoked(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    add_snippet(h, "hello", "Hi {username}")
    await h.interaction(
        "snippet", {"name": "hello"}, user=MOD_ID, channel=TICKET_CH, subcommand="use"
    )
    assert h.http.sent(DM_CH)[0].embed["description"] == "Hi alice"

    await h.interaction("snippet", {"name": "hello"}, user=MOD_ID, subcommand="remove")
    assert h.db.snippet == {}


async def test_logging_with_channel_option(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, logging=None)
    await h.interaction("logging", {"channel": str(GENERAL_CH)}, types={"channel": 7})

    assert h.db.data[GUILD_ID]["logging"] == GENERAL_CH
    assert direct(h)[0].embed["description"] == "ModMail logging is enabled."


async def test_user_option_value(h: Any) -> None:
    h.setup_guild()
    await h.interaction("blacklist", {"target": str(USER_ID)}, user=MOD_ID, types={"target": 6})
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]


async def test_boolean_option(h: Any) -> None:
    h.setup_guild()
    await h.interaction("commandonly", {"enabled": True}, types={"enabled": 5})
    assert h.db.data[GUILD_ID]["commandonly"] is True
    await h.interaction("commandonly", {"enabled": True}, types={"enabled": 5})
    assert h.db.data[GUILD_ID]["commandonly"] is True
    await h.interaction("commandonly", {"enabled": False}, types={"enabled": 5})
    assert h.db.data[GUILD_ID]["commandonly"] is False
    await h.interaction("commandonly")
    assert h.db.data[GUILD_ID]["commandonly"] is True


async def test_anonymous_explicit_value(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=anonymous off")
    assert h.db.data[GUILD_ID]["anonymous"] is False
    await h.guild_message("=anonymous on")
    assert h.db.data[GUILD_ID]["anonymous"] is True
    await h.guild_message("=anonymous")
    assert h.db.data[GUILD_ID]["anonymous"] is False


async def test_loggingplus_mode(h: Any) -> None:
    h.setup_guild()
    await h.interaction("loggingplus", {"mode": "plain"})
    assert h.db.data[GUILD_ID]["loggingplus"] == 2
    await h.guild_message("=loggingplus disabled")
    assert h.db.data[GUILD_ID]["loggingplus"] == 0
    await h.guild_message("=loggingplus AI")
    assert h.db.data[GUILD_ID]["loggingplus"] == 1
    await h.guild_message("=loggingplus")
    assert h.db.data[GUILD_ID]["loggingplus"] == 2
    await h.guild_message("=loggingplus sometimes")
    assert h.find_embed(title="Invalid Arguments")
    assert h.db.data[GUILD_ID]["loggingplus"] == 2


async def test_configuration_commands_are_ephemeral(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("anonymous")
    assert h.callbacks(data)[0].payload["flags"] == 64

    data = await h.interaction("serverinfo")
    assert "flags" not in h.callbacks(data)[0].payload


async def test_ephemeral_follow_up(h: Any) -> None:
    h.setup_guild(configured=False)
    data = await h.interaction("setup")

    assert h.callbacks(data)[0].payload["flags"] == 64
    follow_up = h.http.find("POST", rf"^/webhooks/{BOT_ID}/interaction-token$")[0]
    assert follow_up.embed["title"] == "Setup"
    assert follow_up.body["flags"] == 64


async def test_snippet_autocomplete(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    add_snippet(h, "help", "Need help?")
    add_snippet(h, "bye", "Goodbye")

    assert await h.autocomplete("snippet", "name", "HEL", user=MOD_ID, subcommand="use") == [
        {"name": "hello", "value": "hello"},
        {"name": "help", "value": "help"},
    ]
    assert len(await h.autocomplete("snippet", "name", "", user=MOD_ID, subcommand="view")) == 3
    assert not h.http.find(None, "/webhooks/")


async def test_autocomplete_is_capped(h: Any) -> None:
    h.setup_guild()
    for index in range(30):
        add_snippet(h, f"s{index:02}", "content")
    assert len(await h.autocomplete("snippet", "name", "", subcommand="use")) == 25


async def test_help_autocomplete(h: Any) -> None:
    h.setup_guild()
    choices = await h.autocomplete(
        "help", "command", "premium", user=USER_ID, guild=None, channel=DM_CH
    )
    assert [x["value"] for x in choices] == [
        "premium assign",
        "premium info",
        "premium remove",
        "premium status",
        "premium view",
    ]
    assert await h.autocomplete("help", "command", "eval") == []
    assert len(await h.autocomplete("help", "command", " ")) == 25
    assert await h.autocomplete("help", "command", " Ping ") == [
        {"name": "ping", "value": "ping"},
        {"name": "pingrole", "value": "pingrole"},
    ]


async def test_whitelist_autocomplete(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, blacklist=[USER_ID, 123])
    assert await h.autocomplete("whitelist", "target", "", user=MOD_ID) == []

    await h.interaction("whitelist", {"target": str(USER_ID)}, user=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklist"] == [123]


async def test_role_blacklist_options(h: Any) -> None:
    h.setup_guild()
    await h.interaction("blacklist", {"target": str(PING_ROLE)}, user=MOD_ID, types={"target": 9})
    assert h.db.data[GUILD_ID]["blacklistrole"] == [PING_ROLE]
    assert h.db.data[GUILD_ID]["blacklist"] == []

    h.db.set_data(GUILD_ID, blacklistrole=[PING_ROLE, 456])
    choices = await h.autocomplete("whitelist", "target", "", user=MOD_ID)
    assert choices == [{"name": f"@Pingable ({PING_ROLE})", "value": str(PING_ROLE)}]

    target = slash_options(h, "blacklistclear")["target"]
    assert target["required"] is True
    assert [x["value"] for x in target["choices"]] == ["users", "roles"]

    await h.interaction("whitelist", {"target": str(PING_ROLE)}, user=MOD_ID)
    assert h.db.data[GUILD_ID]["blacklistrole"] == [456]


async def test_premium_remove_autocomplete(h: Any) -> None:
    h.setup_guild()
    h.db.premium[USER_ID] = {"guild": [GUILD_ID, 5], "expiry": None}
    choices = await h.autocomplete("premium", "guild", "", user=USER_ID, subcommand="remove")
    assert choices == [
        {"name": "Test Server", "value": str(GUILD_ID)},
        {"name": "Unknown server (5)", "value": "5"},
    ]


async def test_send_autocomplete(h: Any) -> None:
    h.setup_guild()
    h.redis.put_json(f"user_guilds:{USER_ID}", [str(GUILD_ID), "5"])
    choices = await h.autocomplete("send", "guild", "test", user=USER_ID, guild=None, channel=DM_CH)
    assert choices == [{"name": "Test Server", "value": str(GUILD_ID)}]


async def test_send_autocomplete_for_unverified_user(h: Any) -> None:
    h.setup_guild()
    assert await h.autocomplete("send", "guild", "", user=USER_ID, guild=None, channel=DM_CH) == []


async def test_autocomplete_for_unknown_command(h: Any) -> None:
    await h.gateway(
        "INTERACTION_CREATE",
        {
            "id": "1",
            "application_id": str(BOT_ID),
            "type": 4,
            "token": "t",
            "channel_id": str(GENERAL_CH),
            "user": {"id": str(USER_ID)},
            "data": {"name": "nothing", "options": []},
        },
    )
    assert h.http.calls == []


async def test_greeting_modal_is_prefilled(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, welcome="Hello {username}")
    data = await h.interaction("greetingmessage")

    calls = h.callbacks(data)
    assert len(h.http.calls) == 1
    assert calls[0].body["type"] == 9
    modal = calls[0].body["data"]
    assert modal["custom_id"] == "command:greetingmessage"
    assert modal["title"] == "Greeting Message"
    text = modal["components"][0]["components"][0]
    assert text["value"] == "Hello {username}"
    assert text["style"] == 2
    assert text["required"] is False
    assert h.db.data[GUILD_ID]["welcome"] == "Hello {username}"


async def test_greeting_modal_submit_keeps_line_breaks(h: Any) -> None:
    h.setup_guild()
    data = await h.modal_submit("command:greetingmessage", {"text": "Line one\n\nLine two"})

    assert h.callbacks(data)[0].payload["flags"] == 64
    assert h.db.data[GUILD_ID]["welcome"] == "Line one\n\nLine two"
    assert h.find_embed(contains="The greeting message is set successfully.")


async def test_empty_modal_submit_clears_the_message(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, goodbye="Bye")
    await h.modal_submit("command:closingmessage", {"text": ""})
    assert h.db.data[GUILD_ID]["goodbye"] is None


async def test_modal_is_not_shown_without_permission(h: Any) -> None:
    h.setup_guild()
    h.db.set_data(GUILD_ID, welcome="secret")
    data = await h.interaction("greetingmessage", user=MOD_ID)

    assert h.callbacks(data)[0].payload["flags"] == 64
    embed = direct(h)[0].embed
    assert embed["title"] == "Permission Denied"
    assert len(direct(h)) == 1
    assert "secret" not in str([x.body for x in h.http.calls])


async def test_modal_submit_checks_permissions(h: Any) -> None:
    h.setup_guild()
    await h.modal_submit("command:greetingmessage", {"text": "hi"}, user=MOD_ID)
    assert h.db.data[GUILD_ID]["welcome"] is None
    assert h.find_embed(title="Permission Denied")


async def test_modal_is_not_shown_when_a_check_fails(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("reply", user=MOD_ID)

    calls = h.callbacks(data)
    assert len(calls) == 1
    assert calls[0].payload["flags"] == 64
    responses = direct(h)
    assert len(responses) == 1
    assert responses[0].embed["description"] == "This channel is not a ModMail channel."


async def test_reply_modal(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.interaction("reply", user=MOD_ID, channel=TICKET_CH)

    modal = h.callbacks(data)[0].body
    assert modal["type"] == 9
    assert modal["data"]["custom_id"] == "command:reply"
    assert modal["data"]["components"][0]["components"][0]["required"] is False
    upload = modal["data"]["components"][1]
    assert upload["type"] == 18
    assert upload["component"]["type"] == 19
    assert upload["component"]["custom_id"] == "attachments"
    assert upload["component"]["required"] is False
    assert upload["component"]["max_values"] == 10

    h.http.calls.clear()
    await h.modal_submit(
        "command:reply", {"message": "First line\nSecond line"}, user=MOD_ID, channel=TICKET_CH
    )
    dm = h.http.sent(DM_CH)[0].embed
    assert dm["title"] == "Message Received"
    assert dm["description"] == "First line\nSecond line"
    assert dm["author"]["name"] == "moderator"


async def test_reply_message_option(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()

    for name in ["reply", "areply"]:
        option = slash_options(h, name)["message"]
        assert option["type"] == 3
        assert option["required"] is False

    data = await h.interaction("reply", {"message": "quick answer"}, user=MOD_ID, channel=TICKET_CH)

    dm = h.http.sent(DM_CH)[0].embed
    assert dm["description"] == "quick answer"
    assert dm["author"]["name"] == "moderator"
    responses = h.callbacks(data)
    assert len(responses) == 1
    assert responses[0].body["type"] == 4
    assert responses[0].embed["title"] == "Message Sent"


async def test_areply_message_option(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("areply", {"message": "quick answer"}, user=MOD_ID, channel=TICKET_CH)

    dm = h.http.sent(DM_CH)[0].embed
    assert dm["description"] == "quick answer"
    assert "author" not in dm


async def test_areply_modal(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.interaction("areply", user=MOD_ID, channel=TICKET_CH)
    assert h.callbacks(data)[0].body["data"]["custom_id"] == "command:areply"

    await h.modal_submit("command:areply", {"message": "hi"}, user=MOD_ID, channel=TICKET_CH)
    assert "author" not in h.http.sent(DM_CH)[0].embed


async def test_reply_modal_with_attachments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.modal_submit(
        "command:reply",
        {"message": "see attached"},
        user=MOD_ID,
        channel=TICKET_CH,
        attachments={"fix.png": 4, "log.txt": 4},
    )

    dm = h.http.sent(DM_CH)[0]
    assert dm.embed["description"] == "see attached"
    assert dm.files == ["fix.png", "log.txt"]
    echo = h.http.sent(TICKET_CH)[0]
    assert echo.embed["title"] == "Message Sent"
    assert echo.files == ["fix.png", "log.txt"]
    assert field(echo.embed, "Attachment 1").endswith("/fix.png")
    assert field(echo.embed, "Attachment 2").endswith("/log.txt")


async def test_reply_modal_with_only_attachments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.modal_submit(
        "command:reply", {"message": ""}, user=MOD_ID, channel=TICKET_CH, attachments={"a.png": 4}
    )

    dm = h.http.sent(DM_CH)[0]
    assert dm.files == ["a.png"]
    assert dm.embed["author"]["name"] == "moderator"


async def test_areply_modal_with_attachments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.modal_submit(
        "command:areply", {"message": ""}, user=MOD_ID, channel=TICKET_CH, attachments={"a.png": 4}
    )

    dm = h.http.sent(DM_CH)[0]
    assert dm.files == ["a.png"]
    assert "author" not in dm.embed


async def test_reply_modal_rejects_oversized_attachments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.modal_submit(
        "command:reply",
        {"message": "big one"},
        user=MOD_ID,
        channel=TICKET_CH,
        attachments={"video.mp4": 20 * 1024 * 1024 + 1},
    )

    assert not h.http.sent(DM_CH)
    assert not h.http.sent(TICKET_CH)
    response = h.callbacks(data)[0]
    assert "at most 20 MB" in response.embed["description"]
    assert response.payload["flags"] == 64


async def test_reply_modal_without_message_or_attachments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.modal_submit(
        "command:reply", {"message": ""}, user=MOD_ID, channel=TICKET_CH, attachments={}
    )

    assert h.find_embed(title="Invalid Arguments")
    assert not h.http.sent(DM_CH)


async def test_reply_with_only_an_attachment(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=reply", author=MOD_ID, channel=TICKET_CH, attachments=["a.png"])
    assert h.http.sent(DM_CH)[0].files == ["a.png"]


async def test_reply_without_message_by_prefix(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=reply", author=MOD_ID, channel=TICKET_CH)
    assert h.find_embed(title="Invalid Arguments")
    assert not h.http.sent(DM_CH)


async def test_snippetadd_modal(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("snippet", user=MOD_ID, subcommand="add")

    modal = h.callbacks(data)[0].body
    assert modal["type"] == 9
    assert modal["data"]["custom_id"] == "command:snippetadd"
    name, content = [x["components"][0] for x in modal["data"]["components"]]
    assert (name["custom_id"], name["max_length"]) == ("name", 100)
    assert (content["custom_id"], content["max_length"], content["style"]) == ("content", 1000, 2)

    await h.modal_submit(
        "command:snippetadd", {"name": 'Two "odd" Words', "content": "Hello\nthere"}, user=MOD_ID
    )
    assert h.db.snippet[(GUILD_ID, 'two "odd" words')]["content"] == "Hello\nthere"


async def test_snippetedit(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")

    await h.guild_message("=snippetedit hello Hi again", author=MOD_ID)
    assert h.db.snippet[(GUILD_ID, "hello")]["content"] == "Hi again"
    assert h.find_embed(contains="The snippet was edited successfully.")

    await h.guild_message("=snippetedit nope text", author=MOD_ID)
    assert h.find_embed(contains="A snippet with that name was not found.")

    await h.guild_message(f"=snippetedit hello {'x' * 1001}", author=MOD_ID)
    assert h.find_embed(contains="The snippet content cannot exceed 1000 characters.")


async def test_snippetedit_modal_is_prefilled(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    data = await h.interaction("snippet", {"name": "hello"}, user=MOD_ID, subcommand="edit")

    modal = h.callbacks(data)[0].body
    assert modal["type"] == 9
    name, content = [x["components"][0] for x in modal["data"]["components"]]
    assert name["value"] == "hello"
    assert content["value"] == "Hi there"

    await h.modal_submit("command:snippetedit", {"name": "hello", "content": "New"}, user=MOD_ID)
    assert h.db.snippet[(GUILD_ID, "hello")]["content"] == "New"


async def test_snippetedit_modal_for_unknown_snippet(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("snippet", {"name": "nope"}, user=MOD_ID, subcommand="edit")

    assert h.callbacks(data)[0].payload["flags"] == 64
    assert len(h.callbacks(data)) == 1
    responses = direct(h)
    assert len(responses) == 1
    assert responses[0].embed["description"] == "A snippet with that name was not found."
    assert not h.http.find("DELETE", ORIGINAL)


async def test_snippetremove_is_case_insensitive(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    await h.guild_message("=snippetremove HELLO", author=MOD_ID)
    assert h.db.snippet == {}


async def test_confirmation_prompt(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    await h.guild_message("=snippetclear", author=MOD_ID)

    prompt = h.http.sent(GENERAL_CH)[0]
    assert prompt.embed["title"] == "Confirmation"
    assert prompt.embed["description"] == "This will remove every snippet in this server."
    assert custom_ids(prompt) == ["confirm:yes", "confirm:no"]
    assert prompt.body["components"][0]["components"][0]["style"] == 4

    menu = h.menu(GENERAL_CH, h.last_message_id(GENERAL_CH))
    assert menu["kind"] == "confirm"
    assert menu["user"] == MOD_ID
    assert menu["data"] == {"content": "snippetclear"}
    assert "fields" not in prompt.embed


async def test_confirmation_cancel(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    await h.guild_message("=snippetclear", author=MOD_ID)
    message_id = h.last_message_id(GENERAL_CH)
    data = await h.confirm(user=MOD_ID, action="no")

    response = h.callbacks(data)[0].body
    assert response["type"] == 7
    assert response["data"]["embeds"][0]["description"] == "Request cancelled successfully."
    assert response["data"]["components"] == []
    assert len(h.db.snippet) == 1
    assert h.menu(GENERAL_CH, message_id) is None


async def test_confirmation_belongs_to_the_invoker(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    await h.guild_message("=snippetclear", author=MOD_ID)
    data = await h.confirm(user=OWNER_ID)

    assert h.callbacks(data)[0].body["type"] == 4
    assert len(h.db.snippet) == 1


async def test_confirmed_command_replaces_the_prompt(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "hello", "Hi there")
    await h.guild_message("=snippetclear", author=MOD_ID)
    h.http.calls.clear()
    data = await h.confirm(user=MOD_ID)

    response = h.callbacks(data)[0].body
    assert response["type"] == 7
    assert response["data"]["components"] == []
    results = h.http.find("PATCH", ORIGINAL)
    assert len(results) == 1
    assert results[0].embed["description"] == "All snippets were removed successfully."
    assert not h.http.sent()


async def test_confirmation_keeps_arguments(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.interaction("closeall", {"reason": "spring clean"}, user=MOD_ID)

    prompt = direct(h)[0]
    assert custom_ids(prompt) == ["confirm:yes", "confirm:no"]
    assert field(prompt.embed, "Reason") == "spring clean"
    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")

    await h.component("confirm:yes", h.last_message_id(0), user=MOD_ID)
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert h.http.sent(DM_CH)[0].embed["description"] == "spring clean"


async def test_confirmation_is_skipped_when_a_check_fails(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=snippetclear", author=USER_ID)

    sent = h.http.sent(GENERAL_CH)
    assert len(sent) == 1
    assert sent[0].embed["description"] == "You do not have access to this command."

    h.http.calls.clear()
    await h.guild_message("=restart", author=USER_ID)
    assert [x.embed["title"] for x in h.http.sent(GENERAL_CH)] == ["Permission Denied"]


async def test_ticket_controls(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.component("ticket:close", 12345, TICKET_CH, user=MOD_ID)

    modal = h.callbacks(data)[0].body
    assert modal["type"] == 9
    assert modal["data"]["custom_id"] == "command:close"
    assert modal["data"]["components"][0]["components"][0]["required"] is False

    data = await h.component("ticket:aclose", 12345, TICKET_CH, user=MOD_ID)
    assert h.callbacks(data)[0].body["data"]["custom_id"] == "command:aclose"

    await h.modal_submit("command:close", {"reason": "all done"}, user=MOD_ID, channel=TICKET_CH)
    assert h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    closed = h.http.sent(DM_CH)[0].embed
    assert closed["title"] == "Ticket Closed"
    assert closed["description"] == "all done"
    assert closed["author"]["name"] == "moderator"


async def test_ticket_close_without_reason(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.modal_submit("command:aclose", {"reason": ""}, user=MOD_ID, channel=TICKET_CH)

    closed = h.http.sent(DM_CH)[0].embed
    assert closed["description"] == "No reason was provided."
    assert "author" not in closed


async def test_ticket_close_requires_access(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.modal_submit("command:close", {"reason": "x"}, user=USER_ID, channel=TICKET_CH)

    assert not h.http.find("DELETE", rf"^/channels/{TICKET_CH}$")
    assert h.find_embed(contains="You do not have access to this command.")


async def test_ticket_blacklist_button(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    data = await h.component("ticket:blacklist", 12345, TICKET_CH, user=MOD_ID)

    assert "flags" not in h.callbacks(data)[0].payload
    assert h.db.data[GUILD_ID]["blacklist"] == [USER_ID]

    await h.component("ticket:blacklist", 12345, TICKET_CH, user=USER_ID)
    assert h.find_embed(contains="You do not have access to this command.")


async def test_viewconfig_has_no_components(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=viewconfig")

    sent = h.http.sent(GENERAL_CH)[0]
    assert sent.embed["title"] == "Server Configurations"
    assert not sent.body.get("components")

    data = await h.component("config:commandonly", h.last_message_id(GENERAL_CH))
    assert h.callbacks(data) == []
    assert h.db.data[GUILD_ID]["commandonly"] is False


async def test_link_buttons(h: Any) -> None:
    from conftest import BASE_URI

    h.setup_guild()
    for command, url in [
        ("invite", f"{BASE_URI}/invite"),
        ("website", BASE_URI),
        ("partners", f"{BASE_URI}/partners"),
        ("source", "https://github.com/chamburr/modmail"),
        ("premium", f"{BASE_URI}/premium"),
        ("stats", f"{BASE_URI}/status"),
    ]:
        h.http.calls.clear()
        await h.guild_message(f"={command}")
        button = h.http.sent(GENERAL_CH)[0].body["components"][0]["components"][0]
        assert (button["style"], button["url"]) == (5, url), command
        assert "custom_id" not in button


async def test_confirmation_without_reason(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=closeall", author=MOD_ID)

    prompt = h.http.sent(GENERAL_CH)[0]
    assert field(prompt.embed, "Reason") == "No reason was provided."

    await h.confirm(user=MOD_ID)
    assert h.http.sent(DM_CH)[0].embed["description"] == "No reason was provided."


async def test_ephemeral_general_commands(h: Any) -> None:
    h.setup_guild()
    for name in ("website", "support", "source", "partners", "stats", "help", "ping", "invite"):
        data = await h.interaction(name)
        assert h.callbacks(data)[0].payload["flags"] == 64, name


async def test_ephemeral_named_commands(h: Any) -> None:
    h.setup_guild()
    data = await h.interaction("permissions")
    assert h.callbacks(data)[0].payload["flags"] == 64
    data = await h.interaction("premium", subcommand="info")
    assert h.callbacks(data)[0].payload["flags"] == 64
    data = await h.interaction("premium", subcommand="status")
    assert "flags" not in h.callbacks(data)[0].payload


async def test_premium_error_is_hidden(h: Any, monkeypatch: Any) -> None:
    h.setup_guild()
    h.db.premium[USER_ID] = {"guild": [GUILD_ID], "expiry": None}
    await h.interaction("premium", user=USER_ID, subcommand="assign")

    response = direct(h)[0]
    assert response.embed["description"] == "The server already has premium."
    assert response.payload["flags"] == 64
    assert not h.http.find(None, rf"^/webhooks/{BOT_ID}/")
