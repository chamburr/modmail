from __future__ import annotations

import asyncio
import copy
import io
import logging

from typing import Any

import discord

from discord.ext import commands

from classes.bot import ModMail
from classes.context import Context
from classes.embed import Embed, ErrorEmbed
from classes.interaction import Interaction
from utils import checks, components, tools
from utils.converters import RoleConverter, UserConverter

log = logging.getLogger(__name__)


BLACKLIST_TITLE = "User Blacklisted"


def blacklistclear_confirm(ctx: Context, args: str) -> str | None:
    target = args.strip('"').lower()
    if target not in ["users", "roles"]:
        return None

    return f"This will remove every {target[:-1]} from the blacklist."


def closeall_arguments(ctx: Context, args: str) -> tuple[str | None, str]:
    args = args.strip()
    if ctx.invoked_with.lower() == "acloseall":
        return "anonymous", args

    first, _, rest = args.partition(" ")
    mode = first.strip('"').lower()
    if mode in ["silent", "anonymous"]:
        return mode, rest.strip()

    return None, args


def closeall_confirm(ctx: Context, args: str) -> str:
    mode = closeall_arguments(ctx, args)[0]
    if mode == "silent":
        return "This will close every open ticket in this server without notifying the users."
    elif mode == "anonymous":
        return "This will close every open ticket in this server anonymously."

    return "This will close every open ticket in this server."


def closeall_reason(ctx: Context, args: str) -> str:
    return closeall_arguments(ctx, args)[1]


class Core(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Reply to the ticket.",
        usage="reply <message>",
        aliases=["r"],
        extras={
            "modal": "reply_modal",
            "options": {
                "message": {"description": "The message to send. Leave empty to open a form."}
            },
        },
    )
    async def reply(self, ctx: Context, *, message: str = "") -> None:
        if not message and not ctx.message.attachments:
            raise commands.MissingRequiredArgument(ctx.command.clean_params["message"])

        reply = copy.copy(ctx.message)
        reply.content = message
        await self.bot.cogs["ModMailEvents"].send_mail_mod(reply, ctx.prefix, anon=False, ctx=ctx)

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Reply to the ticket anonymously.",
        usage="areply <message>",
        aliases=["ar"],
        extras={
            "modal": "reply_modal",
            "options": {
                "message": {"description": "The message to send. Leave empty to open a form."}
            },
        },
    )
    async def areply(self, ctx: Context, *, message: str = "") -> None:
        if not message and not ctx.message.attachments:
            raise commands.MissingRequiredArgument(ctx.command.clean_params["message"])

        reply = copy.copy(ctx.message)
        reply.content = message
        await self.bot.cogs["ModMailEvents"].send_mail_mod(reply, ctx.prefix, anon=True, ctx=ctx)

    async def reply_modal(self, ctx: Context, values: dict[str, str]) -> dict[str, Any] | None:
        if values.get("message"):
            return None

        return components.modal(
            f"command:{ctx.command.name}",
            "Reply Anonymously" if ctx.command.name == "areply" else "Reply",
            components.text_input(
                "message", "Message", components.PARAGRAPH, required=False, max_length=4000
            ),
            components.label(
                "Attachments",
                components.file_upload("attachments", min_values=0, max_values=10, required=False),
                "Optional. Up to 10 files, each at most 20 MB.",
            ),
        )

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Use AI to generate a response based on the context and the prompt, with "
        "optional additional instructions. This command will prompt for confirmation.",
        usage="aireply <instructions>",
        aliases=["air"],
        extras={
            "options": {"instructions": {"description": "Additional instructions for the AI."}}
        },
    )
    async def aireply(self, ctx: Context, *, instructions: str | None = None) -> None:
        if self.bot.ai is None:
            await ctx.send(ErrorEmbed("AI features are disabled."))
            return

        data = await tools.get_data(self.bot, ctx.guild.id)

        try:
            response = await self.generate_reply(ctx.channel, data[13], instructions)
        except Exception:
            await ctx.send(ErrorEmbed("Failed to generate a response."))
            return

        try:
            await ctx.message.delete()
        except (discord.Forbidden, discord.NotFound):
            pass

        msg = await ctx.send(
            Embed("AI Reply", response[:2048]),
            components=[
                components.row(
                    components.button("Send", "aireply:send", components.SUCCESS),
                    components.button("Send Anonymously", "aireply:anon"),
                    components.button("Edit", "aireply:edit"),
                    components.button("Regenerate", "aireply:regenerate"),
                    components.button("Discard", "aireply:discard", components.DANGER),
                )
            ],
        )

        await tools.create_menu(
            self.bot,
            msg,
            "aireply",
            {
                "anon": data[10],
                "prefix": ctx.prefix,
                "author": ctx.author.id,
                "guild": ctx.guild.id,
                "instructions": instructions,
            },
        )

    async def generate_reply(
        self, channel: Any, prompt: str | None, instructions: str | None
    ) -> str:
        history = await self.generate_history(channel)
        truncated_history = "\n".join(history.splitlines()[-100:])

        return await self.bot.ai_generate(
            "You are a Discord moderator for a server. The following is the entire history of "
            "the conversation between staff and the user. Please fill in the suitable response "
            "given the transcript. Only give 1 response option. Do not output additional text such "
            "as 'My response would be...'. Try to appear as supportive as possible.\nHere are "
            f"additional information you should consider (if any): {prompt}\nHere are additional "
            f"instructions for your response (if any): {instructions}\n\nFull transcript: "
            f"{truncated_history}.\n\nStaff response: "
        )

    @commands.Cog.listener()
    async def on_component(self, interaction: Interaction) -> None:
        if interaction.kind == "ticket":
            if interaction.action in ["close", "aclose"]:
                await interaction.open_modal(
                    components.modal(
                        f"command:{interaction.action}",
                        "Close Ticket",
                        components.text_input(
                            "reason",
                            "Reason",
                            components.PARAGRAPH,
                            required=False,
                            max_length=1000,
                        ),
                    )
                )
            elif interaction.action == "blacklist":
                await self.bot.cogs["Events"].run_command(
                    interaction.data, self.bot.get_command("blacklist")
                )

            return

        if interaction.kind != "aireply":
            return

        menu, channel, message = await tools.get_menu(self.bot, interaction, "aireply")
        if not await tools.check_menu(interaction, menu):
            return

        if interaction.action == "edit":
            await interaction.open_modal(
                components.modal(
                    "aireply:edit",
                    "Edit Reply",
                    components.text_input(
                        "content",
                        "Reply",
                        components.PARAGRAPH,
                        value=interaction.message["embeds"][0].get("description"),
                        max_length=2048,
                    ),
                )
            )
            return

        await interaction.defer_update()

        guild = await self.bot.get_guild(menu["data"]["guild"])
        channel = await guild.get_channel(channel.id)

        if interaction.action == "regenerate":
            data = await tools.get_data(self.bot, guild.id)

            try:
                response = await self.generate_reply(
                    channel, data[13], menu["data"].get("instructions")
                )
            except Exception:
                await channel.send(ErrorEmbed("Failed to generate a response."))
                return

            await message.edit(Embed("AI Reply", response[:2048]))
            await tools.save_menu(self.bot, channel.id, message.id, menu)
            return

        await tools.delete_menu(self.bot, channel.id, message.id)

        if interaction.action == "discard":
            try:
                await message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass

            return

        message = await channel.fetch_message(message.id)
        message.author = await self.bot.fetch_user(menu["data"]["author"])
        message.content = message.embeds[0].description
        await self.bot.cogs["ModMailEvents"].send_mail_mod(
            message,
            menu["data"]["prefix"],
            anon=menu["data"]["anon"] or interaction.action == "anon",
        )

    @commands.Cog.listener()
    async def on_modal_submit(self, interaction: Interaction) -> None:
        if interaction.kind != "aireply":
            return

        menu, channel, message = await tools.get_menu(self.bot, interaction, "aireply")
        if not await tools.check_menu(interaction, menu):
            return

        await interaction.update(Embed("AI Reply", interaction.fields["content"][:2048]))
        await tools.save_menu(self.bot, channel.id, message.id, menu)

    async def generate_history(self, channel: Any) -> str:
        history = ""
        messages = [message async for message in channel.history(limit=10000)]

        for message in messages:
            if message.author.bot and (
                message.author.id != self.bot.id
                or len(message.embeds) <= 0
                or message.embeds[0].title
                not in ["Message Received", "Message Sent", BLACKLIST_TITLE]
            ):
                continue

            if not message.author.bot and message.content == "":
                continue

            if message.author.bot and message.embeds[0].title == BLACKLIST_TITLE:
                author = f"{message.embeds[0].author.name} (Action)"
                description = "Blacklisted the user."
            elif message.author.bot:
                if not message.embeds[0].author.name:
                    author = f"{' '.join(message.embeds[0].footer.text.split()[:-2])} (User)"
                elif message.embeds[0].author.name.endswith(" (Anonymous)"):
                    author = f"{message.embeds[0].author.name[:-12]} (Staff)"
                else:
                    author = f"{message.embeds[0].author.name} (Staff)"

                description = message.embeds[0].description

                for attachment in [
                    field.value
                    for field in message.embeds[0].fields
                    if field.name.startswith("Attachment ")
                ]:
                    if not description:
                        description = f"(Attachment: {attachment})"
                    else:
                        description += f" (Attachment: {attachment})"
            else:
                author = f"{message.author.name} (Comment)"
                description = message.content

            history = (
                f"[{message.created_at.strftime('%Y-%m-%d %H:%M:%S')}] {author}: {description}\n"
                + history
            )

        return history

    async def close_channel(
        self, ctx: Context, reason: str | None, anon: bool = False, silent: bool = False
    ) -> None:
        await ctx.send(Embed("Closing ticket..."))

        data = await tools.get_data(self.bot, ctx.guild.id)

        if data[7] > 0:
            history = await self.generate_history(ctx.channel)
            history += (
                f"[{discord.utils.utcnow().strftime('%Y-%m-%d %H:%M:%S')}] {ctx.author.name} "
                f"(Action): Closed the ticket{' silently' if silent else ''}: "
                f"{reason if reason else 'No reason was provided.'}\n"
            )

        try:
            await ctx.channel.delete()
        except discord.Forbidden:
            await ctx.send(ErrorEmbed("Missing permissions to delete this channel."))
            return

        embed = ErrorEmbed(
            "Ticket Closed",
            reason if reason else "No reason was provided.",
            timestamp=True,
        )
        embed.set_footer(
            f"{ctx.guild.name} | {ctx.guild.id}", (ctx.guild.icon.url if ctx.guild.icon else None)
        )

        if anon is False:
            embed.set_author(str(ctx.author.name), ctx.author.display_avatar.url)

        try:
            member = await ctx.guild.fetch_member(tools.get_modmail_user(ctx.channel).id)
        except discord.NotFound:
            member = None
        else:
            if not silent:
                dm_channel = tools.get_modmail_channel(self.bot, ctx.channel)

                if data[6]:
                    embed2 = Embed(
                        "Closing Message",
                        tools.tag_format(data[6], member),
                        colour=0xFF4500,
                        timestamp=True,
                    )
                    embed2.set_footer(
                        f"{ctx.guild.name} | {ctx.guild.id}",
                        (ctx.guild.icon.url if ctx.guild.icon else None),
                    )
                    try:
                        await dm_channel.send(embed2)
                    except discord.Forbidden:
                        pass

                try:
                    await dm_channel.send(embed)
                except discord.Forbidden:
                    pass

        if data[4] is None:
            return

        channel = await ctx.guild.get_channel(data[4])
        if channel is None:
            return

        if member is None:
            try:
                member = await self.bot.fetch_user(tools.get_modmail_user(ctx.channel).id)
            except discord.NotFound:
                pass

        if member:
            embed.set_footer(f"{member.name} | {member.id}", member.display_avatar.url)
        else:
            embed.set_footer(
                "Unknown | 000000000000000000",
                "https://cdn.discordapp.com/embed/avatars/0.png",
            )

        author = str(ctx.author.name)
        if silent:
            author += " (Silent)"
        elif anon:
            author += " (Anonymous)"

        embed.set_author(author, ctx.author.display_avatar.url)

        if data[7] > 0:
            file = discord.File(
                io.BytesIO(history.encode()),
                f"modmail_log_{tools.get_modmail_user(ctx.channel).id}.txt",
            )

            try:
                msg = await channel.send(embed, file=file)
            except discord.Forbidden:
                return

            if self.bot.ai is not None and data[7] == 1:
                try:
                    truncated_history = "\n".join(history.splitlines()[-100:])
                    summary = await self.bot.ai_generate(
                        "The following is the entire history of the conversation between staff and "
                        "the user. Please summarise the entire interaction into 1 or 2 sentences. "
                        "Only give 1 response option. Do not output additional text such as 'Here "
                        "is the summary...'.\n\nFull transcript:\n" + truncated_history
                    )
                    embed.add_field("AI Summary", summary[:1024])
                except Exception:
                    pass

            log_url = f"{self.bot.config.BASE_URI}/logs/"
            log_url += f"{hex(channel.id)[2:]}-{hex(msg.id)[2:]}-{hex(msg.attachments[0].id)[2:]}"
            embed.add_field("Message Logs", log_url, False)

            await asyncio.sleep(0.5)
            await msg.edit(
                embed, components=[components.row(components.link_button("View Logs", log_url))]
            )
            return

        try:
            await channel.send(embed)
        except discord.Forbidden:
            pass

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_mod()
    @checks.bot_has_permissions(manage_channels=True)
    @commands.guild_only()
    @commands.command(
        description="Close the ticket.",
        usage="close [reason]",
        aliases=["c"],
        extras={"options": {"reason": {"description": "The reason shown to the user."}}},
    )
    async def close(self, ctx: Context, *, reason: str | None = None) -> None:
        await self.close_channel(ctx, reason)

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_mod()
    @checks.bot_has_permissions(manage_channels=True)
    @commands.guild_only()
    @commands.command(
        description="Close the ticket anonymously.",
        usage="aclose [reason]",
        aliases=["ac"],
        extras={"options": {"reason": {"description": "The reason shown to the user."}}},
    )
    async def aclose(self, ctx: Context, *, reason: str | None = None) -> None:
        await self.close_channel(ctx, reason, True)

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_mod()
    @checks.bot_has_permissions(manage_channels=True)
    @commands.guild_only()
    @commands.command(
        description="Close the ticket without notifying the user.",
        usage="silentclose [reason]",
        extras={"options": {"reason": {"description": "The reason recorded in the log."}}},
    )
    async def silentclose(self, ctx: Context, *, reason: str | None = None) -> None:
        await self.close_channel(ctx, reason, silent=True)

    @checks.in_database()
    @checks.is_mod()
    @checks.bot_has_permissions(manage_channels=True)
    @commands.guild_only()
    @commands.command(
        description="Close all the tickets, optionally anonymously or without notifying the users.",
        usage="closeall [silent|anonymous] [reason]",
        aliases=["acloseall"],
        extras={
            "confirm": closeall_confirm,
            "confirm_reason": closeall_reason,
            "options": {
                "mode": {
                    "description": "Close anonymously, or silently without notifying the users.",
                    "choices": [
                        {"name": "Silent", "value": "silent"},
                        {"name": "Anonymous", "value": "anonymous"},
                    ],
                },
                "reason": {"description": "The reason shown to the users or recorded in the log."},
            },
        },
    )
    async def closeall(
        self, ctx: Context, mode: str | None = None, *, reason: str | None = None
    ) -> None:
        mode, reason = closeall_arguments(ctx, " ".join(x for x in [mode, reason] if x))

        for channel in await ctx.guild.text_channels():
            if tools.is_modmail_channel(channel):
                msg = copy.copy(ctx.message)
                msg.channel = channel
                new_ctx = await self.bot.get_context(msg, cls=type(ctx))
                await self.close_channel(
                    new_ctx, reason, anon=mode == "anonymous", silent=mode == "silent"
                )

        result = "All tickets are successfully closed"
        if mode == "anonymous":
            result += " anonymously"
        elif mode == "silent":
            result += " silently"

        try:
            await ctx.send(Embed(f"{result}."))
        except discord.HTTPException:
            pass

    async def _blacklist_targets(
        self, ctx: Context, targets: list[Any] | None, check: str | None
    ) -> tuple[list[int], list[int]] | None:
        if targets is None:
            targets = []
            if tools.is_modmail_channel(ctx.channel):
                try:
                    targets.append(
                        await self.bot.fetch_user(tools.get_modmail_user(ctx.channel).id)
                    )
                except discord.NotFound:
                    pass

        if len(targets) == 0:
            await ctx.send(
                ErrorEmbed("You must provide a user or role, or run this command in a ticket.")
            )
            return None

        if check:
            await ctx.send(ErrorEmbed("The user or role was not found. Please try again."))
            return None

        users = [x.id for x in targets if not isinstance(x, discord.Role)]
        roles = [x.id for x in targets if isinstance(x, discord.Role)]

        return users, roles

    @staticmethod
    def _blacklist_embed(ctx: Context, users: list[int], description: str) -> Embed:
        if (
            not tools.is_modmail_channel(ctx.channel)
            or tools.get_modmail_user(ctx.channel).id not in users
        ):
            return Embed(description)

        embed = Embed(BLACKLIST_TITLE, description, timestamp=True)
        embed.set_author(str(ctx.author.name), ctx.author.display_avatar.url)
        return embed

    @staticmethod
    def _blacklist_label(users: list[int], roles: list[int]) -> str:
        parts = []
        if users:
            parts.append("user" if len(set(users)) == 1 else "users")
        if roles:
            parts.append("role" if len(set(roles)) == 1 else "roles")

        verb = "is" if len(set(users)) + len(set(roles)) == 1 else "are"

        return f"{' and '.join(parts)} {verb}"

    @checks.in_database()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Blacklist a user or role to prevent them from creating tickets. If nothing "
        "is provided, this will blacklist the user of the current ticket.",
        usage="blacklist [users or roles]",
        aliases=["block"],
        extras={
            "options": {
                "target": {
                    "type": 9,
                    "description": "The user or role to blacklist. Leave empty for the current "
                    "ticket.",
                },
                "check": {"hidden": True},
            }
        },
    )
    async def blacklist(
        self,
        ctx: Context,
        target: commands.Greedy[RoleConverter | UserConverter] = None,
        *,
        check: str | None = None,
    ) -> None:
        targets = await self._blacklist_targets(ctx, target, check)
        if targets is None:
            return

        user_ids, role_ids = targets
        if ctx.guild.id in role_ids:
            await ctx.send(ErrorEmbed("The everyone role cannot be blacklisted."))
            return

        data = await tools.get_data(self.bot, ctx.guild.id)
        blacklist, blacklistrole = data[9], data[14]
        blacklist.extend(x for x in dict.fromkeys(user_ids) if x not in blacklist)
        blacklistrole.extend(x for x in dict.fromkeys(role_ids) if x not in blacklistrole)

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET blacklist=$1, blacklistrole=$2 WHERE guild=$3",
                blacklist,
                blacklistrole,
                ctx.guild.id,
            )

        await ctx.send(
            self._blacklist_embed(
                ctx,
                user_ids,
                f"The {self._blacklist_label(user_ids, role_ids)} blacklisted successfully.",
            )
        )

    @checks.in_database()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Whitelist a user or role to allow them to create tickets. If nothing is "
        "provided, this will whitelist the user of the current ticket.",
        usage="whitelist [users or roles]",
        aliases=["unblock"],
        extras={
            "options": {
                "target": {
                    "type": 3,
                    "description": "A blacklisted role, or a user's ID (users are not listed). "
                    "Leave empty for the current ticket.",
                    "autocomplete": "blacklist",
                },
                "check": {"hidden": True},
            }
        },
    )
    async def whitelist(
        self,
        ctx: Context,
        target: commands.Greedy[RoleConverter | UserConverter] = None,
        *,
        check: str | None = None,
    ) -> None:
        targets = await self._blacklist_targets(ctx, target, check)
        if targets is None:
            return

        user_ids, role_ids = targets
        data = await tools.get_data(self.bot, ctx.guild.id)
        blacklist = [x for x in data[9] if x not in user_ids]
        blacklistrole = [x for x in data[14] if x not in role_ids]

        async with self.bot.pool.acquire() as conn:
            await conn.execute(
                "UPDATE data SET blacklist=$1, blacklistrole=$2 WHERE guild=$3",
                blacklist,
                blacklistrole,
                ctx.guild.id,
            )

        await ctx.send(
            Embed(f"The {self._blacklist_label(user_ids, role_ids)} whitelisted successfully.")
        )

    @checks.in_database()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Remove all users or all roles from the blacklist.",
        usage="blacklistclear <users|roles>",
        extras={
            "confirm": blacklistclear_confirm,
            "options": {
                "target": {
                    "description": "Whether to clear the blacklisted users or roles.",
                    "choices": [
                        {"name": "Users", "value": "users"},
                        {"name": "Roles", "value": "roles"},
                    ],
                }
            },
        },
    )
    async def blacklistclear(self, ctx: Context, target: str) -> None:
        target = target.lower()
        if target not in ["users", "roles"]:
            raise commands.BadArgument("The target must be either users or roles.")

        column = "blacklist" if target == "users" else "blacklistrole"
        async with self.bot.pool.acquire() as conn:
            await conn.execute(f"UPDATE data SET {column}=$1 WHERE guild=$2", [], ctx.guild.id)

        await ctx.send(Embed(f"The blacklisted {target} are cleared successfully."))

    @checks.in_database()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(description="View the blacklist.", usage="viewblacklist")
    async def viewblacklist(self, ctx: Context) -> None:
        data = await tools.get_data(self.bot, ctx.guild.id)
        blacklist = [f"<@&{role}> ({role})" for role in data[14]]
        blacklist += [f"<@{user}> ({user})" for user in data[9]]
        if not blacklist:
            await ctx.send(Embed("No one is blacklisted."))
            return

        all_pages = []
        for chunk in [blacklist[i : i + 25] for i in range(0, len(blacklist), 25)]:
            page = Embed("Blacklist", "\n".join(chunk))
            page.set_footer("Use the buttons to flip pages.")
            all_pages.append(page)

        if len(all_pages) == 1:
            embed = all_pages[0]
            embed.set_footer(None)
            await ctx.send(embed)
            return

        await tools.create_paginator(self.bot, ctx, all_pages)


async def setup(bot: ModMail) -> None:
    await bot.add_cog(Core(bot))
