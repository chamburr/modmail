from __future__ import annotations

import copy

from typing import Any

from conftest import (
    BOT_ID,
    BOT_ROLE,
    CATEGORY_CH,
    DM_CH,
    GENERAL_CH,
    GUILD_ID,
    LOG_CH,
    MOD_ID,
    MOD_ROLE,
    OWNER_ID,
    TICKET_CH,
    USER_ID,
)

VIEW_CHANNEL = 0x400
SEND_MESSAGES = 0x800


async def test_enabled_events_have_parsers(h: Any) -> None:
    for event in h.bot._enabled_events:
        assert event in h.bot.state.parsers, event


async def test_state_redis_round_trip(h: Any) -> None:
    state = h.bot.state

    await state.set("thing:1", {"a": 1})
    assert await state.get("thing:1") == {"a": 1, "_key": "thing:1"}

    await state.set("plain", "text")
    assert await state.get("plain", False) == "text"
    assert await state.get("missing") is None

    await state.sadd("numbers", 5)
    assert await state.sismember("numbers", 5)
    assert await state.scard("numbers") == 1
    await state.srem("numbers", 5)
    assert not await state.sismember("numbers", 5)

    await state.delete("thing:1")
    assert await state.get("thing:1") is None


async def test_guild_from_cache(h: Any) -> None:
    h.setup_guild()
    guild = await h.bot.get_guild(GUILD_ID)

    assert guild.id == GUILD_ID
    assert guild.name == "Test Server"
    assert guild.owner_id == OWNER_ID
    assert guild.member_count == 4
    assert guild.shard_id == 0
    assert guild.created_at is not None
    assert await h.bot.get_guild(123) is None


async def test_unavailable_guild_is_hidden(h: Any) -> None:
    h.add_guild(GUILD_ID, unavailable=True)
    assert await h.bot.get_guild(GUILD_ID) is None


async def test_guild_channels_roles_and_members(h: Any) -> None:
    from classes.channel import TextChannel

    h.setup_guild()
    h.add_ticket()
    guild = await h.bot.get_guild(GUILD_ID)

    text = await guild.text_channels()
    assert [x.id for x in text] == [GENERAL_CH, LOG_CH, TICKET_CH]
    assert all(isinstance(x, TextChannel) for x in text)
    assert len(await guild.channels()) == 4

    category = await guild.get_channel(CATEGORY_CH)
    assert category.name == "ModMail"
    assert not isinstance(category, TextChannel)

    ticket = await guild.get_channel(TICKET_CH)
    assert ticket.category_id == CATEGORY_CH
    assert ticket.topic.startswith("ModMail Channel ")
    assert ticket.guild.id == GUILD_ID
    assert ticket.mention == f"<#{TICKET_CH}>"

    roles = await guild.roles()
    assert {x.id for x in roles} == {GUILD_ID, BOT_ROLE, MOD_ROLE, 1000000000000000022}
    assert (await guild.default_role()).id == GUILD_ID
    assert (await guild.get_role(MOD_ROLE)).name == "Staff"
    assert await guild.get_role(1) is None

    me = await guild.me()
    assert me.id == BOT_ID
    assert me.bot is True
    assert (await me.guild_permissions()).administrator


async def test_other_channel_types_load(h: Any) -> None:
    h.setup_guild()
    base = {
        "guild_id": str(GUILD_ID),
        "position": 5,
        "permission_overwrites": [],
        "parent_id": None,
        "nsfw": False,
    }
    extra = {
        2: {"bitrate": 64000, "user_limit": 0, "rtc_region": None},
        13: {"bitrate": 64000, "user_limit": 0, "rtc_region": None, "topic": None},
        5: {"topic": "news", "rate_limit_per_user": 0},
        15: {"topic": "forum", "available_tags": [], "default_reaction_emoji": None},
    }
    for index, (channel_type, fields) in enumerate(extra.items()):
        channel_id = 1000000000000000090 + index
        payload = dict(base, id=str(channel_id), type=channel_type, name=f"type-{channel_type}")
        payload.update(fields)
        h.redis.put_json(f"channel:{channel_id}", payload)
        h._index(GUILD_ID, f"channel:{channel_id}")

    guild = await h.bot.get_guild(GUILD_ID)
    channels = await guild.channels()
    assert len(channels) == 7
    assert [x.id for x in await guild.text_channels()][0] == GENERAL_CH


async def test_guild_me_falls_back_to_http(h: Any) -> None:
    h.setup_guild()
    del h.redis.kv[f"member:{GUILD_ID}:{BOT_ID}"]

    me = await (await h.bot.get_guild(GUILD_ID)).me()
    assert me.id == BOT_ID
    assert h.http.find("GET", rf"/guilds/{GUILD_ID}/members/{BOT_ID}")


async def test_fetch_member(h: Any) -> None:
    h.setup_guild()
    guild = await h.bot.get_guild(GUILD_ID)
    member = await guild.fetch_member(MOD_ID)

    assert member.id == MOD_ID
    assert member.name == "moderator"
    assert list(member._roles) == [MOD_ROLE]
    assert member.joined_at is not None
    assert member.created_at is not None
    assert member.mention == f"<@{MOD_ID}>"
    assert [x.id for x in await member.roles()] == [GUILD_ID, MOD_ROLE]
    assert not (await member.guild_permissions()).administrator


async def test_channel_permissions(h: Any) -> None:
    h.setup_guild()
    h.add_channel(
        GUILD_ID,
        TICKET_CH,
        "private",
        overwrites=[
            {"id": str(GUILD_ID), "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
            {"id": str(MOD_ROLE), "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"},
            {"id": str(USER_ID), "type": 1, "allow": "0", "deny": str(SEND_MESSAGES)},
        ],
    )
    guild = await h.bot.get_guild(GUILD_ID)
    private = await guild.get_channel(TICKET_CH)
    general = await guild.get_channel(GENERAL_CH)

    owner = await private.permissions_for(await guild.fetch_member(OWNER_ID))
    assert owner.administrator and owner.manage_channels

    mod = await private.permissions_for(await guild.fetch_member(MOD_ID))
    assert mod.read_messages and mod.send_messages and not mod.manage_channels

    user = await general.permissions_for(await guild.fetch_member(USER_ID))
    assert user.read_messages and user.send_messages and not user.administrator

    bot = await private.permissions_for(await guild.me())
    assert bot.manage_channels and bot.embed_links and bot.add_reactions


async def test_channel_permissions_ignore_other_roles_overwrites(h: Any) -> None:
    h.setup_guild()
    h.add_channel(
        GUILD_ID,
        TICKET_CH,
        "private",
        overwrites=[
            {"id": str(GUILD_ID), "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
            {"id": str(MOD_ROLE), "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"},
        ],
    )
    guild = await h.bot.get_guild(GUILD_ID)
    private = await guild.get_channel(TICKET_CH)

    user = await private.permissions_for(await guild.fetch_member(USER_ID))
    assert not user.read_messages

    mod = await private.permissions_for(await guild.fetch_member(MOD_ID))
    assert mod.read_messages


async def test_guild_message_model(h: Any) -> None:
    h.setup_guild()
    channel = await h.bot.get_channel(GENERAL_CH)
    data = h.message_payload(
        "hello there",
        MOD_ID,
        GENERAL_CH,
        GUILD_ID,
        attachments=["cat.png"],
        message_reference={"message_id": "5", "channel_id": str(GENERAL_CH)},
        sticker_items=[{"id": "9", "name": "wave", "format_type": 1}],
        components=[],
        poll=None,
    )
    message = h.bot.state.create_message(channel=channel, data=data)

    assert message.id == int(data["id"])
    assert message.content == "hello there"
    assert message.guild.id == GUILD_ID
    assert message.channel.id == GENERAL_CH
    assert message.author.id == MOD_ID
    assert message.author.name == "moderator"
    assert message.author.bot is False
    assert message.member.id == MOD_ID
    assert list(message.member._roles) == [MOD_ROLE]
    assert message.attachments[0].filename == "cat.png"
    assert message.attachments[0].url.endswith("cat.png")
    assert message.embeds == []
    assert message.reference.message_id == 5
    assert message.is_system() is False
    assert message.created_at is not None
    assert message.jump_url.endswith(f"/{GUILD_ID}/{GENERAL_CH}/{message.id}")

    clone = copy.copy(message)
    clone.content = "changed"
    assert message.content == "hello there"
    assert clone.author.id == MOD_ID


async def test_dm_message_model(h: Any) -> None:
    import discord

    from classes.channel import DMChannel

    captured = []

    async def on_message(message: Any) -> None:
        captured.append(message)

    h.bot.add_listener(on_message, "on_message")
    await h.dm_message("=doesnotexist")

    message = captured[0]
    assert isinstance(message.channel, DMChannel)
    assert isinstance(message.channel, discord.DMChannel)
    assert message.channel.id == DM_CH
    assert message.guild is None
    assert message.member is None
    assert message.author.id == USER_ID
    assert message.author.display_name


async def test_message_with_embeds(h: Any) -> None:
    h.setup_guild()
    channel = await h.bot.get_channel(GENERAL_CH)
    data = h.message_payload(
        "",
        BOT_ID,
        GENERAL_CH,
        embeds=[
            {
                "type": "rich",
                "title": "Message Received",
                "description": "hi",
                "footer": {"text": f"Test Server | {GUILD_ID}"},
                "author": {"name": "moderator"},
                "fields": [{"name": "Attachment 1", "value": "https://x", "inline": False}],
            }
        ],
    )
    message = h.bot.state.create_message(channel=channel, data=data)
    embed = message.embeds[0]

    assert embed.title == "Message Received"
    assert embed.description == "hi"
    assert embed.footer.text.split()[-1] == str(GUILD_ID)
    assert embed.author.name == "moderator"
    assert embed.fields[0].name == "Attachment 1"


async def test_embed_helpers(h: Any) -> None:
    from classes.embed import Embed, ErrorEmbed

    embed = Embed("Title", "Description")
    embed.set_footer("footer")
    embed.set_author("author", "https://example.com/a.png")
    embed.add_field("name", 5, False)
    data = embed.to_dict()

    assert data["title"] == "Title"
    assert data["description"] == "Description"
    assert data["color"] == 0x1E90FF
    assert data["footer"]["text"] == "footer"
    assert data["author"] == {"name": "author", "icon_url": "https://example.com/a.png"}
    assert data["fields"] == [{"name": "name", "value": "5", "inline": False}]

    assert Embed("only description").to_dict()["description"] == "only description"
    assert "title" not in Embed("only description").to_dict()
    assert ErrorEmbed("oops").to_dict()["color"] == 0xFF0000
    assert "timestamp" in Embed("x", timestamp=True).to_dict()

    restored = Embed.from_dict(data)
    assert restored.title == "Title"
    assert len(restored.fields) == 1


async def test_fake_objects(h: Any) -> None:
    from utils import tools

    user = tools.create_fake_user(USER_ID)
    assert user.id == USER_ID
    assert h.bot.user.id == BOT_ID

    channel = tools.create_fake_channel(h.bot, str(DM_CH))
    assert channel.id == DM_CH

    message = tools.create_fake_message(h.bot, channel, 77)
    assert message.id == 77
    assert message.channel.id == DM_CH

    await message.edit(tools.ErrorEmbed("gone"))
    await message.add_reaction("✅")
    await message.remove_reaction("✅", h.bot.user)
    await message.clear_reactions()
    await message.delete()

    assert h.http.edits(DM_CH)[0].embed["description"] == "gone"
    assert h.http.find("PUT", "/reactions/")
    assert len(h.http.find("DELETE", "/reactions")) == 2
    assert h.http.find("DELETE", rf"^/channels/{DM_CH}/messages/77$")


async def test_modmail_channel_helpers(h: Any) -> None:
    from utils import tools

    h.setup_guild()
    h.add_ticket()
    guild = await h.bot.get_guild(GUILD_ID)
    ticket = await guild.get_channel(TICKET_CH)
    general = await guild.get_channel(GENERAL_CH)

    assert tools.is_modmail_channel(ticket)
    assert tools.is_modmail_channel(ticket, USER_ID)
    assert not tools.is_modmail_channel(ticket, MOD_ID)
    assert not tools.is_modmail_channel(general)
    assert tools.get_modmail_user(ticket).id == USER_ID
    assert tools.get_modmail_channel(h.bot, ticket).id == DM_CH

    member = await guild.fetch_member(USER_ID)
    assert (
        tools.tag_format("{username} {userid} {usermention}", member)
        == f"alice {USER_ID} <@{USER_ID}>"
    )
    assert tools.perm_format("manage_guild") == "Manage Server"


async def test_bot_accessors(h: Any) -> None:
    h.setup_guild()

    assert (await h.bot.real_user()).id == BOT_ID
    assert await h.bot.get_shard_count() == 1
    assert (await h.bot.statuses())[0].latency == 42
    assert await h.bot.started() is not None
    assert [x.id for x in await h.bot.guilds()] == [GUILD_ID]
    assert (await h.bot.get_channel(GENERAL_CH)).name == "general"
    assert await h.bot.get_channel(None) is None
    assert (await h.bot.fetch_user(USER_ID)).name == "alice"


async def test_guild_prefix_lookup(h: Any) -> None:
    from utils import tools

    h.setup_guild()
    guild = await h.bot.get_guild(GUILD_ID)

    assert await tools.get_guild_prefix(h.bot, None) == "="
    assert await tools.get_guild_prefix(h.bot, guild) == "="
    assert h.redis.kv[f"prefix:{GUILD_ID}"] == b""

    h.db.set_data(GUILD_ID, prefix="!")
    del h.redis.kv[f"prefix:{GUILD_ID}"]
    assert await tools.get_guild_prefix(h.bot, guild) == "!"
    assert h.redis.kv[f"prefix:{GUILD_ID}"] == b"!"
