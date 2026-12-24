from __future__ import annotations

import asyncio
import logging

from typing import TYPE_CHECKING, Any

import discord

from discord.ext.commands import context
from discord.http import Route

from classes.embed import ErrorEmbed
from classes.message import interaction_body

if TYPE_CHECKING:
    from classes.bot import ModMail

log = logging.getLogger(__name__)

ACK_DELAY = 1.5
ACK_TASKS: dict[str, asyncio.Task[None]] = {}


def _callback(interaction: dict[str, Any]) -> Route:
    return Route(
        "POST",
        "/interactions/{interaction_id}/{interaction_token}/callback",
        interaction_id=interaction["id"],
        interaction_token=interaction["token"],
    )


async def _acknowledge_later(bot: ModMail, interaction: dict[str, Any]) -> None:
    await asyncio.sleep(ACK_DELAY)

    if interaction.get("acked", True):
        return

    interaction["acked"] = True
    try:
        await bot.http.request(
            _callback(interaction),
            json=(
                {"type": 5, "data": {"flags": 64}} if interaction.get("ephemeral") else {"type": 5}
            ),
        )
    except discord.HTTPException:
        log.warning("Failed to acknowledge an interaction.")


def arm(bot: ModMail, interaction: dict[str, Any]) -> None:
    task = asyncio.create_task(_acknowledge_later(bot, interaction))
    ACK_TASKS[interaction["id"]] = task
    task.add_done_callback(lambda _: ACK_TASKS.pop(interaction["id"], None))


def disarm(interaction: dict[str, Any]) -> None:
    interaction["acked"] = True
    task = ACK_TASKS.pop(interaction["id"], None)
    if task is not None:
        task.cancel()


class Context(context.Context["ModMail"]):
    bot: ModMail

    def __init__(self, **kwargs: Any) -> None:
        super(Context, self).__init__(**kwargs)

    def _route(self, method: str, interaction: dict[str, Any], original: bool) -> Route:
        return Route(
            method,
            "/webhooks/{application_id}/{interaction_token}"
            + ("/messages/@original" if original else ""),
            application_id=interaction["application_id"],
            interaction_token=interaction["token"],
        )

    async def _respond(
        self, interaction: dict[str, Any], body: dict[str, Any], hidden: bool
    ) -> dict[str, Any]:
        if not interaction.get("acked", True):
            disarm(interaction)
            interaction["responded"] = True

            if hidden:
                interaction["ephemeral"] = True

            if interaction.get("ephemeral"):
                body["flags"] = 64

            data = await self.bot.http.request(
                _callback(interaction),
                json={"type": 4, "data": body},
                params={"with_response": "true"},
            )

            if data and data.get("resource") and data["resource"].get("message"):
                return data["resource"]["message"]

            return await self.bot.http.request(self._route("GET", interaction, True))

        task = ACK_TASKS.get(interaction["id"])
        if task is not None and task is not asyncio.current_task():
            await asyncio.wait([task])

        if not interaction.get("responded"):
            interaction["responded"] = True

            if not hidden or interaction.get("ephemeral"):
                return await self.bot.http.request(
                    self._route("PATCH", interaction, True), json=body
                )

            try:
                await self.bot.http.request(self._route("DELETE", interaction, True))
            except discord.HTTPException:
                pass

        if hidden or interaction.get("ephemeral"):
            body["flags"] = 64

        return await self.bot.http.request(self._route("POST", interaction, False), json=body)

    async def send(self, *args: Any, **kwargs: Any) -> discord.Message:
        interaction = getattr(self.message, "_interaction", None)
        content = args[0] if args else kwargs.get("content")
        hidden = kwargs.pop("ephemeral", False) or isinstance(
            kwargs.get("embed", content), ErrorEmbed
        )

        if interaction is not None and not kwargs.get("file") and not kwargs.get("files"):
            data = await self._respond(interaction, interaction_body(content, **kwargs), hidden)
            message = self.bot.state.create_message(channel=self.channel, data=data)
            message._interaction = interaction
            return message

        return await self.channel.send(*args, **kwargs)

    async def finish_interaction(self, content: str, hidden: bool = False) -> None:
        interaction = getattr(self.message, "_interaction", None)
        if interaction is None or interaction.get("responded"):
            return

        try:
            await self._respond(interaction, {"content": content}, hidden)
        except discord.HTTPException:
            pass
