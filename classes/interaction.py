from __future__ import annotations

import logging

from typing import TYPE_CHECKING, Any

from discord.http import Route

from classes.message import interaction_body

if TYPE_CHECKING:
    from classes.bot import ModMail

log = logging.getLogger(__name__)


class Interaction:
    def __init__(self, bot: ModMail, data: dict[str, Any]) -> None:
        self.bot = bot
        self.data = data
        self.id = data["id"]
        self.token = data["token"]
        self.application_id = data["application_id"]
        self.type = data["type"]
        self.channel_id = int(data["channel_id"])
        self.guild_id = int(data["guild_id"]) if data.get("guild_id") else None
        self.member = data.get("member")
        self.user = self.member["user"] if self.member else data["user"]
        self.user_id = int(self.user["id"])
        self.message = data.get("message")
        self.message_id = int(self.message["id"]) if self.message else None
        self.custom_id = data["data"].get("custom_id", "")
        self.values = data["data"].get("values", [])

        parts = self.custom_id.split(":", 2)
        self.kind = parts[0]
        self.action = parts[1] if len(parts) > 1 else ""
        self.arg = parts[2] if len(parts) > 2 else ""

    @property
    def fields(self) -> dict[str, str]:
        fields = {}
        for row in self.data["data"].get("components", []):
            for component in row.get("components", []):
                fields[component["custom_id"]] = component.get("value", "")

        return fields

    @property
    def attachments(self) -> list[dict[str, Any]]:
        resolved = self.data["data"].get("resolved", {}).get("attachments", {})
        attachments = []
        for row in self.data["data"].get("components", []):
            for value in row.get("component", {}).get("values", []):
                if value in resolved:
                    attachments.append(resolved[value])

        return attachments

    @property
    def permissions(self) -> int:
        if not self.member:
            return 0

        return int(self.member.get("permissions", 0))

    @property
    def is_administrator(self) -> bool:
        return self.permissions & 0x8 == 0x8

    async def respond(self, kind: int, body: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {"type": kind}
        if body is not None:
            payload["data"] = body

        await self.bot.http.request(
            Route(
                "POST",
                "/interactions/{interaction_id}/{interaction_token}/callback",
                interaction_id=self.id,
                interaction_token=self.token,
            ),
            json=payload,
        )

    async def update(self, content: Any = None, **kwargs: Any) -> None:
        await self.respond(7, interaction_body(content, **kwargs))

    async def defer_update(self) -> None:
        await self.respond(6)

    async def defer(self, ephemeral: bool = False) -> None:
        await self.respond(5, {"flags": 64} if ephemeral else None)

    async def reply(self, content: Any = None, ephemeral: bool = True, **kwargs: Any) -> None:
        if ephemeral:
            kwargs["flags"] = 64

        await self.respond(4, interaction_body(content, **kwargs))

    async def open_modal(self, modal: dict[str, Any]) -> None:
        await self.respond(9, modal)

    async def edit(self, content: Any = None, **kwargs: Any) -> None:
        await self.bot.http.request(
            Route(
                "PATCH",
                "/webhooks/{application_id}/{interaction_token}/messages/@original",
                application_id=self.application_id,
                interaction_token=self.token,
            ),
            json=interaction_body(content, **kwargs),
        )
