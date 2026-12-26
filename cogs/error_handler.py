from __future__ import annotations

import logging
import traceback

from typing import Any

import discord

from discord.ext import commands

from classes.bot import ModMail
from classes.context import Context
from classes.embed import ErrorEmbed
from utils import components, tools

log = logging.getLogger(__name__)


class ErrorHandler(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot
        bot.on_command_error = self._on_command_error

    async def _on_command_error(
        self, ctx: Context, error: commands.CommandError, bypass: bool = False
    ) -> None:
        try:
            await self._handle_command_error(ctx, error, bypass)
        finally:
            if isinstance(ctx, Context):
                await ctx.finish_interaction("The command could not be executed.", hidden=True)

    def _support_button(self) -> list[dict[str, Any]] | None:
        if not self.bot.config.SUPPORT_SERVER:
            return None

        return [
            components.row(components.link_button("Support Server", self.bot.config.SUPPORT_SERVER))
        ]

    def _report_hint(self) -> str:
        if self.bot.config.SUPPORT_SERVER:
            return "Please report this in the support server."

        return "Please report this to the bot owner."

    async def _handle_command_error(
        self, ctx: Context, error: commands.CommandError, bypass: bool = False
    ) -> None:
        if (
            hasattr(ctx.command, "on_error")
            or (ctx.command and hasattr(ctx.cog, f"_{ctx.command.cog_name}__error"))
            and not bypass
        ):
            return

        if isinstance(error, commands.CommandNotFound):
            return
        elif isinstance(error, commands.NoPrivateMessage):
            await ctx.send(
                ErrorEmbed("Command Unavailable", "This command cannot be used in direct message.")
            )
        elif isinstance(error, commands.PrivateMessageOnly):
            await ctx.send(
                ErrorEmbed(
                    "Command Unavailable",
                    "This command can only be used in direct message.",
                )
            )
        elif isinstance(error, commands.MissingRequiredArgument) or isinstance(
            error, commands.BadArgument
        ):
            description = "Please check the usage below."
            if self.bot.config.SUPPORT_SERVER:
                description = (
                    "Please check the usage below or join the support server with "
                    f"`{ctx.prefix}support` if you don't know what went wrong."
                )

            embed = ErrorEmbed("Invalid Arguments", description)
            usage = tools.format_usage(ctx.prefix, ctx.command)
            embed.add_field("Usage", f"```{usage}```")
            await ctx.send(embed, components=self._support_button())
        elif isinstance(error, commands.NotOwner):
            await ctx.send(
                ErrorEmbed("Permission Denied", "You do not have permission to use this command.")
            )
        elif isinstance(error, commands.MissingPermissions):
            await ctx.send(
                ErrorEmbed(
                    "Permission Denied",
                    "You do not have permission to use this command. Permissions needed: "
                    f"{', '.join([tools.perm_format(x) for x in error.missing_permissions])}.",
                )
            )
        elif isinstance(error, commands.BotMissingPermissions):
            await ctx.send(
                ErrorEmbed(
                    "Bot Missing Permissions",
                    "Bot is missing permissions to perform that action. Permissions needed: "
                    f"{', '.join([tools.perm_format(x) for x in error.missing_permissions])}.",
                )
            )
        elif isinstance(error, discord.HTTPException):
            await ctx.send(
                ErrorEmbed(
                    "Unknown HTTP Exception",
                    f"{self._report_hint()}\n```{error.text}````",
                ),
                components=self._support_button(),
            )
        elif isinstance(error, commands.CommandInvokeError):
            log.error(
                f"{error.original.__class__.__name__}: {error.original} (In {ctx.command.name})\n"
                f"Traceback:\n{''.join(traceback.format_tb(error.original.__traceback__))}"
            )

            try:
                await ctx.send(
                    ErrorEmbed(
                        "Unknown Error",
                        f"{self._report_hint()}\n"
                        f"```{error.original.__class__.__name__}: {error.original}```",
                    ),
                    components=self._support_button(),
                )
            except discord.HTTPException:
                pass


async def setup(bot: ModMail) -> None:
    await bot.add_cog(ErrorHandler(bot))
