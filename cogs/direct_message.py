from __future__ import annotations

import io
import logging
import string

import discord

from discord.ext import commands

from classes.bot import ModMail
from classes.context import Context
from classes.embed import Embed, ErrorEmbed
from classes.guild import Guild
from classes.interaction import Interaction
from classes.message import Message
from utils import components, tools
from utils.converters import GuildConverter

log = logging.getLogger(__name__)


class DirectMessageEvents(commands.Cog, name="Direct Message"):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot
        self.guild = None

    async def send_mail(self, message: Message, guild: Guild | None) -> bool:
        self.bot.prom.tickets_message.inc({})

        if not guild:
            await message.channel.send(ErrorEmbed("The server was not found."))
            return False

        if tools.attachments_too_large(message):
            await message.channel.send(ErrorEmbed(tools.ATTACHMENT_ERROR))
            return False

        try:
            member = await guild.fetch_member(message.author.id)
        except discord.NotFound:
            await message.channel.send(
                ErrorEmbed("You are not in that server, and the message is not sent.")
            )
            return False

        data = await tools.get_data(self.bot, guild.id)

        category = await guild.get_channel(data[2])
        if not category:
            await message.channel.send(
                ErrorEmbed(
                    "A ModMail category is not found. The bot is not set up properly in the server."
                )
            )
            return False

        if tools.is_blacklisted(data, member.id, member._roles):
            await message.channel.send(
                ErrorEmbed("That server has blacklisted you from sending a message there.")
            )
            return False

        if tools.is_timeout_blocked(data, member.timed_out_until):
            await message.channel.send(
                ErrorEmbed("You are timed out in that server and cannot send a message there.")
            )
            return False

        channel = None
        for text_channel in await guild.text_channels():
            if tools.is_modmail_channel(text_channel, message.author.id):
                channel = text_channel
                break

        created = channel is None

        if channel is None:
            if data[12] is not None:
                embed = ErrorEmbed(
                    "Ticket Creation Disabled",
                    data[12] if data[12] else "No reason was provided.",
                    timestamp=True,
                )
                embed.set_footer(
                    f"{guild.name} | {guild.id}", (guild.icon.url if guild.icon else None)
                )
                await message.channel.send(embed)
                return False

            self.bot.prom.tickets.inc({})

            name = "".join(
                [
                    x
                    for x in message.author.name.lower()
                    if x not in string.punctuation and x.isprintable()
                ]
            )

            if not name:
                name = message.author.id

            try:
                channel = await guild.create_text_channel(
                    name=name,
                    category=category,
                    topic=f"ModMail Channel {message.author.id} {message.channel.id} (Please do "
                    "not change this)",
                )
            except discord.HTTPException as e:
                if "Contains words not allowed" in e.text:
                    channel = await guild.create_text_channel(
                        name=message.author.id,
                        category=category,
                        topic=f"ModMail Channel {message.author.id} {message.channel.id} (Please "
                        "do not change this)",
                    )
                elif "Maximum number of channels" in e.text:
                    await message.channel.send(
                        ErrorEmbed(
                            "The server has reached the maximum number of active tickets. Please "
                            "try again later."
                        )
                    )
                    return False
                else:
                    await message.channel.send(
                        ErrorEmbed(
                            "An HTTPException error occurred. Please contact an admin on the "
                            f"server with the following information: {e.text} ({e.code})."
                        )
                    )
                    return False

            log_channel = await guild.get_channel(data[4])
            if log_channel:
                embed = Embed(
                    title="New Ticket",
                    colour=0x00FF00,
                    timestamp=True,
                )
                embed.set_footer(
                    f"{message.author.name} | {message.author.id}",
                    message.author.display_avatar.url,
                )

                try:
                    await log_channel.send(embed)
                except discord.Forbidden:
                    pass

            prefix = await tools.get_guild_prefix(self.bot, guild)

            embed = Embed(
                "New Ticket",
                "Type a message in this channel to reply. Messages starting with the server prefix "
                f"`{prefix}` are ignored, and can be used for staff discussion. Use the command "
                f"`{prefix}close [reason]` to close this ticket.",
                timestamp=True,
            )

            if data[11]:
                embed.description = (
                    f"Type `{prefix}reply <message>` in this channel to reply. All other messages "
                    "are ignored, and can be used for staff discussion. Use the command "
                    f"`{prefix}close [reason]` to close this ticket. (Command only mode enabled)"
                )

            embed.add_field("User", f"<@{message.author.id}> ({message.author.id})")
            embed.add_field(
                "Roles",
                (
                    "*None*"
                    if len(member._roles) == 0
                    else (
                        " ".join([f"<@&{x}>" for x in member._roles])
                        if len(" ".join([f"<@&{x}>" for x in member._roles])) <= 1024
                        else f"*{len(member._roles)} roles*"
                    )
                ),
            )
            embed.set_footer(
                f"{message.author.name} | {message.author.id}", message.author.display_avatar.url
            )

            roles = []
            for role in data[8]:
                if role == guild.id:
                    roles.append("@everyone")
                elif role == -1:
                    roles.append("@here")
                else:
                    roles.append(f"<@&{role}>")

            try:
                await channel.send(
                    " ".join(roles),
                    embed=embed,
                    components=[
                        components.row(
                            components.button("Close", "ticket:close", components.DANGER),
                            components.button("Close Anonymously", "ticket:aclose"),
                            components.button("Blacklist User", "ticket:blacklist"),
                        )
                    ],
                )
            except discord.HTTPException:
                await message.channel.send(
                    ErrorEmbed(
                        "The bot is missing permissions. Please contact an admin on the server."
                    )
                )
                return False

            if data[5]:
                embed = Embed(
                    "Greeting Message",
                    tools.tag_format(data[5], message.author),
                    colour=0xFF4500,
                    timestamp=True,
                )
                embed.set_footer(
                    f"{guild.name} | {guild.id}", (guild.icon.url if guild.icon else None)
                )

                await message.channel.send(embed)

        embed = Embed("Message Sent", message.content, colour=0x00FF00, timestamp=True)
        embed.set_footer(f"{guild.name} | {guild.id}", (guild.icon.url if guild.icon else None))
        tools.add_stickers(embed, message)

        files = []
        for file in message.attachments:
            saved_file = io.BytesIO()
            await file.save(saved_file)
            files.append(discord.File(saved_file, file.filename))

        try:
            dm_message = await message.channel.send(embed, files=files)
        except discord.HTTPException as e:
            if not tools.is_too_large(e):
                raise

            if created:
                await channel.delete()

            await message.channel.send(ErrorEmbed(tools.UPLOAD_ERROR))
            return False

        embed.title = "Message Received"
        embed.set_footer(
            f"{message.author.name} | {message.author.id}",
            message.author.display_avatar.url,
        )

        for count, attachment in enumerate(
            [attachment.url for attachment in dm_message.attachments], start=1
        ):
            embed.add_field(f"Attachment {count}", attachment, False)

        for file in files:
            file.reset()

        try:
            await channel.send(embed, files=files)
        except discord.Forbidden:
            await dm_message.delete()
            await message.channel.send(
                ErrorEmbed("The bot is missing permissions. Please contact an admin on the server.")
            )
            return False

        return True

    async def _panel_error(self, interaction: Interaction) -> ErrorEmbed | None:
        guild = await self.bot.get_guild(interaction.guild_id) if interaction.guild_id else None
        if not guild:
            return ErrorEmbed("The server was not found.")

        for text_channel in await guild.text_channels():
            if tools.is_modmail_channel(text_channel, interaction.user_id):
                return ErrorEmbed(
                    "You already have an open ticket in this server. Send me a direct message to "
                    "continue the conversation."
                )

        data = await tools.get_data(self.bot, guild.id)

        if not await guild.get_channel(data[2]):
            return ErrorEmbed(
                "A ModMail category is not found. The bot is not set up properly in the server."
            )

        member = interaction.member or {}

        if tools.is_blacklisted(data, interaction.user_id, member.get("roles", [])):
            return ErrorEmbed("This server has blacklisted you from creating a ticket.")

        if tools.is_timeout_blocked(
            data, discord.utils.parse_time(member.get("communication_disabled_until"))
        ):
            return ErrorEmbed("You are timed out in this server and cannot create a ticket.")

        if data[12] is not None:
            return ErrorEmbed(
                "Ticket Creation Disabled", data[12] if data[12] else "No reason was provided."
            )

        return None

    async def _create_panel_ticket(self, interaction: Interaction) -> None:
        await interaction.defer(ephemeral=True)

        error = await self._panel_error(interaction)
        if error:
            await interaction.edit(error)
            return

        if any(x.get("size", 0) > tools.ATTACHMENT_LIMIT for x in interaction.attachments):
            await interaction.edit(ErrorEmbed(tools.ATTACHMENT_ERROR))
            return

        guild = await self.bot.get_guild(interaction.guild_id)

        try:
            channel = tools.create_fake_channel(
                self.bot, (await self.bot.http.start_private_message(interaction.user_id))["id"]
            )
            await channel.send(
                Embed(
                    f"You are creating a ticket in **{guild.name}**. Replies from the staff will "
                    "be sent here, and you can send a message here to reply."
                )
            )
        except discord.HTTPException:
            await interaction.edit(
                ErrorEmbed(
                    "I could not send you a direct message. Please allow direct messages from "
                    "members of this server and try again."
                )
            )
            return

        message = Message(
            state=self.bot.state,
            channel=channel,
            data={
                "id": interaction.id,
                "channel_id": channel.id,
                "author": interaction.user,
                "content": interaction.fields.get("message", ""),
                "attachments": interaction.attachments,
                "embeds": [],
                "edited_timestamp": None,
                "type": 0,
                "pinned": False,
                "mention_everyone": False,
                "tts": False,
            },
        )

        if await self.send_mail(message, guild):
            await interaction.edit(
                Embed(
                    "Your ticket has been created. Check your direct messages to continue the "
                    "conversation."
                )
            )
        else:
            await interaction.edit(
                ErrorEmbed(
                    "Your ticket could not be created. Check your direct messages for more "
                    "information."
                )
            )

    @commands.Cog.listener()
    async def on_modal_submit(self, interaction: Interaction) -> None:
        if interaction.kind == "panel":
            await self._create_panel_ticket(interaction)

    @commands.Cog.listener()
    async def on_component(self, interaction: Interaction) -> None:
        if interaction.kind == "panel":
            error = await self._panel_error(interaction)
            if error:
                await interaction.reply(error)
                return

            await interaction.open_modal(
                components.modal(
                    "panel:create",
                    "Create Ticket",
                    components.text_input(
                        "message",
                        "Message",
                        components.PARAGRAPH,
                        max_length=4000,
                        placeholder="How can we help you?",
                    ),
                    components.label(
                        "Attachments",
                        components.file_upload(
                            "attachments", min_values=0, max_values=10, required=False
                        ),
                        "Optional. Up to 10 files, each at most 20 MB.",
                    ),
                )
            )
        elif interaction.kind == "confirmation":
            menu, channel, msg = await tools.get_menu(self.bot, interaction, "confirmation")
            if not await tools.check_menu(interaction, menu):
                return

            await tools.delete_menu(self.bot, channel.id, msg.id)

            message = Message(state=self.bot.state, channel=channel, data=menu["data"]["msg"])

            if interaction.action in ["send", "disable"]:
                await interaction.defer_update()

                if interaction.action == "disable":
                    async with self.bot.pool.acquire() as conn:
                        await conn.execute(
                            "INSERT INTO account VALUES ($1, $2, NULL) ON CONFLICT (identifier) "
                            "DO UPDATE SET confirmation=$2",
                            interaction.user_id,
                            False,
                        )

                await self.send_mail(message, await self.bot.get_guild(menu["data"]["guild"]))
                await msg.delete()

                if interaction.action == "disable":
                    await channel.send(
                        Embed(
                            "Confirmation messages are disabled. To send messages to another "
                            "server, either use `/new <message>` or `/send <server ID> <message>`."
                        )
                    )
            elif interaction.action == "switch":
                await interaction.update(Embed("Loading servers..."), components=[])
                self.bot.loop.create_task(tools.select_guild(self.bot, message, msg))
            else:
                await interaction.update(
                    ErrorEmbed("Request cancelled successfully."), components=[]
                )
        elif interaction.kind == "selection":
            menu, channel, msg = await tools.get_menu(self.bot, interaction, "selection")
            if not await tools.check_menu(interaction, menu):
                return

            guilds = menu["data"]["guilds"]
            page = menu["data"]["page"]

            if interaction.action == "choose":
                await interaction.defer_update()
                await tools.delete_menu(self.bot, channel.id, msg.id)
                await msg.delete()

                message = Message(state=self.bot.state, channel=channel, data=menu["data"]["msg"])
                await self.send_mail(message, await self.bot.get_guild(int(interaction.values[0])))
                return

            if interaction.action == "prev" and page > 0:
                page -= 1
            elif interaction.action == "next" and (page + 1) * 25 < len(guilds):
                page += 1

            await interaction.update(components=tools.selection_components(guilds, page))

            menu["data"]["page"] = page
            await tools.save_menu(self.bot, channel.id, msg.id, menu)

    @commands.Cog.listener()
    async def on_message(self, message: Message) -> None:
        if (
            message.is_system()
            or message.author.bot
            or not isinstance(message.channel, discord.DMChannel)
        ):
            return

        for prefix in [f"<@{self.bot.id}> ", f"<@!{self.bot.id}> ", self.bot.config.DEFAULT_PREFIX]:
            if message.content.startswith(prefix):
                return

        if await tools.is_user_banned(self.bot, message.author):
            await message.channel.send(ErrorEmbed("You are banned from this bot."))
            return

        if tools.attachments_too_large(message):
            await message.channel.send(ErrorEmbed(tools.ATTACHMENT_ERROR))
            return

        guild = None
        confirmation = False
        if self.bot.config.DEFAULT_SERVER is not None:
            guild = await self.bot.get_guild(int(self.bot.config.DEFAULT_SERVER))
        else:
            async for msg in message.channel.history(limit=30):
                if (
                    msg.author.id == self.bot.id
                    and len(msg.embeds) > 0
                    and msg.embeds[0].title in ["Message Received", "Message Sent"]
                ):
                    guild = msg.embeds[0].footer.text.split()[-1]
                    guild = await self.bot.get_guild(int(guild))
                    break

            settings = await tools.get_user_settings(self.bot, message.author.id)
            if settings is None or settings[0] is True:
                confirmation = True

        if guild and confirmation is True:
            embed = Embed(
                "Confirmation",
                f"You're sending this message to **{guild.name}** (ID: {guild.id}). Use the "
                "buttons below to send it, choose another server, or cancel this request.",
            )
            embed.set_footer(
                "Tip: You can disable confirmation messages with the "
                f"{self.bot.config.DEFAULT_PREFIX}confirmation command."
            )
            msg = await message.channel.send(
                embed,
                components=[
                    components.row(
                        components.button("Send", "confirmation:send", components.SUCCESS),
                        components.button("Another Server", "confirmation:switch"),
                        components.button("Cancel", "confirmation:cancel", components.DANGER),
                        components.button("Send and Don't Ask Again", "confirmation:disable"),
                    )
                ],
            )

            await tools.create_menu(
                self.bot,
                msg,
                "confirmation",
                {"guild": guild.id, "msg": message._data},
                message.author.id,
            )
        elif guild:
            await self.send_mail(message, guild)
        else:
            msg = await message.channel.send(Embed("Loading servers..."))
            await tools.select_guild(self.bot, message, msg)

    @commands.dm_only()
    @commands.command(
        description="Send message to another server, useful when confirmation messages are "
        "disabled.",
        usage="new <message>",
        aliases=["create", "switch", "change"],
        extras={"options": {"message": {"description": "The message to send."}}},
    )
    async def new(self, ctx: Context, *, message: str) -> None:
        ctx.message.content = message
        ctx.message._data["content"] = message

        msg = await ctx.send(Embed("Loading servers..."))
        await tools.select_guild(self.bot, ctx.message, msg)

    @commands.dm_only()
    @commands.command(
        description="Shortcut to send message to a server.",
        usage="send <server ID> <message>",
        extras={
            "options": {
                "guild": {"description": "The server to send to.", "autocomplete": "server"},
                "message": {"description": "The message to send."},
            }
        },
    )
    async def send(self, ctx: Context, guild: GuildConverter, *, message: str) -> None:
        ctx.message.content = message
        await self.send_mail(ctx.message, guild)

    @commands.dm_only()
    @commands.command(
        description="Enable or disable the confirmation message.", usage="confirmation"
    )
    async def confirmation(self, ctx: Context) -> None:
        data = await tools.get_user_settings(self.bot, ctx.author.id)

        if not data or data[0] is True:
            async with self.bot.pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO account VALUES ($1, $2, NULL) ON CONFLICT (identifier) DO UPDATE "
                    "SET confirmation=$2",
                    ctx.author.id,
                    False,
                )

            await ctx.send(
                Embed(
                    "Confirmation messages are disabled. To send messages to another server, "
                    f"either use `{ctx.prefix}new <message>` or `{ctx.prefix}send <server ID> "
                    "<message>`.",
                )
            )
            return

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE account SET confirmation=$1 WHERE identifier=$2",
                True,
                ctx.author.id,
            )

        await ctx.send(Embed("Confirmation messages are enabled."))


async def setup(bot: ModMail) -> None:
    await bot.add_cog(DirectMessageEvents(bot))
