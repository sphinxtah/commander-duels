"""Practice games through the API (v0.0.6), against a fake engine that speaks the service routes.

Covers seat ownership (T29's match case), the controller lease (AUTH07), a resent command running
once (T14), the WebSocket's refusals and session refreshes, results and restarts (also while the
database is unreachable), SysOp's inspection and deck lists, and the limits on games and
connections. No payload the API sends may carry an engine seat token or the service token.
"""

import argparse
import asyncio
import importlib.util
import json
import os
import secrets
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from alembic.config import Config
from catalog_fixtures import bulk, engine_list, import_bulk
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import Engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from api import games, metrics
from api.config import Settings
from api.decklists import parse_deck_list
from api.identity import ApiError, hash_token, utcnow
from api.main import create_app
from api.models import AuditEvent, Game, GameSeat, RoleGrant, User, UserSession

SERVICE_TOKEN = "service-token-for-the-api-tests-0123456789"
SYSOP_ADDRESS = ("10.20.0.7", 50000)
ORIGIN = "http://localhost:5173"


class FakeGame:
    def __init__(self, body: dict[str, Any]) -> None:
        self.id = str(uuid.uuid4())
        self.body = body
        self.token = secrets.token_urlsafe(32)
        self.spectator = secrets.token_urlsafe(32)
        self.revision = 1
        self.prompt = str(uuid.uuid4())
        self.applied = 0
        self.actions: dict[str, tuple[str, tuple[int, dict[str, Any]]]] = {}
        self.result: dict[str, Any] | None = None
        self.log: list[str] = ["The game begins."]
        # Its structured events (v0.9.10) and how many times the engine took it up.
        self.events: list[dict[str, Any]] = []
        self.epoch = 0
        fixtures = games.FIXTURE_DECKS[body.get("format", "legacy")]
        self.decks = []
        for index, seat in enumerate(body["seats"]):
            deck = seat.get("deck") or ("custom" if "deck_list" in seat else None)
            self.decks.append(deck or fixtures[index % len(fixtures)])

    def snapshot(self, log_from: int | None) -> dict[str, Any]:
        start = max(0, len(self.log) - 20) if log_from is None else min(log_from, len(self.log))
        return {
            "game_id": self.id,
            "revision": self.revision,
            "status": "finished" if self.result else "your_prompt",
            "seat": 0,
            "settings": {"seats": [{"seat": 0, "player": "human", "deck": self.decks[0]}]},
            "prompt": None
            if self.result
            else {"id": self.prompt, "kind": "priority", "options": [{"id": "1"}]},
            "view": {"seat": 0, "turn": 1, "hand": []},
            "result": self.result,
            "log_count": len(self.log),
            "log_from": start,
            "log": [{"index": i, "text": text} for i, text in enumerate(self.log)][start:],
        }


class FakeEngine:
    """The engine's service routes, enough for the API: seat tokens, revisions, prompts, resends."""

    def __init__(self, cap: int = 8) -> None:
        self.lock = threading.Lock()
        self.games: dict[str, FakeGame] = {}
        self.cap = cap
        # What the engine answers when it runs every game it can (v0.9.10 adds the words).
        self.busy: dict[str, Any] = {"code": "games_busy"}
        self.closed: list[str] = []
        self.created: list[dict[str, Any]] = []
        self.inspections = 0
        # SysOp's passive bots, by game (v0.8.6).
        self.passive: dict[str, bool] = {}
        # Views asked for without waiting: a new connection's, a resync's or a read over HTTP.
        self.pages = 0
        # A slow engine: creating a game takes this long, and so does stopping one ("closing").
        self.create_delay = 0.0
        self.close_delay = 0.0
        # A view asked for without waiting (a page) is answered only once the game has reached
        # this revision, and a moment later, when set.
        self.page_at: int | None = None
        # The answer to the next create is changed by this, when set.
        self.mangle: Any = None
        # Recordings (v0.9.9): whether the engine keeps them, and so answers an attach; the games
        # of an engine that died (restart), which it gives back from their recordings; every
        # attach asked for; and how many attaches to answer first as an engine still loading.
        self.recordings = False
        self.lost: dict[str, FakeGame] = {}
        self.attaches: list[str] = []
        self.attach_failures = 0
        # Saved games (v1.0.0): each waits in its recording with the build that saved it. Only an
        # attach that asks to resume brings one back, and only the build that saved it can.
        self.build = "build-1"
        self.saved: dict[str, tuple[FakeGame, str]] = {}
        self.saves: list[tuple[str, int]] = []
        self.discarded: list[str] = []
        # The answer to the next save, in place of saving, when set: (status, body).
        self.save_refusal: tuple[int, dict[str, Any]] | None = None
        # How many times the engine was asked for its recordings' numbers (its build).
        self.builds_asked = 0

    def game(self, game_id: str) -> FakeGame:
        return self.games[game_id]

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-service-token") != SERVICE_TOKEN:
            return httpx.Response(401, json={"code": "service_unauthorized"})
        parts = request.url.path.removeprefix("/v1/service/").split("/")
        body = json.loads(request.content) if request.content else None
        if parts == ["cards"]:
            return httpx.Response(200, json={"names": ["Lightning Bolt", "Lightning Helix"]})
        if parts == ["games"]:
            await asyncio.sleep(self.create_delay)
            created = self.create(body)
            if self.mangle is not None and created.status_code == 201:
                answer = json.loads(created.content)
                self.mangle(answer)
                return httpx.Response(201, json=answer)
            return created
        if parts == ["recordings"]:
            with self.lock:
                self.builds_asked += 1
                return httpx.Response(200, json={"enabled": True, "engine_build": self.build})
        if len(parts) == 3 and parts[2] == "attach":
            return self.attach(parts[1], bool(body and body.get("resume")))
        if len(parts) == 3 and parts[2] == "save":
            return self.save(parts[1], body)
        if len(parts) == 3 and parts[2] == "discard":
            with self.lock:
                self.discarded.append(parts[1])
                removed = self.saved.pop(parts[1], None) is not None
                return httpx.Response(
                    200, json={"game_id": parts[1], "status": "discarded", "removed": removed}
                )
        if len(parts) == 3 and parts[2] == "events":
            return self.events(parts[1], request.url.params)
        game = self.games.get(parts[1])
        if game is None:
            return httpx.Response(404, json={"code": "not_found"})
        if parts[2] == "close":
            with self.lock:
                self.closed.append(game.id)
                if game.result is None and self.close_delay:
                    asyncio.get_running_loop().call_later(self.close_delay, self.finish, game)
                    return httpx.Response(200, json={"status": "closing"})
            self.finish(game)
            return httpx.Response(200, json={"status": "finished"})
        if parts[2] == "inspection":
            with self.lock:
                self.inspections += 1
                return httpx.Response(200, json=inspection(game))
        if parts[2] == "bots":
            # SysOp's passive bots (v0.8.6): the engine logs a change.
            with self.lock:
                if game.result is not None:
                    return httpx.Response(409, json={"code": "game_over"})
                passive = bool(body["passive"])
                if passive != self.passive.get(game.id, False):
                    game.log.append("Bots set to passive." if passive else "Bots set to normal.")
                    game.revision += 1
                self.passive[game.id] = passive
                return httpx.Response(200, json={"passive": passive})
        if request.headers.get("authorization") != f"Bearer {game.token}":
            return httpx.Response(404, json={"code": "not_found"})
        if parts[2] == "view":
            return await self.view(game, request.url.params)
        return self.command(game, body)

    def events(self, game_id: str, params: httpx.QueryParams) -> httpx.Response:
        """GET /games/{id}/events (v0.9.10): the game's structured events after ``since``, of a
        running game or of a dead engine's (from its recording)."""
        with self.lock:
            game = self.games.get(game_id) or self.lost.get(game_id)
            if game is None:
                return httpx.Response(404, json={"code": "not_found"})
            since = int(params.get("since", 0))
            limit = int(params.get("limit", 2000))
            found = [event for event in game.events if event["seq"] > since][:limit]
            return httpx.Response(
                200,
                json={
                    "v": 1,
                    "game_id": game_id,
                    "epoch": game.epoch,
                    "events": found,
                    "next": found[-1]["seq"] if found else since,
                },
            )

    def finish(self, game: FakeGame) -> None:
        with self.lock:
            if game.result is None:
                game.result = closed()
                game.revision += 1

    def restart(self) -> None:
        """The engine dies and comes back: it runs no game, and has its recordings if it keeps
        them."""
        with self.lock:
            self.lost.update(self.games)
            self.games.clear()

    def save(self, game_id: str, body: dict[str, Any] | None) -> httpx.Response:
        """POST /games/{id}/save (v1.0.0): the game stops and waits in its recording."""
        with self.lock:
            if self.save_refusal is not None:
                status, answer = self.save_refusal
                self.save_refusal = None
                return httpx.Response(status, json=answer)
            game = self.games.get(game_id)
            if game is None:
                return httpx.Response(404, json={"code": "not_found"})
            if game.result is not None:
                return httpx.Response(409, json={"code": "game_over"})
            until = body.get("until_millis") if body else None
            if not isinstance(until, int) or until <= time.time() * 1000:
                return httpx.Response(400, json={"code": "invalid_request"})
            del self.games[game_id]
            self.saved[game_id] = (game, self.build)
            self.saves.append((game_id, until))
            return httpx.Response(
                200,
                json={
                    "game_id": game_id,
                    "status": "saved",
                    "until_millis": until,
                    "engine_build": self.build,
                },
            )

    def attach(self, game_id: str, resume: bool = False) -> httpx.Response:
        """POST /games/{id}/attach (v0.9.9): a running game gets new tokens; a game of a dead
        engine is taken up from its recording, its revisions far on; a game that is over is
        answered with its result. An engine that keeps no recordings knows no such route. A
        saved game (v1.0.0) is taken up only when the attach asks to resume it, and only by the
        build that saved it."""
        with self.lock:
            self.attaches.append(game_id)
            if not self.recordings:
                return httpx.Response(404, json={"code": "not_found"})
            if self.attach_failures > 0:
                self.attach_failures -= 1
                return httpx.Response(503, json={"code": "engine_loading"})
            if game_id in self.saved:
                if not resume:
                    return httpx.Response(409, json={"code": "recording_saved"})
                if self.saved[game_id][1] != self.build:
                    return httpx.Response(409, json={"code": "recording_incompatible"})
                if sum(running.result is None for running in self.games.values()) >= self.cap:
                    return httpx.Response(429, json=self.busy)
                self.lost[game_id] = self.saved.pop(game_id)[0]
            status = "attached"
            game = self.games.get(game_id)
            if game is None:
                game = self.lost.get(game_id)
                if game is None:
                    return httpx.Response(404, json={"code": "not_found"})
                status = "recovered"
            if game.result is not None:
                return httpx.Response(
                    200, json={"game_id": game.id, "status": "finished", "result": game.result}
                )
            if status == "recovered":
                del self.lost[game_id]
                game.revision += 1_000_000
                self.games[game_id] = game
            game.token = secrets.token_urlsafe(32)
            tokens: dict[int, str] | None = getattr(game, "tokens", None)
            if tokens is not None:
                for seat in tokens:
                    tokens[seat] = secrets.token_urlsafe(32)
            seats = [
                {
                    "seat": i,
                    "player": seat["player"],
                    "seat_token": tokens.get(i)
                    if tokens is not None
                    else (game.token if i == 0 else None),
                }
                for i, seat in enumerate(game.body["seats"])
            ]
            return httpx.Response(
                200,
                json={
                    "game_id": game.id,
                    "status": status,
                    "seats": seats,
                    "spectator_token": game.spectator,
                    "settings": {"format": game.body.get("format", "legacy")},
                },
            )

    def create(self, body: dict[str, Any]) -> httpx.Response:
        names = [
            entry["name"]
            for seat in body["seats"]
            for entry in seat.get("deck_list", {}).get("cards", [])
            if entry["name"].startswith("Unknown")
        ]
        if names:
            return httpx.Response(400, json={"code": "unknown_cards", "names": names})
        with self.lock:
            if sum(game.result is None for game in self.games.values()) >= self.cap:
                return httpx.Response(429, json=self.busy)
            game = FakeGame(body)
            self.games[game.id] = game
            self.created.append(body)
        seats = [
            {"seat": i, "player": seat["player"], "seat_token": game.token if i == 0 else None}
            for i, seat in enumerate(body["seats"])
        ]
        settings = {
            "format": body["format"],
            "seats": [
                {"seat": i, "player": seat["player"], "deck": game.decks[i]}
                for i, seat in enumerate(body["seats"])
            ],
        }
        return httpx.Response(
            201,
            json={
                "game_id": game.id,
                "seats": seats,
                "spectator_token": game.spectator,
                "settings": settings,
            },
        )

    async def view(self, game: FakeGame, params: httpx.QueryParams) -> httpx.Response:
        since = int(params.get("since", -1))
        deadline = time.monotonic() + min(int(params.get("wait_ms", 0)), 1000) / 1000
        log_from = int(params["log_from"]) if "log_from" in params else None
        if "wait_ms" not in params:
            self.pages += 1
            if self.page_at is not None:
                while game.revision < self.page_at:
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0.2)
        while True:
            with self.lock:
                if game.revision > since or game.result or time.monotonic() >= deadline:
                    return httpx.Response(200, json=game.snapshot(log_from))
            await asyncio.sleep(0.01)

    def command(self, game: FakeGame, body: dict[str, Any]) -> httpx.Response:
        fingerprint = json.dumps({k: v for k, v in body.items() if k != "action_id"})
        with self.lock:
            earlier = game.actions.get(body["action_id"])
            if earlier is not None:
                if earlier[0] != fingerprint:
                    return httpx.Response(409, json={"code": "action_id_reused"})
                return httpx.Response(earlier[1][0], json=earlier[1][1])
            if game.result is not None:
                return httpx.Response(409, json={"code": "game_over"})
            if body["type"] == "set_priority":
                reply = {"status": "accepted", "action_id": body["action_id"], "revision": 0}
                reply["priority"] = {"passing": None, **body["payload"]}
                game.actions[body["action_id"]] = (fingerprint, (200, reply))
                return httpx.Response(200, json=reply)
            if body["type"] == "concede":
                game.result = {
                    "kind": "completed",
                    "winner_seat": 1,
                    "draw": False,
                    "turns": 2,
                    "conceded_seats": [0],
                    "error": None,
                }
            elif body.get("prompt_id") != game.prompt:
                return httpx.Response(409, json={"code": "stale_prompt"})
            elif body["expected_revision"] != game.revision:
                return httpx.Response(409, json={"code": "stale_revision"})
            game.applied += 1
            game.revision += 1
            game.prompt = str(uuid.uuid4())
            game.log.append(f"Answer {game.applied}")
            reply = {
                "status": "accepted",
                "action_id": body["action_id"],
                "revision": game.revision,
            }
            game.actions[body["action_id"]] = (fingerprint, (200, reply))
            return httpx.Response(200, json=reply)


def closed() -> dict[str, Any]:
    return {
        "kind": "closed",
        "winner_seat": None,
        "winner_seats": [],
        "draw": False,
        "turns": 1,
        "conceded_seats": [],
        "error": None,
    }


def inspection(game: FakeGame) -> dict[str, Any]:
    return {
        "game_id": game.id,
        "version": game.revision,
        "status": "finished" if game.result else "live",
        "players": [
            {"seat": 0, "name": "Human 1", "hand": [{"name": "Mountain"}], "library": []},
            {"seat": 1, "name": "Bot 2", "hand": [{"name": "Forest"}], "library": []},
        ],
        "result": game.result,
    }


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    url = f"sqlite:///{tmp_path}/games.db"
    monkeypatch.setenv("CD_DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    return url


def build(database: str, engine: FakeEngine | None, **settings: Any) -> FastAPI:
    config = Settings(
        database_url=database,
        sysop_networks="10.20.0.0/24",
        engine_service_token=SERVICE_TOKEN if engine else "",
        games_max=4,
    )
    app = create_app(config.model_copy(update=settings))
    if engine is not None:
        app.state.engine_transport = httpx.MockTransport(engine)
    return app


@pytest.fixture
def engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def client(database: str, engine: FakeEngine) -> Iterator[TestClient]:
    with connect(build(database, engine)) as client:
        yield client


@pytest.fixture
def app(client: TestClient) -> FastAPI:
    return client.app  # type: ignore[return-value]


def connect(app: FastAPI) -> TestClient:
    """One client for every account: its requests share the event loop the game tasks run on."""
    return TestClient(app, base_url="https://testserver", client=SYSOP_ADDRESS)


class Account:
    def __init__(self, client: TestClient, handle: str, kind: str = "player") -> None:
        app: FastAPI = client.app  # type: ignore[assignment]
        now = utcnow()
        self.token = secrets.token_urlsafe(32)
        with Session(app.state.database, expire_on_commit=False) as db:
            user = User(
                handle=handle,
                normalized_handle=handle.casefold(),
                display_name=handle,
                kind=kind,
                status="active",
                onboarding="complete",
                created_at=now,
            )
            db.add(user)
            db.flush()
            session = UserSession(
                token_hash=hash_token(self.token),
                user_id=user.id,
                kind="sysop" if kind == "sysop" else "google",
                csrf_token=secrets.token_urlsafe(32),
                privilege_version=0,
                created_at=now,
                authenticated_at=now,
                last_seen_at=now,
                idle_expires_at=now + timedelta(days=1),
                absolute_expires_at=now + timedelta(days=1),
            )
            db.add(session)
            db.commit()
            self.id, self.csrf, self.session_id = user.id, session.csrf_token, session.id
        self.http = client

    def get(self, path: str, **params: str) -> httpx.Response:
        return self.http.get(
            path, params=params, headers={"cookie": f"__Host-cd_session={self.token}"}
        )

    def post(self, path: str, body: object = None, csrf: bool = True) -> httpx.Response:
        headers = {"cookie": f"__Host-cd_session={self.token}"}
        if csrf:
            headers["x-csrf-token"] = self.csrf
        return self.http.post(path, json=body, headers=headers)

    def put(self, path: str, body: object = None) -> httpx.Response:
        headers = {"cookie": f"__Host-cd_session={self.token}", "x-csrf-token": self.csrf}
        return self.http.put(path, json=body, headers=headers)

    def socket(self, game_id: str, origin: str | None = ORIGIN) -> Any:
        headers = {"cookie": f"__Host-cd_session={self.token}"}
        if origin:
            headers["origin"] = origin
        return self.http.websocket_connect(f"/api/v1/games/{game_id}/events", headers=headers)

    def hello(self, **fields: Any) -> dict[str, Any]:
        return {"type": "hello", "csrf_token": self.csrf} | fields


class Tab:
    """One WebSocket, with every message it received, so nothing escapes the leak check."""

    def __init__(self, socket: Any, seen: list[str]) -> None:
        self.socket = socket
        self.seen = seen

    def receive(self) -> dict[str, Any]:
        message = self.socket.receive_json()
        self.seen.append(json.dumps(message))
        return message  # type: ignore[no-any-return]

    def until(self, kind: str, **match: Any) -> dict[str, Any]:
        for _ in range(50):
            message = self.receive()
            if message["type"] == kind and all(message.get(k) == v for k, v in match.items()):
                return message
        raise AssertionError(f"no {kind} message")

    def snapshot(self, revision: int) -> dict[str, Any]:
        for _ in range(50):
            message = self.receive()
            if message["type"] == "snapshot" and message["snapshot"]["revision"] >= revision:
                return message["snapshot"]  # type: ignore[no-any-return]
        raise AssertionError(f"no snapshot at revision {revision}")

    def command(self, snapshot: dict[str, Any], action_id: str | None = None) -> dict[str, Any]:
        envelope = {
            "v": 1,
            "game_id": snapshot["game_id"],
            "action_id": action_id or str(uuid.uuid4()),
            "expected_revision": snapshot["revision"],
            "prompt_id": snapshot["prompt"]["id"],
            "type": "submit_choice",
            "payload": {"option_id": "1"},
        }
        self.socket.send_json({"type": "command", "command": envelope})
        return envelope


def closes_with(socket: Any, code: int) -> str:
    """The refusal's error code, after which the server closes with ``code``."""
    error = socket.receive_json()
    with pytest.raises(WebSocketDisconnect) as closed:
        socket.receive_json()
    assert closed.value.code == code
    return str(error["code"])


def ended_with(tab: Tab, code: int) -> str:
    """The error code an open connection gets, after which the server closes it with ``code``."""
    error = tab.until("error")
    with pytest.raises(WebSocketDisconnect) as closed:
        tab.receive()
    assert closed.value.code == code
    return str(error["code"])


def drained(tab: Tab) -> list[str]:
    """The kinds of every message queued for the tab so far: they all arrive before its pong."""
    tab.socket.send_json({"type": "ping"})
    kinds = [tab.receive()["type"]]
    while kinds[-1] != "pong":
        kinds.append(tab.receive()["type"])
    return kinds


def grant_role(app: FastAPI, account: Account) -> None:
    """What a role grant does to the account's sessions: they must be renewed."""
    with Session(app.state.database) as db:
        user = db.get(User, account.id)
        assert user is not None
        user.privilege_version += 1
        db.commit()


def renew(account: Account) -> str:
    """The page's next HTTP request rotates a session older than its account's privileges, and
    the browser keeps the new cookie. Returns the old token."""
    response = account.get("/api/v1/me")
    assert response.status_code == 200, response.text
    cookies = [
        c for c in response.headers.get_list("set-cookie") if c.startswith("__Host-cd_session=")
    ]
    assert cookies, "the session was not rotated"
    old, account.token = (
        account.token,
        cookies[-1].split(";", 1)[0].removeprefix("__Host-cd_session="),
    )
    return old


def past_grace(app: FastAPI, token: str) -> None:
    """Ages a rotated session past the rotation grace: its token no longer stands for its
    successor, so it signs nothing in any more."""
    with Session(app.state.database) as db:
        found = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
        assert found is not None and found.revoked_reason == "rotated"
        found.revoked_at = utcnow() - timedelta(hours=1)
        db.commit()


def until_status(account: Account, game_id: str, status: str) -> dict[str, Any]:
    for _ in range(200):
        state = account.get(f"/api/v1/games/{game_id}").json()
        if state["game"]["status"] == status:
            return state  # type: ignore[no-any-return]
        time.sleep(0.02)
    raise AssertionError(f"game {game_id} never became {status}")


def audit_actions(app: FastAPI) -> list[str]:
    with Session(app.state.database) as db:
        return list(db.scalars(select(AuditEvent.action).order_by(AuditEvent.occurred_at)))


def test_a_practice_game_belongs_to_its_owner(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    ada, bea = Account(client, "ada"), Account(client, "bea")
    options = ada.get("/api/v1/practice-games/options").json()
    assert options["deck_lists"] is False
    assert [f["id"] for f in options["formats"]] == [
        "legacy",
        "commander",
        "two_headed_giant",
        "kings_table",
    ]

    refused = ada.post("/api/v1/practice-games", {}, csrf=False)
    assert refused.json()["code"] == "csrf_failed"
    created = ada.post("/api/v1/practice-games", {"deck": "legacy-mono-red-burn"})
    assert created.status_code == 201, created.text
    summary = created.json()
    game_id = summary["id"]
    assert summary["status"] == "active" and summary["your_seat"] == 0
    assert summary["seats"][0] == {
        "seat": 0,
        "player": "human",
        "handle": "ada",
        "portrait": None,
        "deck": "legacy-mono-red-burn",
        "left": None,
        # King's Table's (v0.8.7) alone.
        "team": None,
        "role": None,
        "starting_life": None,
        # v0.8.9: the official card back, and the player for their profile.
        "sleeve": None,
        "player_id": str(ada.id),
    }
    assert summary["seats"][1]["player"] == "bot" and summary["seats"][1]["deck"] is None
    assert engine.created[0]["seats"] == [
        {"player": "human", "deck": "legacy-mono-red-burn"},
        {"player": "bot"},
    ]
    secret = engine.game(game_id).token
    assert secret not in created.text and SERVICE_TOKEN not in created.text

    limit = ada.post("/api/v1/practice-games", {})
    assert limit.status_code == 409 and limit.json()["code"] == "game_limit"
    for invalid in (
        {"deck": "commander-mono-blue-flyers"},
        {"format": "legacy", "bots": [{}, {}]},
        {"seat": 1},
    ):
        assert bea.post("/api/v1/practice-games", invalid).status_code == 422

    # Another account cannot read, watch, command or close the game (T29's match case).
    assert bea.get(f"/api/v1/games/{game_id}").status_code == 404
    assert bea.post(f"/api/v1/games/{game_id}/close").status_code == 404
    assert bea.get("/api/v1/games").json() == []
    with bea.socket(game_id) as socket:
        assert closes_with(socket, games.CLOSE_NOT_FOUND) == "not_found"
    assert bea.get(f"/api/v1/games/{game_id}/inspection").status_code == 403

    state = ada.get(f"/api/v1/games/{game_id}")
    assert state.status_code == 200 and secret not in state.text
    assert state.json()["snapshot"]["prompt"]["id"] == engine.game(game_id).prompt
    assert [game["id"] for game in ada.get("/api/v1/games").json()] == [game_id]


def test_one_tab_controls_the_seat_and_resends_run_once(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    fake = engine.game(game_id)
    seen: list[str] = []
    with ada.socket(game_id) as first_socket, ada.socket(game_id) as second_socket:
        first, second = Tab(first_socket, seen), Tab(second_socket, seen)
        first_socket.send_json(ada.hello(control=True))
        assert first.until("welcome")["seat"] == 0
        assert first.until("lease")["role"] == "controller"
        opening = first.snapshot(1)
        second_socket.send_json(ada.hello())
        welcome = second.until("welcome")
        assert welcome["role"] == "observer" and welcome["controlled"] is True
        second.snapshot(1)

        # The observer cannot command; the controller can, and both tabs see the result.
        second.command(opening)
        refused = second.until("command_result")
        assert refused["status"] == 409 and refused["body"]["code"] == "not_controller"
        sent = first.command(opening)
        accepted = first.until("command_result", action_id=sent["action_id"])
        assert accepted["status"] == 200 and accepted["body"]["status"] == "accepted"
        after = first.snapshot(2)
        assert second.snapshot(2)["revision"] == after["revision"]
        assert fake.applied == 1

        # Taking control moves the lease; the old tab is refused from then on.
        second_socket.send_json({"type": "take_control"})
        assert second.until("lease")["role"] == "controller"
        lost = first.until("lease")
        assert lost["role"] == "observer" and lost["reason"] == "taken_over"
        first.command(after)
        assert first.until("command_result")["body"]["code"] == "not_controller"

        # A resend of an applied command returns its first result and runs nothing (T14).
        second.command(opening, action_id=sent["action_id"])
        again = second.until("command_result", action_id=sent["action_id"])
        assert again == accepted and fake.applied == 1

        # A command whose tab drops without acting on the reply is applied once, however often
        # it is resent. The tab closes only after the server has answered: closing mid-command
        # makes Starlette's test client cancel the handler and, rarely, fail its own teardown
        # (uvicorn never cancels a WebSocket handler on disconnect).
        lost_action = str(uuid.uuid4())
        second.command(after, action_id=lost_action)
        second.until("command_result", action_id=lost_action)
        assert fake.applied == 2
    with ada.socket(game_id) as third_socket:
        third = Tab(third_socket, seen)
        third_socket.send_json(ada.hello(control=True, since=after["revision"]))
        assert third.until("lease")["role"] == "controller"
        latest = third.snapshot(3)
        third.command(after, action_id=lost_action)
        resent = third.until("command_result", action_id=lost_action)
        assert resent["status"] == 200 and fake.applied == 2
        third.command(latest)
        assert third.until("command_result")["status"] == 200 and fake.applied == 3
        third_socket.send_json({"type": "ping"})
        assert third.until("pong")
    text = "\n".join(seen)
    assert fake.token not in text and SERVICE_TOKEN not in text


def test_a_refusal_to_a_client_already_gone_raises_nothing() -> None:
    """v0.9.7: a tab that closes before its hello has gone when the socket refuses it. Sending
    the refusal then raised, and every such close logged a server error with its traceback."""

    class Gone:
        sent: list[str] = []

        async def send_json(self, message: dict[str, str]) -> None:
            self.sent.append(message["code"])
            raise WebSocketDisconnect(1006)

        async def close(self, code: int, reason: str) -> None:
            raise RuntimeError('Cannot call "send" once a close message has been sent.')

    gone = Gone()
    asyncio.run(games.refuse(gone, games.CLOSE_BAD_MESSAGE, "hello_required"))  # type: ignore[arg-type]
    assert gone.sent == ["hello_required"]


def test_the_websocket_refuses_strangers(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    with ada.socket(game_id, origin="https://evil.example") as socket:
        assert closes_with(socket, games.CLOSE_FORBIDDEN) == "origin_refused"
    with client.websocket_connect(f"/api/v1/games/{game_id}/events") as socket:
        assert closes_with(socket, games.CLOSE_UNAUTHENTICATED) == "authentication_required"
    with ada.socket(game_id) as socket:
        socket.send_json({"type": "hello", "csrf_token": "wrong"})
        assert closes_with(socket, games.CLOSE_FORBIDDEN) == "csrf_failed"
    # A token with characters outside ASCII is a wrong token too, not a server error (v0.8.6, I5).
    with ada.socket(game_id) as socket:
        socket.send_json({"type": "hello", "csrf_token": "jeton-\u00e9t\u00e9-\u2603"})
        assert closes_with(socket, games.CLOSE_FORBIDDEN) == "csrf_failed"
    with ada.socket(game_id) as socket:
        socket.send_json({"type": "command"})
        assert closes_with(socket, games.CLOSE_BAD_MESSAGE) == "hello_required"
    with ada.socket(game_id) as socket:
        socket.send_json(ada.hello(inspect=True))
        assert closes_with(socket, games.CLOSE_FORBIDDEN) == "forbidden"
    with ada.socket(str(uuid.uuid4())) as socket:
        assert closes_with(socket, games.CLOSE_NOT_FOUND) == "not_found"

    # Signing out everywhere ends the connection at its next command, and says so first.
    with ada.socket(game_id) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        opening = tab.snapshot(1)
        assert ada.post("/api/v1/auth/logout-all").status_code == 204
        tab.command(opening)
        assert ended_with(tab, games.CLOSE_UNAUTHENTICATED) == "authentication_required"
    assert engine.game(game_id).applied == 0


def test_results_are_recorded_and_restarts_interrupt(
    database: str, engine: FakeEngine, client: TestClient
) -> None:
    ada = Account(client, "ada")
    first = ada.post("/api/v1/practice-games", {"format": "commander"}).json()
    assert len(first["seats"]) == 4
    with ada.socket(first["id"]) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        opening = tab.snapshot(1)
        socket.send_json(
            {
                "type": "command",
                "command": {
                    "v": 1,
                    "game_id": opening["game_id"],
                    "action_id": str(uuid.uuid4()),
                    "expected_revision": opening["revision"],
                    "type": "concede",
                    "payload": {},
                },
            }
        )
        assert tab.until("command_result")["status"] == 200
        assert tab.snapshot(2)["result"]["kind"] == "completed"
    finished = until_status(ada, first["id"], "finished")["game"]
    assert finished["result"] == {
        "kind": "completed",
        "winner_seat": 1,
        # The fake engine names no winning team, as engines before v0.5.0 did.
        "winner_seats": [1],
        "draw": False,
        "turns": 2,
        "conceded_seats": [0],
        # King's Table's (v0.8.7) alone.
        "winner_team": None,
    }
    assert finished["finished_at"] is not None

    second = ada.post("/api/v1/practice-games", {}).json()
    closed_now = ada.post(f"/api/v1/games/{second['id']}/close")
    assert closed_now.status_code == 200
    assert until_status(ada, second["id"], "finished")["game"]["result"]["kind"] == "closed"

    third = ada.post("/api/v1/practice-games", {}).json()
    # A new API process cannot play the game: its seat token died with the old one.
    with connect(build(database, engine)) as restarted:
        assert third["id"] in engine.closed
        with Session(restarted.app.state.database) as db:  # type: ignore[attr-defined]
            assert db.get(Game, uuid.UUID(third["id"])).status == "interrupted"  # type: ignore[union-attr]


def test_sysop_inspects_observes_and_plays_any_card(
    client: TestClient, app: FastAPI, engine: FakeEngine, tmp_path: Path
) -> None:
    # SysOp's deck lists name cards in the game (v0.4.5): the test catalog's.
    import_bulk(app.state.database, tmp_path / "catalog", bulk(), engine_list())
    ada, root = Account(client, "ada"), Account(client, "sysop", kind="sysop")
    listed = ada.post("/api/v1/practice-games", {"deck_list": "4 Lightning Bolt"})
    assert listed.status_code == 403
    assert ada.get("/api/v1/engine/cards", q="bolt").status_code == 403
    # The engine knows Lightning Helix too; the test catalog does not, so it is not offered.
    assert root.get("/api/v1/engine/cards", q="bolt").json()["names"] == ["Lightning Bolt"]
    assert root.get("/api/v1/practice-games/options").json()["deck_lists"] is True

    unknown = root.post(
        "/api/v1/practice-games",
        {"deck_list": "20 Mountain\n4 Unknown Card\n1 Unknown Other"},
    )
    assert unknown.status_code == 422, unknown.text
    assert unknown.json()["names"] == ["Unknown Card", "Unknown Other"]
    # A card out of the game is refused as one no card is, a token too. Since v0.6.2 a card the
    # engine lacks is in it, as a stand-in, and the list describes it to the engine.
    unplayable = root.post(
        "/api/v1/practice-games",
        {"deck_list": "20 Mountain\n1 Temple of Khonshu\n1 Goblin"},
    )
    assert (unplayable.status_code, unplayable.json()["code"]) == (422, "cards_not_playable")
    assert unplayable.json()["names"] == ["Goblin"]
    deck = (
        "Commander\n1 Kenrith, the Returned King\n\nDeck\n4x Lightning Bolt (M10) 146\n"
        "36 Mountain\n"
    )
    created = root.post(
        "/api/v1/practice-games",
        {
            "format": "commander",
            "deck_list": deck,
            # A double-faced card by its front face, as the engine names it.
            "bots": [
                {"deck_list": "Commander: Karlach, Fury of Avernus\n1 Delver of Secrets\n40 Plains"}
            ],
        },
    )
    assert created.status_code == 201, created.text
    own = created.json()
    assert own["seats"][0]["deck"] == "custom" and own["seats"][1]["deck"] == "custom"
    assert engine.created[-1]["seats"][0]["deck_list"] == {
        "cards": [{"name": "Lightning Bolt", "count": 4}, {"name": "Mountain", "count": 36}],
        "commanders": ["Kenrith, the Returned King"],
    }
    # SysOp has no per-account limit.
    second = root.post("/api/v1/practice-games", {})
    assert second.status_code == 201
    assert "game.deck_lists_used" in audit_actions(app)

    theirs = ada.post("/api/v1/practice-games", {}).json()["id"]
    every = root.get("/api/v1/games", scope="all").json()
    assert {game["id"] for game in every} == {own["id"], second.json()["id"], theirs}
    assert ada.get("/api/v1/games", scope="all").status_code == 403
    observed = root.get(f"/api/v1/games/{theirs}")
    assert observed.status_code == 200
    assert observed.json()["game"]["your_seat"] is None
    assert observed.json()["game"]["seats"][1]["deck"] is not None, "SysOp sees every deck"
    inspected = root.get(f"/api/v1/games/{theirs}/inspection")
    assert inspected.status_code == 200
    assert inspected.json()["players"][1]["hand"] == [{"name": "Forest"}]
    actions = audit_actions(app)
    assert "game.observed" in actions and "game.inspection_opened" in actions

    with root.socket(theirs) as socket:
        tab = Tab(socket, [])
        socket.send_json(root.hello(control=True, inspect=True))
        welcome = tab.until("welcome")
        assert welcome["seat"] is None
        assert tab.until("error")["code"] == "not_owner"
        assert tab.until("inspection")["inspection"]["players"][0]["hand"]
    assert root.post(f"/api/v1/games/{theirs}/close").status_code == 200
    assert "game.closed" in audit_actions(app)


def test_only_inspecting_connections_receive_the_inspection(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    """SysOp's inspection (every hand and library) reaches only the connections that asked for it:
    never the seat owner's, nor SysOp's own tab that did not ask."""
    ada, root = Account(client, "ada"), Account(client, "sysop", kind="sysop")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    seen: list[str] = []
    with (
        ada.socket(game_id) as own_socket,
        root.socket(game_id) as plain_socket,
        root.socket(game_id) as inspecting_socket,
    ):
        own, plain = Tab(own_socket, seen), Tab(plain_socket, seen)
        inspecting = Tab(inspecting_socket, [])
        own_socket.send_json(ada.hello(control=True))
        opening = own.snapshot(1)
        plain_socket.send_json(root.hello())
        plain.snapshot(1)
        inspecting_socket.send_json(root.hello(inspect=True))
        assert inspecting.until("inspection")["inspection"]["players"][1]["hand"]
        # Each new revision brings another.
        own.command(opening)
        own.until("command_result")
        while inspecting.until("inspection")["inspection"]["version"] < 2:
            pass
        # Anything sent to the other tabs by now is queued ahead of their pong.
        assert "inspection" not in drained(own)
        assert "inspection" not in drained(plain)
    assert '"Forest"' not in "\n".join(seen)


def test_the_scripted_client_counts_inspections_only_where_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CI's game through the API (scripts/api_practice_game.py) treats an inspection reaching a tab
    that did not ask to inspect as a problem."""
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location(
        "api_practice_game", Path("scripts/api_practice_game.py")
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    view = {
        "view": {"opponents": [{"seat": 1, "hand_count": 1, "library_count": 0}]},
        "players": [{"seat": 1, "hand": [{"name": "Forest"}], "library": []}],
    }
    run = script.Run(argparse.Namespace(schemas=None))
    run.seen({"type": "inspection", "inspection": view}, True)
    assert run.inspections == 1 and run.inspection_problems == []
    run.seen({"type": "inspection", "inspection": view}, False)
    assert run.inspections == 1
    assert run.inspection_problems == ["an inspection view reached a tab that did not ask for one"]


def test_limits_and_configuration(database: str) -> None:
    engine = FakeEngine(cap=8)
    with connect(build(database, engine, games_max=1)) as client:
        ada, bea = Account(client, "ada"), Account(client, "bea")
        assert ada.post("/api/v1/practice-games", {}).status_code == 201
        busy = bea.post("/api/v1/practice-games", {})
        assert busy.status_code == 429 and busy.headers["retry-after"] == "30"
    with connect(build(database, None)) as client:
        cara = Account(client, "cara")
        off = cara.post("/api/v1/practice-games", {})
        assert off.status_code == 503 and off.json()["code"] == "games_unavailable"
    with pytest.raises(ValueError, match="32 characters"):
        Settings(engine_service_token="short")


def test_a_game_takes_forty_turns_for_each_player_unless_told(
    client: TestClient, engine: FakeEngine
) -> None:
    """The owner's default (v0.9.7): 40 turns for each player, counted as the engine counts a
    game's turns, so a duel stops after 80, a table of three after 120 and of four after 160.
    Two-Headed Giant's teams take their turns together: its 80 turns are 40 for each player."""
    ada = Account(client, "ada")
    options = ada.get("/api/v1/practice-games/options").json()
    assert options["max_turn_cap"] == 400
    assert {found["id"]: found["turn_caps"] for found in options["formats"]} == {
        "legacy": {"1": 80},
        "commander": {"1": 80, "2": 120, "3": 160},
        "two_headed_giant": {"3": 80},
        "kings_table": {"5": 240},
    }
    for body, turns in (
        ({}, 80),
        ({"format": "commander"}, 160),
        ({"format": "commander", "bots": [{}, {}]}, 120),
        ({"format": "commander", "bots": [{}]}, 80),
        ({"format": "two_headed_giant"}, 80),
        # A limit the player names is kept, up to the new maximum (200 before).
        ({"format": "commander", "turn_cap": 33}, 33),
        ({"turn_cap": 400}, 400),
    ):
        created = ada.post("/api/v1/practice-games", body)
        assert created.status_code == 201, created.text
        # The engine is told the number, the game keeps it, and so does its request (a rematch
        # replays it).
        assert engine.created[-1]["turn_cap"] == turns, body
        assert created.json()["turn_cap"] == turns, body
        with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
            game = db.get(Game, uuid.UUID(created.json()["id"]))
            assert game is not None and game.turn_cap == turns
            assert game.settings is not None and game.settings["turn_cap"] == turns
        assert ada.post(f"/api/v1/games/{created.json()['id']}/close").status_code == 200
    for refused in (0, 401):
        assert ada.post("/api/v1/practice-games", {"turn_cap": refused}).status_code == 422


def test_fixture_decks_are_the_engines() -> None:
    files = {path.stem for path in Path("engine/decks").glob("*.txt")}
    assert {deck for decks in games.FIXTURE_DECKS.values() for deck in decks} == files


def test_deck_list_text() -> None:
    deck = parse_deck_list(
        "# a comment\n4 Lightning Bolt\n2x lightning bolt\nMountain\n"
        "1 Fire // Ice (MH2) 290 *F*\n\nSideboard\n3 Pyroblast\n",
        "legacy",
    )
    assert deck == {
        "cards": [
            {"name": "Lightning Bolt", "count": 6},
            {"name": "Mountain", "count": 1},
            {"name": "Fire // Ice", "count": 1},
        ]
    }
    commander = parse_deck_list("Commander: Krenko, Mob Boss\n99 Mountain", "commander")
    assert commander["commanders"] == ["Krenko, Mob Boss"]
    for text, game_format in (
        ("", "legacy"),
        ("# nothing", "legacy"),
        ("251 Mountain", "legacy"),
        ("200 Mountain\n60 mountain", "legacy"),
        ("Commander: Krenko, Mob Boss\n20 Mountain", "legacy"),
        ("60 Mountain", "commander"),
        ("Commander\n2 Krenko, Mob Boss\n10 Mountain", "commander"),
        ("\n".join(f"1 Card {n}" for n in range(251)), "legacy"),
    ):
        with pytest.raises(ApiError) as refused:
            parse_deck_list(text, game_format)
        assert refused.value.code == "invalid_deck_list", text


def test_seats_record_their_owner(client: TestClient, app: FastAPI, engine: FakeEngine) -> None:
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {"format": "commander", "bots": [{}]})
    assert game_id.status_code == 201
    with Session(app.state.database) as db:
        seats = list(db.scalars(select(GameSeat).order_by(GameSeat.seat)))
    assert [(seat.player, seat.user_id) for seat in seats] == [("human", ada.id), ("bot", None)]
    assert seats[0].deck == "commander-mono-white-soldiers"


def test_connections_are_limited_and_share_one_view(
    client: TestClient, app: FastAPI, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each connection costs a copy of every snapshot, so a player's are limited and SysOp's are
    not. New connections and resyncs reuse the view the engine built for the revision."""
    ada, root = Account(client, "ada"), Account(client, "sysop", kind="sysop")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    with ExitStack() as stack:
        tabs = []
        for index in range(games.CONNECTIONS_PER_ACCOUNT):
            socket = stack.enter_context(ada.socket(game_id))
            tab = Tab(socket, [])
            socket.send_json(ada.hello(control=index == 0))
            tab.snapshot(1)
            socket.send_json({"type": "resync", "since": -1})
            drained(tab)
            tabs.append(tab)
        with ada.socket(game_id) as extra:
            extra.send_json(ada.hello())
            assert closes_with(extra, games.CLOSE_TOO_MANY) == "too_many_connections"
        for _ in range(games.CONNECTIONS_PER_ACCOUNT + 1):
            socket = stack.enter_context(root.socket(game_id))
            socket.send_json(root.hello())
            Tab(socket, []).snapshot(1)
        assert engine.pages == 1, "one view from the engine for every connection and resync"

        # The connections already open follow the game; the next revision is one more view.
        opening = engine.game(game_id).snapshot(None)
        tabs[0].command(opening)
        assert tabs[0].until("command_result")["status"] == 200
        for tab in tabs:
            tab.snapshot(2)
        with root.socket(game_id) as late:
            late.send_json(root.hello())
            assert Tab(late, []).snapshot(2)["log"][-1]["text"] == "Answer 1"
        assert engine.pages == 2

    # Closed connections free their places.
    with ada.socket(game_id) as again:
        again.send_json(ada.hello())
        Tab(again, []).until("welcome")

    # The game as a whole has a limit too; SysOp is still let in.
    monkeypatch.setattr(games, "CONNECTIONS_PER_GAME", 2)
    with ExitStack() as stack:
        for _ in range(2):
            socket = stack.enter_context(ada.socket(game_id))
            socket.send_json(ada.hello())
            Tab(socket, []).until("welcome")
        with ada.socket(game_id) as extra:
            extra.send_json(ada.hello())
            assert closes_with(extra, games.CLOSE_TOO_MANY) == "too_many_connections"
        with root.socket(game_id) as sysop:
            sysop.send_json(root.hello())
            Tab(sysop, []).until("welcome")


def test_a_role_change_mid_game_asks_for_a_session_refresh(
    client: TestClient, app: FastAPI, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A role change during a game is no sign-out: the socket sends session_refresh before it
    closes with 4401, so the page renews the session and reconnects (docs/game-screen.md). The
    same holds once the page's own HTTP request has rotated the cookie the socket opened with."""
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    fake = engine.game(game_id)

    # At the next command, which goes no further.
    with ada.socket(game_id) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        opening = tab.snapshot(1)
        grant_role(app, ada)
        tab.command(opening)
        assert ended_with(tab, games.CLOSE_UNAUTHENTICATED) == "session_refresh"
    assert fake.applied == 0
    renew(ada)

    # At the session check, with no command.
    monkeypatch.setattr(games, "SESSION_CHECK_SECONDS", 0.1)
    with ada.socket(game_id) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        tab.snapshot(1)
        grant_role(app, ada)
        assert ended_with(tab, games.CLOSE_UNAUTHENTICATED) == "session_refresh"
    renew(ada)
    monkeypatch.setattr(games, "SESSION_CHECK_SECONDS", 60.0)

    # The cookie was rotated by an HTTP request long enough ago that the old token signs nothing
    # in any more: the browser holds the new one.
    with ada.socket(game_id) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        opening = tab.snapshot(1)
        grant_role(app, ada)
        old = renew(ada)
        past_grace(app, old)
        tab.command(opening)
        assert ended_with(tab, games.CLOSE_UNAUTHENTICATED) == "session_refresh"

    # The socket went out with the old cookie just after an HTTP request rotated it (the page
    # read the game while connecting), so it stood for the new session during the grace.
    grant_role(app, ada)
    old = renew(ada)
    new, ada.token = ada.token, old
    with ada.socket(game_id) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        opening = tab.snapshot(1)
        past_grace(app, old)
        tab.command(opening)
        assert ended_with(tab, games.CLOSE_UNAUTHENTICATED) == "session_refresh"
    ada.token = new
    assert ada.get("/api/v1/me").status_code == 200, "the browser's cookie still stands"
    assert fake.applied == 0
    # Once the new session ends as well, nothing is left to refresh.
    assert games.rotated(app.state.database, old)
    assert ada.post("/api/v1/auth/logout-all").status_code == 204
    assert not games.rotated(app.state.database, old)


def test_closing_a_game_answers_with_its_end(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    """The reply to a close, and the list read right after it, show the game finished; even when
    the engine still had to stop the game thread ("closing")."""
    ada = Account(client, "ada")
    for delay in (0.0, 0.3):
        engine.close_delay = delay
        created = ada.post("/api/v1/practice-games", {})
        assert created.status_code == 201, created.text
        game_id = created.json()["id"]
        closed_now = ada.post(f"/api/v1/games/{game_id}/close")
        assert closed_now.status_code == 200
        assert closed_now.json()["status"] == "finished"
        assert closed_now.json()["result"]["kind"] == "closed"
        listed = {game["id"]: game["status"] for game in ada.get("/api/v1/games").json()}
        assert listed[game_id] == "finished"
    assert ada.post("/api/v1/practice-games", {}).status_code == 201


def test_an_end_the_database_missed_is_recorded_later(
    client: TestClient, app: FastAPI, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A game's end is written again until the database takes it. Otherwise the game would stay
    active, holding its owner's only game, and Close could not clear it."""
    monkeypatch.setattr(games, "RETRY_SECONDS", 0.05)
    record_end = games.record_end
    failures = [OperationalError("UPDATE games", {}, Exception("the database is restarting"))]

    def flaky(*args: Any) -> None:
        if failures:
            raise failures.pop()
        record_end(*args)

    monkeypatch.setattr(games, "record_end", flaky)
    metrics.COUNTERS.reset()
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    closed_now = ada.post(f"/api/v1/games/{game_id}/close").json()
    assert not failures
    assert closed_now["status"] == "finished" and closed_now["result"]["kind"] == "closed"
    assert ada.post("/api/v1/practice-games", {}).status_code == 201
    # v0.9.13: the wait is counted, and the end it came to.
    assert metrics.COUNTERS.read("settlement.retried") == 1
    assert metrics.COUNTERS.read("settlement.recorded", status="finished") == 1
    assert metrics.COUNTERS.read("settlement.failed") == 0


def test_a_create_that_gets_no_answer_is_closed_by_its_id() -> None:
    """v0.8.3: the API names the game it asks for. When the engine does not answer, the API closes
    that id, so a game the engine made anyway (or makes later) is not left running unfollowed."""
    calls: list[tuple[str, str, Any]] = []

    class Unanswering:
        async def request(self, method: str, path: str, *, body: Any = None, **_: Any) -> Any:
            calls.append((method, path, body))
            if path == "/games":
                raise games.EngineUnavailable("timed out")
            return 404, {"code": "not_found"}

    engine: Any = Unanswering()
    with pytest.raises(games.EngineUnavailable):
        asyncio.run(games.create_in_engine(engine, {"format": "commander"}))
    create, close = calls
    game_id = create[2]["game_id"]
    assert str(uuid.UUID(game_id)) == game_id and create[2]["format"] == "commander"
    assert close == ("POST", f"/games/{game_id}/close", {})


def test_an_end_that_cannot_be_written_interrupts_the_game(
    client: TestClient, app: FastAPI, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """v0.8.3: an end whose writing fails for a reason waiting cannot cure (here a bug in a hook)
    is logged and the game recorded interrupted, so it stops holding its owner's only game."""
    record_end = games.record_end
    refused: list[str] = []

    def broken(database: Any, game_id: Any, status: str, *args: Any) -> None:
        if status == "finished":
            refused.append(status)
            raise RuntimeError("a hook failed")
        record_end(database, game_id, status, *args)

    monkeypatch.setattr(games, "record_end", broken)
    metrics.COUNTERS.reset()
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    closed_now = ada.post(f"/api/v1/games/{game_id}/close").json()
    assert refused == ["finished"]
    assert closed_now["status"] == "interrupted"
    assert ada.post("/api/v1/practice-games", {}).status_code == 201
    # v0.9.13: the failure is counted for the operator, and the game says why it paid nothing.
    assert metrics.COUNTERS.read("settlement.failed", outcome="recorded_interrupted") == 1
    assert metrics.COUNTERS.read("settlement.recorded") == 0
    with Session(app.state.database) as db:
        kept = db.get_one(Game, uuid.UUID(game_id)).eligibility
    assert kept is not None and kept["withheld"]["tokens"] == "settlement_failed"  # type: ignore[index]


def test_closing_a_game_nothing_follows_interrupts_it(
    database: str, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A game left active that no task follows (an earlier process ran it, and the restart's
    check has not reached the database yet) cannot be played. Close ends it, so it no longer holds
    its owner's limit, and stops it in the engine, where it would hold a slot until it idled out:
    the restart's check, once it runs, no longer sees it."""
    with connect(build(database, engine)) as first:
        ada = Account(first, "ada")
        orphan = ada.post("/api/v1/practice-games", {}).json()["id"]
    # The check fails at startup and does not come round again during the test.
    monkeypatch.setattr(games, "RETRY_SECONDS", 60.0)
    active_games = games.active_games
    failures = [OperationalError("SELECT games", {}, Exception("the database is starting"))]

    def flaky(database: Engine, before: datetime | None = None) -> list[uuid.UUID]:
        if failures:
            raise failures.pop()
        return active_games(database, before)

    monkeypatch.setattr(games, "active_games", flaky)
    with connect(build(database, engine)) as restarted:
        ada.http = restarted
        assert not failures
        assert ada.post("/api/v1/practice-games", {}).json()["code"] == "game_limit"
        assert orphan not in engine.closed
        closed_now = ada.post(f"/api/v1/games/{orphan}/close")
        assert closed_now.status_code == 200 and closed_now.json()["status"] == "interrupted"
        assert orphan in engine.closed
        assert ada.post("/api/v1/practice-games", {}).status_code == 201


def test_a_restart_before_the_database_is_up_interrupts_later(
    database: str, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the database cannot be reached at startup, the check for games an earlier process
    left active retries in the background. It spares games started in the meantime."""
    monkeypatch.setattr(games, "RETRY_SECONDS", 0.5)
    with connect(build(database, engine)) as first:
        orphan = Account(first, "ada").post("/api/v1/practice-games", {}).json()["id"]
    active_games = games.active_games
    calls: list[datetime | None] = []

    def flaky(database: Engine, before: datetime | None = None) -> list[uuid.UUID]:
        calls.append(before)
        if len(calls) == 1:
            raise OperationalError("SELECT games", {}, Exception("the database is starting"))
        return active_games(database, before)

    monkeypatch.setattr(games, "active_games", flaky)
    with connect(build(database, engine)) as restarted:
        mine = Account(restarted, "bea").post("/api/v1/practice-games", {}).json()["id"]
        for _ in range(200):
            if orphan in engine.closed:
                break
            time.sleep(0.02)
        assert orphan in engine.closed and mine not in engine.closed
        with Session(restarted.app.state.database) as db:  # type: ignore[attr-defined]
            assert db.get(Game, uuid.UUID(orphan)).status == "interrupted"  # type: ignore[union-attr]
            assert db.get(Game, uuid.UUID(mine)).status == "active"  # type: ignore[union-attr]


def test_a_full_engine_tells_the_player_why_in_its_own_words(database: str) -> None:
    """Since v0.9.10 the engine refuses a game whose process would not fit its memory, and says so;
    the player reads the engine's words, and is asked to wait a minute."""
    engine = FakeEngine(cap=0)
    engine.busy = {"code": "games_busy", "message": games.ENGINE_FULL}
    with connect(build(database, engine)) as client:
        reply = Account(client, "ada").post("/api/v1/practice-games", {})
        assert reply.status_code == 429
        assert reply.json()["code"] == "games_busy"
        assert reply.json()["message"] == "The tables are full; try again in a minute."
        assert reply.headers["retry-after"] == "60"
        # An engine that gives no words is answered as before.
        engine.busy = {"code": "games_busy"}
        reply = Account(client, "bea").post("/api/v1/practice-games", {})
        assert reply.json()["message"] == "The engine is running every game it can."
        assert reply.headers["retry-after"] == "30"


def test_games_starting_at_once_keep_the_global_limit(database: str) -> None:
    """Players on several accounts start games at the same moment against CD_GAMES_MAX=1, and the
    engine takes a while to create each: only one starts."""
    engine = FakeEngine(cap=8)
    engine.create_delay = 0.3
    with connect(build(database, engine, games_max=1)) as client:
        hub: games.GameHub = client.app.state.games  # type: ignore[attr-defined]
        players = {handle: Account(client, handle) for handle in ("ada", "bea", "cara")}
        barrier = threading.Barrier(len(players))
        replies: list[httpx.Response] = []

        def start(player: Account) -> None:
            barrier.wait()
            replies.append(player.post("/api/v1/practice-games", {}))

        threads = [threading.Thread(target=start, args=(player,)) for player in players.values()]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert sorted(reply.status_code for reply in replies) == [201, 429, 429]
        for reply in replies:
            if reply.status_code == 429:
                assert reply.json()["code"] == "games_busy"
                assert reply.headers["retry-after"] == "30"
        assert len(engine.created) == 1
        assert hub.running() == 1 and hub.starting == 0

        # A creation that fails gives its slot back.
        won = next(reply for reply in replies if reply.status_code == 201).json()
        winner = players.pop(won["seats"][0]["handle"])
        assert winner.post(f"/api/v1/games/{won['id']}/close").json()["status"] == "finished"
        other = next(iter(players.values()))
        engine.cap = 0
        refused = other.post("/api/v1/practice-games", {})
        assert refused.status_code == 429 and hub.starting == 0
        engine.cap = 8
        assert other.post("/api/v1/practice-games", {}).status_code == 201
        assert hub.starting == 0


def test_priority_settings_reach_the_engine_without_a_prompt(
    engine: FakeEngine, client: TestClient
) -> None:
    ada = Account(client, "ada")
    game = ada.post("/api/v1/practice-games", {}).json()
    with ada.socket(game["id"]) as socket:
        tab = Tab(socket, [])
        socket.send_json(ada.hello(control=True))
        opening = tab.snapshot(1)

        def send(payload: dict[str, Any], **extra: Any) -> dict[str, Any]:
            action = str(uuid.uuid4())
            command = {
                "v": 1,
                "game_id": opening["game_id"],
                "action_id": action,
                "expected_revision": opening["revision"],
                "type": "set_priority",
                "payload": payload,
                **extra,
            }
            socket.send_json({"type": "command", "command": command})
            return tab.until("command_result", action_id=action)

        done = send({"full_control": True, "your_turn": ["upkeep", "main1"]})
        assert done["status"] == 200
        assert done["body"]["priority"]["full_control"] is True
        assert send({})["body"]["code"] == "invalid_command"
        assert send({"your_turn": ["cleanup"]})["body"]["code"] == "invalid_command"
        assert send({"cancel_passes": True}, prompt_id=str(uuid.uuid4()))["status"] == 400
    sent = [c for c in engine.game(game["id"]).actions.values()]
    assert len(sent) == 1


def test_a_typed_name_goes_to_the_engine_as_text() -> None:
    """Naming a card (choose_name) answers with text; it never rides along with an option."""
    base = {
        "v": 1,
        "game_id": str(uuid.uuid4()),
        "action_id": str(uuid.uuid4()),
        "expected_revision": 3,
        "prompt_id": str(uuid.uuid4()),
        "type": "submit_choice",
    }
    named = games.GameCommand.model_validate(base | {"payload": {"text": "Black Lotus"}})
    assert named.engine_body()["payload"] == {"text": "Black Lotus"}
    for payload in [{"text": ""}, {"text": "x" * 201}, {"text": "Island", "option_id": "1"}]:
        with pytest.raises(ValidationError):
            games.GameCommand.model_validate(base | {"payload": payload})
    with pytest.raises(ValidationError):
        games.GameCommand.model_validate(base | {"type": "concede", "payload": {"text": "Island"}})


def test_a_batch_of_attackers_goes_to_the_engine_whole() -> None:
    """Several attackers or blockers with one command (v0.9.12): the API bounds the batch's shape
    and sends it on as it came; the engine checks it against the open prompt."""
    base = {
        "v": 1,
        "game_id": str(uuid.uuid4()),
        "action_id": str(uuid.uuid4()),
        "expected_revision": 3,
        "prompt_id": str(uuid.uuid4()),
        "type": "submit_choice",
    }
    sent = games.GameCommand.model_validate(
        base | {"payload": {"batch": {"objects": ["a1", "b2"], "then": {"seat": 2}}}}
    )
    assert sent.engine_body()["payload"] == {
        "batch": {"objects": ["a1", "b2"], "declare": True, "then": {"seat": 2}}
    }
    withdrawn = games.GameCommand.model_validate(
        base | {"payload": {"batch": {"objects": ["a1"], "declare": False}}}
    )
    assert withdrawn.engine_body()["payload"] == {"batch": {"objects": ["a1"], "declare": False}}
    blocked = games.GameCommand.model_validate(
        base | {"payload": {"batch": {"objects": ["a1"], "then": {"object_id": "w9"}}}}
    )
    assert blocked.engine_body()["payload"]["batch"]["then"] == {"object_id": "w9"}  # type: ignore[index]
    for batch in [
        {"objects": []},
        {"objects": ["a1", "a1"]},
        {"objects": [f"o{number}" for number in range(251)]},
        {"objects": ["a1"], "confirm": True},
        {"objects": ["a1"], "then": {}},
        {"objects": ["a1"], "then": {"seat": 6}},
        {"objects": ["a1"], "then": {"seat": 1, "object_id": "w9"}},
        {"objects": ["a1"], "declare": False, "then": {"seat": 1}},
        {"objects": [""]},
    ]:
        with pytest.raises(ValidationError):
            games.GameCommand.model_validate(base | {"payload": {"batch": batch}})
    # Never beside another answer, and never with a concession.
    for payload in [
        {"batch": {"objects": ["a1"]}, "option_id": "1"},
        {"batch": {"objects": ["a1"]}, "text": "Island"},
    ]:
        with pytest.raises(ValidationError):
            games.GameCommand.model_validate(base | {"payload": payload})
    with pytest.raises(ValidationError):
        games.GameCommand.model_validate(
            base | {"type": "concede", "payload": {"batch": {"objects": ["a1"]}}}
        )


def test_an_answer_for_the_rest_of_a_group_goes_to_the_engine_as_it_came() -> None:
    """One answer for the rest of the like questions (v1.0.0): the API bounds the repeat's shape
    and sends it on; the engine checks it against the open prompt and what waits."""
    base = {
        "v": 1,
        "game_id": str(uuid.uuid4()),
        "action_id": str(uuid.uuid4()),
        "expected_revision": 3,
        "prompt_id": str(uuid.uuid4()),
        "type": "submit_choice",
    }
    sent = games.GameCommand.model_validate(base | {"payload": {"repeat": {"option_id": "3"}}})
    assert sent.engine_body()["payload"] == {"repeat": {"option_id": "3"}}
    for repeat in [
        {},
        {"option_id": ""},
        {"option_id": "1" * 17},
        {"option_id": 3},
        {"option_id": "3", "for": "all"},
        "3",
    ]:
        with pytest.raises(ValidationError):
            games.GameCommand.model_validate(base | {"payload": {"repeat": repeat}})
    # Never beside another answer, never without a prompt, and never with a concession.
    for payload in [
        {"repeat": {"option_id": "3"}, "option_id": "3"},
        {"repeat": {"option_id": "3"}, "batch": {"objects": ["a1"]}},
    ]:
        with pytest.raises(ValidationError):
            games.GameCommand.model_validate(base | {"payload": payload})
    with pytest.raises(ValidationError):
        games.GameCommand.model_validate(
            {key: value for key, value in base.items() if key != "prompt_id"}
            | {"payload": {"repeat": {"option_id": "3"}}}
        )
    with pytest.raises(ValidationError):
        games.GameCommand.model_validate(
            base | {"type": "concede", "payload": {"repeat": {"option_id": "3"}}}
        )


def test_a_new_tab_gets_the_whole_log_while_the_game_moves_on(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    """A tab that connects while the game moves on gets a whole page of the log first. Snapshots
    the follow task publishes while that page is fetched carry only their new lines: they wait
    for the page, which covers them, rather than reach the tab before it."""
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    with ada.socket(game_id) as first, ada.socket(game_id) as second:
        playing = Tab(first, [])
        first.send_json(ada.hello(control=True))
        playing.command(playing.snapshot(1))
        moved = playing.snapshot(2)
        # The page of revision 2 was never asked for, so the new tab's page is fetched: the
        # engine answers it only after the next revision, which the follow task publishes first.
        engine.page_at = 3
        late = Tab(second, [])
        second.send_json(ada.hello())
        late.until("welcome")
        playing.command(moved)
        assert playing.until("command_result")["status"] == 200
        opening = late.snapshot(1)
        assert opening["revision"] == 3 and opening["log_from"] == 0
        assert [line["text"] for line in opening["log"]] == [
            "The game begins.",
            "Answer 1",
            "Answer 2",
        ]
        assert "snapshot" not in drained(late)


def test_a_signed_out_tab_cannot_take_control_or_resync(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    """Taking control and asking to resync check the session as a command does, so a tab whose
    session ended cannot hold the seat's lease until the minute's check."""
    ada = Account(client, "ada")
    game_id = ada.post("/api/v1/practice-games", {}).json()["id"]
    hub: games.GameHub = app.state.games
    with ada.socket(game_id) as first, ada.socket(game_id) as second:
        taking, syncing = Tab(first, []), Tab(second, [])
        for socket, tab in ((first, taking), (second, syncing)):
            socket.send_json(ada.hello())
            tab.snapshot(1)
        assert ada.post("/api/v1/auth/logout-all").status_code == 204
        first.send_json({"type": "take_control"})
        assert ended_with(taking, games.CLOSE_UNAUTHENTICATED) == "authentication_required"
        assert hub.games[uuid.UUID(game_id)].seats[0].controller is None
        second.send_json({"type": "resync", "since": -1})
        assert ended_with(syncing, games.CLOSE_UNAUTHENTICATED) == "authentication_required"


def test_a_create_answer_the_api_cannot_follow_is_closed(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    """An engine answer without a human seat's token, or without the seats' decks, would leave
    a game running that nothing follows, or one recorded active that nobody can play. The API
    checks the answer before it records anything: the game is closed in the engine, nothing is
    recorded, the slot is given back and the player may start again."""
    ada = Account(client, "ada")
    hub: games.GameHub = app.state.games

    def tokenless(answer: dict[str, Any]) -> None:
        answer["seats"][0].pop("seat_token")

    def deckless(answer: dict[str, Any]) -> None:
        answer["settings"]["seats"][1].pop("deck")

    for mangle in (tokenless, deckless):
        engine.mangle = mangle
        refused = ada.post("/api/v1/practice-games", {})
        assert (refused.status_code, refused.json()["code"]) == (503, "engine_unavailable")
        made = list(engine.games)[-1]
        assert made in engine.closed
        assert hub.starting == 0 and hub.running() == 0
    with Session(app.state.database) as db:
        assert db.scalars(select(Game)).all() == []
    engine.mangle = None
    assert ada.post("/api/v1/practice-games", {}).status_code == 201
    assert not hub.locks


def test_a_game_that_cannot_be_recorded_is_closed_and_interrupted(
    client: TestClient, app: FastAPI, engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Recording a created game may fail for any reason, not only the database's (here a bug),
    and registering it may fail after the record's commit. Either way the game is closed in the
    engine and, if it was recorded, recorded interrupted, so it holds no slot and no player's
    limit; the request fails with its own error (the test client raises it)."""
    ada = Account(client, "ada")
    hub: games.GameHub = app.state.games

    def broken(*args: Any) -> games.Game:
        raise KeyError("seats")

    with monkeypatch.context() as patched:
        patched.setattr(games, "record_game", broken)
        with pytest.raises(KeyError, match="seats"):
            ada.post("/api/v1/practice-games", {})
    assert list(engine.games)[-1] in engine.closed
    assert hub.starting == 0 and hub.running() == 0

    def unregistrable(game: games.LiveGame) -> None:
        raise RuntimeError("registering failed")

    with monkeypatch.context() as patched:
        patched.setattr(hub, "register", unregistrable)
        with pytest.raises(RuntimeError, match="registering failed"):
            ada.post("/api/v1/practice-games", {})
    made = list(engine.games)[-1]
    assert made in engine.closed
    with Session(app.state.database) as db:
        assert db.get(Game, uuid.UUID(made)).status == "interrupted"  # type: ignore[union-attr]
    assert hub.starting == 0 and hub.running() == 0
    assert ada.post("/api/v1/practice-games", {}).status_code == 201


def test_a_close_that_fails_does_not_hide_the_failure() -> None:
    """Giving up a created game closes it in the engine; a close the engine does not answer is
    logged, and the error that made the API give the game up is the one raised."""

    class Silent:
        async def request(self, method: str, path: str, **_: Any) -> Any:
            raise games.EngineUnavailable("no answer")

    hub: Any = argparse.Namespace(
        games={},
        database=None,
        settings=argparse.Namespace(content_dir=None),
        require_engine=lambda: Silent(),
    )

    async def failing() -> None:
        async with games.followed_or_closed(hub, {"game_id": str(uuid.uuid4())}):
            raise KeyError("seat_token")

    with pytest.raises(KeyError, match="seat_token"):
        asyncio.run(failing())


def test_locks_are_kept_only_while_held_or_awaited() -> None:
    """The hub's locks by account, table, game and match id: one is dropped once no task holds
    or waits for it, and asking whether one is held keeps nothing."""
    locks = games.KeyedLocks()
    key, other = uuid.uuid4(), uuid.uuid4()
    order: list[str] = []

    async def holding(name: str, wait: float) -> None:
        async with locks[key]:
            order.append(name)
            await asyncio.sleep(wait)

    async def run() -> None:
        assert not locks.locked(other) and not locks
        first = asyncio.create_task(holding("first", 0.05))
        await asyncio.sleep(0)
        second = asyncio.create_task(holding("second", 0))
        await asyncio.sleep(0.01)
        assert locks.locked(key) and len(locks) == 1 and order == ["first"]
        await asyncio.gather(first, second)
        assert order == ["first", "second"] and not locks

        async def cancelled() -> None:
            async with locks[key]:
                await asyncio.sleep(10)

        task = asyncio.create_task(cancelled())
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not locks

    asyncio.run(run())


def test_a_second_api_process_on_postgresql_does_not_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The games live in one process's memory, so on PostgreSQL a process takes an advisory lock
    on running them before it marks earlier games interrupted. A second process on the same
    database (another worker) fails to start and leaves the first one's games alone; once the
    first stops, the lock is free again."""
    url = os.environ.get("CD_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("PostgreSQL URL not supplied")
    from sqlalchemy import create_engine, make_url, text

    from api.models import Base

    schema = f"test_{uuid.uuid4().hex}"
    admin = create_engine(url, connect_args={"connect_timeout": 3})
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = (
        make_url(url)
        .update_query_dict({"options": f"-csearch_path={schema}"})
        .render_as_string(hide_password=False)
    )
    settings = Settings(database_url=scoped)
    database = create_engine(scoped, connect_args={"connect_timeout": 3})
    try:
        Base.metadata.create_all(database)
        checked: list[games.GameHub] = []
        active_games = games.active_games

        def checking(hub: games.GameHub) -> None:
            # Since v0.9.9 the startup check asks the engine for the games left running, which it
            # finds with active_games (it marked them interrupted before).
            monkeypatch.setattr(
                games,
                "active_games",
                lambda *args: checked.append(hub) or active_games(*args),
            )

        async def run() -> None:
            first = games.GameHub(settings, database, None)
            second = games.GameHub(settings, database, None)
            checking(first)
            await first.start()
            checking(second)
            with pytest.raises(RuntimeError, match="second API process"):
                await second.start()
            assert checked == [first]
            assert first.holder is not None and second.holder is None
            await first.stop()
            assert first.holder is None
            again = games.GameHub(settings, database, None)
            checking(again)
            await again.start()
            assert again.holder is not None and checked == [first, again]
            await again.stop()

        asyncio.run(run())
    finally:
        database.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_only_sysop_and_administrators_switch_bots_in_their_own_game_against_bots(
    client: TestClient, app: FastAPI, engine: FakeEngine
) -> None:
    """Passive bots (v0.8.6): SysOp's own running practice game against bots alone, and since
    v0.8.7 an administrator's; the server refuses anyone else, and both anywhere else. Each
    switch is audited, and the game remembers that its bots were passive."""
    ada, root = Account(client, "ada"), Account(client, "sysop", kind="sysop")
    theirs = ada.post("/api/v1/practice-games", {}).json()["id"]
    refused = ada.put(f"/api/v1/games/{theirs}/bots", {"passive": True})
    assert (refused.status_code, refused.json()["code"]) == (403, "forbidden")
    assert ada.get(f"/api/v1/games/{theirs}").json()["game"]["passive_bots"] is None
    # SysOp observing a player's game may not switch its bots.
    elsewhere = root.put(f"/api/v1/games/{theirs}/bots", {"passive": True})
    assert (elsewhere.status_code, elsewhere.json()["code"]) == (409, "passive_bots_unavailable")
    assert root.get(f"/api/v1/games/{theirs}").json()["game"]["passive_bots"] is None
    assert theirs not in engine.passive

    own = root.post("/api/v1/practice-games", {}).json()["id"]
    assert root.get(f"/api/v1/games/{own}").json()["game"]["passive_bots"] is False
    switched = root.put(f"/api/v1/games/{own}/bots", {"passive": True})
    assert switched.status_code == 200, switched.text
    assert switched.json()["passive_bots"] is True
    assert engine.passive[own] is True
    assert engine.game(own).log[-1] == "Bots set to passive."
    back = root.put(f"/api/v1/games/{own}/bots", {"passive": False})
    assert back.json()["passive_bots"] is False
    assert engine.game(own).log[-1] == "Bots set to normal."
    with Session(app.state.database) as db:
        game = db.get_one(Game, uuid.UUID(own))
        assert (game.bots_passive, game.passive_bots_used) == (False, True)
    actions = audit_actions(app)
    assert "game.bots_passive" in actions and "game.bots_normal" in actions
    assert root.put(f"/api/v1/games/{own}/bots", {"passive": "yes"}).status_code == 422
    # A game that has ended has no bots to switch.
    assert root.post(f"/api/v1/games/{own}/close").status_code == 200
    ended = root.put(f"/api/v1/games/{own}/bots", {"passive": True})
    assert (ended.status_code, ended.json()["code"]) == (409, "passive_bots_unavailable")

    # An administrator (v0.8.7): their own game against bots; a player's is not even theirs to see.
    eve = Account(client, "eve")
    with Session(app.state.database) as db:
        db.add(RoleGrant(user_id=eve.id, role="administrator", granted_at=utcnow()))
        db.commit()
    assert eve.put(f"/api/v1/games/{theirs}/bots", {"passive": True}).status_code == 404
    assert theirs not in engine.passive
    eves = eve.post("/api/v1/practice-games", {}).json()["id"]
    assert eve.get(f"/api/v1/games/{eves}").json()["game"]["passive_bots"] is False
    theirs_now = eve.put(f"/api/v1/games/{eves}/bots", {"passive": True})
    assert theirs_now.status_code == 200, theirs_now.text
    assert theirs_now.json()["passive_bots"] is True
    assert engine.passive[eves] is True
    with Session(app.state.database) as db:
        assert db.get_one(Game, uuid.UUID(eves)).passive_bots_used is True
