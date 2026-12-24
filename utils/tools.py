from __future__ import annotations

import asyncio
import datetime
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
from utils import components
from utils.converters import (
    CategoryConverter,
    ChannelConverter,
    MemberConverter,
    RoleConverter,
    UserConverter,
)

if TYPE_CHECKING:
    from classes.bot import ModMail
    from classes.context import Context
    from classes.guild import Guild
    from classes.interaction import Interaction

log = logging.getLogger(__name__)

ATTACHMENT_LIMIT = 20 * 1024 * 1024
ATTACHMENT_ERROR = "Each attachment can be at most 20 MB. Please try again."
UPLOAD_ERROR = (
    "The attachments are too large to send. Please try again with smaller or fewer attachments."
)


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


def is_ephemeral(command: commands.Command) -> bool:
    return command.extras.get("ephemeral", command.cog_name == "Configuration")


def format_usage(prefix: str, command: commands.Command) -> str:
    lines = [x.strip() for x in command.usage.split("\n")]
    if prefix == "/":
        lines = [
            slash_name(command) + x[len(command.name) :] if x.startswith(command.name) else x
            for x in lines
        ]

    return "\n".join([prefix + x for x in lines])


def _option_type(annotation: Any) -> int:
    greedy = isinstance(annotation, commands.Greedy)
    if greedy:
        annotation = annotation.converter

    candidates = [x for x in typing.get_args(annotation) if x is not type(None)] or [annotation]

    for candidate in candidates:
        if not isinstance(candidate, type):
            continue

        if issubclass(candidate, (MemberConverter, UserConverter)):
            return 6
        elif greedy:
            continue
        elif issubclass(candidate, ChannelConverter):
            return 7
        elif issubclass(candidate, RoleConverter):
            return 8
        elif candidate is bool:
            return 5

    return 3


def option_metadata(command: commands.Command, name: str) -> dict[str, Any]:
    return command.extras.get("options", {}).get(name, {})


def _slash_options(command: commands.Command) -> list[dict[str, Any]]:
    options = []
    for param in command.clean_params.values():
        if option_metadata(command, param.name).get("hidden"):
            continue

        option = {
            "type": _option_type(param.annotation),
            "name": param.name.lower(),
            "description": f"The {param.name}.",
            "required": _slash_param_required(param),
        }
        if CategoryConverter in (param.annotation, *typing.get_args(param.annotation)):
            option["type"] = 7
            option["channel_types"] = [4]
        elif option["type"] == 7:
            option["channel_types"] = [0, 5]

        option.update(option_metadata(command, param.name))
        if "autocomplete" in option:
            option["autocomplete"] = True

        options.append(option)

    options.sort(key=lambda option: not option["required"])

    return options


def quote_argument(value: str) -> str:
    return '"' + value.replace('"', '\\"') + '"'


def build_arguments(command: commands.Command, values: dict[str, str]) -> str:
    args = ""
    for param in command.clean_params.values():
        value = values.get(param.name.lower())
        if value is None or value == "":
            continue

        if param.kind is param.KEYWORD_ONLY or isinstance(param.annotation, commands.Greedy):
            args += f" {value}"
        else:
            args += f" {quote_argument(value)}"

    return args


async def autocomplete(
    bot: ModMail, source: str, data: dict[str, Any], value: str
) -> list[dict[str, str]]:
    guild_id = int(data["guild_id"]) if data.get("guild_id") else None
    user = data["member"]["user"] if data.get("member") else data["user"]
    choices: list[tuple[str, str]] = []

    if source == "command":
        for command in bot.commands:
            if command.cog_name not in ["Admin", "Owner"]:
                choices.append((slash_name(command), slash_name(command)))
    elif source == "snippet" and guild_id:
        async with bot.pool.acquire() as conn:
            res = await conn.fetch("SELECT name, content FROM snippet WHERE guild=$1", guild_id)

        choices = [(x[0], x[0]) for x in res]
    elif source == "blacklist" and guild_id:
        for identifier in (await get_data(bot, guild_id))[9]:
            cached = await bot.get_user(identifier)
            name = f"{cached.name} ({identifier})" if cached else str(identifier)
            choices.append((name, str(identifier)))

        guild = await bot.get_guild(guild_id)
        for identifier in (await get_data(bot, guild_id))[14]:
            role = await guild.get_role(identifier) if guild else None
            name = f"@{role.name} ({identifier})" if role else str(identifier)
            choices.append((name, str(identifier)))
    elif source in ["premium", "server"]:
        guilds: list[int] = []

        if source == "premium":
            async with bot.pool.acquire() as conn:
                res = await conn.fetchrow(
                    "SELECT guild FROM premium WHERE identifier=$1", int(user["id"])
                )

            guilds = list(res[0]) if res and res[0] else []
        else:
            try:
                guilds = (
                    await asyncio.wait_for(
                        get_user_guilds(bot, create_fake_user(user["id"])), timeout=2
                    )
                    or []
                )
            except (asyncio.TimeoutError, discord.HTTPException):
                guilds = []

        for identifier in guilds:
            guild = await bot.get_guild(identifier)
            if guild:
                choices.append((guild.name, str(identifier)))
            elif source == "premium":
                choices.append((f"Unknown server ({identifier})", str(identifier)))

    value = value.strip().lower()
    choices = [x for x in sorted(choices) if value in x[0].lower()]

    return [{"name": name[:100], "value": value} for name, value in choices[:25]]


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


async def create_menu(
    bot: ModMail, msg: discord.Message, kind: str, data: dict[str, Any], user: int | None = None
) -> None:
    key = f"menu:{msg.channel.id}:{msg.id}"
    await bot.state.set(
        key, {"kind": kind, "end": int(time.time()) + 180, "user": user, "data": data}
    )
    await bot.state.sadd("menu_keys", key)


async def get_menu(
    bot: ModMail, interaction: Interaction, kind: str
) -> tuple[dict[str, Any], DMChannel, Message] | tuple[None, None, None]:
    menu = await bot.state.get(f"menu:{interaction.channel_id}:{interaction.message_id}")
    if menu and menu["kind"] == kind:
        channel = create_fake_channel(bot, interaction.channel_id)
        message = create_fake_message(bot, channel, interaction.message_id)

        return menu, channel, message

    return None, None, None


async def check_menu(interaction: Interaction, menu: dict[str, Any] | None) -> bool:
    if menu is None:
        await interaction.reply(ErrorEmbed("This menu has expired."))
        return False

    if menu.get("user") and menu["user"] != interaction.user_id:
        await interaction.reply(
            ErrorEmbed("This menu can only be used by the person who opened it.")
        )
        return False

    return True


async def save_menu(bot: ModMail, channel_id: int, message_id: int, menu: dict[str, Any]) -> None:
    menu["end"] = int(time.time()) + 180
    await bot.state.set(f"menu:{channel_id}:{message_id}", menu)


async def delete_menu(bot: ModMail, channel_id: int, message_id: int) -> None:
    await bot.state.delete(f"menu:{channel_id}:{message_id}")
    await bot.state.srem("menu_keys", f"menu:{channel_id}:{message_id}")


def paginator_components(page: int, total: int) -> list[dict[str, Any]]:
    return [
        components.row(
            components.button("First", "paginator:first", disabled=page == 0),
            components.button("Previous", "paginator:prev", disabled=page == 0),
            components.button(f"Page {page + 1}/{total}", "paginator:page", disabled=True),
            components.button("Next", "paginator:next", disabled=page == total - 1),
            components.button("Last", "paginator:last", disabled=page == total - 1),
        )
    ]


async def create_paginator(bot: ModMail, ctx: Context, pages: list[Embed]) -> None:
    if len(pages) == 1:
        embed = pages[0]
        embed.set_footer()
        await ctx.send(embed)
        return

    msg = await ctx.send(pages[0], components=paginator_components(0, len(pages)))

    await create_menu(
        bot,
        msg,
        "paginator",
        {"page": 0, "all_pages": [page.to_dict() for page in pages]},
        ctx.author.id,
    )


def selection_components(guilds: list[list[Any]], page: int) -> list[dict[str, Any]]:
    rows = [
        components.row(
            components.string_select(
                "selection:choose",
                [
                    components.option(
                        name,
                        str(guild),
                        "Existing ticket." if existing else "Create a new ticket.",
                    )
                    for guild, name, existing in guilds[page * 25 : (page + 1) * 25]
                ],
                placeholder="Select a server",
            )
        )
    ]

    total = (len(guilds) + 24) // 25
    if total > 1:
        rows.append(
            components.row(
                components.button("Previous", "selection:prev", disabled=page == 0),
                components.button(f"Page {page + 1}/{total}", "selection:page", disabled=True),
                components.button("Next", "selection:next", disabled=page == total - 1),
            )
        )

    return rows


async def select_guild(bot: ModMail, message: Message, msg: Message) -> None:
    guilds = []

    user_guilds = await get_user_guilds(bot, message.author)
    if user_guilds is None:
        embed = Embed(
            "Please verify using the button below. This will allow the bot to see your servers "
            "and is required for the bot to function. Then, close the page and return back here."
        )
        await msg.edit(
            embed,
            components=[
                components.row(
                    components.link_button(
                        "Verify", f"{bot.config.BASE_URI}/login?redirect=/authorized"
                    )
                )
            ],
        )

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

        guilds.append([guild.id, guild.name, channel is not None])

    if len(guilds) == 0:
        await message.channel.send(ErrorEmbed("Oops, something strange happened. No server found."))
        return

    embed = Embed(
        "Select Server",
        "Please select the server you want to send this message to using the menu below.",
    )

    await msg.edit(embed, components=selection_components(guilds, 0))

    await create_menu(
        bot,
        msg,
        "selection",
        {"msg": message._data, "page": 0, "guilds": guilds},
        message.author.id,
    )


async def get_data(bot: ModMail, guild: int) -> Any:
    async with bot.pool.acquire() as conn:
        res = await conn.fetchrow("SELECT * FROM data WHERE guild=$1", guild)
        if res:
            return res

        return await conn.fetchrow(
            "INSERT INTO data VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, "
            "$15, $16) RETURNING *",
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
            [],
            False,
        )


def is_blacklisted(data: Any, user_id: int, roles: typing.Iterable[int | str]) -> bool:
    return user_id in data[9] or any(int(role) in data[14] for role in roles)


def is_timeout_blocked(data: Any, until: datetime.datetime | None) -> bool:
    return data[15] is True and until is not None and discord.utils.utcnow() < until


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


async def has_premium(bot: ModMail, guild: int) -> bool:
    if not bot.config.MAIN_SERVER:
        return True

    async with bot.pool.acquire() as conn:
        res = await conn.fetchrow("SELECT identifier FROM premium WHERE $1=any(guild)", guild)

    return res is not None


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


def attachments_too_large(message: Message) -> bool:
    return any(x.size > ATTACHMENT_LIMIT for x in message.attachments)


def is_too_large(error: discord.HTTPException) -> bool:
    return error.status == 413 or error.code == 40005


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
