from __future__ import annotations

import copy
import logging

from typing import Any

import asyncpg

from discord.ext import commands

from classes.bot import ModMail
from classes.context import Context
from classes.embed import Embed, ErrorEmbed
from utils import checks, components, tools

log = logging.getLogger(__name__)

NAME_OPTION = {"description": "The snippet name.", "autocomplete": "snippet"}


class Snippet(commands.Cog):
    def __init__(self, bot: ModMail) -> None:
        self.bot = bot

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Use a snippet.",
        aliases=["s"],
        usage="snippet <name>",
        extras={"slash": "snippet use", "options": {"name": NAME_OPTION}},
    )
    async def snippet(self, ctx: Context, *, name: str) -> None:
        async with self.bot.pool.acquire() as conn:
            res = await conn.fetchrow(
                "SELECT content FROM snippet WHERE name=$1 AND guild=$2", name.lower(), ctx.guild.id
            )

        if not res:
            await ctx.send(ErrorEmbed("The snippet was not found."))
            return

        reply = copy.copy(ctx.message)
        reply.content = res[0]
        await self.bot.cogs["ModMailEvents"].send_mail_mod(
            reply, ctx.prefix, anon=False, snippet=True, ctx=ctx
        )

    @checks.is_modmail_channel()
    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Use a snippet anonymously.",
        aliases=["as"],
        usage="asnippet <name>",
        extras={"slash": "snippet anonymous", "options": {"name": NAME_OPTION}},
    )
    async def asnippet(self, ctx: Context, *, name: str) -> None:
        async with self.bot.pool.acquire() as conn:
            res = await conn.fetchrow(
                "SELECT content FROM snippet WHERE name=$1 AND guild=$2", name.lower(), ctx.guild.id
            )

        if not res:
            await ctx.send(ErrorEmbed("The snippet was not found."))
            return

        reply = copy.copy(ctx.message)
        reply.content = res[0]
        await self.bot.cogs["ModMailEvents"].send_mail_mod(
            reply, ctx.prefix, anon=True, snippet=True, ctx=ctx
        )

    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Add a snippet. Tags `{username}`, `{userid}` and `{usermention}` "
        "can be used.",
        usage="snippetadd <name> <content>",
        extras={
            "slash": "snippet add",
            "modal": "snippet_modal",
            "options": {"name": {"hidden": True}, "content": {"hidden": True}},
        },
    )
    async def snippetadd(self, ctx: Context, name: str, *, content: str) -> None:
        if len(name) > 100:
            await ctx.send(ErrorEmbed("The snippet name cannot exceed 100 characters."))
            return

        if len(content) > 1000:
            await ctx.send(ErrorEmbed("The snippet content cannot exceed 1000 characters."))
            return

        async with self.bot.pool.acquire() as conn:
            try:
                await conn.execute(
                    "INSERT INTO snippet VALUES ($1, $2, $3, $4)",
                    ctx.guild.id,
                    name.lower(),
                    content,
                    ctx.author.id,
                )
            except asyncpg.UniqueViolationError:
                await ctx.send(ErrorEmbed("A snippet with that name already exists."))
                return

        await ctx.send(Embed("The snippet was added successfully."))

    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Edit the content of a snippet.",
        usage="snippetedit <name> <content>",
        extras={
            "slash": "snippet edit",
            "modal": "snippet_modal",
            "options": {"name": NAME_OPTION, "content": {"hidden": True}},
        },
    )
    async def snippetedit(self, ctx: Context, name: str, *, content: str) -> None:
        if len(content) > 1000:
            await ctx.send(ErrorEmbed("The snippet content cannot exceed 1000 characters."))
            return

        async with self.bot.pool.acquire() as conn:
            res = await conn.execute(
                "UPDATE snippet SET content=$1 WHERE name=$2 AND guild=$3",
                content,
                name.lower(),
                ctx.guild.id,
            )

        if res == "UPDATE 0":
            await ctx.send(ErrorEmbed("A snippet with that name was not found."))
            return

        await ctx.send(Embed("The snippet was edited successfully."))

    async def snippet_modal(self, ctx: Context, values: dict[str, str]) -> dict[str, Any] | None:
        name = values.get("name")
        content = None

        if ctx.command.name == "snippetedit":
            if not name:
                return None

            async with self.bot.pool.acquire() as conn:
                res = await conn.fetchrow(
                    "SELECT content FROM snippet WHERE name=$1 AND guild=$2",
                    name.lower(),
                    ctx.guild.id,
                )

            if not res:
                await ctx.send(ErrorEmbed("A snippet with that name was not found."))
                return True

            content = res[0]

        return components.modal(
            f"command:{ctx.command.name}",
            "Edit Snippet" if ctx.command.name == "snippetedit" else "Add Snippet",
            components.text_input("name", "Name", value=name, max_length=100),
            components.text_input(
                "content", "Content", components.PARAGRAPH, value=content, max_length=1000
            ),
        )

    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Remove a snippet.",
        usage="snippetremove <name>",
        extras={"slash": "snippet remove", "options": {"name": NAME_OPTION}},
    )
    async def snippetremove(self, ctx: Context, *, name: str) -> None:
        async with self.bot.pool.acquire() as conn:
            res = await conn.execute(
                "DELETE FROM snippet WHERE name=$1 AND guild=$2", name.lower(), ctx.guild.id
            )

        if res == "DELETE 0":
            await ctx.send(ErrorEmbed("A snippet with that name was not found."))
            return

        await ctx.send(Embed("The snippet was removed successfully."))

    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="Remove all the snippets.",
        usage="snippetclear",
        extras={
            "slash": "snippet clear",
            "confirm": "This will remove every snippet in this server.",
        },
    )
    async def snippetclear(self, ctx: Context) -> None:
        async with self.bot.pool.acquire() as conn:
            await conn.execute("DELETE FROM snippet WHERE guild=$1", ctx.guild.id)

        await ctx.send(Embed("All snippets were removed successfully."))

    @checks.in_database()
    @checks.is_premium()
    @checks.is_mod()
    @commands.guild_only()
    @commands.command(
        description="View all the snippets or a specific one if specified.",
        aliases=["viewsnippets", "snippetlist", "vs"],
        usage="viewsnippet [name]",
        extras={"slash": "snippet view", "options": {"name": NAME_OPTION}},
    )
    async def viewsnippet(self, ctx: Context, *, name: str | None = None) -> None:
        if name:
            async with self.bot.pool.acquire() as conn:
                res = await conn.fetchrow(
                    "SELECT name, content, author FROM snippet WHERE name=$1 AND guild=$2",
                    name.lower(),
                    ctx.guild.id,
                )

            if not res:
                await ctx.send(ErrorEmbed("A snippet with that name was not found."))
                return

            embed = Embed(title="Snippet")
            embed.add_field("Name", res[0], False)
            embed.add_field("Content", res[1], False)
            embed.add_field("Author", f"<@{res[2]}>", False)
            await ctx.send(embed)
            return

        async with self.bot.pool.acquire() as conn:
            res = await conn.fetch("SELECT name, content FROM snippet WHERE guild=$1", ctx.guild.id)

        if not res:
            await ctx.send(Embed("No snippet has been added yet."))
            return

        all_pages = []
        for chunk in [res[i : i + 10] for i in range(0, len(res), 10)]:
            page = Embed(title="Snippets")

            for snippet in chunk:
                page.add_field(
                    snippet[0],
                    snippet[1][:97] + "..." if len(snippet[1]) > 100 else snippet[1],
                    False,
                )

            page.set_footer("Use the buttons to flip pages.")
            all_pages.append(page)

        if len(all_pages) == 1:
            embed = all_pages[0]
            embed.set_footer(None)
            await ctx.send(embed)
            return

        await tools.create_paginator(self.bot, ctx, all_pages)


async def setup(bot: ModMail) -> None:
    await bot.add_cog(Snippet(bot))
