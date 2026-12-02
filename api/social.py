"""Finding other players, friends, presence and the notification bell (v0.4.3). docs/social.md
describes them for players and staff.

- **The search** (GET /players): a handle matches in part, case aside; an email address only when
  typed in full, case aside, and only an account that lets itself be found by email
  (email_searchable). No answer ever holds an email. It finds active players who have chosen a
  handle; never SysOp, the one searching, or a player who has blocked them. An account searches
  SEARCHES_PER_MINUTE times a minute, EMAIL_SEARCHES_PER_DAY of them by email a day; SysOp has no
  limit.
- **A player with no handle yet** (v0.5.1): an approved player who has not finished the setup
  wizard's first step, or whose account SysOp reset, has no handle and so no profile. An email
  search that finds no one else says when it found such a player (unnamed), and nothing more about
  them; a friend request to them (PUT /friends/waiting/{id}) waits unseen until they choose a
  handle, then reaches them as any request does.
- **Profiles** (GET /players/{id}): the handle, portrait, tier, wins and first day, and what is
  between the two accounts: friends, a request either way, a block. Any active account with a
  handle has one, SysOp's included, though the search never lists SysOp.
- **Friends are mutual.** Add friend sends a request, which waits until the other player accepts
  it or adds back; either may withdraw, decline or end it. A block ends any friendship or request
  between the two; the blocked player's requests then wait unseen, and they no longer see the
  blocker's presence or find them. A friendship's end, or a block, ends an invitation to the
  Two-Headed Giant queue between the two (v0.5.1, api/queues.py).
- **Presence** comes from the app's check-in (POST /presence, every CHECK_IN_SECONDS from each
  open tab), which says only whether its own player is using that tab, and from the games the
  server runs: in a game, in a public queue (v0.5.0), online, idle (no tab in use for IDLE_AFTER),
  or offline (no check-in for OFFLINE_AFTER). Friends see it, or everyone when the player
  chooses. Appearing offline shows offline to everyone but administrators and SysOp
  (players.presence), who see the real state and that the player appears offline; nothing tells
  the player.
- **Notifications:** a friend request, a request accepted, and a friend come online, the last only
  to friends online at that moment and at most once in ONLINE_NOTICE_GAP for the same friend; since
  v0.4.4 new messages from a friend too (api/chat.py), one while unread; since v0.5.0 a daily quest
  completed and an achievement earned (api/quests.py, api/achievements.py), with no actor, and a
  rematch offered at the end of a table's game (api/rematches.py), which waits while the offer
  stands. Since v0.6.0 the auction house's news (api/auctions.py): outbid, won, sold, unsold and
  cancelled, each naming its auction (the subject) and the other player, if any.
  Kept NOTIFICATION_DAYS days, at most NOTIFICATION_LIMIT per account. The bell alone shows them:
  no email, no browser notifications.
"""

import threading
import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import Field, StringConstraints
from sqlalchemy import ColumnElement, and_, case, delete, exists, func, or_, select, update
from sqlalchemy.orm import InstrumentedAttribute, Session

from api.admin import decode_cursor, encode_cursor
from api.auth import INPUT_ERRORS
from api.identity import Active, ApiError, Db, Principal, not_found, utcnow
from api.models import (
    Auction,
    CardConcept,
    CardPrinting,
    ExternalIdentity,
    Friendship,
    Game,
    GameSeat,
    GameTable,
    Notification,
    PlayerBlock,
    ProgressEntry,
    QueueEntry,
    Rematch,
    RematchPlayer,
    TableSeat,
    User,
)
from api.progression import TierInfo, tier_info
from api.roster import tier_of
from api.schemas import Avatar, Contract, GameFormatId, TableFormatId, without_nul
from api.signups import draining

router = APIRouter(prefix="/api/v1", responses=INPUT_ERRORS)

# How often each open tab of the app checks in (the web app's presence.ts says the same).
CHECK_IN_SECONDS = 30
# No check-in for this long: offline. No check-in from a tab in use for this long: idle.
OFFLINE_AFTER = timedelta(seconds=90)
IDLE_AFTER = timedelta(seconds=90)
ONLINE_NOTICE_GAP = timedelta(minutes=30)
# One notification of a friend request a day from the same player, however often they ask again.
REQUEST_NOTICE_GAP = timedelta(days=1)
NOTIFICATION_DAYS = 90
NOTIFICATION_LIMIT = 200
# Unread notifications newer than the page's last check-in, for its pop-ups.
FRESH_LIMIT = 5
SEARCH_RESULTS = 20
SEARCHES_PER_MINUTE = 60
EMAIL_SEARCHES_PER_DAY = 30
# Requests an account may have waiting for others' answers.
PENDING_LIMIT = 50

FriendState = Literal["none", "friends", "requested", "requested_you"]
PresenceState = Literal["in_game", "in_queue", "online", "idle", "offline"]
NotificationKind = Literal[
    "friend_request",
    "friend_accepted",
    "friend_online",
    "message",
    "quest_completed",
    "achievement_earned",
    "rematch",
    "team_invite",
    "auction_outbid",
    "auction_won",
    "auction_sold",
    "auction_unsold",
    "auction_cancelled",
    "table_invite",
    "warden_deck",
    "replay_shared",
    "deck_offered",
    "watch_invite",
    "coach_invite",
]
AuctionKind = Literal[
    "auction_outbid", "auction_won", "auction_sold", "auction_unsold", "auction_cancelled"
]
AUCTION_KINDS = frozenset(
    {"auction_outbid", "auction_won", "auction_sold", "auction_unsold", "auction_cancelled"}
)
AwardKind = Literal["quest_completed", "achievement_earned", "warden_deck"]
SearchText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=320),
]


# Contracts.


class Presence(Contract):
    state: PresenceState
    game_kind: Literal["practice", "table"] | None = Field(
        default=None, description="In a game: a practice game against bots, or a human table."
    )
    game_format: GameFormatId | None = Field(
        default=None, description="In a game, or since v0.5.0 in a public queue: its format."
    )
    appears_offline: bool = Field(
        default=False,
        description="Shown only to the player and to administrators and SysOp: everyone else "
        "sees this player offline.",
    )


class PlayerRef(Contract):
    """Who a player is to everyone: never an email."""

    id: UUID
    handle: str
    avatar: Avatar
    alliance: str | None = Field(description="The allied Planeswalker; its portrait is theirs.")


class PlayerSummary(PlayerRef):
    tier: TierInfo
    presence: Presence | None = Field(
        description="Null when the player does not share their presence with you."
    )
    friendship: FriendState = Field(
        description="none, friends, requested (you asked) or requested_you (they asked)."
    )


class PlayerProfile(PlayerSummary):
    wins: int
    member_since: datetime
    blocked: bool = Field(description="Whether you have blocked this player.")
    you: bool = Field(description="Whether this is your own profile.")
    title: str | None = Field(
        default=None,
        description="The campaign title the player shows (v0.8.8, api/cosmetics.py); null: none.",
    )
    badges: list[str] = Field(
        default_factory=list,
        description="The campaign's badges the player holds (v0.9.3): Apex Unbound.",
    )


class UnnamedPlayer(Contract):
    """A player found by email who has not chosen a handle yet (v0.5.1): nothing about them but
    what is between the two accounts."""

    id: UUID
    friendship: FriendState = Field(
        description="requested when your friend request waits for them to choose a handle."
    )


class PlayerSearch(Contract):
    players: list[PlayerSummary]
    by_email: bool = Field(description="Whether the text was taken as an email address.")
    unnamed: UnnamedPlayer | None = Field(
        default=None,
        description="By email, when no player with a handle matched (v0.5.1): an active player "
        "who lets themselves be found by email but has not chosen a handle yet. A friend request "
        "to them waits until they do.",
    )


class WaitingRequest(Contract):
    """Your friend request to a player who has not chosen a handle yet (v0.5.1)."""

    player_id: UUID
    requested_at: datetime


class FriendList(Contract):
    friends: list[PlayerSummary]
    incoming: list[PlayerSummary] = Field(description="Requests waiting for your answer.")
    outgoing: list[PlayerSummary] = Field(description="Your requests, waiting for theirs.")
    waiting: list[WaitingRequest] = Field(
        default_factory=list,
        description="Your requests to players found by email who have not chosen a handle yet "
        "(v0.5.1): each reaches its player once they choose one.",
    )


class BlockedPlayer(Contract):
    player: PlayerRef
    blocked_at: datetime


class PrivacySettings(Contract):
    presence_visibility: Literal["friends", "everyone"] = Field(
        description="Who sees whether you are online, idle or in a game."
    )
    appear_offline: bool = Field(
        description="Everyone sees you offline, except administrators and SysOp."
    )
    email_searchable: bool = Field(
        description="Whether a player who types your email address in full finds you."
    )


class PrivacyUpdate(Contract):
    presence_visibility: Literal["friends", "everyone"] | None = None
    appear_offline: bool | None = None
    email_searchable: bool | None = None


class CheckIn(Contract):
    idle: bool = Field(
        default=False,
        description="Whether this tab's player has left it: hidden, or untouched for minutes.",
    )
    since: datetime | None = Field(
        default=None,
        description="The newest notification the page knows of; newer unread ones come back as "
        "fresh.",
    )


class Award(Contract):
    """A daily quest completed or an achievement earned (v0.5.0), as the bell names it."""

    id: str
    name: str
    tokens: int = Field(description="What it paid.")


class AuctionNotice(Contract):
    """The auction a notification of the auction house's names (v0.6.0)."""

    id: UUID
    name: str = Field(description="The card's name.")
    set_code: str
    collector_number: str
    finish: Literal["nonfoil", "foil", "etched"]
    price: int | None = Field(
        description="For an outbid, the auction's leading bid now; for a win or a sale, its "
        "price; null otherwise."
    )


class TableExpectations(Contract):
    """What a table's Rule Zero profile says of it (v1.0.0), for an invitation: what the host
    describes, which nothing checks, apart from what the server checks on every deck."""

    intent_name: str
    pace_name: str | None
    duration: int | None = Field(description="The minutes the game is expected to take.")
    note: str
    enforced: list[str] = Field(
        description="Every rule checked on a deck at the table, in words: the table's own "
        "rules and the profile's restrictions. Empty: any deck its format takes."
    )


class TableNotice(Contract):
    """The table an invitation names (v0.9.2), which the bell links to (#tables/<code>)."""

    code: str
    format: TableFormatId
    open: bool = Field(
        description="Whether the table still waits for players: not started, "
        "closed or left open too long."
    )
    expectations: TableExpectations | None = Field(
        default=None,
        description="Since v1.0.0: what the table's Rule Zero profile says of it, so that an "
        "invitation shows what is expected before it is answered; null for a table without one.",
    )


class NotificationItem(Contract):
    id: UUID
    kind: NotificationKind
    created_at: datetime
    read: bool
    actor: PlayerRef | None
    award: Award | None = Field(
        default=None,
        description="For a quest completed or an achievement earned (v0.5.0): which, and what "
        "it paid.",
    )
    request_pending: bool = Field(
        default=False,
        description="For a friend request, since v0.5.0 a rematch, since v0.5.1 an invitation "
        "to the Two-Headed Giant queue as a friend's teammate, or since v0.9.2 an invitation to a "
        "table: whether it still waits for your answer (a table: open, with a free seat, and you "
        "not seated there).",
    )
    messages: int = Field(
        default=0,
        description="For new messages (v0.4.4): how many from this friend are still unread.",
    )
    game_id: UUID | None = Field(
        default=None,
        description="For a rematch (v0.5.0): the finished game, whose result screen holds the "
        "offer. For a replay a friend shared (v1.0.0): the game, which the bell links to "
        "(#replay/<game>/<the friend>). For a friend who asks you to coach them (v1.0.0): "
        "their game, which the bell links to.",
    )
    auction: AuctionNotice | None = Field(
        default=None,
        description="For the auction house's news (v0.6.0): the auction, which the bell links to "
        "(/auctions).",
    )
    table: TableNotice | None = Field(
        default=None,
        description="For an invitation to a table (v0.9.2): the table, which the bell links to.",
    )


class CheckedIn(Contract):
    unread: int
    messages_unread: int = Field(
        default=0, description="Unread messages from friends (v0.4.4), in every conversation."
    )
    newest: datetime | None = Field(description="The newest notification's time, if any.")
    fresh: list[NotificationItem] = Field(
        description="Unread notifications newer than the check-in's since, newest first."
    )
    draining: bool = Field(
        default=False,
        description="Whether drain mode is on (v1.0.3): nobody but SysOp and administrators signs "
        "in, and an account that signs out cannot sign back in until it ends. Sessions already "
        "open are untouched. The app warns its player with it.",
    )


class NotificationPage(Contract):
    items: list[NotificationItem]
    unread: int
    next: str | None = Field(description="The cursor of the next, older page.")


class NotificationsRead(Contract):
    up_to: datetime | None = Field(
        default=None, description="Marks unread notifications up to this time read; all if null."
    )


class Unread(Contract):
    unread: int


# Limits on searching, in this process's memory: the API runs as one process (its games live in
# it too), and a restart forgetting the counts errs on the player's side.


@dataclass
class SearchLimits:
    lock: threading.Lock = field(default_factory=threading.Lock)
    recent: dict[UUID, deque[float]] = field(default_factory=dict)
    emails: dict[UUID, deque[float]] = field(default_factory=dict)

    def take(self, user_id: UUID, *, email: bool, now: float | None = None) -> None:
        moment = time.monotonic() if now is None else now
        with self.lock:
            recent = self.window(self.recent, user_id, moment - 60)
            emails = self.window(self.emails, user_id, moment - 86400)
            if len(recent) >= SEARCHES_PER_MINUTE:
                raise ApiError(
                    429,
                    "search_limited",
                    "That is a lot of searching. Wait a minute and try again.",
                )
            if email and len(emails) >= EMAIL_SEARCHES_PER_DAY:
                raise ApiError(
                    429,
                    "search_limited",
                    f"You have searched by email {EMAIL_SEARCHES_PER_DAY} times in the last day. "
                    "Search by handle, or try again tomorrow.",
                )
            recent.append(moment)
            if email:
                emails.append(moment)

    @staticmethod
    def window(store: dict[UUID, deque[float]], user_id: UUID, after: float) -> deque[float]:
        found = store.setdefault(user_id, deque())
        while found and found[0] <= after:
            found.popleft()
        return found


def limits_of(request: Request) -> SearchLimits:
    state = request.app.state
    if not hasattr(state, "search_limits"):
        state.search_limits = SearchLimits()
    return cast(SearchLimits, state.search_limits)


# Who is who to whom.


def pair(one: UUID, other: UUID) -> tuple[UUID, UUID]:
    """A friendship's two IDs in its row's order."""
    return (one, other) if one < other else (other, one)


def friendship_between(db: Session, one: UUID, other: UUID) -> Friendship | None:
    low, high = pair(one, other)
    return db.scalar(
        select(Friendship).where(Friendship.user_low == low, Friendship.user_high == high)
    )


def befriended(user_id: UUID, other: InstrumentedAttribute[UUID]) -> ColumnElement[bool]:
    """The rows whose other column names a friend of the account: an accepted friendship, and no
    block either way. A friend's invitation to the Two-Headed Giant queue (v0.5.1) shows only while
    the two are friends, so one a friendship's end left behind never does."""
    return and_(
        exists().where(
            Friendship.status == "accepted",
            or_(
                and_(Friendship.user_low == user_id, Friendship.user_high == other),
                and_(Friendship.user_low == other, Friendship.user_high == user_id),
            ),
        ),
        ~exists().where(
            or_(
                and_(PlayerBlock.blocker_id == user_id, PlayerBlock.blocked_id == other),
                and_(PlayerBlock.blocker_id == other, PlayerBlock.blocked_id == user_id),
            )
        ),
    )


def friendships_of(db: Session, user_id: UUID) -> dict[UUID, Friendship]:
    """Every friendship and request the account is part of, by the other player's ID."""
    rows = db.scalars(
        select(Friendship).where(
            or_(Friendship.user_low == user_id, Friendship.user_high == user_id)
        )
    )
    return {row.user_high if row.user_low == user_id else row.user_low: row for row in rows}


def blocked_by(db: Session, user_id: UUID) -> set[UUID]:
    """The players who have blocked the account."""
    return set(db.scalars(select(PlayerBlock.blocker_id).where(PlayerBlock.blocked_id == user_id)))


def blocks_of(db: Session, user_id: UUID) -> set[UUID]:
    """The players the account has blocked."""
    return set(db.scalars(select(PlayerBlock.blocked_id).where(PlayerBlock.blocker_id == user_id)))


@dataclass
class Viewer:
    """What decides what one account sees of others."""

    id: UUID
    sees_all: bool
    friendships: dict[UUID, Friendship]
    blocked_by: set[UUID]
    blocks: set[UUID]

    def friends(self) -> set[UUID]:
        return {other for other, row in self.friendships.items() if row.status == "accepted"}

    def state_with(self, other: UUID) -> FriendState:
        row = self.friendships.get(other)
        if row is None:
            return "none"
        if row.status == "accepted":
            return "friends"
        if row.requested_by == self.id:
            return "requested"
        # A request from a player this account blocked waits unseen.
        return "none" if other in self.blocks else "requested_you"


def viewer_of(db: Session, principal: Principal) -> Viewer:
    user_id = principal.user.id
    return Viewer(
        id=user_id,
        sees_all=principal.can("players.presence"),
        friendships=friendships_of(db, user_id),
        blocked_by=blocked_by(db, user_id),
        blocks=blocks_of(db, user_id),
    )


def wins_by_user(db: Session, ids: Iterable[UUID]) -> dict[UUID, int]:
    rows = db.execute(
        select(ProgressEntry.user_id, func.coalesce(func.sum(ProgressEntry.wins), 0))
        .where(ProgressEntry.user_id.in_(list(ids)))
        .group_by(ProgressEntry.user_id)
    )
    return {user_id: int(wins) for user_id, wins in rows}


def games_by_user(db: Session, ids: Iterable[UUID]) -> dict[UUID, tuple[str, str]]:
    """Each account's running game, the newest if several: its kind and format."""
    rows = db.execute(
        select(GameSeat.user_id, Game.kind, Game.format)
        .join(Game, Game.id == GameSeat.game_id)
        .where(
            GameSeat.user_id.in_(list(ids)),
            GameSeat.left_at.is_(None),
            Game.status == "active",
        )
        .order_by(Game.created_at.desc())
    )
    found: dict[UUID, tuple[str, str]] = {}
    for user_id, kind, game_format in rows:
        if user_id is not None:
            found.setdefault(user_id, (kind, game_format))
    return found


def queues_by_user(db: Session, ids: Iterable[UUID]) -> dict[UUID, str]:
    """Each account waiting in a public queue (v0.5.0), or since v0.5.1 inviting a friend to wait
    with it: the queue's format."""
    rows = db.execute(
        select(QueueEntry.user_id, QueueEntry.format).where(
            QueueEntry.user_id.in_(list(ids)),
            QueueEntry.status.in_(("inviting", "waiting", "starting")),
        )
    )
    return {user_id: game_format for user_id, game_format in rows}


def online(user: User, now: datetime) -> bool:
    return user.presence_at is not None and now - user.presence_at <= OFFLINE_AFTER


def real_presence(
    user: User, game: tuple[str, str] | None, now: datetime, queue: str | None = None
) -> Presence:
    if not online(user, now):
        return Presence(state="offline")
    if game is not None:
        return Presence(
            state="in_game",
            game_kind=game[0],  # type: ignore[arg-type]
            game_format=game[1],  # type: ignore[arg-type]
        )
    if queue is not None:
        return Presence(state="in_queue", game_format=queue)  # type: ignore[arg-type]
    if user.active_at is None or now - user.active_at > IDLE_AFTER:
        return Presence(state="idle")
    return Presence(state="online")


def presence_for(
    viewer: Viewer,
    user: User,
    game: tuple[str, str] | None,
    now: datetime,
    queue: str | None = None,
) -> Presence | None:
    real = real_presence(user, game, now, queue)
    if viewer.id == user.id or viewer.sees_all:
        # Administrators and SysOp see it passively: nothing records or tells that they did.
        return real.model_copy(update={"appears_offline": user.appear_offline})
    if user.id in viewer.blocked_by:
        return None
    if user.presence_visibility != "everyone" and viewer.state_with(user.id) != "friends":
        return None
    if user.appear_offline:
        return Presence(state="offline")
    return real


def player_ref(user: User) -> PlayerRef:
    return PlayerRef(
        id=user.id,
        handle=user.handle or "",
        avatar=user.avatar,  # type: ignore[arg-type]
        alliance=user.alliance,
    )


def summaries(db: Session, viewer: Viewer, users: list[User]) -> list[PlayerSummary]:
    ids = [user.id for user in users]
    wins = wins_by_user(db, ids)
    games = games_by_user(db, ids)
    queues = queues_by_user(db, ids)
    now = utcnow()
    return [
        PlayerSummary(
            **player_ref(user).model_dump(),
            tier=tier_info(tier_of(wins.get(user.id, 0))),
            presence=presence_for(viewer, user, games.get(user.id), now, queues.get(user.id)),
            friendship=viewer.state_with(user.id),
        )
        for user in users
    ]


def profile_of(db: Session, viewer: Viewer, user: User) -> PlayerProfile:
    summary = summaries(db, viewer, [user])[0]
    return PlayerProfile(
        **summary.model_dump(),
        wins=wins_by_user(db, [user.id]).get(user.id, 0),
        member_since=user.created_at,
        blocked=user.id in viewer.blocks,
        you=user.id == viewer.id,
    )


def visible_player(db: Session, player_id: UUID) -> User:
    """An active account with a handle, SysOp's included; any other is not found."""
    user = db.get(User, player_id)
    if user is None or user.status != "active" or not user.normalized_handle:
        raise not_found()
    return user


def other_player(db: Session, principal: Principal, player_id: UUID) -> User:
    """The other player of a friendship or block, for an account that has chosen its handle."""
    if not principal.user.normalized_handle:
        raise ApiError(409, "handle_required", "Choose your handle first.")
    if player_id == principal.user.id:
        raise ApiError(409, "own_account", "That is your own account.")
    return visible_player(db, player_id)


def unnamed_player(db: Session, principal: Principal, player_id: UUID, *, asking: bool) -> User:
    """A player who has not chosen a handle yet (v0.5.1), for an account that has chosen its own:
    to ask them, one an email search finds (active, letting themselves be found by email, neither
    of the two having blocked the other); to withdraw or end, any active player without a handle
    with whom the account has a request or a friendship, so an ID alone tells nothing."""
    if not principal.user.normalized_handle:
        raise ApiError(409, "handle_required", "Choose your handle first.")
    user = db.get(User, player_id)
    if (
        user is None
        or user.id == principal.user.id
        or user.status != "active"
        or user.kind != "player"
        or user.normalized_handle is not None
    ):
        raise not_found()
    if asking:
        viewer = viewer_of(db, principal)
        if not user.email_searchable or user.id in viewer.blocked_by | viewer.blocks:
            raise not_found()
    elif friendship_between(db, principal.user.id, user.id) is None:
        raise not_found()
    return user


# Notifications.


def prune(db: Session, user_id: UUID, now: datetime) -> None:
    """Drops notifications older than NOTIFICATION_DAYS and those past the newest
    NOTIFICATION_LIMIT."""
    db.execute(
        delete(Notification).where(
            Notification.user_id == user_id,
            Notification.created_at < now - timedelta(days=NOTIFICATION_DAYS),
        )
    )
    extra = db.scalars(
        select(Notification.id)
        .where(Notification.user_id == user_id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset(NOTIFICATION_LIMIT)
    ).all()
    if extra:
        db.execute(delete(Notification).where(Notification.id.in_(extra)))


def notify(
    db: Session,
    user_id: UUID,
    kind: NotificationKind,
    actor_id: UUID,
    now: datetime,
    game_id: UUID | None = None,
    subject: str | None = None,
) -> None:
    db.add(
        Notification(
            user_id=user_id,
            kind=kind,
            actor_id=actor_id,
            created_at=now,
            game_id=game_id,
            subject=subject,
        )
    )
    db.flush()
    prune(db, user_id, now)


def notify_auction(
    db: Session,
    user_id: UUID,
    kind: AuctionKind,
    auction_id: UUID,
    actor_id: UUID | None,
    now: datetime,
) -> None:
    """The auction house's news (v0.6.0): the subject names the auction, the actor the other
    player (none for an auction unsold, or one cancelled by an account's reset)."""
    db.add(
        Notification(
            user_id=user_id, kind=kind, actor_id=actor_id, subject=str(auction_id), created_at=now
        )
    )
    db.flush()
    prune(db, user_id, now)


def notify_award(db: Session, user_id: UUID, kind: AwardKind, subject: str, now: datetime) -> None:
    """A quest completed or an achievement earned (v0.5.0): no player caused it, and the subject
    names which."""
    db.add(Notification(user_id=user_id, kind=kind, subject=subject, created_at=now))
    db.flush()
    prune(db, user_id, now)


def rematches_waiting(db: Session, user_id: UUID, game_ids: list[UUID]) -> set[UUID]:
    """The games among these whose rematch (v0.5.0) still waits for the account's answer: open,
    not lapsed, and not answered yet."""
    if not game_ids:
        return set()
    return set(
        db.scalars(
            select(Rematch.game_id)
            .join(RematchPlayer, RematchPlayer.rematch_id == Rematch.id)
            .where(
                Rematch.game_id.in_(game_ids),
                Rematch.status == "open",
                Rematch.expires_at > utcnow(),
                RematchPlayer.user_id == user_id,
                RematchPlayer.answer.is_(None),
            )
        )
    )


def invitations_waiting(db: Session, user_id: UUID, inviters: list[UUID]) -> set[UUID]:
    """The friends among these whose invitation to the Two-Headed Giant queue (v0.5.1) still waits
    for the account's answer: from a friend still, since only a friend's may be accepted."""
    if not inviters:
        return set()
    return set(
        db.scalars(
            select(QueueEntry.user_id).where(
                QueueEntry.user_id.in_(inviters),
                QueueEntry.status == "inviting",
                QueueEntry.partner_id == user_id,
                befriended(user_id, QueueEntry.user_id),
            )
        )
    )


def notified_since(
    db: Session, user_id: UUID, kind: NotificationKind, actor_id: UUID, after: datetime
) -> bool:
    return (
        db.scalar(
            select(Notification.id)
            .where(
                Notification.user_id == user_id,
                Notification.kind == kind,
                Notification.actor_id == actor_id,
                Notification.created_at >= after,
            )
            .limit(1)
        )
        is not None
    )


def announce_waiting_requests(db: Session, user: User, now: datetime) -> None:
    """A player who has just chosen a handle (v0.5.1, api/auth.py) hears of the friend requests
    that waited for it, as if each came now; one from a player they have blocked stays unseen, as
    any does, and one from an account no longer active or named says nothing."""
    blocks = blocks_of(db, user.id)
    for asker in db.scalars(
        select(Friendship.requested_by)
        .join(User, User.id == Friendship.requested_by)
        .where(
            or_(Friendship.user_low == user.id, Friendship.user_high == user.id),
            Friendship.status == "pending",
            Friendship.requested_by != user.id,
            User.status == "active",
            User.normalized_handle.is_not(None),
        )
    ):
        if asker not in blocks and not notified_since(
            db, user.id, "friend_request", asker, now - REQUEST_NOTICE_GAP
        ):
            notify(db, user.id, "friend_request", asker, now)


def announce_online(db: Session, user: User, now: datetime) -> None:
    """Tells each friend online now that the account came online, at most once in a while."""
    friends = [
        other for other, row in friendships_of(db, user.id).items() if row.status == "accepted"
    ]
    if not friends:
        return
    listening = db.scalars(
        select(User.id).where(
            User.id.in_(friends),
            User.status == "active",
            User.presence_at >= now - OFFLINE_AFTER,
        )
    ).all()
    for friend in listening:
        if not notified_since(db, friend, "friend_online", user.id, now - ONLINE_NOTICE_GAP):
            notify(db, friend, "friend_online", user.id, now)


def unread_of(db: Session, user_id: UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        )
        or 0
    )


def items_of(db: Session, viewer: Viewer, rows: list[Notification]) -> list[NotificationItem]:
    # Imported here: api.chat and api.awards import this module.
    from api.awards import award_of
    from api.chat import unread_by_player

    unread = unread_by_player(db, viewer.id) if any(r.kind == "message" for r in rows) else {}
    waiting = rematches_waiting(
        db, viewer.id, [r.game_id for r in rows if r.kind == "rematch" and r.game_id]
    )
    inviting = invitations_waiting(
        db, viewer.id, [r.actor_id for r in rows if r.kind == "team_invite" and r.actor_id]
    )
    actors = {
        user.id: user
        for user in db.scalars(
            select(User).where(User.id.in_([row.actor_id for row in rows if row.actor_id]))
        )
    }
    auctions = auction_notices(
        db, [row for row in rows if row.kind in AUCTION_KINDS and row.subject]
    )
    # A table's invitation to play (v0.9.2) and to watch (v1.0.0) both name the table.
    named = ("table_invite", "watch_invite")
    tables = table_notices(
        db, viewer.id, [row.subject for row in rows if row.kind in named and row.subject]
    )
    items = []
    for row in rows:
        actor = actors.get(row.actor_id) if row.actor_id else None
        items.append(
            NotificationItem(
                id=row.id,
                kind=row.kind,  # type: ignore[arg-type]
                created_at=row.created_at,
                read=row.read_at is not None,
                actor=player_ref(actor) if actor is not None and actor.normalized_handle else None,
                request_pending=(
                    row.kind == "friend_request"
                    and actor is not None
                    and viewer.state_with(actor.id) == "requested_you"
                )
                or (row.kind == "rematch" and row.game_id in waiting)
                or (row.kind == "team_invite" and row.actor_id in inviting)
                or (
                    row.kind == "table_invite" and row.subject in tables and tables[row.subject][1]
                ),
                messages=unread.get(row.actor_id, 0)
                if row.kind == "message" and row.actor_id
                else 0,
                award=award_of(row.kind, row.subject),
                game_id=(
                    row.game_id
                    if row.kind in ("rematch", "replay_shared", "coach_invite")
                    else None
                ),
                auction=auctions.get(row.id),
                table=tables[row.subject][0]
                if row.kind in named and row.subject in tables
                else None,
            )
        )
    return items


def table_notices(
    db: Session, user_id: UUID, codes: list[str]
) -> dict[str, tuple[TableNotice, bool]]:
    """The tables invitations name (v0.9.2), by code, each with whether the invitation still
    waits for the account: the table open, a player's seat free, and the account not seated."""
    if not codes:
        return {}
    # Imported here: api.tables imports this module.
    from api import table_profiles
    from api.tables import cutoff, rules_of

    found = list(db.scalars(select(GameTable).where(GameTable.code.in_(set(codes)))))
    seated: dict[UUID, set[UUID]] = {}
    for table_id, seat_user in db.execute(
        select(TableSeat.table_id, TableSeat.user_id).where(
            TableSeat.table_id.in_([table.id for table in found])
        )
    ):
        seated.setdefault(table_id, set()).add(seat_user)
    notices: dict[str, tuple[TableNotice, bool]] = {}
    for table in found:
        open_now = table.status == "open" and table.created_at >= cutoff()
        players = seated.get(table.id, set())
        free = table.seats - table.bots > len(players)
        shown = table_profiles.view(table_profiles.profile_of(table), rules_of(table))
        notices[table.code] = (
            TableNotice(
                code=table.code,
                format=table.format,  # type: ignore[arg-type]
                open=open_now,
                expectations=TableExpectations(
                    intent_name=shown.intent_name,
                    pace_name=shown.pace_name,
                    duration=shown.duration,
                    note=shown.note,
                    enforced=[rule.text for rule in shown.enforced_rules],
                )
                if shown is not None
                else None,
            ),
            open_now and free and user_id not in players,
        )
    return notices


def auction_notices(db: Session, rows: list[Notification]) -> dict[UUID, AuctionNotice]:
    """The auctions the auction house's notifications name (v0.6.0), by notification."""
    ids: dict[UUID, UUID] = {}
    for row in rows:
        try:
            ids[row.id] = UUID(row.subject or "")
        except ValueError:
            continue
    if not ids:
        return {}
    found = {
        auction.id: (auction, name, set_code, number)
        for auction, name, set_code, number in db.execute(
            select(Auction, CardConcept.name, CardPrinting.set_code, CardPrinting.collector_number)
            .join(CardPrinting, CardPrinting.id == Auction.printing_id)
            .join(CardConcept, CardConcept.id == Auction.concept_id)
            .where(Auction.id.in_(set(ids.values())))
        )
    }
    notices = {}
    for row in rows:
        entry = found.get(ids.get(row.id))  # type: ignore[arg-type]
        if entry is None:
            continue
        auction, name, set_code, number = entry
        price = (
            auction.sold_price
            if row.kind in ("auction_won", "auction_sold")
            else auction.current_bid
            if row.kind == "auction_outbid"
            else None
        )
        notices[row.id] = AuctionNotice(
            id=auction.id,
            name=name,
            set_code=set_code,
            collector_number=number,
            finish=auction.finish,  # type: ignore[arg-type]
            price=price,
        )
    return notices


def delete_social_of(db: Session, user_id: UUID) -> int:
    """An account's friendships and requests, blocks either way, and the notifications it received
    or caused; for deleting the account (api/accounts.py CLEANUPS). Returns the rows removed."""
    removed = 0
    for statement in (
        delete(Friendship).where(
            or_(Friendship.user_low == user_id, Friendship.user_high == user_id)
        ),
        delete(PlayerBlock).where(
            or_(PlayerBlock.blocker_id == user_id, PlayerBlock.blocked_id == user_id)
        ),
        delete(Notification).where(
            or_(Notification.user_id == user_id, Notification.actor_id == user_id)
        ),
    ):
        removed += db.execute(statement).rowcount  # type: ignore[attr-defined]
    return removed


# Routes: the search and profiles.


def escaped(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("/players", response_model=PlayerSearch)
def search_players(
    request: Request,
    principal: Active,
    db: Db,
    q: Annotated[SearchText, Query(description="A handle, or part of one; or an email address.")],
) -> PlayerSearch:
    """Players by handle (in part) or by email address (in full); never anyone's email."""
    text = without_nul(q)
    by_email = "@" in text
    if principal.user.kind != "sysop":
        limits_of(request).take(principal.user.id, email=by_email)
    viewer = viewer_of(db, principal)
    query = select(User).where(
        User.status == "active",
        User.kind == "player",
        User.id != principal.user.id,
    )
    if viewer.blocked_by:
        query = query.where(User.id.not_in(viewer.blocked_by))
    if by_email:
        query = (
            query.join(ExternalIdentity, ExternalIdentity.user_id == User.id)
            .where(
                User.email_searchable.is_(True),
                func.lower(ExternalIdentity.email) == text.lower(),
            )
            .distinct()
        )
        named = query.where(User.normalized_handle.is_not(None)).order_by(User.normalized_handle)
    else:
        wanted = text.casefold()
        pattern = escaped(wanted)
        named = query.where(User.normalized_handle.like(f"%{pattern}%", escape="\\")).order_by(
            case(
                (User.normalized_handle == wanted, 0),
                (User.normalized_handle.like(f"{pattern}%", escape="\\"), 1),
                else_=2,
            ),
            User.normalized_handle,
        )
    users = list(db.scalars(named.limit(SEARCH_RESULTS)))
    unnamed = None
    if by_email and not users:
        # Found, but with no handle and so no profile yet (v0.5.1): the owner's report of a whole
        # address that "found no one" was a player who had not finished the setup wizard.
        found = db.scalar(query.where(User.normalized_handle.is_(None)).limit(1))
        # One this account blocked stays out of sight, as a profile it cannot open would.
        if found is not None and found.id not in viewer.blocks:
            unnamed = UnnamedPlayer(id=found.id, friendship=viewer.state_with(found.id))
    return PlayerSearch(players=summaries(db, viewer, users), by_email=by_email, unnamed=unnamed)


@router.get("/players/{player_id}", response_model=PlayerProfile)
def player_profile(player_id: UUID, request: Request, principal: Active, db: Db) -> PlayerProfile:
    from api.cosmetics import badges_of, title_of

    user = visible_player(db, player_id)
    profile = profile_of(db, viewer_of(db, principal), user)
    return profile.model_copy(
        update={"title": title_of(db, request, user.id), "badges": badges_of(db, request, user.id)}
    )


# Friends.


@router.get("/friends", response_model=FriendList)
def friend_list(principal: Active, db: Db) -> FriendList:
    viewer = viewer_of(db, principal)
    others = list(
        db.scalars(
            select(User)
            .where(
                User.id.in_(list(viewer.friendships)),
                User.status == "active",
                User.normalized_handle.is_not(None),
            )
            .order_by(User.normalized_handle)
        )
    )
    shown = summaries(db, viewer, others)
    unnamed = db.scalars(
        select(User.id).where(
            User.id.in_(list(viewer.friendships)),
            User.status == "active",
            User.normalized_handle.is_(None),
        )
    )
    return FriendList(
        friends=[player for player in shown if player.friendship == "friends"],
        incoming=[player for player in shown if player.friendship == "requested_you"],
        outgoing=[player for player in shown if player.friendship == "requested"],
        waiting=sorted(
            (
                WaitingRequest(player_id=other, requested_at=viewer.friendships[other].created_at)
                for other in unnamed
                if viewer.state_with(other) == "requested"
            ),
            key=lambda request: request.requested_at,
        ),
    )


@router.put("/friends/{player_id}", response_model=PlayerProfile)
def add_friend(player_id: UUID, principal: Active, db: Db) -> PlayerProfile:
    """Add friend: a request, or the answer to theirs, which makes the two friends."""
    other = other_player(db, principal, player_id)
    befriend(db, principal.user, other)
    return profile_of(db, viewer_of(db, principal), other)


@router.put("/friends/waiting/{player_id}", response_model=UnnamedPlayer)
def ask_unnamed(player_id: UUID, principal: Active, db: Db) -> UnnamedPlayer:
    """Add friend to a player an email search found with no handle yet (v0.5.1): the request
    waits, unseen, until they choose one."""
    other = unnamed_player(db, principal, player_id, asking=True)
    befriend(db, principal.user, other)
    # They may have chosen their handle while this request was on its way: their announcement
    # could not see it, so it is told here.
    db.refresh(other)
    if other.normalized_handle:
        announce_waiting_requests(db, other, utcnow())
        db.commit()
    return UnnamedPlayer(id=other.id, friendship=viewer_of(db, principal).state_with(other.id))


def befriend(db: Session, me: User, other: User) -> None:
    """A request to the other player, or the answer to theirs, which makes the two friends."""
    if db.scalar(
        select(PlayerBlock.id).where(
            PlayerBlock.blocker_id == me.id, PlayerBlock.blocked_id == other.id
        )
    ):
        raise ApiError(409, "player_blocked", "You have blocked this player. Unblock them first.")
    now = utcnow()
    row = friendship_between(db, me.id, other.id)
    they_blocked = (
        db.scalar(
            select(PlayerBlock.id).where(
                PlayerBlock.blocker_id == other.id, PlayerBlock.blocked_id == me.id
            )
        )
        is not None
    )
    if row is None:
        waiting = db.scalar(
            select(func.count())
            .select_from(Friendship)
            .where(Friendship.requested_by == me.id, Friendship.status == "pending")
        )
        if (waiting or 0) >= PENDING_LIMIT:
            raise ApiError(
                429,
                "too_many_requests",
                f"{PENDING_LIMIT} of your friend requests are still waiting for an answer.",
            )
        low, high = pair(me.id, other.id)
        db.add(
            Friendship(
                user_low=low, user_high=high, requested_by=me.id, status="pending", created_at=now
            )
        )
        # A player who blocked this one never hears of the request; one with no handle yet hears
        # of it when they choose one (announce_waiting_requests).
        if (
            other.normalized_handle
            and not they_blocked
            and not notified_since(db, other.id, "friend_request", me.id, now - REQUEST_NOTICE_GAP)
        ):
            notify(db, other.id, "friend_request", me.id, now)
    elif row.status == "pending" and row.requested_by != me.id:
        row.status, row.accepted_at = "accepted", now
        # Their request is answered: its notification is read, and they hear of the answer.
        db.execute(
            update(Notification)
            .where(
                Notification.user_id == me.id,
                Notification.kind == "friend_request",
                Notification.actor_id == other.id,
                Notification.read_at.is_(None),
            )
            .values(read_at=now)
        )
        notify(db, other.id, "friend_accepted", me.id, now)
    db.commit()


def forget_requests(db: Session, recipient: UUID, actor: UUID) -> None:
    """A request that no longer waits takes its notification with it."""
    db.execute(
        delete(Notification).where(
            Notification.user_id == recipient,
            Notification.kind == "friend_request",
            Notification.actor_id == actor,
        )
    )


@router.delete("/friends/{player_id}", response_model=PlayerProfile)
def remove_friend(player_id: UUID, principal: Active, db: Db) -> PlayerProfile:
    """Withdraws a request, declines one, or ends a friendship. A request's notification stays,
    no longer waiting, so asking again within a day tells no one twice."""
    other = other_player(db, principal, player_id)
    unfriend(db, principal.user, other)
    return profile_of(db, viewer_of(db, principal), other)


@router.delete("/friends/waiting/{player_id}", response_model=UnnamedPlayer)
def withdraw_unnamed(player_id: UUID, principal: Active, db: Db) -> UnnamedPlayer:
    """Withdraws a request that waits for a player to choose a handle (v0.5.1), or ends what is
    between the two accounts while they have none."""
    other = unnamed_player(db, principal, player_id, asking=False)
    unfriend(db, principal.user, other)
    return UnnamedPlayer(id=other.id, friendship="none")


def unfriend(db: Session, me: User, other: User) -> None:
    """Withdraws a request, declines one, or ends a friendship, and with it (v0.5.1) an invitation
    to the Two-Headed Giant queue either sent the other."""
    # Imported here: api.social reaches api.resets, which imports api.queues.
    from api.queues import end_invitations

    row = friendship_between(db, me.id, other.id)
    if row is not None:
        if row.status == "pending" and row.requested_by == other.id:
            # Declined: answered, so read.
            db.execute(
                update(Notification)
                .where(
                    Notification.user_id == me.id,
                    Notification.kind == "friend_request",
                    Notification.actor_id == other.id,
                    Notification.read_at.is_(None),
                )
                .values(read_at=utcnow())
            )
        db.delete(row)
        end_invitations(db, me.id, other.id, utcnow())
        db.commit()


# Blocks.


@router.get("/me/blocks", response_model=list[BlockedPlayer])
def my_blocks(principal: Active, db: Db) -> list[BlockedPlayer]:
    rows = db.execute(
        select(PlayerBlock.created_at, User)
        .join(User, User.id == PlayerBlock.blocked_id)
        .where(PlayerBlock.blocker_id == principal.user.id, User.normalized_handle.is_not(None))
        .order_by(User.normalized_handle)
    ).all()
    return [BlockedPlayer(player=player_ref(user), blocked_at=at) for at, user in rows]


@router.put("/blocks/{player_id}", response_model=PlayerProfile)
def block_player(player_id: UUID, principal: Active, db: Db) -> PlayerProfile:
    """Blocks a player: any friendship or request between the two ends, and since v0.5.1 any
    invitation to the Two-Headed Giant queue either sent the other."""
    from api.queues import end_invitations  # Imported here: see unfriend.

    me = principal.user
    other = other_player(db, principal, player_id)
    existing = db.scalar(
        select(PlayerBlock.id).where(
            PlayerBlock.blocker_id == me.id, PlayerBlock.blocked_id == other.id
        )
    )
    if existing is None:
        db.add(PlayerBlock(blocker_id=me.id, blocked_id=other.id, created_at=utcnow()))
        row = friendship_between(db, me.id, other.id)
        if row is not None:
            db.delete(row)
        # The notifications they caused here go, and so does a request of this account's that
        # waited for them; what they were told before stays theirs.
        db.execute(
            delete(Notification).where(
                Notification.user_id == me.id, Notification.actor_id == other.id
            )
        )
        forget_requests(db, other.id, me.id)
        end_invitations(db, me.id, other.id, utcnow())
        db.commit()
    return profile_of(db, viewer_of(db, principal), other)


@router.delete("/blocks/{player_id}", response_model=PlayerProfile)
def unblock_player(player_id: UUID, principal: Active, db: Db) -> PlayerProfile:
    """Unblocks a player. A request they sent while blocked is dropped, so nothing old surfaces."""
    me = principal.user
    other = other_player(db, principal, player_id)
    found = db.scalar(
        select(PlayerBlock).where(
            PlayerBlock.blocker_id == me.id, PlayerBlock.blocked_id == other.id
        )
    )
    if found is not None:
        db.delete(found)
        row = friendship_between(db, me.id, other.id)
        if row is not None and row.status == "pending" and row.requested_by == other.id:
            db.delete(row)
        db.commit()
    return profile_of(db, viewer_of(db, principal), other)


# Privacy settings.


def privacy_of(user: User) -> PrivacySettings:
    return PrivacySettings(
        presence_visibility=user.presence_visibility,  # type: ignore[arg-type]
        appear_offline=user.appear_offline,
        email_searchable=user.email_searchable,
    )


@router.get("/me/privacy", response_model=PrivacySettings)
def my_privacy(principal: Active) -> PrivacySettings:
    return privacy_of(principal.user)


@router.patch("/me/privacy", response_model=PrivacySettings)
def change_privacy(body: PrivacyUpdate, principal: Active, db: Db) -> PrivacySettings:
    user = principal.user
    for name, value in body.model_dump(exclude_none=True).items():
        setattr(user, name, value)
    user.updated_at = utcnow()
    db.commit()
    return privacy_of(user)


# Presence and notifications.


@router.post("/presence", response_model=CheckedIn)
def check_in(body: CheckIn, principal: Active, db: Db) -> CheckedIn:
    """The app's check-in, from each open tab every CHECK_IN_SECONDS. It is not activity: it never
    holds off the session's idle limit (identity.BACKGROUND_PATHS)."""
    user = principal.user
    now = utcnow()
    # Locked, so two tabs checking in at once announce the account once.
    db.refresh(user, with_for_update=True)
    came_online = not online(user, now)
    user.presence_at = now
    if not body.idle:
        user.active_at = now
    if came_online and not user.appear_offline and user.normalized_handle:
        announce_online(db, user, now)
    db.commit()
    newest = db.scalar(
        select(func.max(Notification.created_at)).where(Notification.user_id == user.id)
    )
    fresh: list[NotificationItem] = []
    if body.since is not None:
        rows = list(
            db.scalars(
                select(Notification)
                .where(
                    Notification.user_id == user.id,
                    Notification.read_at.is_(None),
                    Notification.created_at > body.since,
                )
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(FRESH_LIMIT)
            )
        )
        fresh = items_of(db, viewer_of(db, principal), rows) if rows else []
    # Imported here: api.chat imports this module.
    from api.chat import unread_total

    return CheckedIn(
        unread=unread_of(db, user.id),
        messages_unread=unread_total(db, user.id),
        newest=newest,
        fresh=fresh,
        draining=draining(db),
    )


@router.get("/notifications", response_model=NotificationPage)
def notifications(
    principal: Active,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> NotificationPage:
    """The account's notifications, newest first; the bell shows the first few."""
    query = select(Notification).where(Notification.user_id == principal.user.id)
    if cursor:
        moment, row_id = decode_cursor(cursor)
        query = query.where(
            or_(
                Notification.created_at < moment,
                (Notification.created_at == moment) & (Notification.id < row_id),
            )
        )
    rows = list(
        db.scalars(
            query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit + 1)
        )
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return NotificationPage(
        items=items_of(db, viewer_of(db, principal), rows),
        unread=unread_of(db, principal.user.id),
        next=encode_cursor(rows[-1].created_at, rows[-1].id) if more and rows else None,
    )


@router.post("/notifications/read", response_model=Unread)
def read_notifications(body: NotificationsRead, principal: Active, db: Db) -> Unread:
    """Marks the account's unread notifications read, up to a time or all of them."""
    statement = (
        update(Notification)
        .where(Notification.user_id == principal.user.id, Notification.read_at.is_(None))
        .values(read_at=utcnow())
    )
    if body.up_to is not None:
        statement = statement.where(Notification.created_at <= body.up_to)
    db.execute(statement)
    db.commit()
    return Unread(unread=unread_of(db, principal.user.id))
