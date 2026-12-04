import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.responses import Response

from api import (
    achievements,
    activity,
    admin,
    auctions,
    auth,
    campaign,
    card_images,
    cards,
    chat,
    coaching,
    cosmetics,
    custom_cards,
    decks,
    economy,
    engine_cards,
    events,
    games,
    how_to_play,
    loans,
    lobby,
    matches,
    metrics,
    operations,
    progression,
    quests,
    queues,
    rematches,
    replays,
    reports,
    rollout,
    sandbox,
    saves,
    shop,
    sleeves,
    social,
    spectators,
    starter_tables,
    stats,
    table_fit,
    table_profiles,
    tables,
    testing,
    tutorial,
    warden_openings,
    workshop,
)
from api.config import Settings
from api.database import build_engine, migration_head
from api.google import CachingTransport, GoogleVerifier
from api.identity import SAFE_METHODS, ApiError, Db, add_rotated_cookie
from api.schemas import (
    AuthConfig,
    Bootstrap,
    Capability,
    EngineStatus,
    Error,
    Format,
    Health,
    Readiness,
)
from api.signups import draining, signups_open
from api.version import APP_VERSION


def is_sysop_path(path: str) -> bool:
    return path == "/api/v1/sysop" or path.startswith("/api/v1/sysop/")


CAPABILITIES = [
    Capability(
        id="catalog",
        name="Card catalog",
        available=True,
        milestone="M1",
        reason="Scryfall's cards, imported daily: every card the game engine can play.",
    ),
    Capability(
        id="decks",
        name="Deck builder",
        available=True,
        milestone="M1",
        reason="Commander and Legacy decks, validated by the server and playable at the practice "
        "table since v0.2.0.",
    ),
    Capability(
        id="gameplay",
        name="Practice play",
        available=True,
        milestone="M0–M3",
        reason="Practice games against bots are playable in the browser since v0.1.0, and human "
        "tables, with a lobby and invite links, since v0.4.0. A game survives a restart of the "
        "servers since v0.9.9; an upgrade still ends the games running.",
    ),
    Capability(
        id="alliance",
        name="Planeswalker Alliance",
        available=True,
        milestone="M4",
        reason="Wins raise your level, which opens Planeswalkers to ally with; an alliance brings "
        "its Planeswalker's cards into your library (v0.3.1).",
    ),
    Capability(
        id="shop",
        name="Leng's card shop",
        available=True,
        milestone="M4",
        reason="Tokens from wins buy booster packs from Revised to the current set, with real "
        "pull ratios; their cards join your library for good (v0.4.0).",
    ),
    Capability(
        id="offline",
        name="Offline practice",
        milestone="M5",
        reason="Browser-local rules and AI execution have not been demonstrated.",
    ),
]


def authentication(config: Settings) -> Capability:
    configured = bool(config.google_client_id)
    return Capability(
        id="authentication",
        name="Google sign-in",
        available=configured,
        milestone="M1",
        reason="Google sign-in is available."
        if configured
        else "Google sign-in needs a Web OAuth client ID in CD_GOOGLE_CLIENT_ID.",
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    expected_revision = migration_head()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.database = build_engine(config.database_url)
        # Friends' messages reach open tabs from the routes' threads through this loop (v0.4.4).
        app.state.chat = chat.ChatHub(asyncio.get_running_loop())
        # The live lobby (v0.9.4): a commit that changes the tables tells every open tab.
        notices = lobby.LobbyNotices(asyncio.get_running_loop(), app.state.chat.send_all)
        stop_lobby = lobby.subscribe(app.state.database, notices.changed)
        token = config.engine_service_token.get_secret_value()
        with httpx.Client(timeout=5.0) as google:
            if config.google_client_id:
                app.state.google_verifier = GoogleVerifier(
                    config.google_client_id, CachingTransport(google)
                )
            async with (
                httpx.AsyncClient(timeout=2.0, trust_env=False) as client,
                httpx.AsyncClient(
                    timeout=10.0,
                    trust_env=False,
                    # Every human seat holds a long poll (games.LONG_POLL_MS), up to four a game, so
                    # httpx's default of 100 connections would leave commands waiting behind them.
                    limits=httpx.Limits(
                        max_connections=None, max_keepalive_connections=4 * config.games_max + 16
                    ),
                    transport=getattr(app.state, "engine_transport", None),
                ) as engine_client,
                httpx.AsyncClient(
                    timeout=10.0,
                    trust_env=False,
                    follow_redirects=False,
                    transport=getattr(app.state, "scryfall_transport", None),
                ) as scryfall,
            ):
                app.state.http = client
                app.state.scryfall = scryfall
                app.state.card_images = card_images.CardImageCache(
                    config, app.state.database, scryfall
                )
                engine = (
                    games.EngineClient(str(config.engine_url), token, engine_client)
                    if token
                    else None
                )
                app.state.games = games.GameHub(config, app.state.database, engine)
                # Which custom cards the running engine has loaded (v0.4.0).
                app.state.engine_cards = engine_cards.EngineCards(engine)
                await app.state.games.start()
                # Matches between games keep their sideboarding's clock (v0.5.0).
                app.state.games.spawn(matches.resume(app.state.games))
                # The public queues' matching (v0.5.0), on a tick among the games' tasks.
                app.state.queues = queues.QueueHub(app)
                app.state.queues.start()
                try:
                    yield
                finally:
                    stop_lobby()
                    await app.state.games.stop()
        app.state.database.dispose()

    app = FastAPI(
        title="Commander Duels",
        version=APP_VERSION,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs",
        redoc_url=None,
        responses={503: {"model": Error}},
        # No redirect to a path with or without its trailing slash (v0.8.6): an address answers
        # as itself or as missing, so /api/v1/sysop/entrance/ looks like any unknown path.
        redirect_slashes=False,
    )
    app.state.settings = config
    allowed_origins = config.allowed_origins

    @app.middleware("http")
    async def same_origin(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Browsers send Origin with every state-changing fetch. Another site's requests stop here,
        # before any cookie is looked at (CSRF defence in depth; sessions also need a token).
        if request.method not in SAFE_METHODS and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if (origin and origin not in allowed_origins) or request.headers.get(
                "sec-fetch-site"
            ) == "cross-site":
                metrics.count("access.refused", code="origin_refused")
                return error_response(
                    request, 403, "origin_refused", "Requests from other sites are refused."
                )
        return await call_next(request)

    @app.middleware("http")
    async def correlation(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = str(uuid4())
        response = await call_next(request)
        # Here, not in the route: FastAPI drops a dependency's cookies from error responses and
        # from routes that return their own Response, which would sign the player out.
        add_rotated_cookie(request, response)
        response.headers["X-Request-ID"] = request.state.request_id
        # Only a route that sets its own caching (card images) keeps it.
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def error_response(
        request: Request, status: int, code: str, message: str, names: list[str] | None = None
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content=Error(
                code=code, message=message, request_id=request.state.request_id, names=names
            ).model_dump(exclude_none=True),
        )

    @app.exception_handler(ApiError)
    async def api_error(request: Request, exc: ApiError) -> JSONResponse:
        if exc.status in (401, 403):
            # Refused for who asked (api/metrics.py): counted by its code, never by its account.
            metrics.count("access.refused", code=exc.code)
        response = error_response(request, exc.status, exc.code, exc.message, exc.names)
        response.headers.update(exc.headers or {})
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        # SysOp's routes answer a wrong method as a missing path (v0.8.6): off SysOp's networks
        # a 405 would show that they exist (docs/identity.md).
        if exc.status_code == 405 and is_sysop_path(request.url.path):
            return error_response(request, 404, "http_404", "Not Found")
        return error_response(request, exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(
            request, 422, "invalid_request", "Request does not match the API contract."
        )

    # A bug's 500. Starlette answers it outside every middleware and then re-raises it for the
    # server's log, so this response gets correlation's work here: the request ID, the headers and
    # a cookie rotated before the failure, without which the player would be signed out.
    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        if not hasattr(request.state, "request_id"):
            request.state.request_id = str(uuid4())
        response = error_response(
            request, 500, "internal_error", "Something went wrong on the server."
        )
        add_rotated_cookie(request, response)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/api/v1/health", response_model=Health)
    def health() -> Health:
        return Health()

    @app.get("/api/v1/ready", response_model=Readiness, responses={503: {"model": Readiness}})
    def ready(request: Request, response: Response) -> Readiness:
        state = "unavailable"
        try:
            with request.app.state.database.connect() as connection:
                connection.execute(text("SELECT 1"))
                state = "migration_required"
                revision = connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar()
                if revision == expected_revision:
                    return Readiness(status="ready", database="ready")
        except SQLAlchemyError:
            pass
        response.status_code = 503
        return Readiness(status="not_ready", database=state)  # type: ignore[arg-type]

    @app.get("/api/v1/bootstrap", response_model=Bootstrap)
    def bootstrap(db: Db) -> Bootstrap:
        return Bootstrap(
            capabilities=[authentication(config), *CAPABILITIES],
            auth=AuthConfig(
                google_client_id=config.google_client_id or None,
                signups_open=signups_open(db, config),
                draining=draining(db),
            ),
        )

    @app.get("/api/v1/formats", response_model=list[Format])
    def formats() -> list[Format]:
        # Practice games against the bots play these (games.FIXTURE_DECKS).
        return [
            Format(
                id="commander",
                name="Commander",
                seats=[2, 3, 4],
                default_seats=4,
                description="Build around your commander. A shared table, a singular strategy.",
                available=True,
            ),
            Format(
                id="legacy",
                name="Legacy",
                seats=[2],
                default_seats=2,
                description="Two players. Deep card history. Your next decisive play.",
                available=True,
            ),
            # On a patched XMage: at the practice table since v0.5.0, and since v0.5.1 at human
            # tables and in the public queue (alone or with a friend). Early until v0.6.1, which
            # gave teams their priority and choices (805.5-805.7) and one combined attack and
            # block (805.10b, 805.10d); 17 rare cards still play wrong (the card audit).
            Format(
                id="two_headed_giant",
                name="Two-Headed Giant",
                seats=[4],
                default_seats=4,
                description="Two teams of two. Plan together and share the victory.",
                available=True,
            ),
            # Since v0.8.7 (api/kings_table.py): at human tables and the practice table, not in
            # the public queues.
            Format(
                id="kings_table",
                name="King's Table",
                seats=[6],
                default_seats=6,
                description="Two teams of three: a King and two Generals each. Guard your King.",
                available=True,
            ),
        ]

    @app.get("/api/v1/engine/status", response_model=EngineStatus)
    async def engine_status(request: Request) -> EngineStatus:
        try:
            response = await request.app.state.http.get(
                f"{str(config.engine_url).rstrip('/')}/health"
            )
            response.raise_for_status()
            return EngineStatus.model_validate(response.json())
        except (httpx.HTTPError, ValueError):
            return EngineStatus(status="unavailable")

    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(rollout.routes)
    app.include_router(operations.router)
    app.include_router(activity.router)
    app.include_router(games.router)
    app.include_router(events.router)
    app.include_router(tables.router)
    app.include_router(table_profiles.router)
    app.include_router(table_fit.router)
    app.include_router(matches.router)
    app.include_router(queues.router)
    app.include_router(rematches.router)
    app.include_router(campaign.router)
    app.include_router(card_images.router)
    # How to play's example cards, for anyone (v0.8.6).
    app.include_router(how_to_play.router)
    app.include_router(cards.router)
    # Before the decks' own routes: /decks/shelves and /decks/organize are not deck ids.
    app.include_router(workshop.router)
    app.include_router(decks.router)
    app.include_router(progression.router)
    app.include_router(tutorial.router)
    app.include_router(custom_cards.router)
    app.include_router(economy.router)
    app.include_router(shop.router)
    app.include_router(starter_tables.router)
    # Save and resume (v1.0.0), behind its gate.
    app.include_router(saves.router)
    app.include_router(replays.router)
    app.include_router(loans.router)
    app.include_router(sandbox.router)
    app.include_router(spectators.router)
    app.include_router(coaching.router)
    app.include_router(auctions.router)
    app.include_router(reports.router)
    app.include_router(social.router)
    app.include_router(chat.router)
    # Statistics, daily quests and achievements (v0.5.0).
    app.include_router(stats.router)
    app.include_router(quests.router)
    app.include_router(warden_openings.router)
    app.include_router(achievements.router)
    app.include_router(testing.router)
    app.include_router(cosmetics.router)
    app.include_router(sleeves.router)
    # No route of an unfinished workflow is served without its gate (v0.9.13, api/rollout.py).
    if open_routes := rollout.unguarded(app):
        raise RuntimeError(f"Routes of unfinished workflows without their gate: {open_routes}")
    return app
