from __future__ import annotations

import logging
import time

from typing import Any

import discord

from discord.ext import commands
from discord.http import Route

from classes.bot import ModMail
from classes.context import Context
from classes.embed import Embed, ErrorEmbed
from classes.message import Message
from utils import checks, tools

log = logging.getLogger(__name__)


class Events(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        pass

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent) -> None:
        if payload.user_id == self.bot.id:
            return

        if payload.member and payload.member.bot:
            return

        if payload.emoji.name in ["✅", "❌"]:
            menu, channel, message = await tools.get_reaction_menu(self.bot, payload, "aireply")
            if menu is None:
                return

            if payload.emoji.name == "✅":
                guild = await self.bot.get_guild(menu["data"]["guild"])
                channel = await guild.get_channel(channel.id)
                message = await channel.fetch_message(message.id)
                message.author = await self.bot.fetch_user(menu["data"]["author"])
                message.content = message.embeds[0].description
                await self.bot.cogs["ModMailEvents"].send_mail_mod(
                    message, menu["data"]["prefix"], anon=menu["data"]["anon"]
                )
            elif payload.emoji.name == "❌":
                try:
                    await message.delete()
                except (discord.Forbidden, discord.NotFound):
                    pass

            await self.bot.state.delete(f"reaction_menu:{channel.id}:{message.id}")
            await self.bot.state.srem(
                "reaction_menu_keys",
                f"reaction_menu:{channel.id}:{message.id}",
            )
            return

        if payload.emoji.name in ["⏮️", "◀️", "⏹️", "▶️", "⏭️"]:
            menu, channel, message = await tools.get_reaction_menu(self.bot, payload, "paginator")
            if menu is None:
                return

            if payload.emoji.name == "⏹️":
                try:
                    await message.clear_reactions()
                except discord.Forbidden:
                    for emoji in ["⏮️", "◀️", "⏹️", "▶️", "⏭️"]:
                        try:
                            await message.remove_reaction(emoji, self.bot.user)
                        except discord.NotFound:
                            pass

                await self.bot.state.delete(f"reaction_menu:{channel.id}:{message.id}")
                await self.bot.state.srem(
                    "reaction_menu_keys",
                    f"reaction_menu:{channel.id}:{message.id}",
                )
                return

            page = menu["data"]["page"]
            all_pages = menu["data"]["all_pages"]

            if payload.emoji.name == "⏮️":
                page = 0
            elif payload.emoji.name == "◀️" and page > 0:
                page -= 1
            elif payload.emoji.name == "▶️" and page < len(all_pages) - 1:
                page += 1
            elif payload.emoji.name == "⏭️":
                page = len(all_pages) - 1

            await message.edit(Embed.from_dict(all_pages[page]))

            try:
                member = tools.create_fake_user(payload.user_id)
                await message.remove_reaction(payload.emoji, member)
            except (discord.Forbidden, discord.NotFound):
                pass

            menu["data"]["page"] = page
            menu["end"] = int(time.time()) + 180
            await self.bot.state.set(f"reaction_menu:{channel.id}:{message.id}", menu)

    @commands.Cog.listener()
    async def on_interaction_create(self, data: dict[str, Any]) -> None:
        if data.get("type") != 2:
            return

        name = data["data"]["name"]
        options = data["data"].get("options", [])

        if options and options[0]["type"] == 1:
            name = f"{name} {options[0]['name']}"
            options = options[0].get("options", [])

        options = {x["name"]: str(x["value"]) for x in options}

        command = tools.get_slash_command(self.bot, name)
        if command is None:
            return

        name = command.name

        args = ""
        for param in command.clean_params.values():
            value = options.get(param.name.lower())
            if value is not None:
                args += f" {value}"

        try:
            await self.bot.http.request(
                Route(
                    "POST",
                    "/interactions/{interaction_id}/{interaction_token}/callback",
                    interaction_id=data["id"],
                    interaction_token=data["token"],
                ),
                json={"type": 5},
            )
        except discord.HTTPException:
            log.warning(f"Failed to acknowledge the {name} slash command.")
            return

        payload = {
            "id": data["id"],
            "channel_id": data["channel_id"],
            "guild_id": data.get("guild_id"),
            "author": data["member"]["user"] if data.get("member") else data["user"],
            "content": f"<@{self.bot.id}> {name}{args}",
            "edited_timestamp": None,
            "type": 0,
            "pinned": False,
            "mention_everyone": False,
            "tts": False,
            "attachments": [],
            "embeds": [],
            "_interaction": {
                "application_id": data["application_id"],
                "token": data["token"],
                "responded": False,
            },
        }

        if data.get("member"):
            payload["member"] = data["member"]

        await self.bot.state.parse_message_create(payload, None)

    async def send_prefix_notice(self, ctx: Context) -> None:
        if not self.bot.slash_commands_enabled:
            return

        if ctx.command.cog_name in ["Admin", "Owner"]:
            return

        key = f"prefix_notice:{ctx.guild.id if ctx.guild else ctx.author.id}"
        if await self.bot.state.get(key, False) is not None:
            return

        try:
            await ctx.send(
                Embed(
                    "Prefix commands will be removed in a future update. Please use slash "
                    f"commands instead, such as `/{tools.slash_name(ctx.command)}`."
                )
            )
        except discord.HTTPException:
            return

        await self.bot.state.set(key, 1)
        await self.bot.state.expire(key, 86400)

    @commands.Cog.listener()
    async def on_message(self, message: Message) -> None:
        if message.author.bot:
            return

        ctx = await self.bot.get_context(message, cls=Context)

        try:
            if not ctx.command:
                return

            self.bot.prom.commands.inc({"name": ctx.command.name})

            if message.guild:
                if await tools.is_guild_banned(self.bot, message.guild):
                    await message.guild.leave()
                    return

                permissions = await message.channel.permissions_for(await ctx.guild.me())

                if permissions.send_messages is False:
                    await ctx.finish_interaction(
                        "Bot is missing permissions to perform that action. Permissions "
                        "needed: Send Messages."
                    )
                    return

                if permissions.embed_links is False:
                    missing = ["embed_links"] + [
                        perm
                        for perm, value in checks.required_bot_permissions(ctx.command).items()
                        if perm != "embed_links" and getattr(permissions, perm) != value
                    ]

                    await ctx.send(
                        "Bot is missing permissions to perform that action. Permissions "
                        f"needed: {', '.join([tools.perm_format(x) for x in missing])}."
                    )
                    return

            if await tools.is_user_banned(self.bot, message.author):
                await ctx.send(ErrorEmbed("You are banned from the bot."))
                return

            if message._interaction is not None:
                ctx.prefix = "/"
            elif ctx.prefix in [f"<@{self.bot.id}> ", f"<@!{self.bot.id}> "]:
                ctx.prefix = await tools.get_guild_prefix(self.bot, message.guild)

            await self.bot.invoke(ctx)

            if message._interaction is None and not ctx.command_failed:
                await self.send_prefix_notice(ctx)
        finally:
            if not ctx.command_failed:
                await ctx.finish_interaction("The command was executed.")


async def setup(bot: ModMail) -> None:
    await bot.add_cog(Events(bot))
