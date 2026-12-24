from __future__ import annotations

import logging
import time
import typing

from typing import TYPE_CHECKING, Any

import discord

from discord.ext import commands
from discord.http import Route
from discord.user import User

from classes.channel import DMChannel, TextChannel
from classes.embed import Embed, ErrorEmbed
from classes.message import Message
from utils.converters import CategoryConverter

if TYPE_CHECKING:
    from classes.bot import ModMail
    from classes.context import Context
    from classes.guild import Guild

log = logging.getLogger(__name__)


def create_fake_user(user_id: int | str | None) -> User:
    return User(
        state=None,
        data={
            "username": "",
            "id": str(user_id),
            "discriminator": "",
            "avatar": "",
        },
    )


def create_fake_channel(bot: ModMail, channel_id: int | str) -> DMChannel:
    return DMChannel(me=bot.user, state=bot.state, data={"id": channel_id})


def create_fake_message(bot: ModMail, channel: DMChannel, message_id: int) -> Message:
    return Message(
        state=bot.state,
        channel=channel,
        data={
            "id": message_id,
            "channel_id": channel.id,
            "attachments": [],
            "embeds": [],
            "edited_timestamp": 0,
            "type": 0,
            "pinned": False,
            "mention_everyone": False,
            "tts": False,
            "content": "",
        },
    )


def _slash_param_required(param: commands.Parameter) -> bool:
    if param.default is not param.empty:
        return False

    if typing.get_origin(param.annotation) is typing.Union and type(None) in typing.get_args(
        param.annotation
    ):
        return False

    return True


def slash_name(command: commands.Command) -> str:
    return command.extras.get("slash", command.name)


def get_slash_command(bot: ModMail, name: str) -> commands.Command | None:
    for command in bot.commands:
        if slash_name(command) == name:
            return command

    return None


def format_usage(prefix: str, command: commands.Command) -> str:
    lines = [x.strip() for x in command.usage.split("\n")]
    if prefix == "/":
        lines = [
            slash_name(command) + x[len(command.name) :] if x.startswith(command.name) else x
            for x in lines
        ]

    return "\n".join([prefix + x for x in lines])


def _slash_options(command: commands.Command) -> list[dict[str, Any]]:
    options = []
    for param in command.clean_params.values():
        option = {
            "type": 3,
            "name": param.name.lower(),
            "description": f"The {param.name}.",
            "required": _slash_param_required(param),
        }

        if CategoryConverter in (param.annotation, *typing.get_args(param.annotation)):
            option["type"] = 7
            option["channel_types"] = [4]

        options.append(option)

    options.sort(key=lambda option: not option["required"])

    return options


def _slash_description(command: commands.Command) -> str:
    description = command.description or command.name
    if len(description) > 100:
        description = description[:97] + "..."

    return description


def _slash_contexts(command: commands.Command) -> list[int]:
    qualnames = [getattr(check, "__qualname__", "") for check in command.checks]
    if any(qualname.startswith("guild_only.") for qualname in qualnames):
        return [0]
    elif any(qualname.startswith("dm_only.") for qualname in qualnames):
        return [1]

    return [0, 1]


def build_slash_commands(bot: ModMail, restricted: bool = False) -> list[dict[str, Any]]:
    entries: dict[str, dict[str, Any]] = {}

    for command in sorted(bot.commands, key=lambda command: command.name):
        if (command.cog_name in ["Admin", "Owner"]) is not restricted:
            continue

        options = _slash_options(command)
        contexts = _slash_contexts(command)
        name, _, subcommand = slash_name(command).partition(" ")

        if subcommand:
            entry = entries.setdefault(
                name,
                {
                    "type": 1,
                    "name": name,
                    "description": f"{name.capitalize()} commands.",
                    "contexts": [],
                    "options": [],
                },
            )
            entry["contexts"] = sorted(set(entry["contexts"] + contexts))
            option = {
                "type": 1,
                "name": subcommand,
                "description": _slash_description(command),
            }
            if options:
                option["options"] = options

            entry["options"].append(option)
            entry["options"].sort(key=lambda option: option["name"])
        else:
            entry = {
                "type": 1,
                "name": name,
                "description": _slash_description(command),
                "contexts": contexts,
            }
            if options:
                entry["options"] = options

            entries[name] = entry

    payload = sorted(entries.values(), key=lambda entry: entry["name"])

    if restricted:
        for entry in payload:
            del entry["contexts"]
            entry["default_member_permissions"] = "0"

    return payload


async def create_paginator(bot: ModMail, ctx: Context, pages: list[Embed]) -> None:
    if len(pages) == 1:
        embed = pages[0]
        embed.set_footer()
        await ctx.send(embed)
        return

    msg = await ctx.send(pages[0])

    for reaction in ["⏮️", "◀️", "⏹️", "▶️", "⏭️"]:
        await msg.add_reaction(reaction)

    await bot.state.set(
        f"reaction_menu:{msg.channel.id}:{msg.id}",
        {
            "kind": "paginator",
            "end": int(time.time()) + 180,
            "data": {
                "page": 0,
                "all_pages": [page.to_dict() for page in pages],
            },
        },
    )
    await bot.state.sadd("reaction_menu_keys", f"reaction_menu:{msg.channel.id}:{msg.id}")


async def select_guild(bot: ModMail, message: Message, msg: Message) -> None:
    guilds = {}

    user_guilds = await get_user_guilds(bot, message.author)
    if user_guilds is None:
        embed = Embed(
            f"Please [click here]({bot.config.BASE_URI}/login?redirect=/authorized) to verify. "
            "This will allow the bot to see your servers and is required for the bot to function. "
            "Then, close the page and return back here."
        )
        await msg.edit(embed)

        await bot.state.set(
            f"user_select:{message.author.id}",
            {
                "message": message._data,
                "msg": msg._data,
            },
        )

        return

    for guild in user_guilds:
        guild = await bot.get_guild(guild)
        if guild is None:
            continue

        channel = None
        for text_channel in await guild.text_channels():
            if is_modmail_channel(text_channel, message.author.id):
                channel = text_channel

        if not channel:
            guilds[str(guild.id)] = (guild.name, False)
        else:
            guilds[str(guild.id)] = (guild.name, True)

    if len(guilds) == 0:
        await message.channel.send(ErrorEmbed("Oops, something strange happened. No server found."))
        return

    embeds = []

    for chunk in [list(guilds.items())[i : i + 10] for i in range(0, len(guilds), 10)]:
        embed = Embed(
            "Select Server",
            "Please select the server you want to send this message to. You can do so by reacting "
            "with the corresponding emote.",
        )

        if len(guilds) > 10:
            embed.set_footer("Use the reactions to flip pages.")

        for guild, value in chunk:
            embed.add_field(
                f"{len(embed.fields) + 1}: {value[0]}",
                f"{'Create a new ticket.' if value[1] is False else 'Existing ticket.'}\n"
                f"Server ID: {guild}",
            )

        embeds.append(embed)

    await msg.edit(embeds[0])

    if len(guilds) > 10:
        await msg.add_reaction("◀️")
        await msg.add_reaction("▶️")

    emojis = ["1⃣", "2⃣", "3⃣", "4⃣", "5⃣", "6⃣", "7⃣", "8⃣", "9⃣", "🔟"]

    for reaction in emojis[: len(embeds[0].fields)]:
        await msg.add_reaction(reaction)

    await bot.state.set(
        f"reaction_menu:{msg.channel.id}:{msg.id}",
        {
            "kind": "selection",
            "end": int(time.time()) + 180,
            "data": {
                "msg": message._data,
                "page": 0,
                "all_pages": [embed.to_dict() for embed in embeds],
            },
        },
    )
    await bot.state.sadd("reaction_menu_keys", f"reaction_menu:{msg.channel.id}:{msg.id}")


async def get_reaction_menu(
    bot: ModMail, payload: discord.RawReactionActionEvent, kind: str
) -> tuple[dict[str, Any], DMChannel, Message] | tuple[None, None, None]:
    menu = await bot.state.get(f"reaction_menu:{payload.channel_id}:{payload.message_id}")
    if menu and menu["kind"] == kind:
        channel = create_fake_channel(bot, payload.channel_id)
        message = create_fake_message(bot, channel, payload.message_id)

        return menu, channel, message

    return None, None, None


async def get_data(bot: ModMail, guild: int) -> Any:
    async with bot.pool.acquire() as conn:
        res = await conn.fetchrow("SELECT * FROM data WHERE guild=$1", guild)
        if res:
            return res

        return await conn.fetchrow(
            "INSERT INTO data VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14) "
            "RETURNING *",
            guild,
            None,
            None,
            [],
            None,
            None,
            None,
            0,
            [],
            [],
            False,
            False,
            None,
            None,
        )


async def can_view_logs(bot: ModMail, channel_id: int, user_id: int | None) -> bool:
    channel = await bot.get_channel(channel_id)
    guild = getattr(channel, "guild", None)
    if guild is None or user_id is None:
        return False

    member = await guild.get_member(user_id)
    if member is None:
        try:
            member = await guild.fetch_member(user_id)
        except discord.NotFound:
            return False

    if (await member.guild_permissions()).administrator:
        return True

    data = await get_data(bot, guild.id)
    return any(role in member._roles for role in data[3])


async def get_guild_prefix(bot: ModMail, guild: Guild | None) -> str | None:
    if not guild:
        return bot.config.DEFAULT_PREFIX

    prefix = await bot.state.get(f"prefix:{guild.id}", False)
    if prefix == "":
        return bot.config.DEFAULT_PREFIX
    elif prefix is not None:
        return prefix

    async with bot.pool.acquire() as conn:
        res = await conn.fetchrow("SELECT prefix FROM data WHERE guild=$1", guild.id)

    if res and res[0]:
        await bot.state.set(f"prefix:{guild.id}", res[0])
        return res[0]

    await bot.state.set(f"prefix:{guild.id}", "")
    return bot.config.DEFAULT_PREFIX


async def get_user_settings(bot: ModMail, user: int) -> Any:
    async with bot.pool.acquire() as conn:
        return await conn.fetchrow("SELECT confirmation FROM account WHERE identifier=$1", user)


async def get_user_guilds(bot: ModMail, member: discord.abc.Snowflake) -> list[int] | None:
    user_guilds = await bot.state.get(f"user_guilds:{member.id}")
    if user_guilds is not None:
        return [int(guild) for guild in user_guilds]

    token = await bot.state.get(f"user_token:{member.id}", False)
    if token is None:
        async with bot.pool.acquire() as conn:
            res = await conn.fetchrow("SELECT token FROM account WHERE identifier=$1", member.id)

        if not res or not res[0]:
            return None

        async with bot.session.post(
            f"{Route.BASE}/oauth2/token",
            data={
                "client_id": bot.config.BOT_CLIENT_ID,
                "client_secret": bot.config.BOT_CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": res[0],
            },
        ) as response:
            if response.status != 200:
                async with bot.pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE account SET token=NULL WHERE identifier=$1",
                        member.id,
                    )
                return None

            response = await response.json()

        token = response["access_token"]
        await bot.state.set(f"user_token:{member.id}", token)
        await bot.state.expire(f"user_token:{member.id}", response["expires_in"])

        async with bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE account SET token=$1 WHERE identifier=$2",
                response["refresh_token"],
                member.id,
            )

    async with bot.session.get(
        f"{Route.BASE}/users/@me/guilds",
        params={"limit": 200},
        headers={"Authorization": f"Bearer {token}"},
    ) as response:
        if response.status == 401:
            await bot.state.delete(f"user_token:{member.id}")
            return await get_user_guilds(bot, member)

        if response.status != 200:
            raise discord.HTTPException(response, await response.text())

        guilds = [guild["id"] for guild in await response.json()]

    await bot.state.set(f"user_guilds:{member.id}", guilds)
    await bot.state.expire(f"user_guilds:{member.id}", 10)

    return [int(guild) for guild in guilds]


async def get_premium_slots(bot: ModMail, user: int) -> int:
    if str(user) in (bot.config.OWNER_USERS or "").split(",") + (
        bot.config.ADMIN_USERS or ""
    ).split(","):
        return 1000

    guild = None
    if bot.config.MAIN_SERVER:
        guild = await bot.get_guild(int(bot.config.MAIN_SERVER))

    if guild:
        try:
            member = await guild.fetch_member(user)
        except discord.NotFound:
            member = None

        if member:
            if int(bot.config.PREMIUM5_ROLE) in member._roles:
                return 5
            elif int(bot.config.PREMIUM3_ROLE) in member._roles:
                return 3
            elif int(bot.config.PREMIUM1_ROLE) in member._roles:
                return 1

    async with bot.pool.acquire() as conn:
        res = await conn.fetchrow("SELECT guild FROM premium WHERE identifier=$1", user)

    if res:
        return 1

    return 0


async def remove_premium(bot: ModMail, guild: int) -> None:
    async with bot.pool.acquire() as conn:
        await conn.execute(
            "UPDATE data SET welcome=$1, goodbye=$2, loggingplus=$3, aiprompt=$4 WHERE guild=$5",
            None,
            None,
            0,
            None,
            guild,
        )
        await conn.execute("DELETE FROM snippet WHERE guild=$1", guild)


async def is_user_banned(bot: ModMail, user: discord.abc.Snowflake) -> bool:
    return await bot.state.sismember("banned_users", user.id)


async def is_guild_banned(bot: ModMail, guild: discord.abc.Snowflake) -> bool:
    return await bot.state.sismember("banned_guilds", guild.id)


def is_modmail_channel(channel: Any, user_id: int | str | None = None) -> bool:
    if not getattr(channel, "topic", None) or not channel.topic.startswith("ModMail Channel "):
        return False

    parts = channel.topic.replace("ModMail Channel ", "").split(" ")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return False

    if user_id and parts[0] != str(user_id):
        return False

    return True


def get_modmail_user(channel: TextChannel) -> User:
    return create_fake_user(channel.topic.replace("ModMail Channel ", "").split(" ")[0])


def get_modmail_channel(bot: ModMail, channel: TextChannel) -> DMChannel:
    return create_fake_channel(bot, channel.topic.replace("ModMail Channel ", "").split(" ")[1])


def add_stickers(embed: Embed, message: Message) -> None:
    for sticker in message.stickers:
        embed.add_field("Sticker", sticker.name, False)

    images = [x for x in message.stickers if x.format is not discord.StickerFormatType.lottie]
    if images:
        embed.set_image(url=images[0].url)


def perm_format(perm: str) -> str:
    return perm.replace("_", " ").replace("guild", "server").title()


def tag_format(message: str, author: Any) -> str:
    tags = {
        "{username}": author.name,
        "{userid}": str(author.id),
        "{usermention}": author.mention,
    }

    for tag, val in tags.items():
        message = message.replace(tag, val)

    if len(message) > 2048:
        return message[:2045] + "..."

    return message
