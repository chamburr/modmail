from __future__ import annotations

import logging
import platform
import time

import discord
import psutil

from discord.ext import commands

from classes.bot import ModMail
from classes.context import Context
from classes.embed import Embed, ErrorEmbed
from utils import components, tools

log = logging.getLogger(__name__)


class General(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    @commands.command(
        description="Shows the help menu or information for a specific command when specified.",
        usage="help [command]",
        aliases=["h", "commands"],
        extras={
            "ephemeral": True,
            "options": {
                "command": {
                    "description": "The command to get help for.",
                    "autocomplete": "command",
                }
            },
        },
    )
    async def help(self, ctx: Context, *, command: str | None = None) -> None:
        if command:
            command = tools.get_slash_command(self.bot, command.lower()) or self.bot.get_command(
                command.lower()
            )
            if not command:
                await ctx.send(
                    Embed(
                        f"That command does not exist. Use `{ctx.prefix}help` to see all the "
                        "commands.",
                    )
                )
                return

            embed = Embed(command.name, command.description)
            usage = tools.format_usage(ctx.prefix, command)
            embed.add_field("Usage", f"```{usage}```", False)

            if len(command.aliases) > 1:
                embed.add_field("Aliases", f"`{'`, `'.join(command.aliases)}`")
            elif len(command.aliases) > 0:
                embed.add_field("Alias", f"`{command.aliases[0]}`")

            embed.set_footer(
                "<> - required, [] - optional.\nDo not include <> or [] when using the command."
            )

            await ctx.send(embed)
            return

        bot_user = await self.bot.real_user()

        all_pages = []

        support_server = self.bot.config.SUPPORT_SERVER

        page = Embed(
            "ModMail Help Menu",
            "ModMail is a feature-rich Discord bot designed to enable your server members to "
            "contact staff easily.\n\nPlease direct message me if you wish to contact staff. You "
            "can also invite me to your server with the link below"
            + (", or join our support server if you need further help" if support_server else "")
            + f".\n\nTo setup the bot, run `{ctx.prefix}setup`."
            + (
                " All commands are also available as slash commands, type `/` to see them."
                if self.bot.slash_commands_enabled
                else ""
            ),
        )
        page.set_thumbnail(bot_user.display_avatar.url)
        page.set_footer("Use the buttons to flip pages.")
        page.add_field("Invite", f"{self.bot.config.BASE_URI}/invite", False)
        if support_server:
            page.add_field("Support Server", support_server, False)
        all_pages.append(page)

        for cog_name in self.bot.cogs:
            if cog_name in ["Owner", "Admin"]:
                continue

            cog = self.bot.get_cog(cog_name)
            cog_commands = cog.get_commands()

            if len(cog_commands) == 0:
                continue

            page = Embed(
                cog_name,
                f"My prefix is `{ctx.prefix}`. Use `{ctx.prefix}help <command>` for more "
                "information on a command.",
            )

            page.set_author("ModMail Help Menu", bot_user.display_avatar.url)
            page.set_thumbnail(bot_user.display_avatar.url)
            page.set_footer("Use the buttons to flip pages.")

            for cmd in cog_commands:
                page.add_field(cmd.name, cmd.description, False)

            all_pages.append(page)

        for page in range(len(all_pages)):
            all_pages[page].set_footer(
                f"Use the buttons to flip pages. (Page {page + 1}/{len(all_pages)})"
            )

        await tools.create_paginator(self.bot, ctx, all_pages)

    @commands.command(description="Pong! Get my latency.", usage="ping", extras={"ephemeral": True})
    async def ping(self, ctx: Context) -> None:
        start = time.time()
        shard = ctx.guild.shard_id if ctx.guild else 0

        msg = await ctx.send(Embed("Checking latency..."))

        await msg.edit(
            Embed(
                "Pong!",
                f"Gateway latency: {round((await self.bot.statuses())[shard].latency, 2)}ms.\n"
                f"HTTP API latency: {round((time.time() - start) * 1000, 2)}ms.",
            )
        )

    @commands.command(
        description="See some super cool statistics about me.",
        usage="stats",
        extras={"ephemeral": True},
        aliases=["statistics", "info"],
    )
    async def stats(self, ctx: Context) -> None:
        total_seconds = int((discord.utils.utcnow() - await self.bot.started()).total_seconds())
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        days, hours = divmod(hours, 24)

        bot_user = await self.bot.real_user()

        embed = Embed(
            "ModMail Statistics",
            f"Visit the bot status page [here]({self.bot.config.BASE_URI}/status) for more "
            "information.",
        )
        owners = [x for x in (self.bot.config.OWNER_USERS or "").split(",") if x]
        embed.add_field("Owner", ", ".join(f"<@{x}>" for x in owners) or "Unknown")
        embed.add_field("Bot Version", self.bot.version)
        if days:
            embed.add_field("Uptime", f"{days}d {hours}h {minutes}m {seconds}s")
        else:
            embed.add_field("Uptime", f"{hours}h {minutes}m {seconds}s")
        embed.add_field("Clusters", self.bot.cluster_count)
        if ctx.guild:
            embed.add_field(
                "Shards", f"{ctx.guild.shard_id + 1}/{await self.bot.get_shard_count()}"
            )
        else:
            embed.add_field("Shards", f"0/{await self.bot.get_shard_count()}")
        embed.add_field("Servers", str(await self.bot.state.scard("guild_keys")))
        embed.add_field("CPU Usage", f"{psutil.cpu_percent(interval=None)}%")
        embed.add_field("RAM Usage", f"{psutil.virtual_memory().percent}%")
        embed.add_field("Python Version", platform.python_version())
        embed.set_thumbnail(bot_user.display_avatar.url)

        await ctx.send(
            embed,
            components=[
                components.row(
                    components.link_button("Status Page", f"{self.bot.config.BASE_URI}/status")
                )
            ],
        )

    @commands.command(
        description="See the amazing stuff we have partnered with.",
        usage="partners",
        extras={"ephemeral": True},
    )
    async def partners(self, ctx: Context) -> None:
        await ctx.send(
            Embed("Partners", f"{self.bot.config.BASE_URI}/partners"),
            components=[
                components.row(
                    components.link_button("Partners", f"{self.bot.config.BASE_URI}/partners")
                )
            ],
        )

    @commands.command(
        description="Get a link to invite me.", usage="invite", extras={"ephemeral": True}
    )
    async def invite(self, ctx: Context) -> None:
        await ctx.send(
            Embed("Invite Link", f"{self.bot.config.BASE_URI}/invite"),
            components=[
                components.row(
                    components.link_button("Invite", f"{self.bot.config.BASE_URI}/invite")
                )
            ],
        )

    @commands.command(
        description="Get a link to my support server.",
        usage="support",
        aliases=["server"],
        extras={"ephemeral": True},
    )
    async def support(self, ctx: Context) -> None:
        if not self.bot.config.SUPPORT_SERVER:
            await ctx.send(ErrorEmbed("This bot does not have a support server."))
            return

        await ctx.send(
            Embed("Support Server", self.bot.config.SUPPORT_SERVER),
            components=[
                components.row(
                    components.link_button("Support Server", self.bot.config.SUPPORT_SERVER)
                )
            ],
        )

    @commands.command(
        description="Get the link to ModMail's website.",
        usage="website",
        extras={"ephemeral": True},
    )
    async def website(self, ctx: Context) -> None:
        await ctx.send(
            Embed("Website", f"{self.bot.config.BASE_URI}"),
            components=[
                components.row(components.link_button("Website", self.bot.config.BASE_URI))
            ],
        )

    @commands.command(
        description="Get the link to ModMail's GitHub repository.",
        usage="source",
        extras={"ephemeral": True},
        aliases=["github"],
    )
    async def source(self, ctx: Context) -> None:
        await ctx.send(
            Embed("GitHub Repository", "https://github.com/chamburr/modmail"),
            components=[
                components.row(
                    components.link_button("GitHub", "https://github.com/chamburr/modmail")
                )
            ],
        )


async def setup(bot: ModMail) -> None:
    await bot.add_cog(General(bot))
