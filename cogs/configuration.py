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
from utils import checks, tools
from utils.converters import CategoryConverter, ChannelConverter, PingRoleConverter, RoleConverter

log = logging.getLogger(__name__)

CATEGORY_CHANNEL_LIMIT = 50


class Configuration(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    async def _get_overwrites(
        self, ctx: Context, roles: list[int]
    ) -> dict[Any, PermissionOverwrite]:
        overwrites = {await ctx.guild.default_role(): PermissionOverwrite(read_messages=False)}

        for role in roles:
            role = await ctx.guild.get_role(role)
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

        overwrites = await self._get_overwrites(ctx, data[3])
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
            )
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
        description="Re-create the category for the ModMail channels.",
        usage="category [name]",
        extras={"slash": "category new"},
    )
    async def category(self, ctx: Context, *, name: str = "ModMail") -> None:
        if len(name) > 100:
            await ctx.send(ErrorEmbed("The category name cannot be longer than 100 characters"))
            return

        data = await tools.get_data(self.bot, ctx.guild.id)
        if await ctx.guild.get_channel(data[2]):
            await ctx.send(
                ErrorEmbed(
                    "A ModMail category already exists. Please delete that category and try again."
                )
            )
            return

        overwrites = await self._get_overwrites(ctx, data[3])
        category = await ctx.guild.create_category(name=name, overwrites=overwrites)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET category=$1 WHERE guild=$2", category.id, ctx.guild.id
            )

        await ctx.send(Embed("Successfully created the category."))

    @checks.bot_has_permissions(manage_channels=True)
    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Replace the category for the ModMail channels with an existing category.",
        usage="categoryreplace <category>",
        extras={"slash": "category replace"},
    )
    async def categoryreplace(self, ctx: Context, *, category: CategoryConverter) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)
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
        description="Set or clear the roles that have access to ticket related commands and "
        "replying to tickets.",
        aliases=["modrole", "supportrole"],
        usage="accessrole [roles]",
    )
    async def accessrole(
        self,
        ctx: Context,
        roles: commands.Greedy[RoleConverter] = None,
        *,
        check: str | None = None,
    ) -> None:
        if roles is None:
            roles = []

        if check:
            await ctx.send(ErrorEmbed("The role(s) are not found. Please try again."))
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

        old_data = await tools.get_data(self.bot, ctx.guild.id)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET accessrole=$1 WHERE guild=$2",
                [role.id for role in roles],
                ctx.guild.id,
            )

        data = await tools.get_data(self.bot, ctx.guild.id)
        category = await ctx.guild.get_channel(data[2])

        if category and roles:
            try:
                for role in old_data[3]:
                    role = await ctx.guild.get_role(role)

                    if role:
                        await category.set_permissions(target=role, overwrite=None)

                for role, permission in (await self._get_overwrites(ctx, data[3])).items():
                    await category.set_permissions(target=role, overwrite=permission)
            except Forbidden:
                await msg.edit(
                    ErrorEmbed(
                        "The role(s) are updated successfully. The permission overwrites for the "
                        "category failed to be changed. Update my permissions and try again or set "
                        "the overwrites manually."
                    )
                )
                return

        await msg.edit(Embed("The role(s) are updated successfully."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set or clear the roles mentioned when a ticket is opened. You can also use "
        "`everyone` and `here`.",
        aliases=["mentionrole"],
        usage="pingrole [roles]",
    )
    async def pingrole(
        self,
        ctx: Context,
        roles: commands.Greedy[PingRoleConverter] = None,
    ) -> None:
        if roles is None:
            roles = []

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
            command = tools.slash_name(self.category) if ctx.prefix == "/" else self.category.name
            await ctx.send(
                ErrorEmbed(
                    f"Your server does not have a ModMail category yet. Use either "
                    f"`{ctx.prefix}setup` or `{ctx.prefix}{command}` to create the category first."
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
        usage="commandonly",
    )
    async def commandonly(self, ctx: Context) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET commandonly=$1 WHERE guild=$2",
                True if data[11] is False else False,
                ctx.guild.id,
            )

        await ctx.send(
            Embed(f"Command only mode is {'enabled' if data[11] is False else 'disabled'}.")
        )

    @checks.in_database()
    @checks.is_premium()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Set or clear the message that is sent when a new ticket is opened. Tags "
        "`{username}`, `{userid}` and `{usermention}` can be used.",
        aliases=["welcomemessage", "greetmessage"],
        usage="greetingmessage [text]",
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
        description="Toggle advanced logging which includes messages sent and received, between "
        "disabled, enabled with AI summary, and enabled without AI summary.",
        aliases=["advancedlogging", "advancedlogs"],
        usage="loggingplus",
    )
    async def loggingplus(self, ctx: Context) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET loggingplus=$1 WHERE guild=$2",
                (data[7] + 1) % 3,
                ctx.guild.id,
            )

        if data[7] == 0:
            await ctx.send(Embed("Advanced logging is enabled with AI summary."))
        elif data[7] == 1:
            await ctx.send(Embed("Advanced logging is enabled without AI summary."))
        else:
            await ctx.send(Embed("Advanced logging is disabled."))

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(description="Toggle default anonymous messages.", usage="anonymous")
    async def anonymous(self, ctx: Context) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET anonymous=$1 WHERE guild=$2",
                True if data[10] is False else False,
                ctx.guild.id,
            )

        await ctx.send(
            Embed(f"Anonymous messaging is {'enabled' if data[10] is False else 'disabled'}.")
        )

    @checks.in_database()
    @checks.has_permissions(administrator=True)
    @commands.guild_only()
    @commands.command(
        description="Toggle whether tickets can be created, optionally with reason if disabling.",
        aliases=["enable", "disable"],
        usage="toggle [reason]",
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
    )
    async def aiprompt(self, ctx: Context, *, text: str | None = None) -> None:
        async with self.bot.pool.acquire() as conn:
            await conn.execute("UPDATE data SET aiprompt=$1 WHERE guild=$2", text, ctx.guild.id)

        await ctx.send(Embed("The AI prompt is set successfully."))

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
        embed.add_field("Ticket Creation", "Enabled" if toggle is None else f"Disabled ({toggle})")
        embed.add_field("Greeting Message", "*Not set*" if greeting is None else greeting, False)
        embed.add_field("Closing Message", "*Not set*" if closing is None else closing, False)
        embed.add_field("AI Prompt", "*Not set*" if prompt is None else prompt, False)

        await ctx.send(embed)


async def setup(bot: ModMail) -> None:
    await bot.add_cog(Configuration(bot))
