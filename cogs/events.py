from __future__ import annotations

import logging

from typing import Any

import discord

from discord.ext import commands

from classes.bot import ModMail
from classes.context import Context, arm, disarm
from classes.embed import Embed, ErrorEmbed
from classes.interaction import Interaction
from classes.message import Message
from utils import checks, components, tools

log = logging.getLogger(__name__)


class Events(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    @commands.Cog.listener()
    async def on_ready(self) -> None:
        pass

    def _resolve_command(
        self, data: dict[str, Any]
    ) -> tuple[commands.Command | None, list[dict[str, Any]]]:
        name = data["data"]["name"]
        options = data["data"].get("options", [])

        if options and options[0]["type"] == 1:
            name = f"{name} {options[0]['name']}"
            options = options[0].get("options", [])

        return tools.get_slash_command(self.bot, name), options

    def _payload(
        self,
        data: dict[str, Any],
        content: str,
        attachments: list[dict[str, Any]] | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        payload = {
            "id": data["id"],
            "channel_id": data["channel_id"],
            "guild_id": data.get("guild_id"),
            "author": data["member"]["user"] if data.get("member") else data["user"],
            "content": f"<@{self.bot.id}> {content}",
            "edited_timestamp": None,
            "type": 0,
            "pinned": False,
            "mention_everyone": False,
            "tts": False,
            "attachments": attachments or [],
            "embeds": [],
            "_interaction": {
                "id": data["id"],
                "application_id": data["application_id"],
                "token": data["token"],
                "acked": True,
                "responded": False,
                "ephemeral": False,
                **extra,
            },
        }

        if data.get("member"):
            payload["member"] = data["member"]

        return payload

    async def _context(self, payload: dict[str, Any]) -> Context | None:
        channel = await self.bot.state.get_channel(int(payload["channel_id"]))
        if not channel and not payload.get("guild_id"):
            channel = tools.create_fake_channel(self.bot, payload["channel_id"])

        if not channel:
            return None

        message = self.bot.state.create_message(channel=channel, data=payload)
        ctx = await self.bot.get_context(message, cls=Context)
        ctx.prefix = "/"
        return ctx

    async def _build_modal(
        self, payload: dict[str, Any], command: commands.Command, values: dict[str, str]
    ) -> dict[str, Any] | bool | None:
        ctx = await self._context(payload)
        if ctx is None or ctx.command is None:
            return False

        if ctx.guild and await tools.is_guild_banned(self.bot, ctx.guild):
            return False

        if await tools.is_user_banned(self.bot, ctx.author):
            return False

        try:
            if not await command.can_run(ctx):
                await ctx.finish_interaction("The command could not be executed.", hidden=True)
                return True

            return await getattr(command.cog, command.extras["modal"])(ctx, values)
        except commands.CommandError as error:
            await self.bot.on_command_error(ctx, error)
            return True

    def _command_payload(
        self,
        data: dict[str, Any],
        command: commands.Command,
        args: str = "",
        attachments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        payload = self._payload(
            data,
            f"{command.name}{args}",
            attachments,
            acked=False,
            ephemeral=tools.is_ephemeral(command),
        )
        arm(self.bot, payload["_interaction"])
        return payload

    async def run_command(
        self,
        data: dict[str, Any],
        command: commands.Command,
        args: str = "",
        attachments: list[dict[str, Any]] | None = None,
    ) -> None:
        await self.bot.state.parse_message_create(
            self._command_payload(data, command, args, attachments), None
        )

    async def _handle_command(self, data: dict[str, Any]) -> None:
        command, options = self._resolve_command(data)
        if command is None:
            return

        values = {option["name"]: str(option["value"]) for option in options}
        payload = self._command_payload(data, command, tools.build_arguments(command, values))

        if command.extras.get("modal"):
            modal = await self._build_modal(payload, command, values)
            if modal is True:
                return

            if modal:
                disarm(payload["_interaction"])

                try:
                    await Interaction(self.bot, data).open_modal(modal)
                except discord.HTTPException:
                    log.warning(f"Failed to open the modal for the {command.name} command.")

                return

        await self.bot.state.parse_message_create(payload, None)

    async def _handle_autocomplete(self, data: dict[str, Any]) -> None:
        command, options = self._resolve_command(data)
        if command is None:
            return

        choices = []
        for option in options:
            if not option.get("focused"):
                continue

            source = tools.option_metadata(command, option["name"]).get("autocomplete")
            if source:
                choices = await tools.autocomplete(self.bot, source, data, str(option["value"]))

        try:
            await Interaction(self.bot, data).respond(8, {"choices": choices})
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_interaction_create(self, data: dict[str, Any]) -> None:
        kind = data.get("type")

        if kind == 2:
            await self._handle_command(data)
        elif kind == 4:
            await self._handle_autocomplete(data)
        elif kind in [3, 5]:
            interaction = Interaction(self.bot, data)

            if interaction.guild_id and await tools.is_guild_banned(
                self.bot, discord.Object(interaction.guild_id)
            ):
                return

            if await tools.is_user_banned(self.bot, discord.Object(interaction.user_id)):
                await interaction.reply(ErrorEmbed("You are banned from the bot."))
                return

            self.bot.dispatch("component" if kind == 3 else "modal_submit", interaction)

    @commands.Cog.listener()
    async def on_component(self, interaction: Interaction) -> None:
        if interaction.kind == "paginator":
            menu, channel, message = await tools.get_menu(self.bot, interaction, "paginator")
            if not await tools.check_menu(interaction, menu):
                return

            page = menu["data"]["page"]
            all_pages = menu["data"]["all_pages"]

            if interaction.action == "first":
                page = 0
            elif interaction.action == "prev" and page > 0:
                page -= 1
            elif interaction.action == "next" and page < len(all_pages) - 1:
                page += 1
            elif interaction.action == "last":
                page = len(all_pages) - 1

            await interaction.update(
                Embed.from_dict(all_pages[page]),
                components=tools.paginator_components(page, len(all_pages)),
            )

            menu["data"]["page"] = page
            await tools.save_menu(self.bot, channel.id, message.id, menu)
        elif interaction.kind == "confirm":
            menu, channel, message = await tools.get_menu(self.bot, interaction, "confirm")
            if not await tools.check_menu(interaction, menu):
                return

            await tools.delete_menu(self.bot, channel.id, message.id)

            if interaction.action != "yes":
                await interaction.update(
                    ErrorEmbed("Request cancelled successfully."), components=[]
                )
                return

            await interaction.update(Embed("Confirmed. Please wait..."), components=[])
            await self.bot.state.parse_message_create(
                self._payload(interaction.data, menu["data"]["content"], confirmed=True), None
            )

    @commands.Cog.listener()
    async def on_modal_submit(self, interaction: Interaction) -> None:
        if interaction.kind != "command":
            return

        command = self.bot.get_command(interaction.action)
        if command is None:
            return

        await self.run_command(
            interaction.data,
            command,
            tools.build_arguments(command, interaction.fields),
            interaction.attachments,
        )

    async def _request_confirmation(self, ctx: Context, content: str) -> bool:
        try:
            if not await ctx.command.can_run(ctx):
                return True
        except commands.CommandError:
            return False

        confirm = ctx.command.extras["confirm"]
        if callable(confirm):
            confirm = confirm(ctx, content[len(ctx.invoked_with) :].strip())
            if confirm is None:
                return False

        embed = Embed("Confirmation", confirm)
        if "reason" in ctx.command.clean_params:
            reason = content[len(ctx.invoked_with) :].strip()
            if "confirm_reason" in ctx.command.extras:
                reason = ctx.command.extras["confirm_reason"](ctx, reason)

            embed.add_field("Reason", reason[:1024] if reason else "No reason was provided.")

        msg = await ctx.send(
            embed,
            components=[
                components.row(
                    components.button("Confirm", "confirm:yes", components.DANGER),
                    components.button("Cancel", "confirm:no"),
                )
            ],
        )
        await tools.create_menu(self.bot, msg, "confirm", {"content": content}, ctx.author.id)
        return True

    async def send_prefix_notice(self, ctx: Context) -> None:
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

            content = message.content[len(ctx.prefix) :]

            self.bot.prom.commands.inc({"name": ctx.command.name})

            if message.guild:
                if await tools.is_guild_banned(self.bot, message.guild):
                    await message.guild.leave()
                    return

                permissions = await message.channel.permissions_for(await ctx.guild.me())

                if permissions.send_messages is False:
                    await ctx.finish_interaction(
                        "Bot is missing permissions to perform that action. Permissions "
                        "needed: Send Messages.",
                        hidden=True,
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
                        f"needed: {', '.join([tools.perm_format(x) for x in missing])}.",
                        ephemeral=True,
                    )
                    return

            if await tools.is_user_banned(self.bot, message.author):
                await ctx.send(ErrorEmbed("You are banned from the bot."))
                return

            if message._interaction is not None:
                ctx.prefix = "/"
            elif ctx.prefix in [f"<@{self.bot.id}> ", f"<@!{self.bot.id}> "]:
                ctx.prefix = await tools.get_guild_prefix(self.bot, message.guild)

            if ctx.command.extras.get("confirm") and not (message._interaction or {}).get(
                "confirmed"
            ):
                if await self._request_confirmation(ctx, content):
                    return

            await self.bot.invoke(ctx)

            if message._interaction is None and not ctx.command_failed:
                await self.send_prefix_notice(ctx)
        finally:
            if not ctx.command_failed:
                await ctx.finish_interaction("The command was executed.")


async def setup(bot: ModMail) -> None:
    await bot.add_cog(Events(bot))
