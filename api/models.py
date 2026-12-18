"""Relational model. Later milestones add domain-specific tables."""

from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    false,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JsonType = JSON().with_variant(JSONB(), "postgresql")
# A JSON column whose None is SQL NULL rather than JSON null (v1.0.6), so `IS NULL` finds it.
NullableJson = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
SYSOP_ONLY = text("kind = 'sysop'")


class UtcDateTime(TypeDecorator[datetime]):
    """A timezone-aware timestamp. SQLite drops the zone, so values read back are marked UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value: Any, dialect: Any) -> datetime | None:
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value  # type: ignore[no-any-return]


class Base(DeclarativeBase):
    pass


class User(Base):
    """An application account. Google users are players; one row is SysOp, the local root. A
    deleted account (v0.4.1, api/accounts.py) keeps its row as "Deleted player", for the records
    that refer to it."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("kind IN ('player', 'sysop')", name="ck_users_kind"),
        CheckConstraint(
            "status IN ('active', 'pending', 'denied', 'disabled', 'banned', 'deleted')",
            name="ck_users_status",
        ),
        CheckConstraint(
            "onboarding IN ('handle', 'starters', 'complete')", name="ck_users_onboarding"
        ),
        CheckConstraint(
            "tutorial IN ('choose', 'demo', 'overview', 'setup', 'tour_shop', 'tour_auctions', "
            "'tour_decks', 'tour_play', 'done')",
            name="ck_users_tutorial",
        ),
        CheckConstraint(
            "tutorial_path IS NULL OR tutorial_path IN ('beginner', 'novice', 'advanced')",
            name="ck_users_tutorial_path",
        ),
        CheckConstraint("privilege_version >= 0", name="ck_users_privilege_version"),
        CheckConstraint(
            "presence_visibility IN ('friends', 'everyone')", name="ck_users_presence_visibility"
        ),
        Index(
            "uq_users_one_sysop",
            "kind",
            unique=True,
            postgresql_where=SYSOP_ONLY,
            sqlite_where=SYSOP_ONLY,
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # Chosen at onboarding (AUTH05); unique case-insensitively through the normalized form.
    normalized_handle: Mapped[str | None] = mapped_column(String(32), unique=True)
    handle: Mapped[str | None] = mapped_column(String(32))
    display_name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(16), default="player")
    # active; banned (v1.0.2: SysOp or an administrator barred it, for a time or for good);
    # disabled; deleted. pending and denied are from before v1.0.2, when a new account waited
    # for approval: the site has been open to everyone since, and none are made.
    status: Mapped[str] = mapped_column(String(16), default="active")
    # A ban's end (v1.0.2); null while the ban has none. The ban lifts itself once it passes.
    banned_until: Mapped[datetime | None] = mapped_column(UtcDateTime())
    ban_reason: Mapped[str | None] = mapped_column(Text)
    onboarding: Mapped[str] = mapped_column(String(16), default="handle")
    # The first-time tutorial (v0.8.4, api/tutorial.py): the path chosen, the stage reached, and
    # whether the player skipped the rest of it.
    tutorial: Mapped[str] = mapped_column(String(16), default="choose")
    tutorial_path: Mapped[str | None] = mapped_column(String(16))
    tutorial_skipped: Mapped[bool] = mapped_column(default=False)
    avatar: Mapped[str] = mapped_column(String(32), default="sigil")
    locale: Mapped[str] = mapped_column(String(16), default="en")
    preferences: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # Argon2id, SysOp only. Google players never hold a password here.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    # Raised on every role or status change; sessions issued before it are rotated (AUTH03).
    privilege_version: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # The Planeswalker the account is allied with (content/planeswalkers.json), and since when.
    alliance: Mapped[str | None] = mapped_column(String(48))
    alliance_since: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # The two starter decks chosen at onboarding, by ID; null until chosen.
    starter_decks: Mapped[list[str] | None] = mapped_column(JsonType)
    # When the account was deleted (v0.4.1); its status is then deleted for good.
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # When SysOp last reset the account to a new one's state (v0.4.5, api/resets.py): its library
    # and its packs count only what came after.
    reset_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # Presence (v0.4.3, api/social.py): the app's latest check-in from any tab, and the latest
    # from a tab its player was using.
    presence_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    active_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # Privacy settings (v0.4.3): who sees the presence (friends or everyone), appearing offline,
    # and being found by an email address typed in full.
    presence_visibility: Mapped[str] = mapped_column(String(16), default="friends")
    appear_offline: Mapped[bool] = mapped_column(default=False)
    email_searchable: Mapped[bool] = mapped_column(default=True)
    # The campaign's cosmetics in use (v0.8.8, api/cosmetics.py): a card back's slug and a title's,
    # each shown only while the reward stays earned.
    card_back: Mapped[str | None] = mapped_column(String(48))
    title: Mapped[str | None] = mapped_column(String(48))


class ExternalIdentity(Base):
    """Google identity, keyed by issuer and subject, never email (AUTH01). Email stays private."""

    __tablename__ = "external_identities"
    __table_args__ = (UniqueConstraint("issuer", "subject"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    issuer: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320))
    email_verified: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    last_login_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class UserSession(Base):
    """A server-side session. The browser holds only a random token; the row holds its hash."""

    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint("kind IN ('google', 'sysop')", name="ck_sessions_kind"),
        CheckConstraint("privilege_version >= 0", name="ck_sessions_privilege_version"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    csrf_token: Mapped[str] = mapped_column(String(64))
    privilege_version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    # When the person last proved who they are; a rotated session keeps it.
    authenticated_at: Mapped[datetime] = mapped_column(UtcDateTime())
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime())
    idle_expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    absolute_expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    revoked_reason: Mapped[str | None] = mapped_column(String(32))
    source_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(256))


class RoleGrant(Base):
    """Granted roles beyond player, which every active account holds (AUTH06)."""

    __tablename__ = "role_grants"
    __table_args__ = (
        UniqueConstraint("user_id", "role"),
        CheckConstraint("role IN ('moderator', 'administrator')", name="ck_role_grants_role"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    granted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(UtcDateTime())


class AuditEvent(Base):
    """Append-only administrative and security record. PostgreSQL refuses updates and deletes."""

    __tablename__ = "audit_events"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    target_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    source_address: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)


class LoginChallenge(Base):
    """One Google sign-in attempt. Its nonce goes into the ID token; the browser holds the secret
    that hashes to it, and a successful sign-in consumes it, so a token cannot be replayed."""

    __tablename__ = "login_challenges"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    nonce: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class Game(Base):
    """A game the API started in the engine. Its id is the engine's game id. The engine holds the
    game itself, in memory; the seat tokens live only in the API process, so a game still active
    when the API restarts is asked for again (v0.9.9). A practice game seats one player against
    bots; a table game (v0.4.0) seats every player of a human table. A game its player saved
    (v1.0.0, api/saves.py) is ``saved``: it runs nowhere, has no end yet, and counts as nobody's
    running game until it is resumed (active again) or its save ends (interrupted)."""

    __tablename__ = "games"
    __table_args__ = (
        CheckConstraint("kind IN ('practice', 'table')", name="ck_games_kind"),
        CheckConstraint(
            "format IN ('legacy', 'commander', 'two_headed_giant', 'kings_table')",
            name="ck_games_format",
        ),
        CheckConstraint(
            "status IN ('active', 'finished', 'interrupted', 'saved')", name="ck_games_status"
        ),
        CheckConstraint("(match_id IS NULL) = (match_game IS NULL)", name="ck_games_match"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), default="practice")
    format: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    bot_skill: Mapped[int]
    turn_cap: Mapped[int]
    # The engine's result, when the game finished: kind, winner_seat, winner_seats (v0.5.0: the
    # winning team in Two-Headed Giant), draw, turns, conceded_seats.
    result: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # What the game started under: the catalog revision and the format's version (T17).
    catalog_revision_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    format_version: Mapped[int | None]
    # The best-of-three match it is a game of (v0.5.0, api/matches.py), and its number there.
    match_id: Mapped[UUID | None] = mapped_column(ForeignKey("matches.id"), index=True)
    match_game: Mapped[int | None]
    # A practice game's request (v0.5.0, api/rematches.py), for its rematch: the same format, decks,
    # bots, skill, turn cap and rules. Null for a table's game and for games before v0.5.0.
    settings: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # Its mode (v0.9.10, api/modes.py): practice or table from its kind when it is made, campaign
    # once a campaign duel links it. Old games were given theirs by migration 0045.
    mode: Mapped[str | None] = mapped_column(
        String(16),
        default=lambda context: context.get_current_parameters().get("kind") or "practice",
    )
    # What it earned its players and what it did not, and why, as it ended (v0.9.10).
    eligibility: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # Passive bots for SysOp (v0.8.6) and administrators (v0.8.7): the switch as it stands, and
    # whether it was ever on. Until v0.9.7 that kept the game's end from paying anything out;
    # since then it is a record only, and the game counts as any other.
    bots_passive: Mapped[bool] = mapped_column(default=False, server_default=false())
    passive_bots_used: Mapped[bool] = mapped_column(default=False, server_default=false())
    # King's Table (v0.8.7, api/kings_table.py): the settings it started with, as the engine took
    # them ({deck_format, life, king_attacks_anyone}, and since v0.9.7 guarded_kings, the house
    # rule's mirror since v1.1.0). Null in other formats.
    kings_table: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # The Rule Zero profile its table's players were ready under when it started (v0.9.12,
    # api/table_profiles.py), copied from the table: the game keeps what was agreed, whatever
    # the table becomes. Null for a game of no table, or of a table with no profile.
    table_profile: Mapped[dict[str, object] | None] = mapped_column(JsonType)


class GameSave(Base):
    """A game saved to be played on later (v1.0.0, api/saves.py; docs/games.md): one row each time
    a game is saved. While ``ended_at`` is null the save is open: its game is ``saved`` and waits
    in the engine's recording until ``expires_at``. It ends when it is resumed, discarded by its
    player, runs out, or cannot be given back: by an upgrade (a recording is played on only by
    the engine build that made it, ``engine_build``) or because the recording is gone. A game has
    at most one open save."""

    __tablename__ = "game_saves"
    __table_args__ = (
        CheckConstraint(
            "ended_reason IS NULL OR ended_reason IN "
            "('resumed', 'discarded', 'expired', 'upgrade', 'unrecoverable', 'account')",
            name="ck_game_saves_ended_reason",
        ),
        CheckConstraint("(ended_at IS NULL) = (ended_reason IS NULL)", name="ck_game_saves_ended"),
        Index(
            "uq_game_saves_open",
            "game_id",
            unique=True,
            postgresql_where=text("ended_at IS NULL"),
            sqlite_where=text("ended_at IS NULL"),
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    saved_at: Mapped[datetime] = mapped_column(UtcDateTime())
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    # The engine build that holds the game: no other can play it on.
    engine_build: Mapped[str] = mapped_column(String(64))
    # The game's turn as it was saved, for the list; null when the last view did not say.
    turn: Mapped[int | None]
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    ended_reason: Mapped[str | None] = mapped_column(String(16))


class TableFit(Base):
    """A player's answer, after a table's game, to how the table fit what its Rule Zero profile
    described (v1.0.0, api/table_fit.py; docs/tables.md): as described, stronger or weaker. One
    a player a game, kept with the kind of game the profile named. Read by nobody but the site's
    numbers (the owner's decision 25, 2026-11-15): it rates no player and no host, and no route
    shows one account's answer to another."""

    __tablename__ = "table_fit"
    __table_args__ = (
        UniqueConstraint("game_id", "user_id", name="uq_table_fit_answer"),
        CheckConstraint("fit IN ('as_described', 'stronger', 'weaker')", name="ck_table_fit_fit"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    fit: Mapped[str] = mapped_column(String(16))
    intent: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class ReplayMark(Base):
    """A reader's own marks on a game's replay (v1.0.0, api/replays.py; docs/replays.md): a
    bookmark at one of the game's events (``seq``, the event's number) with a label and a note,
    or, at ``seq`` 0, the reader's note on the game as a whole. The account's alone: nobody else
    reads them, a shared replay carries none of them, and they go with the game's events (90 days
    after the game) and with the account."""

    __tablename__ = "replay_marks"
    __table_args__ = (
        UniqueConstraint("user_id", "game_id", "seq", name="uq_replay_marks_place"),
        CheckConstraint("seq >= 0", name="ck_replay_marks_seq"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), index=True)
    seq: Mapped[int]
    # The turn the marked event was in, kept so that the list reads without the events.
    turn: Mapped[int | None]
    label: Mapped[str] = mapped_column(String(80), default="", server_default="")
    note: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class AccessGrant(Base):
    """Access one account gives another, for a while (v0.9.10, api/access.py; docs/access.md): to
    use a deck it owns, to watch or replay a game, to see a seat's hand, to a group or a league's
    pool, to cards in the sandbox. Never ownership: a grant is read where access is decided, never
    copied into a library or a game, so a revoked or expired grant takes nothing out of a game
    that started under it. A grant that needs its subject's consent waits for it; each change is
    audited."""

    __tablename__ = "access_grants"
    __table_args__ = (
        CheckConstraint(
            "resource_kind IN ('deck', 'spectator', 'replay', 'hand', 'group', 'pool', 'sandbox')",
            name="ck_access_grants_resource_kind",
        ),
        CheckConstraint(
            "consent IN ('given', 'offered', 'accepted', 'declined')",
            name="ck_access_grants_consent",
        ),
        Index("ix_access_grants_subject", "subject_id", "resource_kind", "resource_id"),
        Index("ix_access_grants_grantor", "grantor_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    grantor_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    subject_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    resource_kind: Mapped[str] = mapped_column(String(16))
    # The deck's, the game's, the group's or the pool's id; none for the sandbox.
    resource_id: Mapped[UUID | None]
    # What within it: a seat ({"seat": 2}), the games a deck may be played in, a card list.
    scope: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # given: the grantor's own (a seat's hand shown to a coach); offered, then accepted or
    # declined: one its subject must take (a deck lent).
    consent: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    answered_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    revoked_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))


class GameEventRow(Base):
    """A game's structured event (v0.9.10, api/events.py; docs/engine/events.md): what happened, as
    the engine numbered it, kept for timelines, replays and spectators past the game's recording.
    The event is stored whole, with who may see each object it names; it is shown only through the
    perspective filter. Kept EVENT_RETENTION_DAYS after the game, then swept by the daily job.
    Written by the games' hub as the game goes on; replaced whole when the engine took the game up
    again (a new epoch) and made its later events anew."""

    __tablename__ = "game_events"
    __table_args__ = (
        Index("ix_game_events_game_id_turn", "game_id", "turn"),
        Index("ix_game_events_game_id_type", "game_id", "type"),
    )
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    # How many times the engine had taken the game up when it made the event.
    epoch: Mapped[int] = mapped_column(SmallInteger)
    turn: Mapped[int]
    type: Mapped[str] = mapped_column(String(32))
    event: Mapped[dict[str, object]] = mapped_column(JsonType)


class GameSeat(Base):
    """A seat in a game: a human seat's owner, or a bot, and its deck."""

    __tablename__ = "game_seats"
    __table_args__ = (
        UniqueConstraint("game_id", "seat"),
        CheckConstraint("player IN ('human', 'bot')", name="ck_game_seats_player"),
        CheckConstraint("(player = 'human') = (user_id IS NOT NULL)", name="ck_game_seats_owner"),
        CheckConstraint(
            "left_reason IS NULL OR left_reason IN ('conceded', 'removed', 'eliminated')",
            name="ck_game_seats_left",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), index=True)
    seat: Mapped[int]
    player: Mapped[str] = mapped_column(String(8))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    # A fixture deck's name, or "custom" for a deck list.
    deck: Mapped[str] = mapped_column(String(64))
    # The deck list's cards and commanders, as sent to the engine; null for fixture decks.
    deck_list: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # The player's deck revision the seat played, bound for good (DECK01).
    deck_revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("deck_revisions.id"))
    # A human seat out of a game that went on without it (v0.4.0): when, and why (it conceded,
    # the other players removed it while it was away, or it lost). Such a seat no longer counts
    # against its player's limit of running games.
    left_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    left_reason: Mapped[str | None] = mapped_column(String(16))


# A table's seats: two to four, at least two of them players', or King's Table's six (v0.8.7), at
# least one a player's.
TABLE_SEATS = (
    "bots >= 0 AND ((format = 'kings_table' AND seats = 6 AND seats - bots >= 1) OR "
    "(format <> 'kings_table' AND seats BETWEEN 2 AND 4 AND seats - bots >= 2))"
)


class GameTable(Base):
    """A human table (v0.4.0): the lobby where players take seats with their own decks, then the
    game it started. It is reached by its code: listed in the lobby when public, by its invite link
    alone when private. Bots fill the seats after the players', or since v0.5.1 at a Two-Headed
    Giant table the seats its teams leave them (bot_seats), and since v0.8.7 at a King's Table
    table the seats the host chooses (bot_seats)."""

    __tablename__ = "game_tables"
    __table_args__ = (
        CheckConstraint(
            "format IN ('legacy', 'commander', 'two_headed_giant', 'kings_table')",
            name="ck_game_tables_format",
        ),
        CheckConstraint("visibility IN ('public', 'private')", name="ck_game_tables_visibility"),
        CheckConstraint(
            "spectators IN ('nobody', 'invited', 'anyone')", name="ck_game_tables_spectators"
        ),
        CheckConstraint("status IN ('open', 'started', 'closed')", name="ck_game_tables_status"),
        # King's Table (v0.8.7) seats six, at least one of them a player's.
        CheckConstraint(TABLE_SEATS, name="ck_game_tables_seats"),
        CheckConstraint(
            "best_of IN (1, 3) AND (best_of = 1 OR format = 'legacy')",
            name="ck_game_tables_best_of",
        ),
        # The lobby's search by a table's Rule Zero profile (v0.9.12).
        Index("ix_game_tables_status_intent", "status", "intent"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # Unguessable: the invite link's code.
    code: Mapped[str] = mapped_column(String(32), unique=True)
    host_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    format: Mapped[str] = mapped_column(String(16))
    visibility: Mapped[str] = mapped_column(String(16))
    # Who may watch its game (v1.0.0, api/spectators.py): nobody, the friends its players
    # invited, or anyone (a public table's alone). Its host's, while the table is open: the
    # engine is told how far behind spectators watch as the game starts.
    spectators: Mapped[str] = mapped_column(String(8), default="nobody", server_default="nobody")
    # Every seat, bots included; the players' seats come first, unless bot_seats says otherwise.
    seats: Mapped[int]
    bots: Mapped[int]
    # The seats bots fill (v0.5.1), when they are not the last ones: at a Two-Headed Giant table,
    # where seats 0 and 1 play seats 2 and 3, a bot may be either team's, and at a King's Table
    # table (v0.8.7) any seat the host chooses. Null: the last bots seats.
    bot_seats: Mapped[list[int] | None] = mapped_column(JsonType)
    bot_skill: Mapped[int]
    turn_cap: Mapped[int]
    # The host's rules (v0.4.5): whether its decks may hold cards banned in the format, and cards
    # not legal in it. Both is casual, neither tournament rules.
    allow_banned: Mapped[bool] = mapped_column(default=True)
    allow_not_legal: Mapped[bool] = mapped_column(default=True)
    # And since v0.6.2 whether they may hold cards the engine plays as stand-ins.
    allow_stand_in: Mapped[bool] = mapped_column(default=True)
    # A starter-deck table (v1.0.0, api/starter_tables.py): each player sits down with a starter
    # deck bought for it, which plays as it came.
    starter: Mapped[bool] = mapped_column(default=False, server_default=false())
    # Best of one game, or (v0.5.0, Legacy only) of three: a match with sideboarding between games.
    best_of: Mapped[int] = mapped_column(default=1)
    # open (the lobby), started (its game holds the rest) or closed (the host left).
    status: Mapped[str] = mapped_column(String(16), index=True)
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # Made by the public queue (v0.5.0, api/queues.py), or a rematch of such a table: started at
    # once, never in the lobby, casual. Its players go back to the queue, not the lobby.
    queued: Mapped[bool] = mapped_column(default=False)
    # Two-Headed Giant (v0.5.1): the players who stay on a team at this table until it closes, by
    # user id, because cards their deck shares with a teammate's were named here. Null for none.
    kept_teams: Mapped[dict[str, int] | None] = mapped_column(JsonType)
    # King's Table (v0.8.7, api/kings_table.py): the host's settings, which the game takes when it
    # starts ({deck_format, life, king_attacks_anyone}). Null in other formats.
    kings_table: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # Ward 15 (v0.9.6): a table the campaign opened for its player's court with friends as their
    # Generals ({campaign_id, encounter, user_id, challenge}). Null for every other table.
    campaign: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # The host's Rule Zero profile (v0.9.12, api/table_profiles.py): what kind of game the table
    # is for, in the host's words, and the restrictions the server enforces on its decks. Null:
    # none, as every table before v0.9.12. What the lobby searches by is kept beside it.
    profile: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # How often the host changed the profile since the table opened (v1.0.0): a seat that last
    # saw fewer changes (table_seats.profile_seen) says so before it gets ready again.
    profile_changes: Mapped[int] = mapped_column(default=0, server_default="0")
    intent: Mapped[str | None] = mapped_column(String(16))
    pace: Mapped[str | None] = mapped_column(String(16))
    duration: Mapped[int | None] = mapped_column(SmallInteger)


class TableSeat(Base):
    """A player's seat at a table in the lobby, with the deck they will play."""

    __tablename__ = "table_seats"
    __table_args__ = (UniqueConstraint("table_id", "seat"), UniqueConstraint("table_id", "user_id"))
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    table_id: Mapped[UUID] = mapped_column(ForeignKey("game_tables.id"), index=True)
    seat: Mapped[int]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    deck_id: Mapped[UUID] = mapped_column(ForeignKey("decks.id"))
    # The revision of the deck the seat is bound to (v0.5.1), checked against the player's library
    # as they chose it, got ready or the game started: what a Two-Headed Giant team's decks are
    # compared by, never a draft. Null for the seats the queue and rematches make, started at
    # once, and for those from before v0.5.1.
    deck_revision_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("deck_revisions.id"), index=True
    )
    ready: Mapped[bool] = mapped_column(default=False)
    # The table's profile changes this seat's player has seen (v1.0.0): all of them as they sat
    # down, and again each time they acknowledge a change as they get ready.
    profile_seen: Mapped[int] = mapped_column(default=0, server_default="0")
    joined_at: Mapped[datetime] = mapped_column(UtcDateTime())


class TableInvite(Base):
    """A friend invited to an open table by one of its players (v0.9.2). The invited player sees
    the table in the lobby, private or not, and among their friends' tables; no seat is held.
    One per player and table: inviting again sends no second notice."""

    __tablename__ = "table_invites"
    __table_args__ = (UniqueConstraint("table_id", "user_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    table_id: Mapped[UUID] = mapped_column(ForeignKey("game_tables.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    invited_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class TableSpectator(Base):
    """A friend invited to watch a table's game by one of its players (v1.0.0,
    api/spectators.py). One per player and table. The table's host removes any, the player who
    invited one withdraws it, and a spectator leaves: the row goes, and with it the access."""

    __tablename__ = "table_spectators"
    __table_args__ = (UniqueConstraint("table_id", "user_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    table_id: Mapped[UUID] = mapped_column(ForeignKey("game_tables.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    invited_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class Match(Base):
    """A best-of-three Legacy match (v0.5.0, api/matches.py): games of its own, each an engine game
    linked here with its number, until a player has two game wins. Between games its players
    sideboard; the loser of a game chooses to play or draw the next one."""

    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("kind IN ('practice', 'table')", name="ck_matches_kind"),
        CheckConstraint("format IN ('legacy', 'commander')", name="ck_matches_format"),
        CheckConstraint("best_of = 3", name="ck_matches_best_of"),
        CheckConstraint(
            "status IN ('playing', 'sideboarding', 'finished', 'closed')", name="ck_matches_status"
        ),
        CheckConstraint(
            "end_reason IS NULL OR end_reason IN ('games', 'conceded', 'removed', 'closed', "
            "'failed')",
            name="ck_matches_end_reason",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # The kind of its games: a practice match against a bot, or a human table's.
    kind: Mapped[str] = mapped_column(String(16))
    format: Mapped[str] = mapped_column(String(16))
    best_of: Mapped[int] = mapped_column(default=3)
    # playing (a game runs), sideboarding (between games), finished (a winner or a draw), or
    # closed (ended without a result: a game closed or timed out, or the next could not start).
    status: Mapped[str] = mapped_column(String(16), index=True)
    created_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # What every game of the match starts with, as its first did. A table's match is the one of
    # the game the table started (game_tables.game_id).
    bot_skill: Mapped[int]
    turn_cap: Mapped[int]
    idle_timeout_seconds: Mapped[int | None]
    # The game in play, or while sideboarding the next one.
    game_number: Mapped[int] = mapped_column(default=1)
    # Who chooses to play or draw the next game (the last game's loser), and the seat that plays
    # first as chosen; both None for the first game, where the engine draws who chooses.
    chooser_seat: Mapped[int | None]
    starting_seat: Mapped[int | None]
    # When sideboarding ends: the next game then starts with every deck as it is arranged.
    sideboard_until: Mapped[datetime | None] = mapped_column(UtcDateTime())
    winner_seat: Mapped[int | None]
    draw: Mapped[bool] = mapped_column(default=False)
    # games (game wins decided it), conceded, removed (away), closed or failed.
    end_reason: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class MatchPlayer(Base):
    """A seat in a match (v0.5.0), the same in each of its games. A player's arrangement of their
    bound deck revision between main deck and sideboard is theirs alone: no answer about the match
    shows it to anyone else, SysOp apart."""

    __tablename__ = "match_players"
    __table_args__ = (
        UniqueConstraint("match_id", "seat"),
        CheckConstraint("player IN ('human', 'bot')", name="ck_match_players_player"),
        CheckConstraint(
            "(player = 'human') = (user_id IS NOT NULL)", name="ck_match_players_owner"
        ),
        CheckConstraint(
            "left_reason IS NULL OR left_reason IN ('conceded', 'removed')",
            name="ck_match_players_left",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    match_id: Mapped[UUID] = mapped_column(ForeignKey("matches.id"), index=True)
    seat: Mapped[int]
    player: Mapped[str] = mapped_column(String(8))
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    # The player's deck revision bound at the match's start (DECK01): every game plays its cards.
    deck_revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("deck_revisions.id"))
    # A seat that never sideboards (a bot, a fixture deck, SysOp's deck list): the deck as the
    # engine took it for the first game, {"deck": name} or {"deck_list": ...}.
    engine_deck: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # The revision's main deck and sideboard as the player arranged them for the next game:
    # {"main": [{card_id, printing_id, quantity}], "sideboard": [...]}.
    arrangement: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    ready: Mapped[bool] = mapped_column(default=False)
    game_wins: Mapped[int] = mapped_column(default=0)
    # Out of the match: conceded it, or removed from one of its games while away.
    left_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    left_reason: Mapped[str | None] = mapped_column(String(16))


class QueueEntry(Base):
    """A player's place in a public queue (v0.5.0, api/queues.py), one row per account: waiting
    with one of their decks, or what became of their last wait (the game it found, or why they were
    taken out). A queue is a format and a number of seats; it seats its players in the order they
    joined. A row being made into a game is starting, which no other match may take. Since v0.5.1
    two friends wait in the Two-Headed Giant queue as a team: the one who invites is inviting until
    the other accepts, then each row names the other (partner_id), and the two are never split."""

    __tablename__ = "queue_entries"
    __table_args__ = (
        CheckConstraint(
            "format IN ('legacy', 'commander', 'two_headed_giant')",
            name="ck_queue_entries_format",
        ),
        CheckConstraint("seats BETWEEN 2 AND 4", name="ck_queue_entries_seats"),
        CheckConstraint(
            "best_of IN (1, 3) AND (best_of = 1 OR format = 'legacy')",
            name="ck_queue_entries_best_of",
        ),
        CheckConstraint(
            "status IN ('inviting', 'waiting', 'starting', 'matched', 'left', 'refused')",
            name="ck_queue_entries_status",
        ),
        # One queue's waiting players, in the order they joined.
        Index("ix_queue_entries_queue", "format", "seats", "status", "joined_at"),
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    format: Mapped[str] = mapped_column(String(16))
    seats: Mapped[int]
    # Legacy's best-of-three queue (v0.5.0, api/matches.py) is a queue of its own.
    best_of: Mapped[int] = mapped_column(default=1)
    deck_id: Mapped[UUID] = mapped_column(ForeignKey("decks.id"))
    # Wait for players only: bots never fill this player's game.
    humans_only: Mapped[bool] = mapped_column(default=False)
    # The friend this player waits with as a team (v0.5.1, Two-Headed Giant): the one invited
    # while inviting, then each of the two rows names the other.
    partner_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))
    joined_at: Mapped[datetime] = mapped_column(UtcDateTime())
    # When the player's app last asked about their place: one that stops asking has left.
    seen_at: Mapped[datetime] = mapped_column(UtcDateTime())
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    # Why the player was taken out (refused, left), or why their match waits (games_busy), with
    # the words the player sees.
    reason: Mapped[str | None] = mapped_column(String(32))
    message: Mapped[str | None] = mapped_column(Text)


class Rematch(Base):
    """A rematch of a finished game (v0.5.0, api/rematches.py), at most one a game. A practice
    game's starts at once. A table's is offered to its players still there, and starts when every
    one of them accepts; one who declines, or an offer nobody finishes answering in time, ends
    it."""

    __tablename__ = "rematches"
    __table_args__ = (
        CheckConstraint(
            "status IN ('open', 'starting', 'started', 'declined', 'lapsed', 'failed')",
            name="ck_rematches_status",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), unique=True)
    proposed_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime())
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    next_game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    declined_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    # Why it failed, in words every player may see: whose deck or game stopped it, never a card.
    message: Mapped[str | None] = mapped_column(Text)


class RematchPlayer(Base):
    """A player a table's rematch asks, by their seat in the finished game, and their answer."""

    __tablename__ = "rematch_players"
    __table_args__ = (
        UniqueConstraint("rematch_id", "seat"),
        UniqueConstraint("rematch_id", "user_id"),
        CheckConstraint("answer IS NULL OR answer IN ('yes', 'no')", name="ck_rematch_players"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    rematch_id: Mapped[UUID] = mapped_column(ForeignKey("rematches.id"), index=True)
    seat: Mapped[int]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    answer: Mapped[str | None] = mapped_column(String(8))
    answered_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class CardImage(Base):
    """What Scryfall answered for a card name: the printing and face whose image is cached on
    disk, or that it knows no such card (tokens, unknown names)."""

    __tablename__ = "card_images"
    __table_args__ = (
        CheckConstraint("status IN ('found', 'missing')", name="ck_card_images_status"),
        CheckConstraint(
            "(status = 'found') = (scryfall_id IS NOT NULL)", name="ck_card_images_found"
        ),
    )
    # The exact name the game asked for; several names may lead to one printing.
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    scryfall_id: Mapped[UUID | None]
    # Which of the card's faces the image shows; null for the card's own image.
    face: Mapped[int | None] = mapped_column(SmallInteger)
    set_code: Mapped[str | None] = mapped_column(Text)
    collector_number: Mapped[str | None] = mapped_column(Text)
    artist: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime())


class RulesBundle(Base):
    __tablename__ = "rules_bundles"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    engine_commit: Mapped[str] = mapped_column(String(64))
    catalog_revision: Mapped[str] = mapped_column(String(64))
    format_revision: Mapped[str] = mapped_column(String(64))
    scenario_revision: Mapped[str] = mapped_column(String(64))
    protocol_version: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ScheduledJob(Base):
    __tablename__ = "scheduled_jobs"
    __table_args__ = (
        CheckConstraint("generation >= 0"),
        CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    kind: Mapped[str] = mapped_column(String(64))
    deduplication_key: Mapped[str] = mapped_column(String(128), unique=True)
    payload: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    generation: Mapped[int] = mapped_column(default=0)
    result_code: Mapped[str | None] = mapped_column(String(64))


# The card catalog (CAT01–CAT10): Scryfall's bulk data, imported by the worker. Concepts, faces and
# printings are never deleted: a record Scryfall drops keeps its row with removed_revision set, so
# no deck loses a card. Rulings, relations, aliases and tags are rebuilt by every import.

CARD_STATUSES = ("catalog_only", "mapped", "implemented", "certified", "suspended", "unsupported")
BigCount = Integer().with_variant(BigInteger(), "postgresql")


class CatalogRevision(Base):
    """One successful import: the catalog as a whole changes only by a new revision."""

    __tablename__ = "catalog_revisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    sync_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("catalog_sync_runs.id"))
    # The engine build whose implementations the statuses were decided against.
    engine_build: Mapped[str | None] = mapped_column(Text)
    # Per dataset: source timestamp, SHA-256 and record count.
    datasets: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    counts: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    changes: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)


class CatalogSyncRun(Base):
    """One run of the catalog job, scheduled or asked for, with what it did or why it failed."""

    __tablename__ = "catalog_sync_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'unchanged', 'failed', 'fenced')",
            name="ck_catalog_sync_runs_status",
        ),
        CheckConstraint("trigger IN ('schedule', 'manual')", name="ck_catalog_sync_runs_trigger"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("scheduled_jobs.id"), index=True)
    generation: Mapped[int] = mapped_column(default=0)
    trigger: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    attempt: Mapped[int] = mapped_column(default=1)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    status: Mapped[str] = mapped_column(String(16), default="running")
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # The revision it made. No foreign key: the revision already points at its run.
    revision_id: Mapped[int | None]
    next_attempt_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class SourceSnapshot(Base):
    """A downloaded bulk file: what Scryfall advertised, what arrived and what became of it."""

    __tablename__ = "catalog_source_snapshots"
    __table_args__ = (
        CheckConstraint(
            "status IN ('downloaded', 'validated', 'applied', 'failed')",
            name="ck_catalog_source_snapshots_status",
        ),
        Index("ix_catalog_source_snapshots_dataset", "dataset", "status"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    sync_run_id: Mapped[UUID] = mapped_column(ForeignKey("catalog_sync_runs.id"), index=True)
    dataset: Mapped[str] = mapped_column(String(32))
    source_updated_at: Mapped[datetime] = mapped_column(UtcDateTime())
    download_uri: Mapped[str] = mapped_column(Text)
    compressed_bytes: Mapped[int] = mapped_column(BigCount)
    decompressed_bytes: Mapped[int | None] = mapped_column(BigCount)
    # Computed here: it shows the file did not change locally, not who made it.
    sha256: Mapped[str] = mapped_column(String(64))
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    records: Mapped[int | None]
    status: Mapped[str] = mapped_column(String(16))
    applied_revision: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class CardConcept(Base):
    """A card as a game piece: one Scryfall Oracle ID, whatever its printings (CAT02). Copy limits
    count construction_key, so another printing of a card is still that card (T03)."""

    __tablename__ = "card_concepts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('catalog_only', 'mapped', 'implemented', 'certified', 'suspended', "
            "'unsupported')",
            name="ck_card_concepts_status",
        ),
        CheckConstraint("review IN ('none', 'pending')", name="ck_card_concepts_review"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    oracle_id: Mapped[UUID] = mapped_column(unique=True)
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text, index=True)
    construction_key: Mapped[str] = mapped_column(Text, index=True)
    layout: Mapped[str] = mapped_column(String(32))
    # Whether a deck may hold it at all: not tokens, emblems, art cards, planes or schemes.
    deck_card: Mapped[bool]
    mana_cost: Mapped[str | None] = mapped_column(Text)
    mana_value: Mapped[float] = mapped_column(Float)
    type_line: Mapped[str] = mapped_column(Text)
    oracle_text: Mapped[str] = mapped_column(Text)
    power: Mapped[str | None] = mapped_column(Text)
    toughness: Mapped[str | None] = mapped_column(Text)
    loyalty: Mapped[str | None] = mapped_column(Text)
    defense: Mapped[str | None] = mapped_column(Text)
    colors: Mapped[list[str]] = mapped_column(JsonType, default=list)
    color_identity: Mapped[list[str]] = mapped_column(JsonType, default=list)
    color_indicator: Mapped[list[str] | None] = mapped_column(JsonType)
    # W=1, U=2, B=4, R=8, G=16: colors and identity as bits, for search.
    colors_mask: Mapped[int] = mapped_column(SmallInteger)
    identity_mask: Mapped[int] = mapped_column(SmallInteger)
    keywords: Mapped[list[str]] = mapped_column(JsonType, default=list)
    produced_mana: Mapped[list[str]] = mapped_column(JsonType, default=list)
    # Scryfall's legality per format; validation reconciles it with our own rules (CAT05).
    legalities: Mapped[dict[str, str]] = mapped_column(JsonType, default=dict)
    reserved: Mapped[bool] = mapped_column(default=False)
    game_changer: Mapped[bool] = mapped_column(default=False)
    # Popularity on EDHREC, which changes daily; it is no change to the card.
    edhrec_rank: Mapped[int | None]
    # The earliest printing; later than today means not yet released.
    first_released_at: Mapped[date | None] = mapped_column(Date)
    # Whether any printing exists on paper (not one printing's games list; CAT05).
    paper: Mapped[bool] = mapped_column(default=True)
    # Deck-building roles, read from the card's types and Oracle text at import (catalog.roles).
    # commander: it may lead a Commander deck. partner: how it pairs with a second commander
    # ("partner", "partner_with:<name>", "partner_group:<group>", "choose_background",
    # "background", "doctors_companion", "time_lord_doctor"). copy_limit: null for the format's
    # limit, 0 for any number (basic lands, "any number of cards named"), else "up to" that many.
    # activated: it has an activated ability (Zirda's companion condition).
    commander: Mapped[bool] = mapped_column(default=False)
    partner: Mapped[str | None] = mapped_column(String(160))
    companion: Mapped[bool] = mapped_column(default=False)
    copy_limit: Mapped[int | None] = mapped_column(SmallInteger)
    activated: Mapped[bool] = mapped_column(default=False)
    # Lower-case, accent-free text of every face, for search.
    name_search: Mapped[str] = mapped_column(Text)
    type_search: Mapped[str] = mapped_column(Text)
    text_search: Mapped[str] = mapped_column(Text)
    # Hashes of the fields that decide play, and of the legalities. A changed gameplay hash is a
    # compatibility review (CAT08).
    gameplay_hash: Mapped[str] = mapped_column(String(64))
    legality_hash: Mapped[str] = mapped_column(String(64))
    # Source fields this version does not map yet, kept as they came (CAT03).
    extra: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # CAT07: catalog_only until mapped; only certified cards start games.
    status: Mapped[str] = mapped_column(String(16), default="catalog_only", index=True)
    status_reason: Mapped[str | None] = mapped_column(String(32))
    status_detail: Mapped[str | None] = mapped_column(Text)
    # The engine card it maps to, and the build that decided its status.
    engine_name: Mapped[str | None] = mapped_column(Text)
    engine_build: Mapped[str | None] = mapped_column(Text)
    # The gameplay hash when it was certified; another one means the Oracle text moved on.
    certified_hash: Mapped[str | None] = mapped_column(String(64))
    # The engine's wording differs from today's Oracle text (shown with the card; CAT08).
    text_differs: Mapped[bool] = mapped_column(default=False)
    review: Mapped[str] = mapped_column(String(16), default="none")
    # Separate capabilities: multiplayer, AI, campaign and offline (CAT07). Staff's decisions ride
    # along: suspended_from, the status a suspension set aside, and since v0.4.5 accepted, an
    # administrator's acceptance of a card the automatic checks held back, which syncs keep.
    capabilities: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # The printing shown when a deck names none.
    default_printing_id: Mapped[UUID | None]
    first_revision: Mapped[int] = mapped_column(ForeignKey("catalog_revisions.id"))
    changed_revision: Mapped[int] = mapped_column(ForeignKey("catalog_revisions.id"))
    removed_revision: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class CardFace(Base):
    """A face of a card concept: split halves, both sides of a double-faced card, an adventure."""

    __tablename__ = "card_faces"
    __table_args__ = (UniqueConstraint("concept_id", "position"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text, index=True)
    mana_cost: Mapped[str | None] = mapped_column(Text)
    type_line: Mapped[str | None] = mapped_column(Text)
    oracle_text: Mapped[str | None] = mapped_column(Text)
    colors: Mapped[list[str] | None] = mapped_column(JsonType)
    color_indicator: Mapped[list[str] | None] = mapped_column(JsonType)
    power: Mapped[str | None] = mapped_column(Text)
    toughness: Mapped[str | None] = mapped_column(Text)
    loyalty: Mapped[str | None] = mapped_column(Text)
    defense: Mapped[str | None] = mapped_column(Text)


class CardPrinting(Base):
    """One printing: set, collector number (text), language, finishes, frame and images."""

    __tablename__ = "card_printings"
    __table_args__ = (Index("ix_card_printings_set", "set_code", "collector_number"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    scryfall_id: Mapped[UUID] = mapped_column(unique=True)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    set_code: Mapped[str] = mapped_column(String(16))
    set_name: Mapped[str] = mapped_column(Text)
    set_type: Mapped[str] = mapped_column(String(32))
    collector_number: Mapped[str] = mapped_column(String(32))
    lang: Mapped[str] = mapped_column(String(8))
    released_at: Mapped[date | None] = mapped_column(Date)
    rarity: Mapped[str] = mapped_column(String(16))
    layout: Mapped[str] = mapped_column(String(32))
    finishes: Mapped[list[str]] = mapped_column(JsonType, default=list)
    frame: Mapped[str | None] = mapped_column(String(16))
    frame_effects: Mapped[list[str]] = mapped_column(JsonType, default=list)
    border_color: Mapped[str | None] = mapped_column(String(16))
    full_art: Mapped[bool] = mapped_column(default=False)
    promo: Mapped[bool] = mapped_column(default=False)
    promo_types: Mapped[list[str]] = mapped_column(JsonType, default=list)
    digital: Mapped[bool] = mapped_column(default=False)
    games: Mapped[list[str]] = mapped_column(JsonType, default=list)
    artist: Mapped[str | None] = mapped_column(Text)
    illustration_id: Mapped[UUID | None]
    image_status: Mapped[str | None] = mapped_column(String(32))
    # Scryfall's image URLs, used as returned (CAT10): the card's own, or one set per face.
    image_uris: Mapped[dict[str, str] | None] = mapped_column(JsonType)
    faces: Mapped[list[dict[str, object]]] = mapped_column(JsonType, default=list)
    flavor_name: Mapped[str | None] = mapped_column(Text)
    printed_name: Mapped[str | None] = mapped_column(Text)
    extra: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    cosmetic_hash: Mapped[str] = mapped_column(String(64))
    first_revision: Mapped[int] = mapped_column(ForeignKey("catalog_revisions.id"))
    changed_revision: Mapped[int] = mapped_column(ForeignKey("catalog_revisions.id"))
    removed_revision: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class CardRuling(Base):
    __tablename__ = "card_rulings"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    source: Mapped[str] = mapped_column(String(16))
    published_at: Mapped[date] = mapped_column(Date)
    comment: Mapped[str] = mapped_column(Text)


class CardRelation(Base):
    """A related object Scryfall lists with a card: its tokens, meld parts, combo pieces."""

    __tablename__ = "card_relations"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    component: Mapped[str] = mapped_column(String(32))
    related_scryfall_id: Mapped[UUID]
    related_name: Mapped[str] = mapped_column(Text)
    related_type_line: Mapped[str | None] = mapped_column(Text)


class CardAlias(Base):
    """Other names a deck list may use for a card: faces, flavor names, plain-letter spellings."""

    __tablename__ = "card_aliases"
    __table_args__ = (UniqueConstraint("alias", "concept_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    alias: Mapped[str] = mapped_column(Text, index=True)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))


class CardTag(Base):
    """A Scryfall Tagger oracle tag ("ramp", "spot removal"); tags form a hierarchy."""

    __tablename__ = "card_tags"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(Text, unique=True)
    label: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    parent_ids: Mapped[list[str]] = mapped_column(JsonType, default=list)
    aliases: Mapped[list[str]] = mapped_column(JsonType, default=list)


class CardTagLink(Base):
    __tablename__ = "card_tag_links"
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"), primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(ForeignKey("card_tags.id"), primary_key=True, index=True)
    weight: Mapped[str] = mapped_column(String(16))


class CatalogChange(Base):
    """What one revision changed: a card added, removed, reworded, re-legalled or re-statused."""

    __tablename__ = "catalog_changes"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    revision_id: Mapped[int] = mapped_column(ForeignKey("catalog_revisions.id"), index=True)
    concept_id: Mapped[UUID | None] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    printing_id: Mapped[UUID | None] = mapped_column(ForeignKey("card_printings.id"))
    kind: Mapped[str] = mapped_column(String(32))
    details: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)


class EngineCard(Base):
    """A card the engine implements, as one engine build exported it, with its automatic gates
    (CAT09). The catalog's statuses are decided from these rows."""

    __tablename__ = "engine_cards"
    __table_args__ = (UniqueConstraint("engine_build", "name"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    engine_build: Mapped[str] = mapped_column(String(128), index=True)
    name: Mapped[str] = mapped_column(Text)
    normalized_name: Mapped[str] = mapped_column(Text, index=True)
    class_name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    # Its characteristics and rules text as the engine prints them.
    data: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    gates: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    passed: Mapped[bool]


class FormatVersion(Base):
    """A dated revision of a format's rules and banned list (CAT05, CAT08). Decks are validated
    against the newest; a game records the one it started under."""

    __tablename__ = "format_versions"
    __table_args__ = (
        UniqueConstraint("format", "version"),
        CheckConstraint("format IN ('legacy', 'commander')", name="ck_format_versions_format"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    format: Mapped[str] = mapped_column(String(16))
    version: Mapped[int]
    effective_at: Mapped[datetime] = mapped_column(UtcDateTime())
    catalog_revision_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    # The construction rules this version applies (deck sizes, copy limits, rules revision).
    rules: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # Construction keys of the banned cards, and of role-specific bans.
    banned: Mapped[list[str]] = mapped_column(JsonType, default=list)
    banned_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


# Decks (DECK01, DECK02): a deck is its owner's. Its draft autosaves, with a version for optimistic
# concurrency; revisions are immutable copies of a draft, and a game binds to one. Decks are never
# deleted outright: "deleted" ones wait in the trash, where they can be restored.

DECK_LOCATIONS = ("main", "sideboard", "commander", "companion", "maybeboard")


class Deck(Base):
    __tablename__ = "decks"
    __table_args__ = (
        CheckConstraint("format IN ('legacy', 'commander')", name="ck_decks_format"),
        CheckConstraint("visibility IN ('private', 'link')", name="ck_decks_visibility"),
        CheckConstraint("draft_version >= 1", name="ck_decks_draft_version"),
        Index("ix_decks_owner", "owner_id", "updated_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(80))
    format: Mapped[str] = mapped_column(String(16))
    # A sandbox deck (v1.0.0, api/sandbox.py): built from every card in the game, owned or not,
    # and played only in the sandbox, until its owner converts it once they own its cards.
    sandbox: Mapped[bool] = mapped_column(default=False, server_default=false())
    # private, or link: anyone signed in who has the link may view it (DECK11).
    visibility: Mapped[str] = mapped_column(String(16), default="private")
    share_code: Mapped[str | None] = mapped_column(String(32), unique=True)
    # The owner's notes; never shared, exported only to the owner.
    notes: Mapped[str] = mapped_column(Text, default="")
    # The draft: {"entries": [{card_id, printing_id, quantity, location}]}.
    draft: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    draft_version: Mapped[int] = mapped_column(default=1)
    draft_hash: Mapped[str] = mapped_column(String(64))
    # The draft's last validation, so a deck list needs no revalidation.
    card_count: Mapped[int] = mapped_column(default=0)
    legal: Mapped[bool] = mapped_column(default=False)
    playable: Mapped[bool] = mapped_column(default=False)
    # Legal, but the owner's library holds too few copies of a card (v0.3.1).
    collection_locked: Mapped[bool] = mapped_column(default=False)
    # The table options its cards need (v0.4.5): banned, not_legal. None for a deck last
    # validated before them; the deck list validates it again.
    needs: Mapped[list[str] | None] = mapped_column(JsonType)
    identity: Mapped[str] = mapped_column(String(8), default="")
    latest_revision: Mapped[int | None]
    # How it began: empty, imported, duplicated, starter, guided, campaign (a warden's deck) or
    # pack (a deck pack from Leng's shop kept together, v0.9.8).
    source: Mapped[str] = mapped_column(String(16), default="empty")
    # The opened deck pack it was saved from (v0.9.8, api/shop.py): a Starter Deck or a Tournament
    # Pack kept together as a deck. One deck per opening while it is among the account's decks.
    opening_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("pack_openings.id", name="fk_decks_opening")
    )
    # Which of the opening's deck lists it holds, when the product gives several (v1.0.6, a Clash
    # Pack's or a two-player starter set's decks, each saved apart; api/pack_decks.py); null for
    # a product of one list.
    opening_list: Mapped[str | None] = mapped_column(String(128))
    # Cards that left the draft because the game cannot play them (v0.4.5), until the owner
    # dismisses the note: [{card_id, name, quantity, reason, removed_at}].
    removed_cards: Mapped[list[dict[str, object]]] = mapped_column(JsonType, default=list)
    # Copies switched to an edition the owner's library holds when v0.5.0 deployed, until the
    # owner dismisses the note: [{card_id, name, quantity, from, to, switched_at}].
    switched_editions: Mapped[list[dict[str, object]]] = mapped_column(JsonType, default=list)
    archived_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # The card sleeve its cards show at a table (v0.8.9, api/sleeves.py): "sleeve:<id>", one of
    # the owner's uploaded sleeves, "default:<slug>", one everyone has, or "back:<slug>", a
    # campaign card back; null, the account's
    # campaign back if it chose one, else the official card back.
    sleeve: Mapped[str | None] = mapped_column(String(64))
    # Where the owner keeps it among their decks (v0.9.12, api/workshop.py): one folder, by its
    # name, and any tags; null for a deck in no folder, or with no tags.
    folder: Mapped[str | None] = mapped_column(String(64))
    tags: Mapped[list[str] | None] = mapped_column(JsonType)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # Deleted from the trash for good (v0.9.3) while a revision a game, match or table used still
    # refers to it: in no list, and not counted toward the deck limit. Its deleted_at stays set.
    purged_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class DeckRevision(Base):
    """An immutable copy of a deck: PostgreSQL refuses updates to it and to its entries. The one
    change it allows (v0.4.1): a deleted account's revision that a game played loses its title and
    notes (api/accounts.py)."""

    __tablename__ = "deck_revisions"
    __table_args__ = (
        UniqueConstraint("deck_id", "number"),
        CheckConstraint("format IN ('legacy', 'commander')", name="ck_deck_revisions_format"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    deck_id: Mapped[UUID] = mapped_column(ForeignKey("decks.id"), index=True)
    number: Mapped[int]
    format: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(80))
    notes: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64))
    catalog_revision_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    format_version: Mapped[int | None]
    legal: Mapped[bool]
    playable: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class DeckEntryRow(Base):
    """A card of a revision: a catalog card, or since v0.4.0 one of the Godlike tier's custom
    cards. A custom card's ID has no foreign key: SysOp may remove the card, and a revision a game
    played stays as it was."""

    __tablename__ = "deck_entries"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_deck_entries_quantity"),
        CheckConstraint(
            "location IN ('main', 'sideboard', 'commander', 'companion', 'maybeboard')",
            name="ck_deck_entries_location",
        ),
        CheckConstraint(
            "(concept_id IS NULL) != (custom_card_id IS NULL)", name="ck_deck_entries_card"
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    revision_id: Mapped[UUID] = mapped_column(ForeignKey("deck_revisions.id"), index=True)
    concept_id: Mapped[UUID | None] = mapped_column(ForeignKey("card_concepts.id"), index=True)
    custom_card_id: Mapped[UUID | None]
    printing_id: Mapped[UUID | None] = mapped_column(ForeignKey("card_printings.id"))
    quantity: Mapped[int]
    location: Mapped[str] = mapped_column(String(16))
    # A choice made as the deck is built (v0.9.12): Cryptic Spires's two circled colours, two of
    # WUBRG in that order; null for every other card.
    choice: Mapped[str | None] = mapped_column(String(8))


class ProgressEntry(Base):
    """The progression ledger (PROG03-PROG05): wins, each counted once from a committed game
    result, and SysOp's settings of an account's wins, kept apart from them. Append-only:
    PostgreSQL refuses updates and deletes. An account's wins are the sum of its entries."""

    __tablename__ = "progress_ledger"
    __table_args__ = (
        CheckConstraint("kind IN ('game_win', 'wins_set')", name="ck_progress_ledger_kind"),
        CheckConstraint(
            "(kind = 'game_win') = (game_id IS NOT NULL)", name="ck_progress_ledger_game"
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    # A change in wins: 1 for a game won; for a setting, the difference it made.
    wins: Mapped[int] = mapped_column(BigInteger)
    # Unique per fact, so retries and replays write nothing twice: win:<game>:<seat>, set:<id>.
    key: Mapped[str] = mapped_column(String(96), unique=True)
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    # The rule an entry was counted under, recorded with it (PROG05).
    policy: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class LibraryGrant(Base):
    """Copies of a card granted into an account's library for good: a starter deck's cards, the
    cards of decks saved before libraries existed, or (v0.8.0) a campaign warden's deck won. An
    alliance's cards are not granted: they are in the library while the alliance lasts.
    Append-only, like the ledger: a reset (v0.4.5) leaves the grants before it recorded, and the
    library counts only those after it. Since v0.5.0 every grant names the edition (printing) it
    gives, and one grant gives one edition; since v0.6.0 one finish of it too. A copy listed at
    the auction house is still granted: the library subtracts the copies on its live and sold
    listings (api/library.py)."""

    __tablename__ = "library_grants"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "grant_key", "printing_id", "finish", name="uq_library_grants_finish"
        ),
        CheckConstraint("quantity > 0", name="ck_library_grants_quantity"),
        CheckConstraint(
            "source IN ('starter', 'grandfathered', 'pack', 'unique', 'auction', 'campaign', "
            "'grant')",
            name="ck_library_grants_source",
        ),
        CheckConstraint("finish IN ('nonfoil', 'foil', 'etched')", name="ck_library_grants_finish"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"))
    # The edition given (v0.5.0): a pack's pulled printing, a starter deck's own, a grandfathered
    # deck's, or else the card's default printing.
    printing_id: Mapped[UUID] = mapped_column(ForeignKey("card_printings.id"))
    # The finish given (v0.6.0): a pack's as pulled; nonfoil for everything else.
    finish: Mapped[str] = mapped_column(String(8), default="nonfoil", server_default="nonfoil")
    quantity: Mapped[int]
    source: Mapped[str] = mapped_column(String(16))
    # What granted it, the same for every card of one grant: starter:<deck>, grandfathered:0.3.1,
    # pack:<opening>, unique:<Scryfall ID> (a one-of-a-kind card, v0.5.1), auction:<auction> (a
    # card bought at Tivit's Auction House, v0.6.0), campaign:<campaign>:<encounter>:<progress> (a
    # warden's deck won, v0.8.0), grant:<id> (SysOp's own cards for testing, v0.8.8); after a
    # reset, a
    # starter deck's carries the reset's time (starter:<deck>:<time>), so the deck can be granted
    # again.
    grant_key: Mapped[str] = mapped_column(String(96))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class TokenEntry(Base):
    """The economy ledger (PROG03, v0.4.0): tokens paid for wins, each from a committed result,
    the welcome grant, back pay for wins before v0.4.0, SysOp's grants, and packs bought; since
    v0.5.0 the rewards of daily quests and achievements; since v0.6.0 the auction house's bids
    held and returned and its sales; since v0.8.0 the campaign's tokens for each warden beaten,
    once. Append-only: PostgreSQL refuses updates and deletes. A
    balance is the sum of its entries."""

    __tablename__ = "token_ledger"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('bot_win', 'human_win', 'back_pay', 'welcome', 'grant', 'pack', 'quest', "
            "'achievement', 'bid', 'bid_return', 'sale', 'campaign')",
            name="ck_token_ledger_kind",
        ),
        CheckConstraint(
            "(kind IN ('bot_win', 'human_win', 'back_pay')) = (game_id IS NOT NULL)",
            name="ck_token_ledger_game",
        ),
        CheckConstraint(
            "kind IN ('grant', 'pack', 'bid') OR amount >= 0", name="ck_token_ledger_earned"
        ),
        CheckConstraint("kind != 'pack' OR amount <= 0", name="ck_token_ledger_spent"),
        CheckConstraint("kind != 'bid' OR amount <= 0", name="ck_token_ledger_bid"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    # Tokens in (earned, given) or out (spent, taken back); 0 for a win past a limit.
    amount: Mapped[int] = mapped_column(BigInteger)
    # Unique per fact, so retries and replays write nothing twice: tokens:<game>:<seat>:<beaten
    # seat>, welcome:<account>, grant:<id>, pack:<opening>; since v0.5.0 quest:<account>:<day>:
    # <quest> and achievement:<account>:<achievement>, each with a reset's time after one; since
    # v0.6.0 bid:<bid>, bid_return:<bid> and sale:<auction> (Tivit's Auction House); since v0.8.0
    # campaign:<account>:<campaign>:<progress>:tokens:<encounter>.
    key: Mapped[str] = mapped_column(String(128), unique=True)
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"), index=True)
    # The seat beaten, and its player when a human sat there.
    opponent_seat: Mapped[int | None] = mapped_column(SmallInteger)
    opponent_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    # The rule an entry was paid under, recorded with it (PROG05).
    policy: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class SiteSetting(Base):
    """A setting SysOp changes in Administration (v0.4.0: the daily cap on bot tokens). Each
    change is audited."""

    __tablename__ = "site_settings"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[object | None] = mapped_column(JsonType)
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


# Leng's card shop (v0.4.0, PROG02): booster products, their collations from MTGJSON's booster
# data, the packs players buy or SysOp gives, and the packs opened. Collations, packs and openings
# are append-only: PostgreSQL refuses updates and deletes, so what a pack held stays recorded.


class ShopProduct(Base):
    """A product on Leng's shelves. Until v1.0.2 that was one thing: a booster pack, named by
    its MTGJSON set and booster name. Since v1.0.2 it is any sealed product MTGJSON describes
    (content/sealed-products.json): a pack, a fixed deck, a booster box or case, a bundle or
    prerelease kit, a Secret Lair drop or another box set. `shelf` says which tab of the shop
    it sits on, `contents` what is inside it.

    Its market price comes from the content files, for the staff's information. Its price in
    tokens is static since v1.0.0 (api/products.py): kept here, apart from the market price, and
    changed only by SysOp and administrators, who also take a product off sale. A product is
    sold only while it has a price, and while what it gives is ready: a product that gives cards
    needs its collation built (every card found in the catalog), and one that holds other
    products needs those."""

    __tablename__ = "shop_products"
    __table_args__ = (
        UniqueConstraint("set_code", "booster"),
        UniqueConstraint("product_uuid"),
        CheckConstraint(
            "origin IN ('price_list', 'mtgjson', 'lands', 'sealed')",
            name="ck_shop_products_origin",
        ),
        CheckConstraint(
            "shelf IN ('pack', 'deck', 'box', 'bundle', 'special')", name="ck_shop_products_shelf"
        ),
        CheckConstraint(
            "data_status IN ('waiting', 'ready', 'unresolved', 'missing')",
            name="ck_shop_products_data_status",
        ),
        CheckConstraint(
            "price_override IS NULL OR price_override > 0", name="ck_shop_products_price"
        ),
        CheckConstraint("price IS NULL OR price > 0", name="ck_shop_products_static_price"),
        CheckConstraint(
            "price_basis IS NULL OR price_basis IN ('rate', 'manual', 'legacy')",
            name="ck_shop_products_price_basis",
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # MTGJSON's set code and booster name, exactly as given. The booster name is null for a
    # product that is not a single booster pack (v1.0.2): a deck, a box, a bundle, a drop. Up to
    # 128 characters since v1.0.3: a Secret Lair bonus pack's name runs to 80.
    set_code: Mapped[str] = mapped_column(String(16))
    booster: Mapped[str | None] = mapped_column(String(128))
    set_name: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    released: Mapped[date | None] = mapped_column(Date)
    # MTGJSON's sealed product uuid (v1.0.2), which names the product across its data; null for
    # a basic land pack, which is the game's own, and for a row MTGJSON no longer lists.
    product_uuid: Mapped[str | None] = mapped_column(String(36))
    # The tab of the shop it sits on: pack, deck, box, bundle or special (v1.0.2).
    shelf: Mapped[str] = mapped_column(String(16), default="pack", server_default="pack")
    # MTGJSON's own words for what it is, for the staff and the filters.
    category: Mapped[str | None] = mapped_column(String(32))
    subtype: Mapped[str | None] = mapped_column(String(32))
    # What is inside, as content/sealed-products.json normalises it (v1.0.2): `packs`, `decks`
    # and `cards` are what this product gives itself, and become its collation; `sealed` are the
    # products a purchase puts in the buyer's inventory; `variable` is a weighted choice among
    # them, drawn as it is bought. Empty for a plain booster pack, whose collation says all.
    contents: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    # Cards in the product, as MTGJSON counts them; null where it does not say.
    card_count: Mapped[int | None]
    # How many of a fixed product's cards the engine cannot play yet (v1.0.2), counted when its
    # collation is built: a deck is sold with the count shown, and cannot start a game until it
    # is nothing (api/validation.py).
    unplayable_count: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    # The decks it saves as once opened (v1.0.6, api/pack_decks.py), as the booster data job last
    # read its lists: [{name, format, cards, minimum}]; null for a product that names no list.
    deck_lists: Mapped[list[dict[str, object]] | None] = mapped_column(NullableJson)
    # price_list: from content/pack-prices.json; sealed: from content/sealed-products.json
    # (v1.0.2); mtgjson: a set released after both lists; lands: a basic land pack (v0.6.4), its
    # collation built from the catalog (api/lands.py).
    origin: Mapped[str] = mapped_column(String(16))
    # The market price of one pack in US dollars, its method and source; staff see it, players
    # never do.
    usd: Mapped[float | None] = mapped_column(Float)
    usd_method: Mapped[str | None] = mapped_column(String(16))
    usd_source: Mapped[str | None] = mapped_column(Text)
    # The static price in tokens (v1.0.0), the one a purchase pays: null while the product is not
    # priced, and then not sold. With it, the US dollar value it was worked out from (null for a
    # price given in tokens alone), how it came about (rate: that value at the site's rate;
    # manual: an administrator's own number; legacy: what an unpriced product cost before v1.0.0,
    # 500 tokens then and 150 since v1.0.1, kept until it is reviewed), when, and by whom (null:
    # the system).
    price: Mapped[int | None] = mapped_column(BigInteger)
    price_usd: Mapped[float | None] = mapped_column(Float)
    price_basis: Mapped[str | None] = mapped_column(String(16))
    priced_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    priced_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    # Until v1.0.0 the staff's price over the curve's. Kept as it stood then, and read no more:
    # going back to the older version finds its prices as it left them.
    price_override: Mapped[int | None] = mapped_column(BigInteger)
    price_reason: Mapped[str | None] = mapped_column(Text)
    on_sale: Mapped[bool] = mapped_column(default=True)
    sale_reason: Mapped[str | None] = mapped_column(Text)
    changed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # The booster data: waiting (never read yet), ready, unresolved (cards the catalog lacks) or
    # missing (MTGJSON describes no such booster). The current collation opens packs; no foreign
    # key, since the collation points at its product.
    data_status: Mapped[str] = mapped_column(String(16), default="waiting")
    collation_id: Mapped[UUID | None]
    pack_size: Mapped[int | None]
    unresolved_count: Mapped[int] = mapped_column(default=0)
    # A few of the unresolved cards: {scryfall_id, name, set, sheet}.
    unresolved: Mapped[list[dict[str, object]]] = mapped_column(JsonType, default=list)
    checked_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class ShopPriceChange(Base):
    """One change of a product's static price (v1.0.0): what it cost before and after, the US
    dollar value and the rate it was worked out from (null for a price given in tokens), why,
    when and by whom (null: the system, as the upgrade to static prices was). The first row of
    every product is that upgrade's, and keeps what the product cost on the curve. Rows are only
    added."""

    __tablename__ = "shop_price_changes"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("shop_products.id"), index=True)
    old_price: Mapped[int | None] = mapped_column(BigInteger)
    new_price: Mapped[int | None] = mapped_column(BigInteger)
    price_usd: Mapped[float | None] = mapped_column(Float)
    tokens_per_usd: Mapped[int | None]
    basis: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(Text)
    changed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    changed_at: Mapped[datetime] = mapped_column(UtcDateTime())


class BoosterCollation(Base):
    """One revision of a product's collation (PROG02): its booster layouts with their weights,
    and its sheets, each card a catalog printing with its weight, colors and finish, as MTGJSON's
    booster data gave them. A new revision only when they change. Append-only."""

    __tablename__ = "booster_collations"
    __table_args__ = (UniqueConstraint("product_id", "revision"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("shop_products.id"), index=True)
    revision: Mapped[int]
    # MTGJSON's meta.version of the set file, and the SHA-256 of the files it was read from.
    mtgjson_version: Mapped[str] = mapped_column(String(64))
    source_sha256: Mapped[str] = mapped_column(String(64))
    # SHA-256 of the layouts and sheets: the same collation read again makes no revision.
    digest: Mapped[str] = mapped_column(String(64))
    # [{contents: {sheet: count}, weight}]
    layouts: Mapped[list[dict[str, object]]] = mapped_column(JsonType)
    # {sheet: {foil, fixed, balance_colors, allow_duplicates, cards: [[printing, weight, colors,
    # finish]]}}
    sheets: Mapped[dict[str, object]] = mapped_column(JsonType)
    # A fixed product's deck lists, each card with its zone (v1.0.6, api/pack_decks.py):
    # [{name, type, cards: [[printing, count, zone]]}]; null before v1.0.6 and for any other
    # product.
    decks: Mapped[list[dict[str, object]] | None] = mapped_column(NullableJson)
    cards: Mapped[int]
    sync_run_id: Mapped[UUID | None] = mapped_column(ForeignKey("booster_sync_runs.id"))
    catalog_revision_id: Mapped[int | None] = mapped_column(ForeignKey("catalog_revisions.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class BoosterSyncRun(Base):
    """One run of the booster data job, scheduled or asked for: what it did, or why it failed."""

    __tablename__ = "booster_sync_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'succeeded', 'unchanged', 'failed', 'fenced')",
            name="ck_booster_sync_runs_status",
        ),
        CheckConstraint("trigger IN ('schedule', 'manual')", name="ck_booster_sync_runs_trigger"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    job_id: Mapped[UUID | None] = mapped_column(ForeignKey("scheduled_jobs.id"), index=True)
    generation: Mapped[int] = mapped_column(default=0)
    trigger: Mapped[str] = mapped_column(String(16))
    requested_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    attempt: Mapped[int] = mapped_column(default=1)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    status: Mapped[str] = mapped_column(String(16), default="running")
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict[str, object]] = mapped_column(JsonType, default=dict)
    next_attempt_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class BoosterSource(Base):
    """A file MTGJSON serves (a set file, or the set list), as last fetched: its validators for
    conditional requests, and its SHA-256 to tell a change."""

    __tablename__ = "booster_sources"
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int] = mapped_column(BigCount)
    mtgjson_version: Mapped[str | None] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime())
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime())


class Pack(Base):
    """A pack an account holds, bought with tokens (ledger key pack:<id>) or given by SysOp. It is
    unopened until an opening names it. A purchase carries the client's key, so a retried request
    buys once. Append-only: the account's packs from before a reset (v0.4.5) no longer count."""

    __tablename__ = "packs"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key"),
        CheckConstraint("source IN ('purchase', 'grant')", name="ck_packs_source"),
        CheckConstraint("tokens >= 0", name="ck_packs_tokens"),
        CheckConstraint("(source = 'grant') = (actor_id IS NOT NULL)", name="ck_packs_actor"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("shop_products.id"))
    source: Mapped[str] = mapped_column(String(16))
    # Tokens paid; 0 for a pack given.
    tokens: Mapped[int] = mapped_column(BigInteger)
    # Bought at the weekly sale's price (v0.9.5, for the quest boards).
    sale: Mapped[bool] = mapped_column(default=False, server_default=false())
    request_key: Mapped[str | None] = mapped_column(String(64))
    # One grant of several packs shares its ID.
    grant_id: Mapped[UUID | None]
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class StarterPurchase(Base):
    """A starter deck bought to be played at a table (v1.0.0, api/starter_tables.py): what was
    bought, the deck it made and the revision of that deck as it came, which is the one such a
    table plays. The purchase carries the client's key, so a retried request buys once. It sits
    down at one table: table_id is the table it last sat at, and once that table's game started
    it sits at no other. Against the bots it may be played again."""

    __tablename__ = "starter_purchases"
    __table_args__ = (
        UniqueConstraint("user_id", "request_key", name="uq_starter_purchases_key"),
        CheckConstraint("format IN ('legacy', 'commander')", name="ck_starter_purchases_format"),
        CheckConstraint("tokens >= 0", name="ck_starter_purchases_tokens"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    request_key: Mapped[str] = mapped_column(String(64))
    format: Mapped[str] = mapped_column(String(16))
    # What Leng sold: a Commander starter deck's ID, or a Legacy deck product's.
    offer: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(160))
    deck_id: Mapped[UUID] = mapped_column(ForeignKey("decks.id"), index=True)
    revision_id: Mapped[UUID] = mapped_column(ForeignKey("deck_revisions.id"))
    # A Legacy deck product's opening, whose cards the deck is.
    opening_id: Mapped[UUID | None] = mapped_column(ForeignKey("pack_openings.id"))
    tokens: Mapped[int] = mapped_column(BigInteger)
    # Bought at the weekly sale's price.
    sale: Mapped[bool] = mapped_column(default=False, server_default=false())
    table_id: Mapped[UUID | None] = mapped_column(ForeignKey("game_tables.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class PackOpening(Base):
    """A pack opened: once per pack, drawn from one collation revision with the server's secure
    randomness. Its cards joined the library under grant key pack:<id>. Append-only."""

    __tablename__ = "pack_openings"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    pack_id: Mapped[UUID] = mapped_column(ForeignKey("packs.id"), unique=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("shop_products.id"))
    collation_id: Mapped[UUID] = mapped_column(ForeignKey("booster_collations.id"))
    # Which of the collation's layouts the pack drew.
    layout: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class PackCard(Base):
    """A card in an opened pack, in the order it is revealed: its printing, finish and sheet, and
    whether it was new to the library then; since v0.4.5, the printing first drawn in its place
    when the game cannot play that card. Append-only."""

    __tablename__ = "pack_cards"
    __table_args__ = (
        UniqueConstraint("opening_id", "position"),
        CheckConstraint("finish IN ('nonfoil', 'foil', 'etched')", name="ck_pack_cards_finish"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    opening_id: Mapped[UUID] = mapped_column(ForeignKey("pack_openings.id"), index=True)
    position: Mapped[int] = mapped_column(SmallInteger)
    printing_id: Mapped[UUID] = mapped_column(ForeignKey("card_printings.id"))
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"))
    finish: Mapped[str] = mapped_column(String(8))
    sheet: Mapped[str] = mapped_column(String(64))
    new: Mapped[bool]
    # No foreign key: the catalog never deletes a printing, and the record only names it.
    replaced_printing_id: Mapped[UUID | None]


class CustomCard(Base):
    """A card of the owner's own making, uploaded by SysOp: never in the catalog's tables, so no
    search, card page or list of others can reach it. Only accounts at the Godlike tier see it
    and may put it in their decks (v0.4.0); a game plays it when the running engine has loaded
    it, and then every seat at that table sees it."""

    __tablename__ = "custom_cards"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    # The roster's Planeswalker whose alliance brings it.
    planeswalker: Mapped[str] = mapped_column(String(48))
    mana_cost: Mapped[str | None] = mapped_column(String(64))
    type_line: Mapped[str] = mapped_column(String(160))
    oracle_text: Mapped[str] = mapped_column(Text, default="")
    flavor_text: Mapped[str | None] = mapped_column(Text)
    power: Mapped[str | None] = mapped_column(String(8))
    toughness: Mapped[str | None] = mapped_column(String(8))
    loyalty: Mapped[str | None] = mapped_column(String(8))
    rarity: Mapped[str] = mapped_column(String(16))
    set_code: Mapped[str | None] = mapped_column(String(16))
    collector_number: Mapped[str | None] = mapped_column(String(16))
    artist: Mapped[str | None] = mapped_column(String(128))
    image: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
    image_type: Mapped[str] = mapped_column(String(32))
    image_sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class ProblemReport(Base):
    """A problem a player reported from the app (v0.4.1), with what the page attached on its own
    and an optional screenshot. SysOp and administrators read them (reports.manage); "new" is
    unread. The screenshot is re-encoded WebP, so it holds no metadata of the file sent."""

    __tablename__ = "problem_reports"
    __table_args__ = (
        CheckConstraint(
            "status IN ('new', 'seen', 'fixed', 'closed')", name="ck_problem_reports_status"
        ),
        CheckConstraint(
            "(screenshot IS NULL) = (screenshot_width IS NULL) "
            "AND (screenshot IS NULL) = (screenshot_height IS NULL)",
            name="ck_problem_reports_screenshot",
        ),
        # Administration's list, newest first by status; and each account's reports of the day.
        Index("ix_problem_reports_status_created_at", "status", "created_at"),
        Index("ix_problem_reports_user_id_created_at", "user_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    summary: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="new")
    status_changed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    status_changed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # What the page attached: its address (the hash route, without a query), the web app's
    # version and the API's, the browser and its window, and at a table the game and its turn.
    page: Mapped[str] = mapped_column(String(200))
    app_version: Mapped[str] = mapped_column(String(32))
    api_version: Mapped[str] = mapped_column(String(32))
    user_agent: Mapped[str | None] = mapped_column(String(512))
    viewport_width: Mapped[int]
    viewport_height: Mapped[int]
    pixel_ratio: Mapped[float]
    # No foreign key: the page says which game it was, and the report keeps that as it was said.
    game_id: Mapped[UUID | None]
    game_turn: Mapped[int | None]
    # The page's latest API requests: method, path without its query, status, request ID, time.
    requests: Mapped[list[dict[str, object]]] = mapped_column(JsonType, default=list)
    screenshot: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    screenshot_width: Mapped[int | None]
    screenshot_height: Mapped[int | None]
    # A reported chat message (v0.4.4): who sent it, and a copy of it with the messages before it
    # that the reporter saw (api/chat.py, ReportedChat). No foreign key: the copy stands as it was
    # reported, whatever becomes of the account or the messages.
    reported_user_id: Mapped[UUID | None]
    chat: Mapped[dict[str, object] | None] = mapped_column(JsonType)
    # A reported card sleeve (v0.8.9, api/sleeves.py); reported_user_id is its owner.
    sleeve_id: Mapped[UUID | None] = mapped_column(ForeignKey("card_sleeves.id"))


class CardSleeve(Base):
    """A card sleeve a player uploaded (v0.8.9, api/sleeves.py): the picture on the backs of a
    deck's cards at a table, shown to everyone there. At most 20 per account. The image is the
    upload cropped to a card's shape and encoded again as WebP from its pixels alone. Deleting a
    sleeve clears its image and keeps the row for the reports that name it; a moderator's removal
    keeps the image for review and hides it from everyone else."""

    __tablename__ = "card_sleeves"
    __table_args__ = (Index("ix_card_sleeves_user_id", "user_id", "created_at"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(40))
    image: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    width: Mapped[int]
    height: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    removed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    removed_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    removed_reason: Mapped[str | None] = mapped_column(Text)


class Friendship(Base):
    """Two players who are friends, or one's request to the other (v0.4.3, api/social.py). A pair
    has one row whichever asked: user_low is the lower of the two IDs. Friendship is mutual, so a
    request waits (pending) until the other player accepts it or asks back."""

    __tablename__ = "friendships"
    __table_args__ = (
        UniqueConstraint("user_low", "user_high"),
        CheckConstraint("status IN ('pending', 'accepted')", name="ck_friendships_status"),
        CheckConstraint("user_low <> user_high", name="ck_friendships_pair"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_low: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    user_high: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    # Who asked first.
    requested_by: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    accepted_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class PlayerBlock(Base):
    """A player one account has blocked (v0.4.3): no friendship or request between the two, and
    the blocked player neither sees the blocker's presence nor finds them in the search."""

    __tablename__ = "player_blocks"
    __table_args__ = (UniqueConstraint("blocker_id", "blocked_id"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    blocker_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    blocked_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class Notification(Base):
    """What the bell shows an account (v0.4.3): a friend request, a request accepted, a friend
    come online, since v0.4.4 new messages from a friend (one while unread, renewed by each
    message), and since v0.5.0 a rematch offered (the game it would replay), since v0.5.1 an
    invitation to the Two-Headed Giant queue as a friend's teammate, and since v0.6.0 the auction
    house's news (outbid, won, sold, unsold, cancelled; the subject is the auction's ID), and since
    v0.9.2 an invitation to a table (the subject is the table's code). The actor is the other
    player.
    Since v0.5.0 also a daily quest completed and an achievement earned, which no player caused:
    the subject names which. Kept NOTIFICATION_DAYS, at most a few hundred per account
    (api/social.py)."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('friend_request', 'friend_accepted', 'friend_online', 'message', "
            "'quest_completed', 'achievement_earned', 'rematch', 'team_invite', "
            "'auction_outbid', 'auction_won', 'auction_sold', 'auction_unsold', "
            "'auction_cancelled', 'table_invite', 'warden_deck', 'replay_shared', "
            "'deck_offered', 'watch_invite', 'coach_invite')",
            name="ck_notifications_kind",
        ),
        # The bell's list, newest first, and its unread count.
        Index("ix_notifications_user_id_created_at", "user_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(32))
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    read_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # The quest or the achievement (v0.5.0), or the auction (v0.6.0), by its ID.
    subject: Mapped[str | None] = mapped_column(String(48))
    # A rematch's finished game (v0.5.0), whose result screen holds the offer.
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))


class Conversation(Base):
    """Two friends' messages to each other (v0.4.4, api/chat.py). One row a pair, user_low the
    lower of the two IDs, with each side's read mark: their messages up to it are read."""

    __tablename__ = "conversations"
    __table_args__ = (
        UniqueConstraint("user_low", "user_high"),
        CheckConstraint("user_low <> user_high", name="ck_conversations_pair"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_low: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    user_high: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    last_message_at: Mapped[datetime] = mapped_column(UtcDateTime())
    low_read_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    high_read_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class DirectMessage(Base):
    """One message between friends (v0.4.4). The sender's client_id makes a resend land once."""

    __tablename__ = "direct_messages"
    __table_args__ = (
        UniqueConstraint("sender_id", "client_id"),
        Index("ix_direct_messages_conversation_id_created_at", "conversation_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"))
    sender_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    client_id: Mapped[UUID]
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)


class TableMessage(Base):
    """One line of a table's chat (v0.4.4, api/table_chat.py): a player's text or preset emote to
    the whole table, a text to their allies only (seats: who it went to besides the sender), or an
    alliance's event (seats: the two allies; the sender, if any, is who ended it). seat is None
    for SysOp watching. Since v1.0.0 also a spectator's text to the game's other spectators
    (channel ``spectators``, no seat), which no player reads."""

    __tablename__ = "table_messages"
    __table_args__ = (
        CheckConstraint(
            "channel IN ('table', 'allies', 'spectators')", name="ck_table_messages_channel"
        ),
        CheckConstraint("kind IN ('text', 'emote', 'event')", name="ck_table_messages_kind"),
        Index("ix_table_messages_game_id_created_at", "game_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"))
    sender_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    seat: Mapped[int | None]
    channel: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))
    body: Mapped[str] = mapped_column(Text)
    seats: Mapped[list[int] | None] = mapped_column(JsonType)
    client_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(UtcDateTime(), index=True)


class WeeklySale(Base):
    """Leng's weekly sale (v0.4.3, api/sales.py): the products a week's sale took, drawn once by
    the first request that needed them, so every player sees the same ones all week."""

    __tablename__ = "shop_weekly_sales"
    # The Sunday the week starts on, in the sale's time zone.
    week_start: Mapped[date] = mapped_column(Date, primary_key=True)
    product_ids: Mapped[list[str]] = mapped_column(JsonType)
    percent: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


# Statistics, daily quests and achievements (v0.5.0, PROG04, PROG07, PROG08): api/stats.py,
# api/quests.py and api/achievements.py. Every one is judged from the server's own record of a
# finished game. A reset (users.reset_at) leaves their rows recorded, and they count only what
# came after it; deleting an account keeps them, as it keeps the ledgers.


class PlayerResult(Base):
    """A player's result in a game that ended (v0.5.0, api/stats.py): one row per human seat,
    written in the transaction that records the game's end, from the engine's result as the API
    recorded it and the deck the seat played. Append-only: PostgreSQL refuses updates and deletes.
    Opponents and the deck's title are read from the game's seats, which a deletion renames."""

    __tablename__ = "player_results"
    __table_args__ = (
        UniqueConstraint("game_id", "seat"),
        CheckConstraint(
            "outcome IN ('win', 'loss', 'draw', 'no_result')", name="ck_player_results_outcome"
        ),
        # A player's totals and history, newest first.
        Index("ix_player_results_user_id_finished_at", "user_id", "finished_at"),
        # Played in a game, or granted by SysOp for testing (v0.8.8).
        CheckConstraint(
            "(game_id IS NULL) = (granted_by IS NOT NULL)", name="ck_player_results_granted"
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # The game played; none for a result SysOp granted itself for testing (v0.8.8, api/testing.py),
    # which counts towards quests and achievements but never towards statistics or the history.
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    granted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    seat: Mapped[int]
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    outcome: Mapped[str] = mapped_column(String(16))
    # The game's, copied: no check, so a format or a kind of game added later counts as itself.
    format: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    # Every seat, the other players' and the bots' (with the game's bot skill when it had bots).
    seats: Mapped[int] = mapped_column(SmallInteger)
    players: Mapped[int] = mapped_column(SmallInteger)
    bots: Mapped[int] = mapped_column(SmallInteger)
    bot_skill: Mapped[int | None] = mapped_column(SmallInteger)
    # The deck's colours, WUBRG letters: a Commander deck's commanders' color identity, a Legacy
    # deck's cards' colors; empty for a colorless deck or a deck list typed by SysOp.
    colors: Mapped[str] = mapped_column(String(8), default="")
    turns: Mapped[int | None]
    started_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime] = mapped_column(UtcDateTime())
    # The rule the outcome was judged under (PROG05).
    policy: Mapped[str] = mapped_column(String(32))
    # The mode of its game (v0.9.10, api/modes.py); "testing" for a result granted for testing.
    mode: Mapped[str | None] = mapped_column(String(16))


class DailyQuest(Base):
    """One quest on an account's board (api/quests.py), drawn the first time the account asks for
    its quests in the board's period, Arizona time. Until v0.9.4 three a day (quests-v1, with one
    swap a day); since v0.9.5 a board: the daily board's five a day (board daily, quests-v2) and the
    weekly board's twenty a week (board weekly, its day the Sunday the week starts on). A quest
    completed is paid through the economy ledger, once: quest:<account>:<day>:<quest> (v1),
    daily:<account>:<day>:<quest> and weekly:<account>:<week>:<goal> (v2)."""

    __tablename__ = "daily_quests"
    __table_args__ = (
        CheckConstraint(
            "(board = 'daily' AND slot BETWEEN 0 AND 4) "
            "OR (board = 'weekly' AND slot BETWEEN 0 AND 19)",
            name="ck_daily_quests_slot",
        ),
        CheckConstraint("board IN ('daily', 'weekly')", name="ck_daily_quests_board"),
        Index("ix_daily_quests_user_id_day", "user_id", "day"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    # The calendar day in Arizona; for the weekly board, the Sunday its week starts on.
    day: Mapped[date] = mapped_column(Date)
    board: Mapped[str] = mapped_column(String(8), default="daily", server_default="daily")
    slot: Mapped[int] = mapped_column(SmallInteger)
    # Unique per slot and period: quest-slot:<account>:<day>:<slot> (v1), daily-slot: and
    # weekly-slot: (v2), with the time of a reset after one, so a reset draws the board again.
    key: Mapped[str] = mapped_column(String(128), unique=True)
    quest: Mapped[str] = mapped_column(String(48))
    # What it pays and how many wins it needs, as they were when it was drawn.
    tokens: Mapped[int]
    target: Mapped[int] = mapped_column(SmallInteger)
    # Games finished from this time count: the day's start, or the swap's time.
    counts_from: Mapped[datetime] = mapped_column(UtcDateTime())
    swapped_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    policy: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class QuestBoard(Base):
    """A quest board an account finished (v0.9.5, api/quests.py): every quest of a day's daily
    board or a week's weekly board completed in its period. Its bonus grows with the streak, the
    boards finished in a row (the previous period's row counts it), and is paid through the
    economy ledger under the same key, once: board:<account>:<board>:<period>, with a reset's time
    after one. Never updated."""

    __tablename__ = "quest_boards"
    __table_args__ = (
        CheckConstraint("board IN ('daily', 'weekly')", name="ck_quest_boards_board"),
        CheckConstraint("streak >= 1", name="ck_quest_boards_streak"),
        Index("ix_quest_boards_user_id_board_period", "user_id", "board", "period"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    board: Mapped[str] = mapped_column(String(8))
    # The day, or the Sunday the week starts on.
    period: Mapped[date] = mapped_column(Date)
    key: Mapped[str] = mapped_column(String(128), unique=True)
    streak: Mapped[int]
    bonus: Mapped[int]
    policy: Mapped[str] = mapped_column(String(32))
    completed_at: Mapped[datetime] = mapped_column(UtcDateTime())


class PlayerAchievement(Base):
    """An achievement an account earned (v0.5.0, api/achievements.py), once, under the version of
    its definition then; its reward is paid through the economy ledger under the same key. Never
    removed by an update (PROG07). Up to three are pinned to the profile, in order."""

    __tablename__ = "player_achievements"
    __table_args__ = (
        CheckConstraint("pin IS NULL OR pin BETWEEN 1 AND 3", name="ck_player_achievements_pin"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    achievement: Mapped[str] = mapped_column(String(48))
    version: Mapped[int] = mapped_column(SmallInteger)
    # achievement:<account>:<achievement>, with the time of a reset after one.
    key: Mapped[str] = mapped_column(String(128), unique=True)
    tokens: Mapped[int]
    pin: Mapped[int | None] = mapped_column(SmallInteger)
    earned_at: Mapped[datetime] = mapped_column(UtcDateTime())


# Tivit's Auction House (v0.6.0, api/auctions.py): players auction cards to each other, one copy
# of one edition in one finish per auction, as Madden Ultimate Team's transfer market does.


class Auction(Base):
    """One copy listed by its seller. The copy leaves the seller's library while the auction runs
    and once it sold (api/library.py), and comes back when it ends unsold, is withdrawn or is
    cancelled. The leading bid is kept on the row, which every bid, Buy Now and settlement lock
    first; then the accounts whose tokens move, in the order of their IDs."""

    __tablename__ = "auctions"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'sold', 'expired', 'withdrawn', 'cancelled')",
            name="ck_auctions_status",
        ),
        CheckConstraint("finish IN ('nonfoil', 'foil', 'etched')", name="ck_auctions_finish"),
        CheckConstraint(
            "duration IN ('1h', '3h', '12h', '24h', '3d', '7d', '30d', 'unlimited')",
            name="ck_auctions_duration",
        ),
        CheckConstraint("starting_bid >= 1", name="ck_auctions_starting_bid"),
        # An unlimited auction (v0.6.3) is Buy Now only: its starting bid is its Buy Now.
        CheckConstraint(
            "(duration = 'unlimited' AND buy_now = starting_bid) "
            "OR (duration != 'unlimited' AND (buy_now IS NULL OR buy_now > starting_bid))",
            name="ck_auctions_buy_now",
        ),
        CheckConstraint("(duration = 'unlimited') = (ends_at IS NULL)", name="ck_auctions_ends"),
        CheckConstraint("(status = 'sold') = (buyer_id IS NOT NULL)", name="ck_auctions_buyer"),
        # One listing request makes up to 20 auctions, numbered; a retry finds them by its key.
        UniqueConstraint("seller_id", "request_key", "batch_index"),
        # The market: the live auctions by their end; and an edition's listings and sales.
        Index("ix_auctions_status_ends_at", "status", "ends_at"),
        Index("ix_auctions_printing_id_finish", "printing_id", "finish"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    seller_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    concept_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"))
    printing_id: Mapped[UUID] = mapped_column(ForeignKey("card_printings.id"))
    finish: Mapped[str] = mapped_column(String(8))
    starting_bid: Mapped[int] = mapped_column(BigInteger)
    buy_now: Mapped[int | None] = mapped_column(BigInteger)
    duration: Mapped[str] = mapped_column(String(9))
    status: Mapped[str] = mapped_column(String(16), default="active")
    # The leading bid and its bidder, and how many bids were made.
    current_bid: Mapped[int | None] = mapped_column(BigInteger)
    high_bidder_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    bid_count: Mapped[int] = mapped_column(default=0)
    buyer_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    sold_price: Mapped[int | None] = mapped_column(BigInteger)
    request_key: Mapped[str] = mapped_column(String(64))
    batch_index: Mapped[int] = mapped_column(SmallInteger, default=0)
    # The unsold auction this one put up again; an auction is relisted once.
    relisted_from: Mapped[UUID | None] = mapped_column(ForeignKey("auctions.id"), unique=True)
    # A cancellation's reason and who made it (SysOp; none for an account's reset or deletion).
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    # The seller cleared it from the transfer list.
    seller_cleared_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    # None for an unlimited auction: it has no end.
    ends_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    # When it was settled, withdrawn or cancelled.
    ended_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class AuctionBid(Base):
    """A bid, held from the bidder's balance (ledger key bid:<id>) until it is outbid or the
    auction ends without it winning (bid_return:<id>); the winning bid's hold is the payment. A
    Buy Now is a bid of the Buy Now price. The client's key makes a retried bid land once."""

    __tablename__ = "auction_bids"
    __table_args__ = (
        CheckConstraint("status IN ('held', 'returned', 'won')", name="ck_auction_bids_status"),
        CheckConstraint("amount >= 1", name="ck_auction_bids_amount"),
        UniqueConstraint("bidder_id", "request_key"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    auction_id: Mapped[UUID] = mapped_column(ForeignKey("auctions.id"), index=True)
    bidder_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    buy_now: Mapped[bool] = mapped_column(default=False)
    status: Mapped[str] = mapped_column(String(16), default="held")
    request_key: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class AuctionWatch(Base):
    """An auction an account watches (a star, or a bid, which watches it too), and when the
    account cleared it from its transfer targets once it ended."""

    __tablename__ = "auction_watches"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    auction_id: Mapped[UUID] = mapped_column(
        ForeignKey("auctions.id"), primary_key=True, index=True
    )
    watching: Mapped[bool] = mapped_column(default=True)
    cleared_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class CampaignProgress(Base):
    """An account's way through a campaign (v0.8.0, api/campaign.py): the encounters it has won and
    the furthest one open, the story scenes it has seen (for its journal and its first-time
    scenes), and the tutorial's settings and lessons. One row an account and campaign, made the
    first time the account opens the campaign. A reset of the account (users.reset_at) after
    started_at starts it again, as the library starts again."""

    __tablename__ = "campaign_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "campaign_id"),
        CheckConstraint("highest_unlocked BETWEEN 1 AND 99", name="ck_campaign_progress_unlocked"),
        CheckConstraint(
            "ending IS NULL OR ending IN ('standard', 'early')", name="ck_campaign_progress_ending"
        ),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(String(48))
    # The content version the progress was last written under.
    content_version: Mapped[int] = mapped_column(SmallInteger)
    highest_unlocked: Mapped[int] = mapped_column(SmallInteger, default=1)
    # The encounters won at least once, ascending: their seals are the account's.
    completed: Mapped[list[int]] = mapped_column(JsonType, default=list)
    # The ending scene seen once the last encounter is won: the standard one, or the early one
    # (a win before the final opponent crossed into the duel).
    ending: Mapped[str | None] = mapped_column(String(16))
    # The story scenes seen, by their keys (FC.OPEN, FC.E01.PRE…), at most SCENES_KEPT.
    scenes_seen: Mapped[list[str]] = mapped_column(JsonType, default=list)
    # The tutorial: hints on or off, skipped, and the lessons (T01…T12) seen.
    hints: Mapped[bool] = mapped_column(default=True)
    tutorial_skipped: Mapped[bool] = mapped_column(default=False)
    lessons: Mapped[list[str]] = mapped_column(JsonType, default=list)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())
    # Ward 15 (v0.9.6): when The Sphinx fled ward 14 in this run, opening the court. Wards 14 and 15
    # are one run: a lost court clears it (back to ward 14), a won one pays both. Apex Unbound's
    # run keeps its own (challenge_fled_at).
    fled_at: Mapped[datetime | None] = mapped_column(UtcDateTime())
    challenge_fled_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class CampaignGame(Base):
    """A game played for a campaign encounter (v0.8.0): a practice game against the encounter's
    opponent, whose end the campaign reads (api/campaign.py game_ended) instead of counting a win,
    paying tokens or advancing quests. The outcome is written in the transaction that records the
    game's end."""

    __tablename__ = "campaign_games"
    __table_args__ = (
        CheckConstraint(
            "outcome IS NULL OR outcome IN ('won', 'lost', 'draw', 'unfinished')",
            name="ck_campaign_games_outcome",
        ),
    )
    game_id: Mapped[UUID] = mapped_column(ForeignKey("games.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(String(48))
    encounter: Mapped[int] = mapped_column(SmallInteger)
    # The opponent as the content named them when the duel began: the roster ID of their portrait,
    # their name and the encounter's title, for the game's summary and the table.
    opponent: Mapped[str] = mapped_column(String(64))
    opponent_name: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(120))
    # The deck the player chose: their own deck, the campaign's loaner, or the loaner with the
    # tutorial's training seed and hints ("learn").
    deck: Mapped[str] = mapped_column(String(16))
    hints: Mapped[bool] = mapped_column(default=False)
    # Whether the final encounter ran with the private finale (its own commander and the
    # incarnation's reserve) or the public stand-in.
    finale: Mapped[str | None] = mapped_column(String(16))
    # The private finale's commander as a custom card (the owner's word): the deck its win gives
    # comes with it. No foreign key, as for a deck's custom cards: SysOp may remove the card.
    prize_card: Mapped[UUID | None]
    # The Apex Unbound challenge (v0.9.3): the finale played again once the campaign is complete,
    # without hints, for its badge alone.
    challenge: Mapped[bool] = mapped_column(default=False, server_default=false())
    # The player's seat (v0.9.6): 0 in a duel, King A's (1) at ward 15's court.
    seat: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"))
    # The court's named bot seats (v0.9.6), {seat: [name, roster ID]}; null in a duel.
    opponents: Mapped[dict[str, list[str]] | None] = mapped_column(JsonType)
    outcome: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class CustomCardGrant(Base):
    """Copies of one of the Godlike tier's custom cards granted to an account for good (v0.8.0):
    the campaign finale's commander, with the deck its win gives (the owner's word). The account
    sees and plays the card whatever its tier, as it does its other cards; a reset counts only the
    grants after it, as for library_grants. No foreign key to the card, as for a deck's."""

    __tablename__ = "custom_card_grants"
    __table_args__ = (
        UniqueConstraint("user_id", "grant_key", name="uq_custom_card_grants_key"),
        CheckConstraint("quantity > 0", name="ck_custom_card_grants_quantity"),
        CheckConstraint("source IN ('campaign')", name="ck_custom_card_grants_source"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    custom_card_id: Mapped[UUID]
    quantity: Mapped[int]
    source: Mapped[str] = mapped_column(String(16))
    # campaign:<campaign>:<encounter>:<progress>, as the deck's library grant.
    grant_key: Mapped[str] = mapped_column(String(96))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class WardenOpening(Base):
    """A warden's deck won in the campaign (v0.9.5), to open as a pack: the spoils' cards as the
    win granted them, in the order they reveal (by rarity, the commander last). Written with the
    spoils in the win's transaction, under the spoils' key; opening it only shows what was given.
    Until opened it waits on the campaign map, and the bell says so."""

    __tablename__ = "warden_openings"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(String(48))
    encounter: Mapped[int] = mapped_column(SmallInteger)
    key: Mapped[str] = mapped_column(String(160), unique=True)
    # The deck the spoils made. No foreign key: its owner may delete it for good (v0.9.3), and the
    # opening still shows what was given.
    deck_id: Mapped[UUID | None]
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    # The warden's roster ID (their portrait), name, and the deck's title.
    opponent: Mapped[str] = mapped_column(String(64))
    opponent_name: Mapped[str] = mapped_column(String(64))
    deck_title: Mapped[str] = mapped_column(String(80))
    # [{card_id, printing_id, commander, custom}], in reveal order; a custom card has no
    # printing and is named by its card ID.
    cards: Mapped[list[dict[str, object]]] = mapped_column(JsonType, default=list)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    opened_at: Mapped[datetime | None] = mapped_column(UtcDateTime())


class CampaignReward(Base):
    """A campaign reward earned (v0.8.0): an encounter's seal, or a chapter's card back or title.
    Keyed by the account, the campaign, the progress it was earned under and the reward, so a
    replayed result or a repeated request earns nothing twice."""

    __tablename__ = "campaign_rewards"
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    campaign_id: Mapped[str] = mapped_column(String(48))
    key: Mapped[str] = mapped_column(String(160), unique=True)
    reward: Mapped[str] = mapped_column(String(64))
    game_id: Mapped[UUID | None] = mapped_column(ForeignKey("games.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class WishlistEntry(Base):
    """A card an account wants (v0.9.12, api/workshop.py): how many copies, and the deck it wants
    them for when it said one. One row a card. The account's own, changed and removed by it
    alone; a deck's deletion leaves the wish and clears its deck; kept with the account."""

    __tablename__ = "wishlist_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "card_id", name="uq_wishlist_entries_card"),
        CheckConstraint("quantity BETWEEN 1 AND 250", name="ck_wishlist_entries_quantity"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    card_id: Mapped[UUID] = mapped_column(ForeignKey("card_concepts.id"))
    quantity: Mapped[int] = mapped_column(SmallInteger)
    deck_id: Mapped[UUID | None] = mapped_column(ForeignKey("decks.id"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())


class TablePreset(Base):
    """A table a host saved to open again (v0.9.12, api/table_profiles.py): a name of the host's
    own, a Rule Zero profile, and the table's other settings. The account's alone: made, changed
    and removed by it; removed with the account. At most a few an account (PRESET_LIMIT)."""

    __tablename__ = "table_presets"
    __table_args__ = (UniqueConstraint("user_id", "name", name="uq_table_presets_name"),)
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(48))
    # {"profile": the profile, "settings": the table's other settings}.
    preset: Mapped[dict[str, object]] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime())
