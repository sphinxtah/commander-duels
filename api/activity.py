"""The activity report (v1.0.5, the owner's request of 2026-12-03; docs/activity.md).

"I want a page in Administration that shows me historical signup data, game result data, etc. I
want the page to be a full report page with filters so I can investigate any user activity. I
also want to be able to track current user account counts, last signins, when they joined."

Administration's Activity tab, for who reads the audit log: SysOp and administrators
(`admin.audit.read`). Nothing here is new data: every number and every line is read from what the
site already keeps, and nothing is written but one audit line for an export.

- ``GET /api/v1/admin/activity/overview``: the accounts now, by status; who is online, signed
  in, and seen in the last day, week and month; who joined, and the games finished, in the same
  windows.
- ``GET /api/v1/admin/activity/trends``: sign-ups, sign-ins, games and the players who played
  them, a day, a week or a month at a time, in the reader's time zone.
- ``GET /api/v1/admin/activity/accounts``: every account with when it joined, its last sign-in,
  when it was last seen, its sign-ins, its games and its tokens; searched, filtered and sorted.
  ``/accounts/{id}`` is one account's whole summary.
- ``GET /api/v1/admin/activity/events``: one timeline of everything on record, newest first,
  for one account or for all of them: sign-ins (the audit trail's), game results
  (player_results), tokens (the ledger), the shop (packs bought and opened, starter decks bought
  at a table), the auction house (listings, bids, sales), and every other audited action that
  names an account, a staff member's on it or its own. Private chats are not here: reading one
  stays the Chats tab's own act, audited each time (api/chat.py).
- ``/accounts.csv`` and ``/events.csv``: the same answers as files, audited
  (``admin.activity_exported``).

SysOp is hidden from administrators here as it is everywhere (api/admin.py): its account is in no
list and no count, its games, tokens and sign-ins are in no timeline, and what it did to a
player's account is the site administrator's, with no address. SysOp sees its own.
"""

import base64
import binascii
import csv
import io
import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal, cast
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field
from sqlalchemy import ColumnElement, Select, and_, case, func, or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import InstrumentedAttribute, Session

from api.admin import actor_label
from api.auth import INPUT_ERRORS
from api.identity import (
    ROLE_PERMISSIONS,
    ApiError,
    Db,
    Principal,
    audit,
    not_found,
    require_permission,
    utcnow,
)
from api.models import (
    Auction,
    AuctionBid,
    AuditEvent,
    CardConcept,
    ExternalIdentity,
    Game,
    Pack,
    PackOpening,
    PlayerResult,
    RoleGrant,
    ShopProduct,
    StarterPurchase,
    TokenEntry,
    User,
    UserSession,
)
from api.schemas import AccountStatus, AuditActor, Contract, GrantableRole, StoredText
from api.social import OFFLINE_AFTER

router = APIRouter(prefix="/api/v1/admin/activity", responses=INPUT_ERRORS)
Reader = Annotated[Principal, Depends(require_permission("admin.audit.read"))]

# The site's own time zone, where its day turns (the quests' and the weekly sale's): Arizona.
SITE_ZONE = "America/Phoenix"
LOGIN = "auth.google_login"
# The most points a trend holds: over a year of days. A longer range is asked for in weeks or
# months.
MOST_POINTS = 400
MOST_EXPORTED = 20_000
# The mark at the start of a file that makes a spreadsheet read it as UTF-8.
BOM = chr(0xFEFF)
Bucket = Literal["day", "week", "month"]
Group = Literal["sign_ins", "games", "tokens", "shop", "auctions", "audit"]
GROUPS: tuple[Group, ...] = ("sign_ins", "games", "tokens", "shop", "auctions", "audit")
Detail = str | int | bool | None | list[str]

# The audit trail's sign-in actions, as the report names them.
SIGN_INS: dict[str, str] = {
    "auth.google_signup": "signed_up",
    "auth.google_login": "signed_in",
    "auth.sysop_login": "signed_in",
    "auth.logout": "signed_out",
    "auth.sysop_logout": "signed_out",
    "auth.logout_all": "signed_out_everywhere",
    "auth.session_revoked": "session_ended",
    "auth.google_login_refused": "sign_in_refused",
    "auth.google_login_failed": "sign_in_failed",
    "auth.sysop_login_failed": "sign_in_failed",
}
OUTCOMES: dict[str, str] = {
    "win": "game_won",
    "loss": "game_lost",
    "draw": "game_drawn",
    "no_result": "game_no_result",
}
OUTCOME_WORDS = {"win": "Won", "loss": "Lost", "draw": "Drew", "no_result": "No result in"}
FORMAT_NAMES = {
    "legacy": "Legacy",
    "commander": "Commander",
    "two_headed_giant": "Two-Headed Giant",
    "kings_table": "King's Table",
}
TOKEN_WORDS: dict[str, str] = {
    "bot_win": "Win against bots",
    "human_win": "Win against a player",
    "back_pay": "Back pay for earlier wins",
    "welcome": "Welcome grant",
    "grant": "Given or taken by staff",
    "pack": "Bought at Leng's Card Shop",
    "quest": "Quest reward",
    "achievement": "Achievement reward",
    "bid": "Auction bid held",
    "bid_return": "Auction bid returned",
    "sale": "Auction sale",
    "campaign": "Campaign reward",
}
AUCTION_ENDS = {
    "sold": "auction_sold",
    "expired": "auction_expired",
    "withdrawn": "auction_withdrawn",
    "cancelled": "auction_cancelled",
}
# The kinds of each group; the audit group's are the audit trail's own action names, which are
# told from these by their dot.
KINDS: dict[Group, tuple[str, ...]] = {
    "sign_ins": tuple(dict.fromkeys(SIGN_INS.values())),
    "games": tuple(OUTCOMES.values()),
    "tokens": tuple(f"tokens_{kind}" for kind in TOKEN_WORDS),
    "shop": ("pack_bought", "deck_bought", "pack_opened"),
    "auctions": ("auction_listed", *AUCTION_ENDS.values(), "auction_won", "auction_bid"),
    "audit": (),
}
AUDIT_WORDS: dict[str, str] = {
    "admin.user_banned": "Suspended the account",
    "admin.user_unbanned": "Lifted the account's suspension",
    "admin.user_status_changed": "Changed the account's status",
    "admin.user_reset": "Reset the account to a new one's state",
    "admin.user_deleted": "Deleted the account",
    "admin.role_granted": "Granted a role",
    "admin.role_revoked": "Removed a role",
    "admin.sessions_revoked": "Signed the account out everywhere",
    "admin.signups_changed": "Changed whether new players may join",
    "admin.drain_changed": "Changed drain mode",
    "admin.report_status_changed": "Changed a problem report's status",
    "admin.activity_exported": "Downloaded an activity report",
    "economy.tokens_granted": "Gave or took tokens",
    "economy.settings_changed": "Changed the token settings",
    "shop.packs_granted": "Gave packs",
    "shop.price_changed": "Changed a product's price",
    "shop.sale_changed": "Put a product on or off sale",
    "shop.rate_changed": "Changed the shop's rate",
    "shop.prices_recalculated": "Worked the shop's prices out again",
    "progress.wins_set": "Set the account's wins",
    "testing.results_granted": "Gave results for testing",
    "testing.cards_granted": "Gave cards for testing",
    "testing.campaign_set": "Set campaign progress for testing",
    "profile.updated": "Updated their profile",
    "alliance.joined": "Joined an alliance",
    "alliance.left": "Left an alliance",
    "library.starters_chosen": "Chose their starter decks",
    "chat.conversation_read": "Read a private conversation",
    "chat.table_read": "Read a table's chat",
    "games.events_inspected": "Inspected a game's events",
    "game.bots_passive": "Made a game's bots passive",
    "game.bots_normal": "Made a game's bots play again",
    "table.player_removed": "Removed a player from a table",
    "rollout.stage_changed": "Changed a feature's gate",
}


# What the routes answer.


class StatusCounts(Contract):
    total: int = Field(description="Every account that is not deleted.")
    active: int
    banned: int
    disabled: int
    pending: int
    denied: int
    deleted: int


class Windows(Contract):
    day: int = Field(description="In the last 24 hours.")
    week: int = Field(description="In the last 7 days.")
    month: int = Field(description="In the last 30 days.")


class ActivityOverview(Contract):
    now: datetime
    since: datetime | None = Field(description="When the first account was made.")
    accounts: StatusCounts
    administrators: int
    moderators: int
    online: int = Field(description="Accounts whose app checked in within the last 90 seconds.")
    signed_in: int = Field(description="Accounts holding a session that has not ended.")
    seen: Windows = Field(description="Accounts last seen in each window.")
    joined: Windows = Field(description="Accounts made in each window, deleted ones included.")
    games: Windows = Field(description="Games finished in each window.")
    never_played: int = Field(description="Active accounts with no finished game.")


class TrendPoint(Contract):
    start: date = Field(description="The first day of the day, week or month, in the zone.")
    signups: int
    sign_ins: int
    accounts_signed_in: int = Field(description="Different accounts that signed in.")
    games: int = Field(description="Games finished.")
    players: int = Field(description="Different accounts that finished a game.")


class ActivityTrends(Contract):
    bucket: Bucket
    time_zone: str
    start: date
    end: date
    points: list[TrendPoint]
    totals: TrendPoint = Field(
        description="The whole range: the accounts and players are counted once each."
    )


class AccountLine(Contract):
    id: UUID
    handle: str | None
    display_name: str
    email: str | None
    status: AccountStatus
    roles: list[GrantableRole]
    created_at: datetime = Field(description="When the account joined.")
    last_sign_in_at: datetime | None = Field(description="Its latest sign-in with Google.")
    last_seen_at: datetime | None = Field(description="Its latest request of any kind.")
    sign_ins: int
    games: int = Field(description="Games finished, whatever the outcome.")
    wins: int
    losses: int
    draws: int
    last_game_at: datetime | None
    tokens: int = Field(description="Its balance now.")
    banned_until: datetime | None


class AccountPage(Contract):
    total: int = Field(description="Accounts the filters match, of which this is one page.")
    offset: int
    items: list[AccountLine]


class AccountSummary(AccountLine):
    email_verified: bool
    ban_reason: str | None
    alliance: str | None
    first_sign_in_at: datetime | None
    live_sessions: int
    deleted_at: datetime | None
    reset_at: datetime | None
    no_results: int = Field(description="Games that ended with no result for this account.")
    games_by_format: dict[str, int]
    tokens_earned: int
    tokens_spent: int
    packs_bought: int
    packs_opened: int
    decks_bought: int = Field(description="Starter decks bought at a table.")
    auctions_listed: int
    auctions_sold: int
    auctions_won: int
    bids: int


class ActivityEvent(Contract):
    id: str = Field(description="Its source and its row there: unique within the report.")
    at: datetime
    group: Group
    kind: str = Field(description="What happened; an audited action is named as the trail does.")
    account: AuditActor | None = Field(description="Whose activity this is.")
    other: AuditActor | None = Field(
        description="The other account it names: the one a staff action was done to, an "
        "auction's buyer or seller."
    )
    summary: str
    tokens: int | None = Field(
        description="Tokens gained or spent, for a line of the token ledger; none otherwise."
    )
    source_address: str | None
    game_id: UUID | None
    details: dict[str, Detail]


class EventPage(Contract):
    items: list[ActivityEvent]
    next_cursor: str | None


# Time, in the reader's zone.


def zone_of(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise ApiError(422, "invalid_time_zone", "That is not a time zone's name.") from error


def starts(day: date, zone: ZoneInfo) -> datetime:
    """The moment a day starts in a zone, in UTC: SQLite keeps no zone, so every moment compared
    in the database is UTC's."""
    return datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)


def bucket_of(day: date, bucket: Bucket) -> date:
    """The first day of the day's week (a Sunday, as the site's weeks start) or month."""
    if bucket == "week":
        return day - timedelta(days=(day.weekday() + 1) % 7)
    if bucket == "month":
        return day.replace(day=1)
    return day


def next_bucket(start: date, bucket: Bucket) -> date:
    if bucket == "day":
        return start + timedelta(days=1)
    if bucket == "week":
        return start + timedelta(days=7)
    return (start.replace(day=28) + timedelta(days=4)).replace(day=1)


def between(
    column: InstrumentedAttribute[Any], lo: datetime | None, hi: datetime | None
) -> list[ColumnElement[bool]]:
    found: list[ColumnElement[bool]] = []
    if lo is not None:
        found.append(column >= lo)
    if hi is not None:
        found.append(column < hi)
    return found


def span(
    start: date | None, end: date | None, zone: ZoneInfo
) -> tuple[datetime | None, datetime | None]:
    """A range of whole days in a zone, the last day included, as two moments."""
    if start is not None and end is not None and end < start:
        raise ApiError(422, "invalid_range", "The range ends before it starts.")
    lo = starts(start, zone) if start else None
    hi = starts(end + timedelta(days=1), zone) if end else None
    return lo, hi


# Who is hidden, and how an account is named.


def hidden_of(db: Session, viewer: Principal) -> UUID | None:
    """SysOp's account, for everyone but SysOp: what the report leaves out for them."""
    if viewer.user.kind == "sysop":
        return None
    return db.scalar(select(User.id).where(User.kind == "sysop"))


def shown_account(db: Session, viewer: Principal, user_id: UUID) -> User:
    """An account the reader may look at: any player's, and SysOp's own for SysOp."""
    user = db.get(User, user_id)
    if user is None or (user.kind == "sysop" and viewer.user.kind != "sysop"):
        raise not_found()
    return user


def by_day(
    db: Session,
    moment: InstrumentedAttribute[Any],
    who: InstrumentedAttribute[Any] | None,
    where: list[ColumnElement[bool]],
    tz: str,
) -> Iterable[tuple[date, UUID | None, int]]:
    """Rows counted by the day of a zone they fall on, and by the account where one is asked
    for: (day, account, how many).

    PostgreSQL counts them itself, in the zone's own days, summer time included, and answers a
    row for each day (and account): a year of a busy site is a few thousand rows, not a million.
    SQLite keeps no zone and knows none, so there (the tests, a developer's own machine) each
    row is read and its day worked out here. The two are held to the same answers
    (tests/test_activity.py runs on both)."""
    if db.get_bind().dialect.name == "postgresql":
        day = func.date(func.timezone(tz, moment))
        columns: list[Any] = [day] if who is None else [day, who]
        # Grouped by the columns' places: the zone is a parameter, and PostgreSQL would not
        # take the same expression written twice with two parameters for one.
        places = [text(str(place)) for place in range(1, len(columns) + 1)]
        query = select(*columns, func.count()).where(*where).group_by(*places)
        try:
            for row in db.execute(query).all():
                yield (row[0], row[1] if who is not None else None, int(row[-1]))
            return
        except DBAPIError:
            # A zone Python knows and this PostgreSQL does not: counted here instead.
            db.rollback()
    zone = zone_of(tz)
    read: list[Any] = [moment] if who is None else [moment, who]
    for row in db.execute(select(*read).where(*where)).yield_per(5000):
        if row[0] is not None:
            yield (row[0].astimezone(zone).date(), row[1] if who is not None else None, 1)


# The overview.


def counted(db: Session, query: Select[Any]) -> int:
    return int(db.scalar(query) or 0)


def windows(db: Session, now: datetime, count: Callable[[datetime], Select[Any]]) -> Windows:
    return Windows(
        day=counted(db, count(now - timedelta(days=1))),
        week=counted(db, count(now - timedelta(days=7))),
        month=counted(db, count(now - timedelta(days=30))),
    )


@router.get("/overview", response_model=ActivityOverview)
def overview(principal: Reader, db: Db) -> ActivityOverview:
    """The accounts as they stand now, and the last day, week and month."""
    now = utcnow()
    players = User.kind == "player"
    by_status = {
        status: int(count)
        for status, count in db.execute(
            select(User.status, func.count()).where(players).group_by(User.status)
        )
    }
    by_role = {
        role: int(count)
        for role, count in db.execute(
            select(RoleGrant.role, func.count())
            .join(User, User.id == RoleGrant.user_id)
            .where(players, User.status == "active")
            .group_by(RoleGrant.role)
        )
    }
    live = and_(
        UserSession.revoked_at.is_(None),
        UserSession.idle_expires_at > now,
        UserSession.absolute_expires_at > now,
    )
    played = select(PlayerResult.user_id).where(PlayerResult.game_id.is_not(None))
    return ActivityOverview(
        now=now,
        since=db.scalar(select(func.min(User.created_at)).where(players)),
        accounts=StatusCounts(
            total=sum(count for status, count in by_status.items() if status != "deleted"),
            active=by_status.get("active", 0),
            banned=by_status.get("banned", 0),
            disabled=by_status.get("disabled", 0),
            pending=by_status.get("pending", 0),
            denied=by_status.get("denied", 0),
            deleted=by_status.get("deleted", 0),
        ),
        administrators=by_role.get("administrator", 0),
        moderators=by_role.get("moderator", 0),
        online=counted(
            db,
            select(func.count())
            .select_from(User)
            .where(players, User.status == "active", User.presence_at > now - OFFLINE_AFTER),
        ),
        signed_in=counted(
            db,
            select(func.count(func.distinct(UserSession.user_id)))
            .join(User, User.id == UserSession.user_id)
            .where(players, User.status == "active", live),
        ),
        seen=windows(
            db,
            now,
            lambda since: select(func.count())
            .select_from(User)
            .where(players, User.status != "deleted", User.last_seen_at >= since),
        ),
        joined=windows(
            db,
            now,
            lambda since: select(func.count())
            .select_from(User)
            .where(players, User.created_at >= since),
        ),
        games=windows(
            db,
            now,
            lambda since: select(func.count())
            .select_from(Game)
            .where(Game.status == "finished", Game.finished_at >= since),
        ),
        never_played=counted(
            db,
            select(func.count())
            .select_from(User)
            .where(players, User.status == "active", User.id.not_in(played)),
        ),
    )


# The trends.


@router.get("/trends", response_model=ActivityTrends, responses={422: INPUT_ERRORS[422]})
def trends(
    principal: Reader,
    db: Db,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    bucket: Bucket = "day",
    tz: Annotated[str, Query(max_length=64)] = SITE_ZONE,
) -> ActivityTrends:
    """Sign-ups, sign-ins, games and their players over a range of days (the last thirty by
    default), counted by the day, the week (from Sunday) or the month of the reader's zone."""
    zone = zone_of(tz)
    last = end or utcnow().astimezone(zone).date()
    first = start or last - timedelta(days=29)
    lo, hi = span(first, last, zone)
    edges = [bucket_of(first, bucket)]
    while (following := next_bucket(edges[-1], bucket)) <= last:
        edges.append(following)
        if len(edges) > MOST_POINTS:
            raise ApiError(
                422,
                "range_too_long",
                f"That is more than {MOST_POINTS} {bucket}s: ask for weeks or months, or for "
                "fewer days.",
            )
    counts: dict[str, dict[date, int]] = {
        name: defaultdict(int) for name in ("signups", "sign_ins", "games")
    }
    people: dict[str, dict[date, set[UUID]]] = {
        name: defaultdict(set) for name in ("accounts", "players")
    }
    sysop = db.scalar(select(User.id).where(User.kind == "sysop"))

    def tally(
        moment: InstrumentedAttribute[Any],
        who: InstrumentedAttribute[Any] | None,
        where: list[ColumnElement[bool]],
        count: str | None,
        accounts: str | None,
    ) -> None:
        for day, account, number in by_day(db, moment, who, [*where, *between(moment, lo, hi)], tz):
            start = bucket_of(day, bucket)
            if count is not None:
                counts[count][start] += number
            if accounts is not None and account is not None and account != sysop:
                people[accounts][start].add(account)

    tally(User.created_at, None, [User.kind == "player"], "signups", None)
    tally(
        AuditEvent.occurred_at,
        AuditEvent.actor_id,
        [AuditEvent.action == LOGIN],
        "sign_ins",
        "accounts",
    )
    tally(
        Game.finished_at,
        None,
        [Game.status == "finished", Game.finished_at.is_not(None)],
        "games",
        None,
    )
    tally(
        PlayerResult.finished_at,
        PlayerResult.user_id,
        [PlayerResult.game_id.is_not(None)],
        None,
        "players",
    )

    def point(day: date) -> TrendPoint:
        return TrendPoint(
            start=day,
            signups=counts["signups"][day],
            sign_ins=counts["sign_ins"][day],
            accounts_signed_in=len(people["accounts"][day]),
            games=counts["games"][day],
            players=len(people["players"][day]),
        )

    points = [point(day) for day in edges]
    return ActivityTrends(
        bucket=bucket,
        time_zone=tz,
        start=first,
        end=last,
        points=points,
        totals=TrendPoint(
            start=first,
            signups=sum(found.signups for found in points),
            sign_ins=sum(found.sign_ins for found in points),
            accounts_signed_in=len(set().union(*people["accounts"].values())),
            games=sum(found.games for found in points),
            players=len(set().union(*people["players"].values())),
        ),
    )


# The accounts.

Seen = Literal["any", "day", "week", "month", "older_month", "older_quarter", "never"]
Played = Literal["any", "yes", "no"]
RoleFilter = Literal["administrator", "moderator", "player"]
Sort = Literal[
    "joined", "last_seen", "last_sign_in", "sign_ins", "games", "wins", "tokens", "handle"
]


@dataclass(frozen=True)
class AccountFilters:
    q: str | None
    status: AccountStatus | None
    role: RoleFilter | None
    joined: tuple[datetime | None, datetime | None]
    seen: Seen
    played: Played
    sort: Sort
    descending: bool


def account_filters(
    q: Annotated[StoredText | None, Query(max_length=64)] = None,
    status: AccountStatus | None = None,
    role: RoleFilter | None = None,
    joined_from: date | None = None,
    joined_to: date | None = None,
    seen: Seen = "any",
    played: Played = "any",
    sort: Sort = "joined",
    order: Literal["asc", "desc"] = "desc",
    tz: Annotated[str, Query(max_length=64)] = SITE_ZONE,
) -> AccountFilters:
    return AccountFilters(
        q=q.strip() if q and q.strip() else None,
        status=status,
        role=role,
        joined=span(joined_from, joined_to, zone_of(tz)),
        seen=seen,
        played=played,
        sort=sort,
        descending=order == "desc",
    )


Filters = Annotated[AccountFilters, Depends(account_filters)]


def accounts_query(
    asked: AccountFilters, viewer: Principal, now: datetime, only: UUID | None = None
) -> Select[Any]:
    """Every account the filters match, each with what the report says of it, in the order
    asked for. Accounts with nothing to sort by come last, whichever way the order runs. With
    `only`, that one account's line whatever it is (SysOp's own is no player's)."""
    last_login = (
        select(
            ExternalIdentity.user_id.label("user_id"),
            func.max(ExternalIdentity.last_login_at).label("last_login"),
            func.min(ExternalIdentity.created_at).label("first_login"),
        )
        .group_by(ExternalIdentity.user_id)
        .subquery()
    )
    logins = (
        select(AuditEvent.actor_id.label("user_id"), func.count().label("sign_ins"))
        .where(AuditEvent.action == LOGIN)
        .group_by(AuditEvent.actor_id)
        .subquery()
    )

    def outcomes(outcome: str) -> ColumnElement[int]:
        return func.sum(case((PlayerResult.outcome == outcome, 1), else_=0))

    results = (
        select(
            PlayerResult.user_id.label("user_id"),
            func.count().label("games"),
            outcomes("win").label("wins"),
            outcomes("loss").label("losses"),
            outcomes("draw").label("draws"),
            func.max(PlayerResult.finished_at).label("last_game"),
        )
        .where(PlayerResult.game_id.is_not(None))
        .group_by(PlayerResult.user_id)
        .subquery()
    )
    balance = (
        select(TokenEntry.user_id.label("user_id"), func.sum(TokenEntry.amount).label("tokens"))
        .group_by(TokenEntry.user_id)
        .subquery()
    )
    games = func.coalesce(results.c.games, 0)
    where: list[ColumnElement[bool]] = (
        [User.id == only]
        if only is not None
        else [
            User.kind == "player",
            User.status == asked.status if asked.status else User.status != "deleted",
            *between(User.created_at, *asked.joined),
        ]
    )
    if asked.q:
        matches = [
            User.normalized_handle.contains(asked.q.casefold(), autoescape=True),
            User.display_name.icontains(asked.q, autoescape=True),
        ]
        if viewer.can("admin.users.manage"):
            matches.append(
                User.id.in_(
                    select(ExternalIdentity.user_id).where(
                        ExternalIdentity.email.icontains(asked.q, autoescape=True)
                    )
                )
            )
        where.append(or_(*matches))
    if asked.role == "player":
        where.append(User.id.not_in(select(RoleGrant.user_id)))
    elif asked.role:
        where.append(User.id.in_(select(RoleGrant.user_id).where(RoleGrant.role == asked.role)))
    recent = {"day": 1, "week": 7, "month": 30}
    if asked.seen in recent:
        where.append(User.last_seen_at >= now - timedelta(days=recent[asked.seen]))
    elif asked.seen == "never":
        where.append(User.last_seen_at.is_(None))
    elif asked.seen != "any":
        days = 30 if asked.seen == "older_month" else 90
        where.append(User.last_seen_at < now - timedelta(days=days))
    if asked.played != "any":
        where.append(games > 0 if asked.played == "yes" else games == 0)
    column: Any = {
        "joined": User.created_at,
        "last_seen": User.last_seen_at,
        "last_sign_in": last_login.c.last_login,
        "sign_ins": func.coalesce(logins.c.sign_ins, 0),
        "games": games,
        "wins": func.coalesce(results.c.wins, 0),
        "tokens": func.coalesce(balance.c.tokens, 0),
        "handle": User.normalized_handle,
    }[asked.sort]
    ordered = column.desc() if asked.descending else column.asc()
    return (
        select(
            User,
            last_login.c.last_login,
            last_login.c.first_login,
            func.coalesce(logins.c.sign_ins, 0),
            games,
            func.coalesce(results.c.wins, 0),
            func.coalesce(results.c.losses, 0),
            func.coalesce(results.c.draws, 0),
            results.c.last_game,
            func.coalesce(balance.c.tokens, 0),
        )
        .outerjoin(last_login, last_login.c.user_id == User.id)
        .outerjoin(logins, logins.c.user_id == User.id)
        .outerjoin(results, results.c.user_id == User.id)
        .outerjoin(balance, balance.c.user_id == User.id)
        .where(*where)
        .order_by(ordered.nulls_last(), User.id)
    )


def marked(moment: datetime | None) -> datetime | None:
    """A moment an aggregate gave, marked UTC where SQLite dropped the zone."""
    return moment.replace(tzinfo=UTC) if moment is not None and moment.tzinfo is None else moment


def account_lines(db: Session, viewer: Principal, rows: Iterable[Any]) -> list[AccountLine]:
    found = list(rows)
    ids = [row[0].id for row in found]
    roles: dict[UUID, list[str]] = defaultdict(list)
    for user_id, role in db.execute(
        select(RoleGrant.user_id, RoleGrant.role).where(RoleGrant.user_id.in_(ids))
    ):
        roles[user_id].append(role)
    emails: dict[UUID, str | None] = {}
    if viewer.can("admin.users.manage"):
        # The address of the latest sign-in, as the Accounts tab shows it.
        for user_id, email in db.execute(
            select(ExternalIdentity.user_id, ExternalIdentity.email)
            .where(ExternalIdentity.user_id.in_(ids))
            .order_by(ExternalIdentity.last_login_at.asc().nulls_first())
        ):
            emails[user_id] = email
    order = list(ROLE_PERMISSIONS)
    return [
        AccountLine(
            id=user.id,
            handle=user.handle,
            display_name=user.display_name,
            email=emails.get(user.id),
            status=cast(AccountStatus, user.status),
            roles=cast(list[GrantableRole], sorted(roles[user.id], key=order.index)),
            created_at=user.created_at,
            last_sign_in_at=marked(last_login),
            last_seen_at=user.last_seen_at,
            sign_ins=int(sign_ins),
            games=int(games),
            wins=int(wins),
            losses=int(losses),
            draws=int(draws),
            last_game_at=marked(last_game),
            tokens=int(tokens),
            banned_until=user.banned_until,
        )
        for user, last_login, _, sign_ins, games, wins, losses, draws, last_game, tokens in found
    ]


@router.get("/accounts", response_model=AccountPage, responses={422: INPUT_ERRORS[422]})
def accounts(
    principal: Reader,
    db: Db,
    asked: Filters,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> AccountPage:
    """The accounts, with when each joined, last signed in and was last seen, and its sign-ins,
    games and tokens. Deleted accounts only when asked for by their status."""
    query = accounts_query(asked, principal, utcnow())
    total = counted(db, select(func.count()).select_from(query.order_by(None).subquery()))
    rows = db.execute(query.limit(limit).offset(offset)).all()
    return AccountPage(total=total, offset=offset, items=account_lines(db, principal, rows))


@router.get("/accounts/{user_id}", response_model=AccountSummary)
def account(user_id: UUID, principal: Reader, db: Db) -> AccountSummary:
    """One account's whole summary: what its line says, and its sessions, tokens, purchases and
    auctions in numbers."""
    user = shown_account(db, principal, user_id)
    now = utcnow()
    # The line as the list gives it, by the same query.
    everything = AccountFilters(None, None, None, (None, None), "any", "any", "joined", True)
    row = db.execute(accounts_query(everything, principal, now, only=user.id)).first()
    if row is None:
        raise not_found()
    line = account_lines(db, principal, [row])[0]
    identity = db.execute(
        select(ExternalIdentity.email_verified)
        .where(ExternalIdentity.user_id == user.id)
        .order_by(ExternalIdentity.last_login_at.desc())
        .limit(1)
    ).first()
    formats = {
        name: int(count)
        for name, count in db.execute(
            select(PlayerResult.format, func.count())
            .where(PlayerResult.user_id == user.id, PlayerResult.game_id.is_not(None))
            .group_by(PlayerResult.format)
        )
    }

    def count(model: Any, *where: ColumnElement[bool]) -> int:
        return counted(db, select(func.count()).select_from(model).where(*where))

    def tokens(*where: ColumnElement[bool]) -> int:
        return counted(
            db,
            select(func.coalesce(func.sum(TokenEntry.amount), 0)).where(
                TokenEntry.user_id == user.id, *where
            ),
        )

    return AccountSummary(
        **line.model_dump(),
        email_verified=bool(identity and identity.email_verified) and line.email is not None,
        ban_reason=user.ban_reason,
        alliance=user.alliance,
        first_sign_in_at=marked(row[2]),
        live_sessions=count(
            UserSession,
            UserSession.user_id == user.id,
            UserSession.revoked_at.is_(None),
            UserSession.idle_expires_at > now,
            UserSession.absolute_expires_at > now,
        ),
        deleted_at=user.deleted_at,
        reset_at=user.reset_at,
        no_results=count(
            PlayerResult,
            PlayerResult.user_id == user.id,
            PlayerResult.game_id.is_not(None),
            PlayerResult.outcome == "no_result",
        ),
        games_by_format=formats,
        tokens_earned=tokens(TokenEntry.amount > 0),
        tokens_spent=-tokens(TokenEntry.amount < 0),
        packs_bought=count(
            Pack, Pack.user_id == user.id, Pack.source == "purchase", Pack.grant_id.is_(None)
        ),
        packs_opened=count(PackOpening, PackOpening.user_id == user.id),
        decks_bought=count(StarterPurchase, StarterPurchase.user_id == user.id),
        auctions_listed=count(Auction, Auction.seller_id == user.id),
        auctions_sold=count(Auction, Auction.seller_id == user.id, Auction.status == "sold"),
        auctions_won=count(Auction, Auction.buyer_id == user.id, Auction.status == "sold"),
        bids=count(AuctionBid, AuctionBid.bidder_id == user.id),
    )


# The timeline.


# A source's query, of whatever it selects, and what makes an event of one of its rows.
Rows = Any
Source = tuple[Rows, Callable[[Any], "Found"]]


@dataclass(frozen=True)
class Cursor:
    at: datetime
    id: UUID
    rank: int


@dataclass(frozen=True)
class Asked:
    """What a page of the timeline is asked for."""

    viewer: Principal
    user: UUID | None
    lo: datetime | None
    hi: datetime | None
    # The kinds wanted of each group; a group that is not here is left out, and one with no
    # kinds named gives all of its own.
    wanted: dict[Group, frozenset[str]]
    hidden: UUID | None
    cursor: Cursor | None
    limit: int


@dataclass(frozen=True)
class Found:
    at: datetime
    id: UUID
    rank: int
    event: ActivityEvent
    # The accounts the event names, filled in once the page is chosen.
    account: UUID | None = None
    other: UUID | None = None

    def key(self) -> tuple[datetime, int, int]:
        """Sorted from the greatest down: the latest moment, then the lowest rank, then the
        greatest id."""
        return (self.at, -self.rank, self.id.int)


def encode_cursor(found: Found) -> str:
    return base64.urlsafe_b64encode(
        f"{found.at.isoformat()}|{found.id}|{found.rank}".encode()
    ).decode()


def decode_cursor(cursor: str) -> Cursor:
    try:
        moment, row_id, rank = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return Cursor(datetime.fromisoformat(moment).astimezone(UTC), UUID(row_id), int(rank))
    except (ValueError, binascii.Error, UnicodeDecodeError) as error:
        raise ApiError(422, "invalid_cursor", "The page cursor is not valid.") from error


def window(
    asked: Asked, at: InstrumentedAttribute[Any], row: InstrumentedAttribute[Any], rank: int
) -> list[ColumnElement[bool]]:
    """A source's rows inside the range and after the cursor. The timeline runs newest first;
    what happened at one moment comes in the order of its sources (a sign-in, then what staff
    did, a game, its tokens, the shop, the auction house), and within a source by the row's id.
    The cursor holds all three, so two events of one row at one moment (an auction sold and
    bought) are never lost or repeated at a page's edge."""
    found = between(at, asked.lo, asked.hi)
    if asked.cursor is not None:
        mark = asked.cursor
        if rank > mark.rank:
            found.append(at <= mark.at)
        elif rank == mark.rank:
            found.append(or_(at < mark.at, and_(at == mark.at, row < mark.id)))
        else:
            found.append(at < mark.at)
    return found


def chosen(asked: Asked, group: Group, kinds: Iterable[str]) -> list[str] | None:
    """The kinds of a source that the page wants: all of them (None), some, or none (empty)."""
    if group not in asked.wanted:
        return []
    wanted = asked.wanted[group]
    if not wanted:
        return None
    return [kind for kind in kinds if kind in wanted]


def not_hidden(asked: Asked, column: InstrumentedAttribute[Any]) -> list[ColumnElement[bool]]:
    return [column != asked.hidden] if asked.hidden is not None else []


def audit_events(
    asked: Asked, group: Literal["sign_ins", "audit"], rank: int
) -> Select[Any] | None:
    query = select(AuditEvent).where(*window(asked, AuditEvent.occurred_at, AuditEvent.id, rank))
    if group == "sign_ins":
        kinds = chosen(asked, group, KINDS["sign_ins"])
        if kinds == []:
            return None
        actions = [action for action, kind in SIGN_INS.items() if kinds is None or kind in kinds]
        query = query.where(AuditEvent.action.in_(actions))
    else:
        if group not in asked.wanted:
            return None
        query = query.where(AuditEvent.action.not_in(list(SIGN_INS)))
        if asked.wanted[group]:
            query = query.where(AuditEvent.action.in_(sorted(asked.wanted[group])))
    if asked.viewer.user.kind != "sysop":
        # SysOp's own trail is SysOp's alone, as in the audit log.
        query = query.where(
            AuditEvent.action.not_like("auth.sysop%"), AuditEvent.action.not_like("account.sysop%")
        )
        if group == "sign_ins" and asked.hidden is not None:
            query = query.where(
                or_(AuditEvent.actor_id.is_(None), AuditEvent.actor_id != asked.hidden)
            )
    if asked.user is not None:
        query = query.where(
            or_(AuditEvent.actor_id == asked.user, AuditEvent.target_user_id == asked.user)
        )
    return query.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())


def flat(details: dict[str, object]) -> dict[str, Detail]:
    found: dict[str, Detail] = {}
    for key, value in details.items():
        if value is None or isinstance(value, (str, int, bool)):
            found[key] = value
        elif isinstance(value, list):
            found[key] = [str(item) for item in value]
        else:
            found[key] = str(value)
    return found


def sign_in_words(kind: str, details: dict[str, Detail]) -> str:
    if kind == "signed_up":
        return "Joined: the account's first sign-in with Google"
    if kind == "signed_in":
        return "Signed in"
    if kind == "signed_out":
        return "Signed out"
    if kind == "signed_out_everywhere":
        sessions = details.get("sessions")
        return (
            f"Signed out everywhere ({sessions} sessions)" if sessions else "Signed out everywhere"
        )
    if kind == "session_ended":
        return "Ended one of their own sessions"
    if kind == "sign_in_refused":
        return (
            f"Sign-in refused ({str(details.get('reason') or 'no reason kept').replace('_', ' ')})"
        )
    reason = details.get("reason") or details.get("step")
    return f"A sign-in failed ({str(reason).replace('_', ' ')})" if reason else "A sign-in failed"


def audited(event: AuditEvent, group: Literal["sign_ins", "audit"], rank: int) -> Found:
    details = flat(event.details or {})
    kind = SIGN_INS[event.action] if group == "sign_ins" else event.action
    words = (
        sign_in_words(kind, details)
        if group == "sign_ins"
        else AUDIT_WORDS.get(event.action, event.action)
    )
    # An event with nobody acting (a refused sign-in) is the account's it was refused to.
    whose = event.actor_id or event.target_user_id
    other = event.target_user_id if event.target_user_id != whose else None
    return Found(
        at=event.occurred_at,
        id=event.id,
        rank=rank,
        account=whose,
        other=other,
        event=ActivityEvent(
            id=f"audit:{event.id}",
            at=event.occurred_at,
            group=group,
            kind=kind,
            account=None,
            other=None,
            summary=words,
            tokens=None,
            source_address=event.source_address,
            game_id=None,
            details=details,
        ),
    )


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def game_words(result: PlayerResult) -> str:
    table = [plural(result.players, "player")]
    if result.bots:
        table.append(plural(result.bots, "bot"))
    parts = [
        f"{OUTCOME_WORDS.get(result.outcome, result.outcome)} a "
        f"{FORMAT_NAMES.get(result.format, result.format)} game",
        " and ".join(table),
    ]
    if result.turns is not None:
        parts.append(plural(result.turns, "turn"))
    minutes = round((result.finished_at - result.started_at).total_seconds() / 60)
    parts.append(f"{minutes} min")
    if result.mode:
        parts.append(result.mode)
    return " · ".join(parts)


def game_results(asked: Asked, rank: int) -> Source | None:
    kinds = chosen(asked, "games", KINDS["games"])
    if kinds == []:
        return None
    query = select(PlayerResult).where(
        PlayerResult.game_id.is_not(None),
        *window(asked, PlayerResult.finished_at, PlayerResult.id, rank),
        *not_hidden(asked, PlayerResult.user_id),
    )
    if kinds is not None:
        outcomes = [outcome for outcome, kind in OUTCOMES.items() if kind in kinds]
        query = query.where(PlayerResult.outcome.in_(outcomes))
    if asked.user is not None:
        query = query.where(PlayerResult.user_id == asked.user)

    def found(row: Any) -> Found:
        result: PlayerResult = row[0]
        return Found(
            at=result.finished_at,
            id=result.id,
            rank=rank,
            account=result.user_id,
            event=ActivityEvent(
                id=f"result:{result.id}",
                at=result.finished_at,
                group="games",
                kind=OUTCOMES.get(result.outcome, "game_no_result"),
                account=None,
                other=None,
                summary=game_words(result),
                tokens=None,
                source_address=None,
                game_id=result.game_id,
                details={
                    "format": result.format,
                    "mode": result.mode,
                    "kind": result.kind,
                    "seats": result.seats,
                    "players": result.players,
                    "bots": result.bots,
                    "bot_skill": result.bot_skill,
                    "turns": result.turns,
                    "colors": result.colors,
                    "started_at": result.started_at.isoformat(),
                },
            ),
        )

    return query.order_by(PlayerResult.finished_at.desc(), PlayerResult.id.desc()), found


def ledger(asked: Asked, rank: int) -> Source | None:
    kinds = chosen(asked, "tokens", KINDS["tokens"])
    if kinds == []:
        return None
    query = select(TokenEntry).where(
        *window(asked, TokenEntry.created_at, TokenEntry.id, rank),
        *not_hidden(asked, TokenEntry.user_id),
    )
    if kinds is not None:
        query = query.where(TokenEntry.kind.in_([kind.removeprefix("tokens_") for kind in kinds]))
    if asked.user is not None:
        query = query.where(TokenEntry.user_id == asked.user)

    def found(row: Any) -> Found:
        entry: TokenEntry = row[0]
        words = TOKEN_WORDS.get(entry.kind, entry.kind)
        return Found(
            at=entry.created_at,
            id=entry.id,
            rank=rank,
            account=entry.user_id,
            other=entry.actor_id if entry.actor_id != entry.user_id else None,
            event=ActivityEvent(
                id=f"tokens:{entry.id}",
                at=entry.created_at,
                group="tokens",
                kind=f"tokens_{entry.kind}",
                account=None,
                other=None,
                summary=f"{words}: {entry.reason}" if entry.reason else words,
                tokens=entry.amount,
                source_address=None,
                game_id=entry.game_id,
                details={"policy": entry.policy},
            ),
        )

    return query.order_by(TokenEntry.created_at.desc(), TokenEntry.id.desc()), found


def packs_bought(asked: Asked, rank: int) -> Source | None:
    if chosen(asked, "shop", ["pack_bought"]) == []:
        return None
    # A purchase's own row: the packs a box or a bundle puts in the inventory (grant_id) are
    # its contents, not purchases, and a staff grant is in the audit trail.
    query: Rows = (
        select(Pack, ShopProduct.name, ShopProduct.set_code)
        .join(ShopProduct, ShopProduct.id == Pack.product_id)
        .where(
            Pack.source == "purchase",
            Pack.grant_id.is_(None),
            *window(asked, Pack.created_at, Pack.id, rank),
            *not_hidden(asked, Pack.user_id),
        )
    )
    if asked.user is not None:
        query = query.where(Pack.user_id == asked.user)

    def found(row: Any) -> Found:
        pack, name, set_code = row
        sale = " in the weekly sale" if pack.sale else ""
        return Found(
            at=pack.created_at,
            id=pack.id,
            rank=rank,
            account=pack.user_id,
            event=ActivityEvent(
                id=f"pack:{pack.id}",
                at=pack.created_at,
                group="shop",
                kind="pack_bought",
                account=None,
                other=None,
                summary=f"Bought {name} ({set_code}) for {pack.tokens:,} tokens{sale}",
                tokens=None,
                source_address=None,
                game_id=None,
                details={"product": name, "set": set_code, "price": pack.tokens, "sale": pack.sale},
            ),
        )

    return query.order_by(Pack.created_at.desc(), Pack.id.desc()), found


def decks_bought(asked: Asked, rank: int) -> Source | None:
    if chosen(asked, "shop", ["deck_bought"]) == []:
        return None
    query = select(StarterPurchase).where(
        *window(asked, StarterPurchase.created_at, StarterPurchase.id, rank),
        *not_hidden(asked, StarterPurchase.user_id),
    )
    if asked.user is not None:
        query = query.where(StarterPurchase.user_id == asked.user)

    def found(row: Any) -> Found:
        bought: StarterPurchase = row[0]
        return Found(
            at=bought.created_at,
            id=bought.id,
            rank=rank,
            account=bought.user_id,
            event=ActivityEvent(
                id=f"deck:{bought.id}",
                at=bought.created_at,
                group="shop",
                kind="deck_bought",
                account=None,
                other=None,
                summary=f"Bought the starter deck {bought.title} at a table for "
                f"{bought.tokens:,} tokens",
                tokens=None,
                source_address=None,
                game_id=None,
                details={
                    "deck": bought.title,
                    "format": bought.format,
                    "price": bought.tokens,
                    "sale": bought.sale,
                },
            ),
        )

    return query.order_by(StarterPurchase.created_at.desc(), StarterPurchase.id.desc()), found


def packs_opened(asked: Asked, rank: int) -> Source | None:
    if chosen(asked, "shop", ["pack_opened"]) == []:
        return None
    query: Rows = (
        select(PackOpening, ShopProduct.name, ShopProduct.set_code)
        .join(ShopProduct, ShopProduct.id == PackOpening.product_id)
        .where(
            *window(asked, PackOpening.created_at, PackOpening.id, rank),
            *not_hidden(asked, PackOpening.user_id),
        )
    )
    if asked.user is not None:
        query = query.where(PackOpening.user_id == asked.user)

    def found(row: Any) -> Found:
        opening, name, set_code = row
        return Found(
            at=opening.created_at,
            id=opening.id,
            rank=rank,
            account=opening.user_id,
            event=ActivityEvent(
                id=f"opening:{opening.id}",
                at=opening.created_at,
                group="shop",
                kind="pack_opened",
                account=None,
                other=None,
                summary=f"Opened {name} ({set_code})",
                tokens=None,
                source_address=None,
                game_id=None,
                details={"product": name, "set": set_code},
            ),
        )

    return query.order_by(PackOpening.created_at.desc(), PackOpening.id.desc()), found


def card_of(auction: Auction, name: str) -> str:
    return name if auction.finish == "nonfoil" else f"{name} ({auction.finish})"


def auction_event(
    auction: Auction,
    name: str,
    kind: str,
    at: datetime,
    rank: int,
    whose: UUID,
    other: UUID | None,
    words: str,
) -> Found:
    return Found(
        at=at,
        id=auction.id,
        rank=rank,
        account=whose,
        other=other,
        event=ActivityEvent(
            id=f"{kind}:{auction.id}",
            at=at,
            group="auctions",
            kind=kind,
            account=None,
            other=None,
            summary=words,
            tokens=None,
            source_address=None,
            game_id=None,
            details={
                "card": name,
                "finish": auction.finish,
                "starting_bid": auction.starting_bid,
                "buy_now": auction.buy_now,
                "duration": auction.duration,
                "bids": auction.bid_count,
                "sold_price": auction.sold_price,
            },
        ),
    )


def auctions_listed(asked: Asked, rank: int) -> Source | None:
    if chosen(asked, "auctions", ["auction_listed"]) == []:
        return None
    query: Rows = (
        select(Auction, CardConcept.name)
        .join(CardConcept, CardConcept.id == Auction.concept_id)
        .where(
            *window(asked, Auction.created_at, Auction.id, rank),
            *not_hidden(asked, Auction.seller_id),
        )
    )
    if asked.user is not None:
        query = query.where(Auction.seller_id == asked.user)

    def found(row: Any) -> Found:
        auction, name = row
        buy = f", buy now {auction.buy_now:,}" if auction.buy_now else ""
        words = (
            f"Listed {card_of(auction, name)} for auction: starting bid "
            f"{auction.starting_bid:,}{buy}, {auction.duration}"
        )
        return auction_event(
            auction,
            name,
            "auction_listed",
            auction.created_at,
            rank,
            auction.seller_id,
            None,
            words,
        )

    return query.order_by(Auction.created_at.desc(), Auction.id.desc()), found


def auctions_ended(asked: Asked, rank: int) -> Source | None:
    kinds = chosen(asked, "auctions", AUCTION_ENDS.values())
    if kinds == []:
        return None
    statuses = [status for status, kind in AUCTION_ENDS.items() if kinds is None or kind in kinds]
    query: Rows = (
        select(Auction, CardConcept.name)
        .join(CardConcept, CardConcept.id == Auction.concept_id)
        .where(
            Auction.ended_at.is_not(None),
            Auction.status.in_(statuses),
            *window(asked, Auction.ended_at, Auction.id, rank),
            *not_hidden(asked, Auction.seller_id),
        )
    )
    if asked.user is not None:
        query = query.where(Auction.seller_id == asked.user)

    def found(row: Any) -> Found:
        auction, name = row
        card = card_of(auction, name)
        if auction.status == "sold":
            words = f"Sold {card} at auction for {auction.sold_price or 0:,} tokens"
        elif auction.status == "cancelled":
            reason = f": {auction.cancel_reason}" if auction.cancel_reason else ""
            words = f"Their auction of {card} was cancelled by staff{reason}"
        elif auction.status == "withdrawn":
            words = f"Withdrew their auction of {card}"
        else:
            words = f"Their auction of {card} ended with no sale"
        other = auction.buyer_id if auction.status == "sold" else auction.cancelled_by
        return auction_event(
            auction,
            name,
            AUCTION_ENDS[auction.status],
            auction.ended_at,
            rank,
            auction.seller_id,
            other,
            words,
        )

    return query.order_by(Auction.ended_at.desc(), Auction.id.desc()), found


def auctions_won(asked: Asked, rank: int) -> Source | None:
    if chosen(asked, "auctions", ["auction_won"]) == []:
        return None
    query: Rows = (
        select(Auction, CardConcept.name)
        .join(CardConcept, CardConcept.id == Auction.concept_id)
        .where(
            Auction.ended_at.is_not(None),
            Auction.status == "sold",
            Auction.buyer_id.is_not(None),
            *window(asked, Auction.ended_at, Auction.id, rank),
            *not_hidden(asked, Auction.buyer_id),
        )
    )
    if asked.user is not None:
        query = query.where(Auction.buyer_id == asked.user)

    def found(row: Any) -> Found:
        auction, name = row
        words = f"Bought {card_of(auction, name)} at auction for {auction.sold_price or 0:,} tokens"
        return auction_event(
            auction,
            name,
            "auction_won",
            auction.ended_at,
            rank,
            auction.buyer_id,
            auction.seller_id,
            words,
        )

    return query.order_by(Auction.ended_at.desc(), Auction.id.desc()), found


def bids_made(asked: Asked, rank: int) -> Source | None:
    if chosen(asked, "auctions", ["auction_bid"]) == []:
        return None
    query: Rows = (
        select(AuctionBid, Auction, CardConcept.name)
        .join(Auction, Auction.id == AuctionBid.auction_id)
        .join(CardConcept, CardConcept.id == Auction.concept_id)
        .where(
            *window(asked, AuctionBid.created_at, AuctionBid.id, rank),
            *not_hidden(asked, AuctionBid.bidder_id),
        )
    )
    if asked.user is not None:
        query = query.where(AuctionBid.bidder_id == asked.user)

    def found(row: Any) -> Found:
        bid, auction, name = row
        how = "Bought now" if bid.buy_now else "Bid"
        return Found(
            at=bid.created_at,
            id=bid.id,
            rank=rank,
            account=bid.bidder_id,
            other=auction.seller_id,
            event=ActivityEvent(
                id=f"bid:{bid.id}",
                at=bid.created_at,
                group="auctions",
                kind="auction_bid",
                account=None,
                other=None,
                summary=f"{how}: {bid.amount:,} tokens on {card_of(auction, name)}",
                tokens=None,
                source_address=None,
                game_id=None,
                details={
                    "card": name,
                    "finish": auction.finish,
                    "amount": bid.amount,
                    "status": bid.status,
                },
            ),
        )

    return query.order_by(AuctionBid.created_at.desc(), AuctionBid.id.desc()), found


# Each source of the timeline, in the order of its rank.
SOURCES: tuple[Callable[[Asked, int], Source | None], ...] = (
    game_results,
    ledger,
    packs_bought,
    decks_bought,
    packs_opened,
    auctions_listed,
    auctions_ended,
    auctions_won,
    bids_made,
)


def page_of(db: Session, asked: Asked) -> tuple[list[ActivityEvent], str | None]:
    """A page of the timeline: each source gives its newest rows after the cursor, one more than
    the page holds, and the newest of them all are the page."""
    found: list[Found] = []
    for rank, group in enumerate(("sign_ins", "audit")):
        query = audit_events(asked, cast(Literal["sign_ins", "audit"], group), rank)
        if query is not None:
            found.extend(
                audited(event, cast(Literal["sign_ins", "audit"], group), rank)
                for event in db.scalars(query.limit(asked.limit + 1))
            )
    for rank, source in enumerate(SOURCES, start=2):
        made = source(asked, rank)
        if made is not None:
            rows, build = made
            found.extend(build(row) for row in db.execute(rows.limit(asked.limit + 1)))
    found.sort(key=Found.key, reverse=True)
    page = found[: asked.limit]
    ids = {entry.account for entry in page} | {entry.other for entry in page}
    users = {user.id: user for user in db.scalars(select(User).where(User.id.in_(ids - {None})))}
    sysop_viewer = asked.viewer.user.kind == "sysop"
    events = []
    for entry in page:
        whose = users.get(entry.account) if entry.account else None
        other = users.get(entry.other) if entry.other else None
        concealed = whose is not None and whose.kind == "sysop" and not sysop_viewer
        events.append(
            entry.event.model_copy(
                update={
                    # As the audit log names an account: SysOp is the site administrator to
                    # anyone else, with no id to follow.
                    "account": actor_label(whose, asked.viewer),
                    "other": actor_label(other, asked.viewer),
                    # SysOp's addresses describe the production network; only SysOp sees them.
                    "source_address": None if concealed else entry.event.source_address,
                }
            )
        )
    more = len(found) > asked.limit
    return events, encode_cursor(page[-1]) if more and page else None


@dataclass(frozen=True)
class EventFilters:
    user: UUID | None
    start: date | None
    end: date | None
    groups: list[Group]
    kinds: list[str]
    tz: str


def event_filters(
    user: UUID | None = None,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    group: Annotated[list[Group] | None, Query()] = None,
    kind: Annotated[list[StoredText] | None, Query(max_length=40)] = None,
    tz: Annotated[str, Query(max_length=64)] = SITE_ZONE,
) -> EventFilters:
    return EventFilters(
        user=user, start=start, end=end, groups=group or [], kinds=kind or [], tz=tz
    )


Events = Annotated[EventFilters, Depends(event_filters)]


def wanted_of(filters: EventFilters) -> dict[Group, frozenset[str]]:
    """The groups and kinds asked for. No group: all of them. A kind narrows its own group, and
    brings it in when groups are named and it is not among them."""
    groups: list[Group] = filters.groups or ([] if filters.kinds else list(GROUPS))
    wanted: dict[Group, set[str]] = {group: set() for group in groups}
    for kind in filters.kinds:
        owner: Group | None = next(
            (group for group, kinds in KINDS.items() if kind in kinds),
            "audit" if "." in kind else None,
        )
        if owner is None:
            raise ApiError(422, "unknown_kind", f"There is no kind of activity called {kind}.")
        wanted.setdefault(owner, set()).add(kind)
    return {group: frozenset(kinds) for group, kinds in wanted.items()}


def asked_of(
    db: Session, viewer: Principal, filters: EventFilters, cursor: str | None, limit: int
) -> Asked:
    if filters.user is not None:
        shown_account(db, viewer, filters.user)
    lo, hi = span(filters.start, filters.end, zone_of(filters.tz))
    return Asked(
        viewer=viewer,
        user=filters.user,
        lo=lo,
        hi=hi,
        wanted=wanted_of(filters),
        hidden=hidden_of(db, viewer),
        cursor=decode_cursor(cursor) if cursor else None,
        limit=limit,
    )


@router.get("/events", response_model=EventPage, responses={422: INPUT_ERRORS[422]})
def events(
    principal: Reader,
    db: Db,
    filters: Events,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> EventPage:
    """The timeline, newest first: everything on record for one account (`user`) or for all of
    them, within a range of days of the reader's zone, of the groups and the kinds asked for."""
    items, following = page_of(db, asked_of(db, principal, filters, cursor, limit))
    return EventPage(items=items, next_cursor=following)


# The exports.


def cell(value: object) -> str:
    """A value for a spreadsheet: text that would be read as a formula is made plain text."""
    text = "" if value is None else str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv_file(name: str, header: list[str], rows: Iterable[list[object]]) -> Response:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([cell(value) if isinstance(value, str) else value for value in row])
    return Response(
        content=BOM + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


def local(moment: datetime | None, zone: ZoneInfo) -> str:
    return moment.astimezone(zone).isoformat(timespec="seconds") if moment else ""


CSV: dict[int | str, dict[str, Any]] = {
    200: {"content": {"text/csv": {"schema": {"type": "string"}}}, "description": "The file."}
}


@router.get("/accounts.csv", response_class=Response, responses=CSV)
def accounts_file(
    request: Request,
    principal: Reader,
    db: Db,
    asked: Filters,
    tz: Annotated[str, Query(max_length=64)] = SITE_ZONE,
) -> Response:
    """The accounts the filters match, all of them, as a file; audited."""
    zone = zone_of(tz)
    now = utcnow()
    lines = account_lines(
        db, principal, db.execute(accounts_query(asked, principal, now).limit(MOST_EXPORTED)).all()
    )
    audit(
        db,
        request,
        "admin.activity_exported",
        actor_id=principal.user.id,
        details={"report": "accounts", "rows": len(lines)},
    )
    db.commit()
    return csv_file(
        f"accounts-{now.astimezone(zone).date().isoformat()}.csv",
        [
            "Handle",
            "Name",
            "Email",
            "Status",
            "Roles",
            "Joined",
            "Last sign-in",
            "Last seen",
            "Sign-ins",
            "Games",
            "Wins",
            "Losses",
            "Draws",
            "Last game",
            "Tokens",
        ],
        (
            [
                line.handle or "",
                line.display_name,
                line.email or "",
                line.status,
                " ".join(line.roles),
                local(line.created_at, zone),
                local(line.last_sign_in_at, zone),
                local(line.last_seen_at, zone),
                line.sign_ins,
                line.games,
                line.wins,
                line.losses,
                line.draws,
                local(line.last_game_at, zone),
                line.tokens,
            ]
            for line in lines
        ),
    )


@router.get("/events.csv", response_class=Response, responses=CSV)
def events_file(request: Request, principal: Reader, db: Db, filters: Events) -> Response:
    """The timeline the filters give, newest first, as a file: at most 20,000 lines; audited."""
    zone = zone_of(filters.tz)
    now = utcnow()
    found: list[ActivityEvent] = []
    cursor: str | None = None
    while len(found) < MOST_EXPORTED:
        items, cursor = page_of(db, asked_of(db, principal, filters, cursor, 200))
        found.extend(items)
        if cursor is None:
            break
    found = found[:MOST_EXPORTED]
    audit(
        db,
        request,
        "admin.activity_exported",
        actor_id=principal.user.id,
        target_user_id=filters.user,
        details={"report": "events", "rows": len(found), "groups": [*wanted_of(filters)]},
    )
    db.commit()
    return csv_file(
        f"activity-{now.astimezone(zone).date().isoformat()}.csv",
        [
            "When",
            "Group",
            "Kind",
            "Account",
            "Other account",
            "What",
            "Tokens",
            "Address",
            "Details",
        ],
        (
            [
                local(event.at, zone),
                event.group,
                event.kind,
                event.account.label if event.account else "",
                event.other.label if event.other else "",
                event.summary,
                event.tokens if event.tokens is not None else "",
                event.source_address or "",
                json.dumps(event.details, ensure_ascii=False, sort_keys=True)
                if event.details
                else "",
            ]
            for event in found
        ),
    )
