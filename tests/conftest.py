from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import sys
import traceback

from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BOT_ID = 1000000000000000001
GUILD_ID = 1000000000000000002
OTHER_GUILD_ID = 1000000000000000003
OWNER_ID = 1000000000000000010
MOD_ID = 1000000000000000011
USER_ID = 1000000000000000012
ADMIN_ID = 1000000000000000013
STRANGER_ID = 1000000000000000014

EVERYONE_ROLE = GUILD_ID
MOD_ROLE = 1000000000000000020
BOT_ROLE = 1000000000000000021
PING_ROLE = 1000000000000000022

GENERAL_CH = 1000000000000000030
CATEGORY_CH = 1000000000000000031
LOG_CH = 1000000000000000032
TICKET_CH = 1000000000000000033
DM_CH = 1000000000000000040

PREFIX = "="
BASE_URI = "https://modmail.test"

ENV = {
    "ENVIRONMENT": "development",
    "BOT_TOKEN": "test-token",
    "BOT_CLIENT_ID": str(BOT_ID),
    "BOT_CLIENT_SECRET": "test-secret",
    "DEFAULT_PREFIX": PREFIX,
    "DEFAULT_SERVER": "",
    "BOT_CLUSTERS": "1",
    "MAIN_SERVER": "",
    "SUPPORT_SERVER": "https://discord.gg/wjWJwJB",
    "OWNER_USERS": str(OWNER_ID),
    "ADMIN_USERS": str(ADMIN_ID),
    "PREMIUM1_ROLE": "0",
    "PREMIUM3_ROLE": "0",
    "PREMIUM5_ROLE": "0",
    "BASE_URI": BASE_URI,
    "BOT_API_HOST": "127.0.0.1",
    "BOT_API_PORT": "6002",
    "GROQ_KEY": "",
    "GROQ_MODEL": "test-model",
}
os.environ.update(ENV)

import discord  # noqa: E402

from discord.gateway import DiscordWebSocket  # noqa: E402

DATA_COLUMNS = [
    "guild",
    "prefix",
    "category",
    "accessrole",
    "logging",
    "welcome",
    "goodbye",
    "loggingplus",
    "pingrole",
    "blacklist",
    "anonymous",
    "commandonly",
    "toggle",
    "aiprompt",
    "blacklistrole",
    "blocktimeout",
]


def user_payload(user_id: int, name: str, bot: bool = False) -> dict[str, Any]:
    return {
        "id": str(user_id),
        "username": name,
        "global_name": name.title(),
        "discriminator": "0",
        "avatar": None,
        "bot": bot,
        "public_flags": 0,
    }


USERS = {
    BOT_ID: user_payload(BOT_ID, "modmail", bot=True),
    OWNER_ID: user_payload(OWNER_ID, "owner"),
    MOD_ID: user_payload(MOD_ID, "moderator"),
    USER_ID: user_payload(USER_ID, "alice"),
    ADMIN_ID: user_payload(ADMIN_ID, "botadmin"),
    STRANGER_ID: user_payload(STRANGER_ID, "stranger"),
}


def _b(value: Any) -> bytes:
    return value if isinstance(value, bytes) else str(value).encode("utf-8")


class FakeRedis:

    def __init__(self) -> None:
        self.kv: dict[str, bytes] = {}
        self.sets: dict[str, set[bytes]] = {}
        self.expiry: dict[str, int] = {}

    async def get(self, key: str) -> bytes | None:
        return self.kv.get(key)

    async def mget(self, *keys: str) -> list[bytes | None]:
        return [self.kv.get(key) for key in keys]

    async def set(self, key: str, value: Any) -> bool:
        self.kv[key] = _b(value)
        return True

    async def mset(self, *pairs: Any) -> bool:
        for key, value in zip(pairs[::2], pairs[1::2]):
            self.kv[key] = _b(value)
        return True

    async def delete(self, key: str) -> int:
        return 1 if self.kv.pop(key, None) is not None else 0

    async def expire(self, key: str, time: int) -> bool:
        self.expiry[key] = time
        return True

    async def sadd(self, key: str, *values: Any) -> int:
        self.sets.setdefault(key, set()).update(_b(x) for x in values)
        return len(values)

    async def srem(self, key: str, *values: Any) -> int:
        self.sets.setdefault(key, set()).difference_update(_b(x) for x in values)
        return len(values)

    async def smembers(self, key: str) -> list[bytes]:
        return list(self.sets.get(key, set()))

    async def sismember(self, key: str, value: Any) -> bool:
        return _b(value) in self.sets.get(key, set())

    async def scard(self, key: str) -> int:
        return len(self.sets.get(key, set()))

    def close(self) -> None:
        pass

    async def wait_closed(self) -> None:
        pass

    def put_json(self, key: str, value: Any) -> None:
        self.kv[key] = json.dumps(value).encode("utf-8")

    def get_json(self, key: str) -> Any:
        value = self.kv.get(key)
        return None if value is None else json.loads(value)

    def members(self, key: str) -> set[str]:
        return {x.decode("utf-8") for x in self.sets.get(key, set())}


class FakeUniqueViolation(Exception):
    pass


class FakePool:

    def __init__(self) -> None:
        self.data: dict[int, dict[str, Any]] = {}
        self.account: dict[int, dict[str, Any]] = {}
        self.premium: dict[int, dict[str, Any]] = {}
        self.snippet: dict[tuple[int, str], dict[str, Any]] = {}
        self.ban: set[tuple[int, int]] = set()
        self.queries: list[tuple[str, tuple[Any, ...]]] = []

    def acquire(self) -> FakePool:
        return self

    async def __aenter__(self) -> FakePool:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    def set_data(self, guild: int = GUILD_ID, **values: Any) -> dict[str, Any]:
        row = self.data.setdefault(guild, self._default_row(guild))
        for key, value in values.items():
            assert key in DATA_COLUMNS, key
            row[key] = value
        return row

    def executed(self, fragment: str) -> list[tuple[str, tuple[Any, ...]]]:
        return [x for x in self.queries if fragment in x[0]]

    @staticmethod
    def _default_row(guild: int) -> dict[str, Any]:
        return {
            "guild": guild,
            "prefix": None,
            "category": None,
            "accessrole": [],
            "logging": None,
            "welcome": None,
            "goodbye": None,
            "loggingplus": 0,
            "pingrole": [],
            "blacklist": [],
            "anonymous": False,
            "commandonly": False,
            "toggle": None,
            "aiprompt": None,
            "blacklistrole": [],
            "blocktimeout": False,
        }

    @staticmethod
    def _copy(value: Any) -> Any:
        return list(value) if isinstance(value, list) else value

    def _data_row(self, row: dict[str, Any]) -> tuple[Any, ...]:
        return tuple(self._copy(row[column]) for column in DATA_COLUMNS)

    async def fetchrow(self, query: str, *args: Any) -> Any:
        rows = await self.fetch(query, *args)
        return rows[0] if rows else None

    async def fetch(self, query: str, *args: Any) -> list[Any]:
        self.queries.append((query, args))
        q = " ".join(query.split())

        if q == "SELECT * FROM data WHERE guild=$1":
            row = self.data.get(args[0])
            return [self._data_row(row)] if row else []
        if q.startswith("INSERT INTO data VALUES") and q.endswith("RETURNING *"):
            self.data[args[0]] = dict(zip(DATA_COLUMNS, [self._copy(x) for x in args]))
            return [self._data_row(self.data[args[0]])]
        match = re.fullmatch(r"SELECT (\w+) FROM data WHERE guild=\$1", q)
        if match:
            row = self.data.get(args[0])
            return [(self._copy(row[match.group(1)]),)] if row else []
        if q == "SELECT guild, prefix FROM data":
            return [(x["guild"], x["prefix"]) for x in self.data.values()]

        match = re.fullmatch(r"SELECT (\w+) FROM account WHERE identifier=\$1", q)
        if match:
            row = self.account.get(args[0])
            return [(row[match.group(1)],)] if row else []

        if q == "SELECT identifier FROM premium WHERE $1=any(guild)":
            return [(k,) for k, v in self.premium.items() if args[0] in v["guild"]]
        if q == "SELECT identifier FROM premium WHERE identifier=$1":
            return [(args[0],)] if args[0] in self.premium else []
        if q == "SELECT guild FROM premium WHERE identifier=$1":
            row = self.premium.get(args[0])
            return [(list(row["guild"]),)] if row else []
        if q == "SELECT array_length(guild, 1) FROM premium WHERE identifier=$1":
            row = self.premium.get(args[0])
            return [(len(row["guild"]) or None,)] if row else []
        if q == "SELECT identifier FROM premium WHERE identifier=$1 AND $2=any(guild)":
            row = self.premium.get(args[0])
            return [(args[0],)] if row and args[1] in row["guild"] else []

        if q == "SELECT content FROM snippet WHERE name=$1 AND guild=$2":
            row = self.snippet.get((args[1], args[0]))
            return [(row["content"],)] if row else []
        if q == "SELECT name, content, author FROM snippet WHERE name=$1 AND guild=$2":
            row = self.snippet.get((args[1], args[0]))
            return [(row["name"], row["content"], row["author"])] if row else []
        if q == "SELECT name, content FROM snippet WHERE guild=$1":
            return [(v["name"], v["content"]) for k, v in self.snippet.items() if k[0] == args[0]]

        raise AssertionError(f"FakePool does not understand this query: {q}")

    async def execute(self, query: str, *args: Any) -> str:
        self.queries.append((query, args))
        q = " ".join(query.split())

        match = re.fullmatch(r"UPDATE data SET (.+) WHERE guild=\$(\d+)", q)
        if match:
            row = self.data.get(args[int(match.group(2)) - 1])
            if row is None:
                return "UPDATE 0"
            for assignment in match.group(1).split(", "):
                column, placeholder = assignment.split("=$")
                assert column in DATA_COLUMNS, column
                row[column] = self._copy(args[int(placeholder) - 1])
            return "UPDATE 1"

        if q.startswith("INSERT INTO account VALUES ($1, $2, NULL) ON CONFLICT"):
            row = self.account.setdefault(args[0], {"confirmation": True, "token": None})
            row["confirmation"] = args[1]
            return "INSERT 0 1"
        if q.startswith("INSERT INTO account VALUES ($1, TRUE, $2) ON CONFLICT"):
            row = self.account.setdefault(args[0], {"confirmation": True, "token": None})
            row["token"] = args[1]
            return "INSERT 0 1"
        if q == "UPDATE account SET confirmation=$1 WHERE identifier=$2":
            if args[1] in self.account:
                self.account[args[1]]["confirmation"] = args[0]
            return "UPDATE 1"
        if q == "UPDATE account SET token=NULL WHERE identifier=$1":
            if args[0] in self.account:
                self.account[args[0]]["token"] = None
            return "UPDATE 1"
        if q == "UPDATE account SET token=$1 WHERE identifier=$2":
            if args[1] in self.account:
                self.account[args[1]]["token"] = args[0]
            return "UPDATE 1"

        if q == "INSERT INTO premium VALUES ($1, $2, NULL)":
            self.premium[args[0]] = {"guild": list(args[1]), "expiry": None}
            return "INSERT 0 1"
        if q == "INSERT INTO premium VALUES ($1, $2, $3)":
            self.premium[args[0]] = {"guild": list(args[1]), "expiry": args[2]}
            return "INSERT 0 1"
        if q == "UPDATE premium SET guild=array_append(guild, $1) WHERE identifier=$2":
            self.premium[args[1]]["guild"].append(args[0])
            return "UPDATE 1"
        if q == "UPDATE premium SET guild=array_remove(guild, $1) WHERE identifier=$2":
            self.premium[args[1]]["guild"].remove(args[0])
            return "UPDATE 1"
        if q == "UPDATE premium SET identifier=$1 WHERE identifier=$2":
            if args[1] in self.premium:
                self.premium[args[0]] = self.premium.pop(args[1])
                return "UPDATE 1"
            return "UPDATE 0"
        if q == "DELETE FROM premium WHERE identifier=$1":
            return f"DELETE {1 if self.premium.pop(args[0], None) else 0}"

        if q == "INSERT INTO snippet VALUES ($1, $2, $3, $4)":
            if (args[0], args[1]) in self.snippet:
                import asyncpg

                raise asyncpg.UniqueViolationError("duplicate key")
            self.snippet[(args[0], args[1])] = {
                "guild": args[0],
                "name": args[1],
                "content": args[2],
                "author": args[3],
            }
            return "INSERT 0 1"
        if q == "UPDATE snippet SET content=$1 WHERE name=$2 AND guild=$3":
            row = self.snippet.get((args[2], args[1]))
            if row is None:
                return "UPDATE 0"
            row["content"] = args[0]
            return "UPDATE 1"
        if q == "DELETE FROM snippet WHERE name=$1 AND guild=$2":
            return f"DELETE {1 if self.snippet.pop((args[1], args[0]), None) else 0}"
        if q == "DELETE FROM snippet WHERE guild=$1":
            keys = [k for k in self.snippet if k[0] == args[0]]
            for key in keys:
                del self.snippet[key]
            return f"DELETE {len(keys)}"

        if q == "INSERT INTO ban VALUES ($1, $2)":
            self.ban.add((args[0], args[1]))
            return "INSERT 0 1"
        if q == "DELETE FROM ban WHERE identifier=$1 AND category=$2":
            if (args[0], args[1]) in self.ban:
                self.ban.remove((args[0], args[1]))
                return "DELETE 1"
            return "DELETE 0"

        raise AssertionError(f"FakePool does not understand this query: {q}")


class _FakeResponse:
    def __init__(self, status: int, reason: str) -> None:
        self.status = status
        self.reason = reason


def http_error(status: int, text: str = "", code: int = 0) -> discord.HTTPException:
    cls = {403: discord.Forbidden, 404: discord.NotFound}.get(status, discord.HTTPException)
    return cls(_FakeResponse(status, text), {"code": code, "message": text})


class Call:

    def __init__(self, method: str, template: str, path: str, kwargs: dict[str, Any]) -> None:
        self.method = method
        self.template = template
        self.path = path
        self.params = kwargs.get("params") or {}
        self.reason = kwargs.get("reason")

        body = kwargs.get("json")
        for part in kwargs.get("form") or []:
            if part.get("name") == "payload_json":
                body = json.loads(part["value"])
        self.body: Any = copy.deepcopy(body) if body is not None else {}
        self.files = [x.filename for x in (kwargs.get("files") or [])]

    @property
    def payload(self) -> Any:
        if self.path.endswith("/callback") and isinstance(self.body.get("data"), dict):
            return self.body["data"]
        return self.body

    @property
    def embeds(self) -> list[dict[str, Any]]:
        if not isinstance(self.payload, dict):
            return []
        return list(self.payload.get("embeds") or [])

    @property
    def embed(self) -> dict[str, Any] | None:
        return self.embeds[0] if self.embeds else None

    @property
    def content(self) -> str | None:
        return self.payload.get("content") if isinstance(self.payload, dict) else None

    def __repr__(self) -> str:
        summary = ""
        if self.embed:
            summary = f" embed={self.embed.get('title')!r}/{self.embed.get('description')!r}"
        elif self.content:
            summary = f" content={self.content!r}"
        return f"<{self.method} {self.path}{summary}>"


class FakeDiscord:

    def __init__(self, redis: FakeRedis) -> None:
        self.redis = redis
        self.calls: list[Call] = []
        self.messages: dict[tuple[int, int], dict[str, Any]] = {}
        self.history: dict[int, list[dict[str, Any]]] = {}
        self.members: dict[tuple[int, int], dict[str, Any]] = {}
        self.users: dict[int, dict[str, Any]] = dict(USERS)
        self.invites: dict[int, list[dict[str, Any]]] = {}
        self.user_guilds: list[dict[str, Any]] = []
        self.failures: list[tuple[str, str, Exception, bool]] = []
        self._next_id = 2000000000000000000

    def next_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def fail(self, method: str, pattern: str, error: Exception, uploads: bool = False) -> None:
        self.failures.append((method, pattern, error, uploads))

    def find(self, method: str | None = None, pattern: str | None = None) -> list[Call]:
        return [
            call
            for call in self.calls
            if (method is None or call.method == method)
            and (pattern is None or re.search(pattern, call.path))
        ]

    def sent(self, channel: int | None = None) -> list[Call]:
        pattern = rf"^/channels/{channel or '[0-9]+'}/messages$"
        return self.find("POST", pattern)

    def edits(self, channel: int | None = None) -> list[Call]:
        return self.find("PATCH", rf"^/channels/{channel or '[0-9]+'}/messages/[0-9]+$")

    def embeds(self, channel: int | None = None) -> list[dict[str, Any]]:
        result = []
        for call in self.calls:
            if call.method not in ("POST", "PATCH"):
                continue
            if channel is not None and not call.path.startswith(f"/channels/{channel}/messages"):
                continue
            if (
                "/messages" in call.path
                or call.path.startswith("/webhooks/")
                or call.path.endswith("/callback")
            ):
                result.extend(call.embeds)
        return result

    def reactions(self, channel: int | None = None) -> list[str]:
        from urllib.parse import unquote

        return [
            unquote(call.path.split("/reactions/")[1].split("/")[0])
            for call in self.find(
                "PUT", rf"^/channels/{channel or '[0-9]+'}/messages/.+/reactions/"
            )
        ]

    def _message(
        self, channel_id: int, call: Call, message_id: int | None = None
    ) -> dict[str, Any]:
        message_id = message_id or self.next_id()
        existing = self.messages.get((channel_id, message_id), {})
        attachments = existing.get("attachments", [])
        if call.files:
            attachments = []
            for filename in call.files:
                attachment_id = self.next_id()
                attachments.append(
                    {
                        "id": str(attachment_id),
                        "filename": filename,
                        "size": 4,
                        "url": f"https://cdn.test/attachments/{channel_id}/{attachment_id}/"
                        f"{filename}",
                        "proxy_url": f"https://media.test/attachments/{channel_id}/"
                        f"{attachment_id}/{filename}",
                    }
                )

        message = {
            "id": str(message_id),
            "channel_id": str(channel_id),
            "author": USERS[BOT_ID],
            "content": call.content or existing.get("content", ""),
            "embeds": call.embeds or existing.get("embeds", []),
            "attachments": attachments,
            "timestamp": "2024-01-01T00:00:00.000000+00:00",
            "edited_timestamp": None,
            "type": 0,
            "pinned": False,
            "mention_everyone": False,
            "tts": False,
            "mentions": [],
            "mention_roles": [],
            "flags": (
                call.payload.get("flags", existing.get("flags", 0))
                if isinstance(call.payload, dict)
                else 0
            ),
            "components": (
                call.payload["components"]
                if isinstance(call.payload, dict) and "components" in call.payload
                else existing.get("components", [])
            ),
        }
        self.messages[(channel_id, message_id)] = message
        return copy.deepcopy(message)

    async def request(self, route: Any, **kwargs: Any) -> Any:
        base = type(route).BASE
        path = route.url[len(base) :] if route.url.startswith(base) else route.url
        path = path.split("?")[0]
        call = Call(route.method, route.path, path, kwargs)
        self.calls.append(call)

        for method, pattern, error, uploads in self.failures:
            if uploads and not call.files:
                continue
            if method == call.method and re.search(pattern, path):
                raise error

        m = call.method

        match = re.fullmatch(r"/channels/(\d+)/messages", path)
        if match and m == "POST":
            return self._message(int(match.group(1)), call)
        if match and m == "GET":
            if call.params.get("before") or call.params.get("after"):
                return []
            return copy.deepcopy(self.history.get(int(match.group(1)), []))

        match = re.fullmatch(r"/channels/(\d+)/messages/(\d+)", path)
        if match:
            key = (int(match.group(1)), int(match.group(2)))
            if m == "PATCH":
                return self._message(key[0], call, key[1])
            if m == "GET":
                if key not in self.messages:
                    raise http_error(404, "Unknown Message", 10008)
                return copy.deepcopy(self.messages[key])
            if m == "DELETE":
                self.messages.pop(key, None)
                return None

        if "/reactions" in path:
            return None

        match = re.fullmatch(r"/webhooks/(\d+)/([^/]+)(/messages/(@original|\d+))?", path)
        if match:
            message_id = match.group(4)
            if m == "DELETE":
                return None
            return self._message(
                0, call, int(message_id) if message_id and message_id.isdigit() else None
            )

        if re.fullmatch(r"/interactions/\d+/[^/]+/callback", path):
            if call.body.get("type") == 4:
                return {"resource": {"type": 4, "message": self._message(0, call)}}
            return None

        match = re.fullmatch(r"/guilds/(\d+)/channels", path)
        if match and m == "POST":
            guild_id = int(match.group(1))
            channel = copy.deepcopy(call.body)
            channel["id"] = str(self.next_id())
            channel["guild_id"] = str(guild_id)
            channel.setdefault("type", 0)
            channel.setdefault("position", 0)
            channel.setdefault("permission_overwrites", [])
            channel.setdefault("topic", None)
            channel.setdefault("nsfw", False)
            if channel.get("parent_id") is not None:
                channel["parent_id"] = str(channel["parent_id"])
            self.redis.put_json(f"channel:{channel['id']}", channel)
            self.redis.sets.setdefault(f"guild_keys:{guild_id}", set()).add(
                f"channel:{channel['id']}".encode()
            )
            return copy.deepcopy(channel)

        match = re.fullmatch(r"/channels/(\d+)", path)
        if match and m == "DELETE":
            channel = self.redis.get_json(f"channel:{match.group(1)}") or {"id": match.group(1)}
            self.redis.kv.pop(f"channel:{match.group(1)}", None)
            for members in self.redis.sets.values():
                members.discard(f"channel:{match.group(1)}".encode())
            return channel

        if match and m == "PATCH":
            channel = self.redis.get_json(f"channel:{match.group(1)}")
            channel.update(call.body)
            self.redis.put_json(f"channel:{match.group(1)}", channel)
            return copy.deepcopy(channel)

        if re.fullmatch(r"/channels/\d+/permissions/\d+", path):
            return None

        match = re.fullmatch(r"/guilds/(\d+)/members/search", path)
        if match:
            return []

        match = re.fullmatch(r"/guilds/(\d+)/members/(\d+)", path)
        if match and m == "GET":
            key = (int(match.group(1)), int(match.group(2)))
            if key not in self.members:
                raise http_error(404, "Unknown Member", 10007)
            return copy.deepcopy(self.members[key])

        match = re.fullmatch(r"/users/(\d+)", path)
        if match and m == "GET":
            if int(match.group(1)) not in self.users:
                raise http_error(404, "Unknown User", 10013)
            return copy.deepcopy(self.users[int(match.group(1))])

        if path == "/users/@me/channels" and m == "POST":
            return {"id": str(DM_CH), "type": 1}

        if path == "/users/@me/guilds" and m == "GET":
            return list(self.user_guilds)

        match = re.fullmatch(r"/users/@me/guilds/(\d+)", path)
        if match and m == "DELETE":
            return None

        match = re.fullmatch(r"/guilds/(\d+)/invites", path)
        if match and m == "GET":
            return [dict(x) for x in self.invites.get(int(match.group(1)), [])]

        match = re.fullmatch(r"/channels/(\d+)/invites", path)
        if match and m == "POST":
            channel = self.redis.get_json(f"channel:{match.group(1)}") or {}
            return {
                "code": "created",
                "guild": {"id": channel.get("guild_id"), "name": "Test Server"},
                "channel": {"id": match.group(1), "name": channel.get("name"), "type": 0},
                "max_age": call.body.get("max_age"),
                "uses": 0,
            }

        if re.fullmatch(r"/applications/\d+(/guilds/\d+)?/commands", path):
            return call.body

        raise AssertionError(f"FakeDiscord does not understand {m} {path}")


class FakeSession:

    def __init__(self, http: FakeDiscord) -> None:
        self.http = http
        self.posts: list[tuple[str, dict[str, Any]]] = []
        self.gets: list[tuple[str, dict[str, Any]]] = []
        self.closed = False

    def get(self, url: str, **kwargs: Any) -> _FakeSessionResponse:
        self.gets.append((url, kwargs))
        path = url.split("/api/v", 1)[1].split("/", 1)[1]
        assert path == "users/@me/guilds", url
        self.http.calls.append(
            Call("GET", "/" + path, "/" + path, {"params": kwargs.get("params")})
        )
        return _FakeSessionResponse(200, list(self.http.user_guilds))

    def post(self, url: str, **kwargs: Any) -> _FakeSessionResponse:
        self.posts.append((url, kwargs))
        return _FakeSessionResponse()

    async def close(self) -> None:
        self.closed = True


class _FakeSessionResponse:
    def __init__(self, status: int = 400, body: Any = None) -> None:
        self.status = status
        self.reason = ""
        self.body = {} if body is None else body

    def __await__(self) -> Any:
        async def _self() -> _FakeSessionResponse:
            return self

        return _self().__await__()

    async def __aenter__(self) -> _FakeSessionResponse:
        return self

    async def __aexit__(self, *_: Any) -> None:
        return None

    async def json(self) -> Any:
        return self.body

    async def text(self) -> str:
        return json.dumps(self.body)


class _Counter:
    def inc(self, *_: Any, **__: Any) -> None:
        pass

    def set(self, *_: Any, **__: Any) -> None:
        pass


class FakeProm:
    def __getattr__(self, name: str) -> _Counter:
        return _Counter()


class Harness:
    def __init__(self, bot: Any, redis: FakeRedis, db: FakePool, http: FakeDiscord) -> None:
        self.bot = bot
        self.redis = redis
        self.db = db
        self.http = http
        self.session: FakeSession = bot.session
        self.errors: list[tuple[str, str]] = []
        self.expected_errors = False
        self._message_id = 3000000000000000000

    def add_guild(self, guild_id: int = GUILD_ID, name: str = "Test Server", **extra: Any) -> None:
        guild = {
            "id": str(guild_id),
            "name": name,
            "owner_id": str(OWNER_ID),
            "icon": None,
            "member_count": 4,
            "verification_level": 0,
            "default_message_notifications": 0,
            "explicit_content_filter": 0,
            "features": [],
            "mfa_level": 0,
            "afk_timeout": 300,
            "premium_tier": 0,
            "preferred_locale": "en-US",
            "system_channel_flags": 0,
        }
        guild.update(extra)
        self.redis.put_json(f"guild:{guild_id}", guild)
        self.redis.sets.setdefault("guild_keys", set()).add(f"guild:{guild_id}".encode())
        self.add_role(guild_id, guild_id, "@everyone", permissions=0x400 | 0x800 | 0x10000)

    def _index(self, guild_id: int, key: str) -> None:
        self.redis.sets.setdefault(f"guild_keys:{guild_id}", set()).add(key.encode())

    def add_role(
        self, guild_id: int, role_id: int, name: str, permissions: int = 0, position: int = 0
    ) -> None:
        self.redis.put_json(
            f"role:{guild_id}:{role_id}",
            {
                "id": str(role_id),
                "name": name,
                "permissions": str(permissions),
                "position": position,
                "color": 0,
                "hoist": False,
                "managed": False,
                "mentionable": False,
            },
        )
        self._index(guild_id, f"role:{guild_id}:{role_id}")

    def add_channel(
        self,
        guild_id: int,
        channel_id: int,
        name: str,
        type: int = 0,
        topic: str | None = None,
        parent_id: int | None = None,
        position: int = 0,
        overwrites: list[dict[str, Any]] | None = None,
    ) -> None:
        self.redis.put_json(
            f"channel:{channel_id}",
            {
                "id": str(channel_id),
                "guild_id": str(guild_id),
                "type": type,
                "name": name,
                "topic": topic,
                "parent_id": None if parent_id is None else str(parent_id),
                "position": position,
                "nsfw": False,
                "rate_limit_per_user": 0,
                "last_message_id": None,
                "permission_overwrites": overwrites or [],
            },
        )
        self._index(guild_id, f"channel:{channel_id}")

    def add_member(
        self, guild_id: int, user_id: int, roles: list[int] | None = None, cache: bool = True
    ) -> dict[str, Any]:
        member = {
            "user": USERS[user_id],
            "roles": [str(x) for x in roles or []],
            "nick": None,
            "joined_at": "2023-01-01T00:00:00.000000+00:00",
            "premium_since": None,
            "deaf": False,
            "mute": False,
            "flags": 0,
        }
        self.http.members[(guild_id, user_id)] = member
        if cache:
            self.redis.put_json(f"member:{guild_id}:{user_id}", member)
            self._index(guild_id, f"member:{guild_id}:{user_id}")
        return member

    def member_payload(self, guild_id: int, user_id: int) -> dict[str, Any]:
        member = dict(self.http.members[(guild_id, user_id)])
        member.pop("user")
        return member

    def setup_guild(self, configured: bool = True) -> None:
        self.add_guild(GUILD_ID)
        self.add_role(GUILD_ID, BOT_ROLE, "ModMail", permissions=8, position=3)
        self.add_role(GUILD_ID, MOD_ROLE, "Staff", permissions=0, position=2)
        self.add_role(GUILD_ID, PING_ROLE, "Pingable", permissions=0, position=1)
        self.add_channel(GUILD_ID, GENERAL_CH, "general", position=0)
        self.add_member(GUILD_ID, BOT_ID, roles=[BOT_ROLE])
        self.add_member(GUILD_ID, OWNER_ID, cache=False)
        self.add_member(GUILD_ID, MOD_ID, roles=[MOD_ROLE], cache=False)
        self.add_member(GUILD_ID, USER_ID, cache=False)
        self.add_member(GUILD_ID, ADMIN_ID, cache=False)

        if configured:
            self.add_channel(GUILD_ID, CATEGORY_CH, "ModMail", type=4)
            self.add_channel(GUILD_ID, LOG_CH, "modmail-log", parent_id=CATEGORY_CH, position=1)
            self.db.set_data(GUILD_ID, category=CATEGORY_CH, logging=LOG_CH, accessrole=[MOD_ROLE])

    def add_ticket(
        self, user_id: int = USER_ID, channel_id: int = TICKET_CH, dm_channel: int = DM_CH
    ) -> int:
        self.add_channel(
            GUILD_ID,
            channel_id,
            "alice",
            parent_id=CATEGORY_CH,
            position=2,
            topic=f"ModMail Channel {user_id} {dm_channel} (Please do not change this)",
        )
        return channel_id

    async def settle(self) -> None:
        current = asyncio.current_task()
        for _ in range(100):
            pending = [x for x in asyncio.all_tasks() if x is not current and not x.done()]
            if not pending:
                return
            await asyncio.wait(pending, timeout=10)
        raise AssertionError("The bot never became idle.")

    async def gateway(self, event: str, data: dict[str, Any], old: Any = None) -> None:
        payload = {"op": 0, "t": event, "d": data}
        if old is not None:
            payload["old"] = old
        await self.bot.receive_message(json.dumps(payload).encode("utf-8"))
        await self.settle()

    def message_payload(
        self,
        content: str,
        author: int,
        channel: int,
        guild: int | None = None,
        attachments: list[str] | dict[str, int] | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        if not isinstance(attachments, dict):
            attachments = dict.fromkeys(attachments or [], 4)
        self._message_id += 1
        data: dict[str, Any] = {
            "id": str(self._message_id),
            "channel_id": str(channel),
            "author": USERS[author],
            "content": content,
            "timestamp": "2024-01-01T00:00:00.000000+00:00",
            "edited_timestamp": None,
            "tts": False,
            "mention_everyone": False,
            "mentions": [],
            "mention_roles": [],
            "attachments": [
                {
                    "id": str(self._message_id + 500 + index),
                    "filename": filename,
                    "size": size,
                    "url": f"https://cdn.test/attachments/{channel}/{index}/{filename}",
                    "proxy_url": f"https://media.test/attachments/{channel}/{index}/{filename}",
                    "content_type": "image/png",
                }
                for index, (filename, size) in enumerate(attachments.items())
            ],
            "embeds": [],
            "pinned": False,
            "type": 0,
            "flags": 0,
            "components": [],
        }
        if guild is not None:
            data["guild_id"] = str(guild)
            data["member"] = self.member_payload(guild, author)
        data.update(extra)
        return data

    async def guild_message(
        self,
        content: str,
        author: int = OWNER_ID,
        channel: int = GENERAL_CH,
        guild: int = GUILD_ID,
        **extra: Any,
    ) -> dict[str, Any]:
        data = self.message_payload(content, author, channel, guild, **extra)
        await self.gateway("MESSAGE_CREATE", data)
        return data

    async def dm_message(
        self, content: str, author: int = USER_ID, channel: int = DM_CH, **extra: Any
    ) -> dict[str, Any]:
        data = self.message_payload(content, author, channel, None, **extra)
        await self.gateway("MESSAGE_CREATE", data)
        return data

    async def react(
        self,
        emoji: str,
        message_id: int | str,
        channel: int,
        user: int = USER_ID,
        guild: int | None = None,
    ) -> None:
        data: dict[str, Any] = {
            "user_id": str(user),
            "channel_id": str(channel),
            "message_id": str(message_id),
            "emoji": {"id": None, "name": emoji},
            "burst": False,
            "burst_colors": [],
            "type": 0,
        }
        if guild is not None:
            data["guild_id"] = str(guild)
            data["member"] = dict(self.http.members[(guild, user)])
        await self.gateway("MESSAGE_REACTION_ADD", data)

    def _interaction_data(
        self, kind: int, body: dict[str, Any], user: int, channel: int, guild: int | None
    ) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": str(self.http.next_id()),
            "application_id": str(BOT_ID),
            "type": kind,
            "token": "interaction-token",
            "channel_id": str(channel),
            "data": body,
        }
        if guild is not None:
            data["guild_id"] = str(guild)
            data["member"] = dict(self.http.members[(guild, user)])
            data["member"]["permissions"] = "8" if user == OWNER_ID else "0"
        else:
            data["user"] = USERS[user]
        return data

    def _command_body(
        self,
        name: str,
        options: dict[str, Any] | None,
        subcommand: str | None,
        types: dict[str, int] | None = None,
        focused: str | None = None,
    ) -> dict[str, Any]:
        values = []
        for key, value in (options or {}).items():
            option = {"name": key, "type": (types or {}).get(key, 3), "value": value}
            if key == focused:
                option["focused"] = True
            values.append(option)
        if subcommand is not None:
            values = [{"name": subcommand, "type": 1, "options": values}]
        return {"id": str(self.http.next_id()), "name": name, "type": 1, "options": values}

    async def interaction(
        self,
        name: str,
        options: dict[str, Any] | None = None,
        user: int = OWNER_ID,
        channel: int = GENERAL_CH,
        guild: int | None = GUILD_ID,
        subcommand: str | None = None,
        types: dict[str, int] | None = None,
        resolved: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        body = self._command_body(name, options, subcommand, types)
        if resolved is not None:
            body["resolved"] = resolved
        data = self._interaction_data(2, body, user, channel, guild)
        await self.gateway("INTERACTION_CREATE", data)
        return data

    async def autocomplete(
        self,
        name: str,
        focused: str,
        value: str = "",
        user: int = OWNER_ID,
        channel: int = GENERAL_CH,
        guild: int | None = GUILD_ID,
        subcommand: str | None = None,
    ) -> list[dict[str, str]]:
        body = self._command_body(name, {focused: value}, subcommand, focused=focused)
        data = self._interaction_data(4, body, user, channel, guild)
        await self.gateway("INTERACTION_CREATE", data)
        call = self.http.find("POST", rf"^/interactions/{data['id']}/")[0]
        assert call.body["type"] == 8
        return call.body["data"]["choices"]

    async def component(
        self,
        custom_id: str,
        message_id: int | str,
        channel: int = GENERAL_CH,
        user: int = OWNER_ID,
        guild: int | None = GUILD_ID,
        values: list[str] | None = None,
    ) -> dict[str, Any]:
        message = (
            self.http.messages.get((channel, int(message_id)))
            or self.http.messages.get((0, int(message_id)))
            or {"id": str(message_id), "embeds": [], "components": []}
        )
        body: dict[str, Any] = {"custom_id": custom_id, "component_type": 2}
        if values is not None:
            body["component_type"] = 3
            body["values"] = values
        data = self._interaction_data(3, body, user, channel, guild)
        data["message"] = copy.deepcopy(message)
        await self.gateway("INTERACTION_CREATE", data)
        return data

    async def modal_submit(
        self,
        custom_id: str,
        fields: dict[str, str],
        message_id: int | str | None = None,
        channel: int = GENERAL_CH,
        user: int = OWNER_ID,
        guild: int | None = GUILD_ID,
        attachments: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "custom_id": custom_id,
            "components": [
                {"type": 1, "components": [{"type": 4, "custom_id": key, "value": value}]}
                for key, value in fields.items()
            ],
        }
        if attachments is not None:
            resolved = {}
            for filename, size in attachments.items():
                attachment_id = str(self.http.next_id())
                resolved[attachment_id] = {
                    "id": attachment_id,
                    "filename": filename,
                    "size": size,
                    "url": f"https://cdn.test/ephemeral-attachments/{attachment_id}/{filename}",
                    "proxy_url": f"https://media.test/ephemeral-attachments/{attachment_id}/"
                    f"{filename}",
                }
            body["components"].append(
                {
                    "type": 18,
                    "component": {
                        "type": 19,
                        "custom_id": "attachments",
                        "values": list(resolved),
                    },
                }
            )
            body["resolved"] = {"attachments": resolved}
        data = self._interaction_data(5, body, user, channel, guild)
        if message_id is not None:
            data["message"] = copy.deepcopy(
                self.http.messages.get((channel, int(message_id)))
                or self.http.messages.get((0, int(message_id)))
            )
        await self.gateway("INTERACTION_CREATE", data)
        return data

    async def confirm(
        self,
        channel: int = GENERAL_CH,
        user: int = OWNER_ID,
        guild: int | None = GUILD_ID,
        action: str = "yes",
    ) -> dict[str, Any]:
        return await self.component(
            f"confirm:{action}", self.last_message_id(channel), channel, user, guild
        )

    def callbacks(self, data: dict[str, Any]) -> list[Call]:
        return self.http.find("POST", rf"^/interactions/{data['id']}/")

    def menu(self, channel: int, message_id: int | str) -> Any:
        return self.redis.get_json(f"menu:{channel}:{message_id}")

    def last_message_id(self, channel: int) -> int:
        ids = [key[1] for key in self.http.messages if key[0] == channel]
        assert ids, f"The bot has not sent a message in {channel}: {self.http.calls}"
        return max(ids)

    def find_embed(
        self,
        title: str | None = None,
        contains: str | None = None,
        channel: int | None = None,
    ) -> dict[str, Any]:
        embeds = self.http.embeds(channel)
        for embed in embeds:
            if title is not None and embed.get("title") != title:
                continue
            if contains is not None and contains not in (embed.get("description") or ""):
                continue
            return embed
        summary = [(x.get("title"), x.get("description")) for x in embeds]
        raise AssertionError(
            f"No embed with title={title!r} contains={contains!r} channel={channel}. "
            f"Embeds seen: {summary}. Errors: {self.errors}"
        )

    def has_embed(self, **kwargs: Any) -> bool:
        try:
            self.find_embed(**kwargs)
        except AssertionError:
            return False
        return True

    def assert_clean(self) -> None:
        assert not self.errors, "The bot raised:\n" + "\n".join(x[1] for x in self.errors)
        unknown = [
            x
            for x in self.http.embeds()
            if x.get("title") in ("Unknown Error", "Unknown HTTP Exception")
        ]
        assert not unknown, f"A command failed: {unknown}"


def custom_ids(source: Any) -> list[str]:
    body = source.body if isinstance(source, Call) else source
    if isinstance(body, dict) and body.get("type") in (4, 7, 9) and "data" in body:
        body = body["data"]
    result = []
    for row in body.get("components") or []:
        for component in row.get("components", []):
            result.append(component.get("custom_id") or component.get("url"))
    return result


def direct(h: Any) -> list[Call]:
    return [x for x in h.http.find("POST", r"/callback$") if x.body.get("type") == 4]


def field(embed: dict[str, Any], name: str) -> str | None:
    for item in embed.get("fields", []):
        if item["name"] == name:
            return item["value"]
    return None


async def build_bot(redis: FakeRedis, db: FakePool, http: FakeDiscord) -> Any:
    from classes.bot import ModMail
    from classes.http import HTTPClient
    from classes.state import State
    from utils import tools

    async def command_prefix(bot2: Any, message: Any) -> list[Any]:
        prefix = await tools.get_guild_prefix(bot2, message.guild)
        return [f"<@{bot.id}> ", f"<@!{bot.id}> ", prefix]

    bot = ModMail(
        command_prefix=command_prefix,
        bot_id=BOT_ID,
        cluster_id=1,
        cluster_count=1,
        version="test",
    )

    @bot.event
    async def on_message(_: Any) -> None:
        pass

    loop = asyncio.get_running_loop()
    bot.loop = loop
    bot.http.loop = loop

    async def request(self: Any, route: Any, **kwargs: Any) -> Any:
        return await http.request(route, **kwargs)

    async def get_from_cdn(self: Any, url: str) -> bytes:
        return b"data"

    HTTPClient.request = request
    HTTPClient.get_from_cdn = get_from_cdn

    bot.session = FakeSession(http)
    bot.http._HTTPClient__session = bot.session

    bot.pool = db
    bot._redis = redis
    bot.prom = FakeProm()
    bot.ai = None

    bot._connection = State(
        id=bot.id,
        dispatch=bot.dispatch,
        handlers=bot._handlers,
        hooks=bot._hooks,
        http=bot.http,
        loop=loop,
        redis=redis,
        shard_count=1,
    )
    bot._connection._get_client = lambda: bot

    bot.ws = DiscordWebSocket(socket=None, loop=loop)
    bot.ws.token = "test-token"
    bot.ws._connection = bot._connection
    bot.ws._discord_parsers = bot._connection.parsers
    bot.ws._dispatch = bot.dispatch

    for extension in bot._cogs:
        await bot.load_extension("cogs." + extension)

    return bot


@pytest.fixture(autouse=True)
def _environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: Any, call: Any) -> Any:
    outcome = yield
    report = outcome.get_result()
    if report.when == "call":
        item.call_failed = report.failed


@pytest.fixture
async def h(request: pytest.FixtureRequest) -> Any:
    redis = FakeRedis()
    db = FakePool()
    http = FakeDiscord(redis)

    redis.put_json("bot_user", USERS[BOT_ID])
    await redis.set("gateway_shards", 1)
    await redis.set("gateway_started", "2024-01-01T00:00:00.000000")
    redis.put_json("gateway_statuses", [{"shard": 0, "status": "Connected", "latency": 42}])
    for identifier in [GUILD_ID, OTHER_GUILD_ID, *USERS]:
        redis.put_json(f"prefix_notice:{identifier}", 1)

    bot = await build_bot(redis, db, http)
    harness = Harness(bot, redis, db, http)

    async def on_error(event: str, *args: Any, **kwargs: Any) -> None:
        harness.errors.append((event, traceback.format_exc()))

    bot.on_error = on_error

    yield harness

    await harness.settle()
    for module in [x for x in sys.modules if x.startswith("cogs.")]:
        del sys.modules[module]

    if not harness.expected_errors and not getattr(request.node, "call_failed", False):
        harness.assert_clean()
