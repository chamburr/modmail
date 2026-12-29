from __future__ import annotations

from typing import Any

import pytest

from conftest import (
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    MOD_ID,
    OTHER_GUILD_ID,
    TICKET_CH,
    USER_ID,
    custom_ids,
    field,
)


def add_snippet(h: Any, name: str, content: str) -> None:
    h.db.snippet[(GUILD_ID, name)] = {
        "guild": GUILD_ID,
        "name": name,
        "content": content,
        "author": MOD_ID,
    }


async def test_snippetadd(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=snippetadd Hello Hi {username}, how can we help?", author=MOD_ID)

    assert h.db.snippet[(GUILD_ID, "hello")] == {
        "guild": GUILD_ID,
        "name": "hello",
        "content": "Hi {username}, how can we help?",
        "author": MOD_ID,
    }
    assert h.find_embed(contains="The snippet was added successfully.")

    await h.guild_message("=snippetadd hello again", author=MOD_ID)
    assert h.find_embed(contains="A snippet with that name already exists.")


async def test_snippetadd_validation(h: Any) -> None:
    h.setup_guild()
    await h.guild_message(f"=snippetadd {'n' * 101} content", author=MOD_ID)
    assert h.find_embed(contains="The snippet name cannot exceed 100 characters.")

    await h.guild_message(f"=snippetadd name {'c' * 1001}", author=MOD_ID)
    assert h.find_embed(contains="The snippet content cannot exceed 1000 characters.")

    await h.guild_message("=snippetadd onlyname", author=MOD_ID)
    assert (
        field(h.find_embed(title="Invalid Arguments"), "Usage")
        == "```=snippetadd <name> <content>```"
    )
    assert h.db.snippet == {}


async def test_use_snippet(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    add_snippet(h, "hello", "Hi {username} ({userid}) {usermention}")
    await h.guild_message("=snippet Hello", author=MOD_ID, channel=TICKET_CH)

    dm = h.http.sent(DM_CH)[0].embed
    assert dm["title"] == "Message Received"
    assert dm["description"] == f"Hi alice ({USER_ID}) <@{USER_ID}>"
    assert dm["author"]["name"] == "moderator"
    assert len(h.http.sent(DM_CH)) == 1
    assert [x.embed["title"] for x in h.http.sent(TICKET_CH)] == ["Message Sent"]


async def test_use_snippet_anonymously(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    add_snippet(h, "hello", "Hi there")
    await h.guild_message("=as hello", author=MOD_ID, channel=TICKET_CH)

    assert h.http.sent(DM_CH)[0].embed["description"] == "Hi there"
    assert "author" not in h.http.sent(DM_CH)[0].embed


async def test_snippet_errors(h: Any) -> None:
    h.setup_guild()
    h.add_ticket()
    await h.guild_message("=snippet missing", author=MOD_ID, channel=TICKET_CH)
    assert h.find_embed(contains="The snippet was not found.")

    await h.guild_message("=snippet missing", author=MOD_ID)
    assert h.find_embed(contains="This channel is not a ModMail channel.", channel=GENERAL_CH)


async def test_snippetremove_and_clear(h: Any) -> None:
    h.setup_guild()
    add_snippet(h, "one", "1")
    add_snippet(h, "two", "2")

    await h.guild_message("=snippetremove one", author=MOD_ID)
    assert list(h.db.snippet) == [(GUILD_ID, "two")]
    assert h.find_embed(contains="The snippet was removed successfully.")

    await h.guild_message("=snippetremove one", author=MOD_ID)
    assert h.find_embed(contains="A snippet with that name was not found.")

    await h.guild_message("=snippetclear", author=MOD_ID)
    assert list(h.db.snippet) == [(GUILD_ID, "two")]
    await h.confirm(user=MOD_ID)
    assert h.db.snippet == {}
    assert h.find_embed(contains="All snippets were removed successfully.")


async def test_viewsnippet(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=viewsnippet", author=MOD_ID)
    assert h.find_embed(contains="No snippet has been added yet.")

    add_snippet(h, "hello", "Hi there")
    add_snippet(h, "long", "x" * 200)

    await h.guild_message("=viewsnippet Hello", author=MOD_ID)
    embed = h.find_embed(title="Snippet")
    assert field(embed, "Name") == "hello"
    assert field(embed, "Content") == "Hi there"
    assert field(embed, "Author") == f"<@{MOD_ID}>"

    await h.guild_message("=viewsnippet nope", author=MOD_ID)
    assert h.find_embed(contains="A snippet with that name was not found.")

    await h.guild_message("=vs", author=MOD_ID)
    embed = h.find_embed(title="Snippets")
    assert field(embed, "hello") == "Hi there"
    assert field(embed, "long") == "x" * 97 + "..."
    assert not embed.get("footer")
    assert h.http.reactions() == []


async def test_viewsnippet_paginates(h: Any) -> None:
    h.setup_guild()
    for index in range(11):
        add_snippet(h, f"s{index:02}", "content")
    await h.guild_message("=viewsnippets", author=MOD_ID)

    assert len(custom_ids(h.http.sent(GENERAL_CH)[0])) == 5
    menu = h.menu(GENERAL_CH, h.last_message_id(GENERAL_CH))
    assert [len(x["fields"]) for x in menu["data"]["all_pages"]] == [10, 1]


async def test_snippets_require_staff(h: Any) -> None:
    h.setup_guild()
    await h.guild_message("=snippetadd a b", author=USER_ID)
    assert h.find_embed(contains="You do not have access to this command.")
    assert h.db.snippet == {}


async def test_snippets_require_premium(h: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MAIN_SERVER", str(OTHER_GUILD_ID))
    h.setup_guild()
    await h.guild_message("=snippetadd a b", author=MOD_ID)
    assert h.find_embed(contains="This server does not have premium.")
    assert h.db.snippet == {}
