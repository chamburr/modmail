from __future__ import annotations

import logging

from typing import Any

from discord.errors import Forbidden
from discord.ext import commands
from discord.permissions import PermissionOverwrite
from discord.role import Role

from classes.bot import ModMail
from classes.context import Context
from classes.embed import Embed, ErrorEmbed
from classes.guild import Guild
from classes.interaction import Interaction
from utils import checks, components, tools
from utils.converters import CategoryConverter, ChannelConverter, PingRoleConverter, RoleConverter

log = logging.getLogger(__name__)

CATEGORY_CHANNEL_LIMIT = 50

LOGGING_MODES = ["disabled", "ai", "plain"]

TEXT_SETTINGS = {
    "greeting": ("welcome", 5, "Greeting Message"),
    "closing": ("goodbye", 6, "Closing Message"),
    "aiprompt": ("aiprompt", 13, "AI Prompt"),
}


class Configuration(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    async def _get_overwrites(
        self, guild: Guild, roles: list[int]
    ) -> dict[Any, PermissionOverwrite]:
        overwrites = {await guild.default_role(): PermissionOverwrite(read_messages=False)}

        for role in roles:
            role = await guild.get_role(role)
            if role:
                overwrites[role] = PermissionOverwrite(
                    read_messages=True,
                    read_message_history=True,
                    send_messages=True,
                    embed_links=True,
                    attach_files=True,
                    add_reactions=True,
                )

        return overwrites

    @checks.bot_has_permissions(
        manage_channels=True,
        manage_roles=True,
        read_messages=True,
        read_message_history=True,
        send_messages=True,
        embed_links=True,
        attach_files=True,
        add_reactions=True,
    )
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(description="Set up ModMail.", usage="setup")
    async def setup(self, ctx: Context) -> None:
        msg = await ctx.send(Embed("Setting up..."))

        data = await tools.get_data(self.bot, ctx.guild.id)
        if await ctx.guild.get_channel(data[2]):
            await msg.edit(ErrorEmbed("The bot has already been set up."))
            return

        overwrites = await self._get_overwrites(ctx.guild, data[3])
        category = await ctx.guild.create_category(name="ModMail", overwrites=overwrites)
        logging_channel = await ctx.guild.create_text_channel(name="modmail-log", category=category)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET category=$1, logging=$2 WHERE guild=$3",
                category.id,
                logging_channel.id,
                ctx.guild.id,
            )

        await msg.edit(
            Embed(
                "Premium",
                "Please consider purchasing premium! It is the best way you can show support to "
                "us. You will get access to premium features including greeting and closing "
                "messages, advanced logging that includes chat history, as well as the snippet "
                "functionality. You will also receive priority support in our server. For more "
                f"information, see `{ctx.prefix}premium`.",
            ),
            components=[
                components.row(
                    components.link_button("Get Premium", f"{self.bot.config.BASE_URI}/premium")
                )
            ],
        )

        await ctx.send(
            Embed(
                "Setup",
                "Everything has been set up! Next up, you can give your staff access to ModMail "
                f"commands using `{ctx.prefix}accessrole [roles]` (by default, any user with the "
                f"administrator permission has full access). You can also test things out by "
                f"direct messaging me. Check out more information and configurations with "
                f"`{ctx.prefix}help`.",
            )
        )

    @commands.guild_only()
    @commands.command(
        description="Change the prefix or view the current prefix.",
        usage="prefix [new prefix]",
        aliases=["setprefix"],
        extras={
            "options": {
                "prefix": {
                    "description": "The new prefix. Leave empty to view the current one.",
                    "max_length": 10,
                }
            }
        },
    )
    async def prefix(self, ctx: Context, *, prefix: str | None = None) -> None:
        if prefix is None:
            await ctx.send(Embed(f"The prefix for this server is `{ctx.prefix}`."))
            return

        if (await ctx.message.member.guild_permissions()).administrator is False:
            raise commands.MissingPermissions(["administrator"])

        if len(prefix) > 10:
            await ctx.send(ErrorEmbed("The chosen prefix is too long."))
            return

        if prefix == self.bot.config.DEFAULT_PREFIX:
            prefix = None

        await tools.get_data(self.bot, ctx.guild.id)
        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET prefix=$1 WHERE guild=$2", prefix, ctx.guild.id)

        await self.bot.state.set(f"prefix:{ctx.guild.id}", "" if prefix is None else prefix)

        await ctx.send(
            Embed(
                "Successfully changed the prefix to "
                f"`{self.bot.config.DEFAULT_PREFIX if prefix is None else prefix}`.",
            )
        )

    @checks.bot_has_permissions(manage_channels=True, manage_roles=True)
    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Re-create the category for the ModMail channels or use an existing category.",
        usage="category [category | name]",
        extras={"options": {"name": {"description": "The category name.", "max_length": 100}}},
    )
    async def category(
        self, ctx: Context, category: CategoryConverter | None, *, name: str | None = None
    ) -> None:
        if category and name:
            await ctx.send(
                ErrorEmbed("Specify either an existing category or a name for a new one, not both.")
            )
            return

        data = await tools.get_data(self.bot, ctx.guild.id)

        if category is None:
            name = name or "ModMail"
            if len(name) > 100:
                await ctx.send(ErrorEmbed("The category name cannot be longer than 100 characters"))
                return

            if await ctx.guild.get_channel(data[2]):
                await ctx.send(
                    ErrorEmbed(
                        "A ModMail category already exists. Please delete that category and try "
                        "again."
                    )
                )
                return

            overwrites = await self._get_overwrites(ctx.guild, data[3])
            category = await ctx.guild.create_category(name=name, overwrites=overwrites)

            async with self.bot.pool.acquire() as conn:
                await conn.execute(
                    "UPDATE data SET category=$1 WHERE guild=$2", category.id, ctx.guild.id
                )

            await ctx.send(Embed("Successfully created the category."))
            return

        if category.id == data[2]:
            await ctx.send(ErrorEmbed("That category is already the ModMail category."))
            return

        channels = await ctx.guild.channels()
        slots = CATEGORY_CHANNEL_LIMIT - len(
            [x for x in channels if getattr(x, "category_id", None) == category.id]
        )

        log_channel = await ctx.guild.get_channel(data[4])
        move_log = log_channel is not None and log_channel.category_id != category.id
        if move_log:
            slots -= 1

        if slots < 0:
            await ctx.send(
                ErrorEmbed(
                    "Could not swap the category because it has too many channels to move the "
                    "logging channel over. Choose another category or remove some channels."
                )
            )
            return

        tickets = [
            x
            for x in channels
            if getattr(x, "category_id", None) == data[2] and tools.is_modmail_channel(x)
        ]
        move_tickets = len(tickets) <= slots

        if move_log:
            await log_channel.edit(category=category)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET category=$1 WHERE guild=$2", category.id, ctx.guild.id
            )

        if move_tickets:
            for ticket in tickets:
                await ticket.edit(category=category)

        if log_channel and move_tickets:
            result = "Category swapped. Logging channel and all tickets moved."
        elif log_channel:
            result = (
                "Category swapped, logging channel moved. Old tickets were unable to be moved due "
                "to the channel limit."
            )
        elif move_tickets:
            result = "Category swapped. All tickets moved."
        else:
            result = (
                "Category swapped. Old tickets were unable to be moved due to the channel limit."
            )

        await ctx.send(Embed(f"{result} New tickets will show up under {category.name}."))

    @checks.bot_has_permissions(manage_channels=True, manage_roles=True)
    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set the roles that have access to ticket related commands and replying to "
        "tickets. Choose them from a menu if no roles are specified.",
        aliases=["modrole", "supportrole"],
        usage="accessrole [roles]",
        extras={
            "options": {
                "roles": {"description": "Role mentions or IDs. Leave empty to use a menu."},
                "check": {"hidden": True},
            }
        },
    )
    async def accessrole(
        self,
        ctx: Context,
        roles: commands.Greedy[RoleConverter] = None,
        *,
        check: str | None = None,
    ) -> None:
        if check:
            await ctx.send(ErrorEmbed("The role(s) are not found. Please try again."))
            return

        if roles is None:
            data = await tools.get_data(self.bot, ctx.guild.id)
            await ctx.send(
                Embed(
                    "Access Roles",
                    "Select the roles that have access to ticket related commands and replying "
                    "to tickets. Remove every role to clear them.",
                ),
                components=[
                    components.row(
                        components.role_select(
                            "config:accessrole",
                            "Select the access roles",
                            min_values=0,
                            max_values=10,
                            default=await self._existing_roles(ctx.guild, data[3]),
                        )
                    )
                ],
            )
            return

        if len(roles) > 10:
            await ctx.send(
                ErrorEmbed(
                    "There can at most be 10 roles. Try using the command again but specify fewer "
                    "roles."
                )
            )
            return

        msg = await ctx.send(Embed("Updating roles..."))

        if not await self._set_access_roles(ctx.guild, [role.id for role in roles]):
            await msg.edit(
                ErrorEmbed(
                    "The role(s) are updated successfully. The permission overwrites for the "
                    "category failed to be changed. Update my permissions and try again or set "
                    "the overwrites manually."
                )
            )
            return

        await msg.edit(Embed("The role(s) are updated successfully."))

    async def _set_access_roles(self, guild: Guild, roles: list[int]) -> bool:
        old_data = await tools.get_data(self.bot, guild.id)

        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET accessrole=$1 WHERE guild=$2", roles, guild.id)

        data = await tools.get_data(self.bot, guild.id)
        category = await guild.get_channel(data[2])

        if category and roles:
            try:
                for role in old_data[3]:
                    role = await guild.get_role(role)

                    if role:
                        await category.set_permissions(target=role, overwrite=None)

                for role, permission in (await self._get_overwrites(guild, data[3])).items():
                    await category.set_permissions(target=role, overwrite=permission)
            except Forbidden:
                return False

        return True

    async def _existing_roles(self, guild: Guild, roles: list[int]) -> list[int]:
        return [x for x in roles if x != guild.id and await guild.get_role(x)]

    async def _ping_components(self, guild: Guild, roles: list[int]) -> list[dict[str, Any]]:
        everyone = guild.id in roles
        here = -1 in roles

        return [
            components.row(
                components.role_select(
                    "config:pingrole",
                    "Select the roles to mention",
                    min_values=0,
                    max_values=8,
                    default=(await self._existing_roles(guild, roles))[:8],
                )
            ),
            components.row(
                components.button(
                    f"@everyone: {'On' if everyone else 'Off'}",
                    "config:pingeveryone",
                    components.SUCCESS if everyone else components.SECONDARY,
                ),
                components.button(
                    f"@here: {'On' if here else 'Off'}",
                    "config:pinghere",
                    components.SUCCESS if here else components.SECONDARY,
                ),
            ),
        ]

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set the roles mentioned when a ticket is opened. You can also use "
        "`everyone` and `here`. Choose them from a menu if no roles are specified.",
        aliases=["mentionrole"],
        usage="pingrole [roles]",
        extras={
            "options": {
                "roles": {"description": "Role mentions or IDs. Leave empty to use a menu."}
            }
        },
    )
    async def pingrole(
        self,
        ctx: Context,
        roles: commands.Greedy[PingRoleConverter] = None,
    ) -> None:
        if roles is None:
            data = await tools.get_data(self.bot, ctx.guild.id)
            await ctx.send(
                Embed(
                    "Ping Roles",
                    "Select the roles that are mentioned when a ticket is opened. Remove every "
                    "role and turn off both buttons to clear them.",
                ),
                components=await self._ping_components(ctx.guild, data[8]),
            )
            return

        role_ids = []
        for role in roles:
            if not isinstance(role, Role):
                role = role.lower()
                role = role.replace("@", "", 1)

                if role == "everyone":
                    role_ids.append(ctx.guild.id)
                elif role == "here":
                    role_ids.append(-1)
                else:
                    await ctx.send(ErrorEmbed("The role(s) are not found. Please try again."))
                    return
            else:
                role_ids.append(role.id)

        if len(role_ids) > 10:
            await ctx.send(
                ErrorEmbed(
                    "There can at most be 10 roles. Try using the command again but specify fewer "
                    "roles."
                )
            )
            return

        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET pingrole=$1 WHERE guild=$2", role_ids, ctx.guild.id)

        await ctx.send(Embed("The role(s) are updated successfully."))

    @checks.bot_has_permissions(manage_channels=True)
    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Toggle ticket logging and optionally in an existing channel.",
        aliases=["logs"],
        usage="logging [channel]",
        extras={
            "options": {
                "channel": {
                    "description": "An existing channel to log tickets in. Leave empty to "
                    "toggle logging."
                }
            }
        },
    )
    async def logging(self, ctx: Context, channel: ChannelConverter | None) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)

        if data[4] and channel is None:
            async with self.bot.pool.acquire() as conn:
                await conn.execute("UPDATE data SET logging=$1 WHERE guild=$2", None, ctx.guild.id)

            await ctx.send(Embed("ModMail logging is disabled. You may delete the channel."))
            return

        category = await ctx.guild.get_channel(data[2])
        if category is None:
            await ctx.send(
                ErrorEmbed(
                    f"Your server does not have a ModMail category yet. Use either "
                    f"`{ctx.prefix}setup` or `{ctx.prefix}category` to create the category first."
                )
            )
            return

        if channel is None:
            channel = await ctx.guild.create_text_channel(name="modmail-log", category=category)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET logging=$1 WHERE guild=$2", channel.id, ctx.guild.id
            )

        await ctx.send(Embed("ModMail logging is enabled."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Toggle whether commands are required to reply to a ticket.",
        aliases=["commandrequired"],
        usage="commandonly [enabled]",
        extras={
            "options": {"enabled": {"description": "Whether to enable it. Leave empty to toggle."}}
        },
    )
    async def commandonly(self, ctx: Context, enabled: bool | None = None) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)
        if enabled is None:
            enabled = data[11] is False

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET commandonly=$1 WHERE guild=$2", enabled, ctx.guild.id
            )

        await ctx.send(Embed(f"Command only mode is {'enabled' if enabled else 'disabled'}."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Toggle whether timed out members are blocked from messaging ModMail.",
        aliases=["timeoutblock"],
        usage="blocktimeout [enabled]",
        extras={
            "options": {"enabled": {"description": "Whether to enable it. Leave empty to toggle."}}
        },
    )
    async def blocktimeout(self, ctx: Context, enabled: bool | None = None) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)
        if enabled is None:
            enabled = data[15] is False

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET blocktimeout=$1 WHERE guild=$2", enabled, ctx.guild.id
            )

        await ctx.send(
            Embed(
                "Timed out members are "
                f"{'blocked from' if enabled else 'allowed to continue'} messaging ModMail."
            )
        )

    async def _text_modal(self, ctx: Context, setting: str) -> dict[str, Any]:
        _, index, title = TEXT_SETTINGS[setting]
        data = await tools.get_data(self.bot, ctx.guild.id)

        return components.modal(
            f"command:{ctx.command.name}",
            title,
            components.text_input(
                "text",
                "Text (leave empty to clear)",
                components.PARAGRAPH,
                value=data[index],
                required=False,
                max_length=2000,
            ),
        )

    async def greeting_modal(self, ctx: Context, values: dict[str, str]) -> dict[str, Any] | None:
        return await self._text_modal(ctx, "greeting")

    async def closing_modal(self, ctx: Context, values: dict[str, str]) -> dict[str, Any] | None:
        return await self._text_modal(ctx, "closing")

    async def aiprompt_modal(self, ctx: Context, values: dict[str, str]) -> dict[str, Any] | None:
        return await self._text_modal(ctx, "aiprompt")

    @checks.in_database()
    @checks.is_premium()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set or clear the message that is sent when a new ticket is opened. Tags "
        "`{username}`, `{userid}` and `{usermention}` can be used.",
        aliases=["welcomemessage", "greetmessage"],
        usage="greetingmessage [text]",
        extras={
            "modal": "greeting_modal",
            "options": {"text": {"hidden": True}},
        },
    )
    async def greetingmessage(self, ctx: Context, *, text: str | None = None) -> None:
        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET welcome=$1 WHERE guild=$2", text, ctx.guild.id)

        await ctx.send(Embed("The greeting message is set successfully."))

    @checks.in_database()
    @checks.is_premium()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set or clear the message that is sent when a ticket is closed. Tags "
        "`{username}`, `{userid}` and `{usermention}` can be used.",
        aliases=["goodbyemessage", "closemessage"],
        usage="closingmessage [text]",
        extras={
            "modal": "closing_modal",
            "options": {"text": {"hidden": True}},
        },
    )
    async def closingmessage(self, ctx: Context, *, text: str | None = None) -> None:
        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET goodbye=$1 WHERE guild=$2", text, ctx.guild.id)

        await ctx.send(Embed("The closing message is set successfully."))

    @checks.in_database()
    @checks.is_premium()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set advanced logging which includes messages sent and received, to "
        "disabled, enabled with AI summary, or enabled without AI summary. Cycles between them "
        "if no mode is specified.",
        aliases=["advancedlogging", "advancedlogs"],
        usage="loggingplus [disabled|ai|plain]",
        extras={
            "options": {
                "mode": {
                    "description": "The logging mode. Leave empty to switch to the next one.",
                    "choices": [
                        {"name": "Disabled", "value": "disabled"},
                        {"name": "Enabled with AI summary", "value": "ai"},
                        {"name": "Enabled without AI summary", "value": "plain"},
                    ],
                }
            }
        },
    )
    async def loggingplus(self, ctx: Context, mode: str | None = None) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)

        if mode is None:
            value = (data[7] + 1) % 3
        elif mode.lower() in LOGGING_MODES:
            value = LOGGING_MODES.index(mode.lower())
        else:
            raise commands.BadArgument("Invalid logging mode.")

        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET loggingplus=$1 WHERE guild=$2", value, ctx.guild.id)

        if value == 1:
            await ctx.send(Embed("Advanced logging is enabled with AI summary."))
        elif value == 2:
            await ctx.send(Embed("Advanced logging is enabled without AI summary."))
        else:
            await ctx.send(Embed("Advanced logging is disabled."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Toggle default anonymous messages.",
        usage="anonymous [enabled]",
        extras={
            "options": {"enabled": {"description": "Whether to enable it. Leave empty to toggle."}}
        },
    )
    async def anonymous(self, ctx: Context, enabled: bool | None = None) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)
        if enabled is None:
            enabled = data[10] is False

        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET anonymous=$1 WHERE guild=$2", enabled, ctx.guild.id)

        await ctx.send(Embed(f"Anonymous messaging is {'enabled' if enabled else 'disabled'}."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Toggle whether tickets can be created, optionally with reason if disabling.",
        aliases=["enable", "disable"],
        usage="toggle [reason]",
        extras={
            "options": {"reason": {"description": "The reason shown to users when disabling."}}
        },
    )
    async def toggle(self, ctx: Context, *, reason: str = "") -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET toggle=$1 WHERE guild=$2",
                reason if data[12] is None else None,
                ctx.guild.id,
            )

        await ctx.send(
            Embed(f"Ticket creation is {'disabled' if data[12] is None else 'enabled'}.")
        )

    @checks.in_database()
    @checks.is_premium()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set or clear the additional AI prompt used by the `aireply` command.",
        usage="aiprompt [text]",
        extras={
            "modal": "aiprompt_modal",
            "options": {"text": {"hidden": True}},
        },
    )
    async def aiprompt(self, ctx: Context, *, text: str | None = None) -> None:
        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET aiprompt=$1 WHERE guild=$2", text, ctx.guild.id)

        await ctx.send(Embed("The AI prompt is set successfully."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Send a message with a button that members can use to create a ticket, "
        "optionally with a custom message.",
        aliases=["ticketpanel"],
        usage="panel [message]",
        extras={
            "options": {
                "message": {
                    "description": "The message shown above the button.",
                    "max_length": 2000,
                }
            }
        },
    )
    async def panel(self, ctx: Context, *, message: str | None = None) -> None:
        await ctx.channel.send(
            Embed(
                "Create Ticket",
                message
                or "Click the button below to create a ticket and contact the staff of this "
                "server.",
            ),
            components=[
                components.row(components.button("Create Ticket", "panel:open", components.PRIMARY))
            ],
        )

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="View the configurations for the current server.", usage="viewconfig"
    )
    async def viewconfig(self, ctx: Context) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)
        category = await ctx.guild.get_channel(data[2])
        logging = await ctx.guild.get_channel(data[4])

        access = []
        for role in data[3]:
            access.append(f"<@&{role}>")

        ping = []
        for role in data[8]:
            if role == -1:
                ping.append("@here")
            elif role == ctx.guild.id:
                ping.append("@everyone")
            else:
                ping.append(f"<@&{role}>")

        loggingplus = ""
        if data[7] == 0:
            loggingplus = "Disabled"
        elif data[7] == 1:
            loggingplus = "Enabled with AI summary"
        else:
            loggingplus = "Enabled without AI summary"

        toggle = data[12]
        if toggle and len(toggle) > 989:
            toggle = toggle[:986] + "..."
        elif toggle == "":
            toggle = "No reason was provided."

        greeting = data[5]
        if greeting and len(greeting) > 1000:
            greeting = greeting[:997] + "..."

        closing = data[6]
        if closing and len(closing) > 1000:
            closing = closing[:997] + "..."

        prompt = data[13]
        if prompt and len(prompt) > 1000:
            prompt = prompt[:997] + "..."

        embed = Embed(title="Server Configurations")
        embed.add_field("Prefix", ctx.prefix)
        embed.add_field("Category", "*Not set*" if category is None else category.name)
        embed.add_field("Access Roles", "*Not set*" if len(access) == 0 else " ".join(access))
        embed.add_field("Ping Roles", "*Not set*" if len(ping) == 0 else " ".join(ping))
        embed.add_field("Logging", "*Not set*" if logging is None else f"<#{logging.id}>")
        embed.add_field("Advanced Logging", loggingplus)
        embed.add_field("Anonymous Messaging", "Enabled" if data[10] is True else "Disabled")
        embed.add_field("Command Only", "Enabled" if data[11] is True else "Disabled")
        embed.add_field("Block Timed Out Members", "Enabled" if data[15] is True else "Disabled")
        embed.add_field("Ticket Creation", "Enabled" if toggle is None else f"Disabled ({toggle})")
        embed.add_field("Greeting Message", "*Not set*" if greeting is None else greeting, False)
        embed.add_field("Closing Message", "*Not set*" if closing is None else closing, False)
        embed.add_field("AI Prompt", "*Not set*" if prompt is None else prompt, False)

        await ctx.send(embed)

    async def _authorize(self, interaction: Interaction) -> bool:
        if not interaction.guild_id:
            return False

        if not interaction.is_administrator:
            await interaction.reply(
                ErrorEmbed(
                    "Permission Denied",
                    "You do not have permission to use this. Permissions needed: Administrator.",
                )
            )
            return False

        return True

    @commands.Cog.listener()
    async def on_component(self, interaction: Interaction) -> None:
        if interaction.kind != "config":
            return

        action = interaction.action
        if action not in ["accessrole", "pingrole", "pingeveryone", "pinghere"]:
            return

        if not await self._authorize(interaction):
            return

        guild = await self.bot.get_guild(interaction.guild_id)
        data = await tools.get_data(self.bot, guild.id)

        if action == "accessrole":
            await interaction.defer_update()

            if await self._set_access_roles(guild, [int(x) for x in interaction.values]):
                await interaction.edit(
                    Embed("The role(s) are updated successfully."), components=[]
                )
            else:
                await interaction.edit(
                    ErrorEmbed(
                        "The role(s) are updated successfully. The permission overwrites for the "
                        "category failed to be changed. Update my permissions and try again or "
                        "set the overwrites manually."
                    ),
                    components=[],
                )

            return

        roles = list(data[8])

        if action == "pingrole":
            roles = [x for x in roles if x in [guild.id, -1]] + [
                int(x) for x in interaction.values if int(x) != guild.id
            ]
        else:
            special = guild.id if action == "pingeveryone" else -1
            if special in roles:
                roles.remove(special)
            else:
                roles.append(special)

        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET pingrole=$1 WHERE guild=$2", roles[:10], guild.id)

        await interaction.update(components=await self._ping_components(guild, roles[:10]))


async def setup(bot: ModMail) -> None:
    await bot.add_cog(Configuration(bot))
