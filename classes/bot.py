from __future__ import annotations

import asyncio
import datetime
import hashlib
import logging
import random
import re
import traceback

from typing import TYPE_CHECKING, Any

import aio_pika
import aiohttp
import aioredis
import asyncpg
import discord
import orjson

from discord.ext import commands
from discord.gateway import DiscordClientWebSocketResponse, DiscordWebSocket
from groq import AsyncGroq

from classes.http import HTTPClient
from classes.misc import Session, Status
from classes.state import State
from utils import tools
from utils.config import Config
from utils.prometheus import Prometheus

if TYPE_CHECKING:
    from classes.guild import Guild
    from classes.message import Message

log = logging.getLogger(__name__)


class ModMail(commands.AutoShardedBot):
    _connection: State

    def __init__(self, command_prefix: Any = None, **kwargs: Any) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True

        super().__init__(
            command_prefix=command_prefix,
            intents=intents,
            case_insensitive=True,
            help_command=None,
            **kwargs,
        )

        self.ws = None
        self.http = HTTPClient(None)

        self._handlers = {"ready": self._handle_ready}
        self._hooks = {}
        self._listeners = {}

        self._closed = False
        self._ready = asyncio.Event()

        self._redis: aioredis.Redis | None = None
        self._amqp: aio_pika.abc.AbstractRobustConnection | None = None
        self._amqp_channel: aio_pika.abc.AbstractRobustChannel | None = None
        self._amqp_queue: aio_pika.abc.AbstractRobustQueue | None = None

        self.config = Config()
        self.session: aiohttp.ClientSession = discord.utils.MISSING
        self.http_uri = f"http://{self.config.BOT_API_HOST}:{self.config.BOT_API_PORT}"
        self.id: int | None = kwargs.get("bot_id")
        self.cluster: int | None = kwargs.get("cluster_id")
        self.cluster_count: int | None = kwargs.get("cluster_count")
        self.version: str | None = kwargs.get("version")
        self.pool: asyncpg.Pool = discord.utils.MISSING
        self.prom: Prometheus = discord.utils.MISSING
        self.ai: AsyncGroq | None = None

        self._enabled_events = [
            "MESSAGE_CREATE",
            "MESSAGE_REACTION_ADD",
            "INTERACTION_CREATE",
            "READY",
        ]

        self._cogs = [
            "admin",
            "configuration",
            "core",
            "direct_message",
            "error_handler",
            "events",
            "general",
            "miscellaneous",
            "modmail_channel",
            "owner",
            "premium",
            "snippet",
        ]

    @property
    def state(self) -> State:
        return self._connection

    @property
    def user(self) -> discord.User:
        return tools.create_fake_user(self.id)

    async def real_user(self) -> discord.ClientUser | None:
        return await self._connection.user()

    async def users(
        self,
    ) -> list[discord.User]:
        return await self._connection._users()

    async def guilds(self) -> list[Guild]:
        return await self._connection.guilds()

    async def emojis(
        self,
    ) -> list[discord.Emoji]:
        return await self._connection.emojis()

    async def cached_messages(
        self,
    ) -> list[Message]:
        return await self._connection._messages()

    async def private_channels(
        self,
    ) -> list[Any]:
        return await self._connection.private_channels()

    async def get_shard_count(self) -> int:
        return int(await self._connection.get("gateway_shards"))

    async def started(self) -> datetime.datetime | None:
        started_at = await self._connection.get("gateway_started")
        if started_at:
            started = discord.utils.parse_time(str(started_at).split(".")[0])
            if started.tzinfo is None:
                started = started.replace(tzinfo=datetime.timezone.utc)
            return started
        return None

    async def statuses(self) -> list[Status]:
        return [Status(x) for x in await self._connection.get("gateway_statuses")]

    async def sessions(self) -> dict[int, Session]:
        return {
            int(x): Session(y) for x, y in (await self._connection.get("gateway_sessions")).items()
        }

    async def get_channel(self, channel_id: int | None) -> Any:
        return await self._connection.get_channel(channel_id)

    async def get_guild(self, guild_id: int | None) -> Guild | None:
        return await self._connection._get_guild(guild_id)

    async def get_user(self, user_id: int) -> discord.User | None:
        return await self._connection.get_user(user_id)

    async def get_emoji(self, emoji_id: int | None) -> discord.Emoji | None:
        return await self._connection.get_emoji(emoji_id)

    async def get_all_channels(
        self,
    ) -> None:
        pass

    async def get_all_members(
        self,
    ) -> None:
        pass

    async def receive_message(self, msg: bytes) -> None:
        self.ws._dispatch("socket_raw_receive", msg)
        msg = orjson.loads(msg)
        self.ws._dispatch("socket_response", msg)

        op = msg.get("op")
        data = msg.get("d")
        event = msg.get("t")
        old = msg.get("old")

        if op != self.ws.DISPATCH:
            return

        try:
            func = self.ws._discord_parsers[event]
        except KeyError:
            log.debug(f"Unknown event {event}.")
            return

        if event not in self._enabled_events:
            return

        try:
            await func(data, old)
        except asyncio.CancelledError:
            pass
        except Exception:
            try:
                await self.on_error(event)
            except asyncio.CancelledError:
                pass

    async def send_message(self, msg: Any) -> None:
        data = orjson.dumps(msg)
        self.ws._dispatch("socket_raw_send", data)
        await self._amqp_channel.default_exchange.publish(
            aio_pika.Message(body=data), routing_key="gateway.send"
        )

    async def on_http_request_start(
        self, _session: aiohttp.ClientSession, trace_config_ctx: Any, _params: Any
    ) -> None:
        trace_config_ctx.start = asyncio.get_event_loop().time()

    async def on_http_request_end(
        self, _session: aiohttp.ClientSession, trace_config_ctx: Any, params: Any
    ) -> None:
        elapsed = asyncio.get_event_loop().time() - trace_config_ctx.start

        if elapsed > 1:
            log.warning(f"{params.method} {params.url} took {round(elapsed, 2)} seconds")

        route = str(params.url)
        route = re.sub(r"https:\/\/[a-z\.]+\/api\/v[0-9]+", "", route)
        route = re.sub(r"\/[%A-Z0-9]+", "/_id", route)
        route = re.sub(r"\?.+", "", route)

        if not route.startswith("/"):
            return

        self.prom.http.inc(
            {
                "method": params.method,
                "route": route,
                "status": str(params.response.status),
            }
        )

    async def ai_generate(self, text: str) -> str | None:
        completion = await self.ai.chat.completions.create(
            messages=[{"role": "user", "content": text}],
            model=random.choice([x.strip() for x in self.config.GROQ_MODEL.split(",")]),
        )
        return completion.choices[0].message.content

    @property
    def slash_commands_enabled(self) -> bool:
        return (self.config.SLASH_COMMANDS or "").lower() == "true"

    async def sync_slash_commands(self, force: bool = False) -> bool:
        if not force and not self.slash_commands_enabled:
            log.info("Slash commands are disabled, skipping registration.")
            return False

        client_id = int(self.config.BOT_CLIENT_ID)
        scopes = [("slash_commands_hash", None, tools.build_slash_commands(self))]

        if self.config.MAIN_SERVER:
            scopes.append(
                (
                    "slash_commands_hash:guild",
                    int(self.config.MAIN_SERVER),
                    tools.build_slash_commands(self, restricted=True),
                )
            )

        synced = False

        for key, guild_id, payload in scopes:
            digest = hashlib.sha256(orjson.dumps(payload, option=orjson.OPT_SORT_KEYS)).hexdigest()
            if guild_id is not None:
                digest = f"{guild_id}:{digest}"

            if not force and await self._connection.get(key, False) == digest:
                continue

            if guild_id is None:
                await self.http.bulk_upsert_global_commands(client_id, payload)
            else:
                await self.http.bulk_upsert_guild_commands(client_id, guild_id, payload)

            await self._connection.set(key, digest)
            log.info(
                f"Registered {len(payload)} {'global' if guild_id is None else 'guild'} slash "
                "commands."
            )
            synced = True

        if not synced:
            log.info("Slash commands are unchanged, skipping registration.")

        return synced

    async def close(self) -> None:
        if self._closed:
            return

        self._closed = True

        await self.http.close()

        if self.session and not self.session.closed:
            await self.session.close()

        if self._redis is not None:
            self._redis.close()
            await self._redis.wait_closed()

        if self._amqp is not None:
            await self._amqp.close()

    async def start(self, worker: bool = True) -> None:
        loop = asyncio.get_running_loop()
        self.loop = loop
        self.http.loop = loop

        trace_config = aiohttp.TraceConfig()
        trace_config.on_request_start.append(self.on_http_request_start)
        trace_config.on_request_end.append(self.on_http_request_end)

        self.http.connector = aiohttp.TCPConnector()
        self.http._global_over = asyncio.Event()
        self.http._global_over.set()
        self.http._HTTPClient__session = aiohttp.ClientSession(
            connector=self.http.connector,
            ws_response_class=DiscordClientWebSocketResponse,
            trace_configs=[trace_config],
        )
        self.http.token = self.config.BOT_TOKEN
        self.session = self.http._HTTPClient__session

        self.pool = await asyncpg.create_pool(
            database=self.config.POSTGRES_DATABASE,
            user=self.config.POSTGRES_USERNAME,
            password=self.config.POSTGRES_PASSWORD,
            host=self.config.POSTGRES_HOST,
            port=int(self.config.POSTGRES_PORT),
            max_size=10,
            command_timeout=60,
        )

        self._redis = await aioredis.create_redis_pool(
            (self.config.REDIS_HOST, int(self.config.REDIS_PORT)),
            password=self.config.REDIS_PASSWORD,
            minsize=5,
            maxsize=10,
            loop=self.loop,
        )

        if worker:
            self._amqp = await aio_pika.connect_robust(
                login=self.config.RABBIT_USERNAME,
                password=self.config.RABBIT_PASSWORD,
                host=self.config.RABBIT_HOST,
                port=int(self.config.RABBIT_PORT),
            )
            self._amqp_channel = await self._amqp.channel()
            self._amqp_queue = await self._amqp_channel.get_queue("gateway.recv")

        self.prom = Prometheus(self)
        await self.prom.start()

        if self.config.GROQ_KEY is not None:
            self.ai = AsyncGroq(api_key=self.config.GROQ_KEY)

        shard_count_val = await self._redis.get("gateway_shards")
        self._connection = State(
            id=self.id,
            dispatch=self.dispatch,
            handlers=self._handlers,
            hooks=self._hooks,
            http=self.http,
            loop=self.loop,
            redis=self._redis,
            shard_count=int(shard_count_val) if shard_count_val else 1,
        )
        self._connection._get_client = lambda: self

        self.ws = DiscordWebSocket(socket=None, loop=self.loop)
        self.ws.token = self.config.BOT_TOKEN
        self.ws._connection = self._connection
        self.ws._discord_parsers = self._connection.parsers
        self.ws._dispatch = self.dispatch

        if not worker:
            return

        for extension in self._cogs:
            try:
                await self.load_extension("cogs." + extension)
            except Exception:
                log.error(f"Failed to load extension {extension}.")
                log.error(traceback.format_exc())

        if self.cluster == 1:
            try:
                await self.sync_slash_commands()
            except Exception:
                log.error("Failed to register slash commands.")
                log.error(traceback.format_exc())

        async with self._amqp_queue.iterator() as queue_iter:
            async for message in queue_iter:
                async with message.process(ignore_processed=True):
                    await self.receive_message(message.body)
                    await message.ack()
