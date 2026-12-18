from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, model_validator

from api.version import APP_VERSION


def without_nul(value: str) -> str:
    """PostgreSQL text holds no NUL character, nor jsonb a \\u0000: such input is refused here
    (422), not by the database (500)."""
    if "\x00" in value:
        raise ValueError("Text may not contain NUL characters.")
    return value


# Text the API stores or searches for in the database.
StoredText = Annotated[str, AfterValidator(without_nul)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Error(Contract):
    code: str
    message: str
    request_id: str
    names: list[str] | None = Field(
        default=None,
        description="For unknown_cards: the names the engine does not know; for "
        "cards_not_playable (v0.4.5): the names of no card in the game.",
    )


class Health(Contract):
    status: Literal["ok"] = "ok"
    version: str = APP_VERSION


class Readiness(Contract):
    status: Literal["ready", "not_ready"]
    database: Literal["ready", "unavailable", "migration_required"]


class Capability(Contract):
    id: str
    name: str
    available: bool = False
    milestone: str
    reason: str


class AuthConfig(Contract):
    """What the browser needs to offer sign-in. The Google client ID is public by design."""

    google_client_id: str | None
    signups_open: bool = Field(
        default=True,
        description="Whether a first Google sign-in creates an account (v1.0.2). The sign-in "
        "page says so when it does not. Approval is gone: an account is active at once.",
    )
    draining: bool = Field(
        default=False,
        description="Whether drain mode is on (v1.0.3): no sign-in at all but SysOp's and "
        "administrators'. The sign-in page says so under the button, which stays for them.",
    )


class Bootstrap(Contract):
    name: Literal["Commander Duels"] = "Commander Duels"
    version: str = APP_VERSION
    protocol_version: Literal[1] = 1
    # Since v0.3.1 players build from their own library; administrators and SysOp from every card.
    collection_policy: Literal["open_collection", "earned_collection"] = "earned_collection"
    capabilities: list[Capability]
    auth: AuthConfig


class Format(Contract):
    id: Literal["commander", "legacy", "two_headed_giant", "kings_table"]
    name: str
    seats: list[int]
    default_seats: int
    description: str
    available: bool = False
    early: bool = Field(
        default=False,
        description="A first playable version, with known gaps (Two-Headed Giant from v0.5.0 "
        "until v0.6.1; no format since).",
    )


class XmageBuild(Contract):
    version: str
    tag: str
    commit: str
    commit_date: str


class CardCounts(Contract):
    printings: int
    distinct_names: int


class ImplementationList(Contract):
    """The engine's list of the cards it implements: its build ID and counts."""

    build: str
    cards: int
    passed: int


class EngineStatus(Contract):
    """Engine /health, passed through. "unavailable" means the engine is unreachable or invalid."""

    status: Literal["unavailable", "loading", "ready", "failed"]
    protocol_version: Literal[1] = 1
    # True once the engine serves games to players (its service routes).
    gameplay_available: bool = False
    xmage: XmageBuild | None = None
    cards: CardCounts | None = None
    bot_match_enabled: bool = False
    service_games_enabled: bool = False
    implementations: ImplementationList | None = None


# The content editor role was removed in v0.8.8 (the owner's decision); its permission stays
# with administrators.
Role = Literal["player", "moderator", "administrator", "sysop"]
GrantableRole = Literal["moderator", "administrator"]
Permission = Literal[
    "profile.edit",
    "games.play",
    "moderation.read",
    "content.edit",
    "admin.users.read",
    "admin.users.approve",
    "admin.users.manage",
    "admin.roles.manage",
    "admin.roles.administrator",
    "admin.audit.read",
    "games.view_concealed",
    "cards.any",
    "decks.edit",
    "catalog.manage",
    "library.unlimited",
    "progress.manage",
    "custom_cards.manage",
    "economy.manage",
    "economy.grant",
    "shop.manage",
    "reports.manage",
    "players.presence",
    "chat.read_all",
    "admin.users.reset",
    "players.history",
    "auctions.manage",
    "games.passive_bots",
    "rollout.manage",
]
Avatar = Literal["sigil", "sun", "moon", "flame", "wave", "leaf", "crown", "tower"]
AccountStatus = Literal["active", "pending", "denied", "disabled", "banned", "deleted"]


class Preferences(Contract):
    large_text: bool = False
    reduced_motion: bool = False
    more_time: bool = Field(
        default=False,
        description="I need more time (v1.0.0): at a table with a pace, the times before the "
        "table says how long it has waited for this player, and before the others may nudge "
        "them, are doubled, and the player's plate says so (api/pace.py).",
    )


class SessionInfo(Contract):
    id: UUID
    kind: Literal["google", "sysop"]
    authenticated_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime


TutorialStage = Literal[
    "choose",
    "demo",
    "overview",
    "setup",
    "tour_shop",
    "tour_auctions",
    "tour_decks",
    "tour_play",
    "done",
]
TutorialPath = Literal["beginner", "novice", "advanced"]


class Tutorial(Contract):
    """The first-time tutorial (v0.8.4): how the player chose to learn, and how far they are."""

    path: TutorialPath | None = Field(
        description="beginner (a watched game, then the setup with tips and the main menu's "
        "tour), novice (an overview, then the same), advanced (the setup alone); null until "
        "chosen."
    )
    stage: TutorialStage = Field(
        description="choose, then demo (beginner) or overview (novice), setup, tour_shop, "
        "tour_auctions, tour_decks and tour_play (the main menu's tour), done."
    )
    skipped: bool = Field(description="Whether the player skipped the rest of it.")


class TutorialUpdate(Contract):
    stage: TutorialStage
    path: TutorialPath | None = Field(
        default=None, description="Chosen with the first stage after choose; kept otherwise."
    )
    skipped: bool = Field(default=False, description="True when the player skips to done.")


class Me(Contract):
    """The signed-in account, for its owner only. Email is private; the Google subject is never
    returned."""

    id: UUID
    kind: Literal["player", "sysop"]
    # banned since v1.0.2; pending and denied are from before it, when a new account waited for
    # approval, and no account is in either state now.
    status: Literal["active", "pending", "denied", "banned"]
    handle: str | None
    display_name: str
    avatar: Avatar
    locale: str
    onboarding: Literal["handle", "starters", "complete"] = Field(
        description="handle, then starters (choose two starter decks), then complete."
    )
    alliance: str | None = Field(
        default=None, description="The allied Planeswalker's ID; its portrait is the account's."
    )
    tutorial: Tutorial
    banned_until: datetime | None = Field(
        default=None,
        description="When a ban ends (v1.0.2); null for a ban with no end, and when not banned.",
    )
    ban_reason: str | None = Field(
        default=None, description="Why the account was banned (v1.0.2), as staff wrote it."
    )
    email: str | None
    roles: list[Role]
    permissions: list[Permission]
    preferences: Preferences
    session: SessionInfo
    csrf_token: str = Field(description="Send as X-CSRF-Token on every state-changing request.")


class ProfileUpdate(Contract):
    handle: str | None = Field(default=None, min_length=3, max_length=20)
    display_name: Annotated[StoredText, Field(min_length=1, max_length=64)] | None = None
    avatar: Avatar | None = None
    locale: str | None = Field(default=None, pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    preferences: Preferences | None = None


class GoogleChallenge(Contract):
    nonce: str
    client_id: str


class GoogleCredential(Contract):
    credential: str = Field(min_length=1, max_length=8192)


class SysopLogin(Contract):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=1024)


class SysopPasswordChange(Contract):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=12, max_length=1024)


class SessionSummary(Contract):
    id: UUID
    kind: Literal["google", "sysop"]
    current: bool
    created_at: datetime
    last_seen_at: datetime
    idle_expires_at: datetime
    absolute_expires_at: datetime
    source_address: str | None
    user_agent: str | None


class AdminUser(Contract):
    id: UUID
    handle: str | None
    display_name: str
    email: str | None
    email_verified: bool = Field(
        default=False,
        description="Whether Google said the email is verified (v0.8.5); false when no email is "
        "shown.",
    )
    status: AccountStatus
    roles: list[Role]
    created_at: datetime
    last_seen_at: datetime | None
    wins: int = 0
    tier: Literal["bronze", "silver", "gold", "platinum", "mythic", "godlike"] = "bronze"
    alliance: str | None = None
    tokens: int = Field(default=0, description="The account's token balance (v0.4.0).")
    deleted_at: datetime | None = Field(
        default=None, description="When the account was deleted (v0.4.1); null otherwise."
    )
    banned_until: datetime | None = Field(
        default=None,
        description="When a ban ends (v1.0.2); null for a ban with no end, and for an account "
        "that is not banned.",
    )
    ban_reason: str | None = Field(
        default=None, description="Why the account was banned (v1.0.2); staff see it."
    )


class UserPage(Contract):
    items: list[AdminUser]
    next_cursor: str | None


class StatusChange(Contract):
    status: Literal["active", "disabled"]
    reason: Annotated[StoredText, Field(max_length=200)] | None = None


class BanRequest(Contract):
    """Barring an account (v1.0.2). With no `until` the ban has no end; with one it lifts
    itself when that moment passes, and nothing has to run for the account to come back."""

    until: datetime | None = Field(
        default=None, description="When the ban ends; null for a ban with no end."
    )
    reason: Annotated[StoredText, Field(min_length=1, max_length=200)]


class SignupSettings(Contract):
    """Whether Commander Duels is taking new players (v1.0.2)."""

    open: bool = Field(description="A first Google sign-in creates an account while this is on.")
    updated_at: datetime | None = None
    updated_by: str | None = Field(default=None, description="The handle of who last set it.")


class SignupChange(Contract):
    open: bool
    reason: Annotated[StoredText, Field(min_length=1, max_length=200)]


class DrainSettings(Contract):
    """Whether the server is draining (v1.0.3): nobody signs in but SysOp and administrators,
    while every session already open stays live until it signs out or expires."""

    draining: bool = Field(description="No sign-in but SysOp's and administrators' while on.")
    updated_at: datetime | None = None
    updated_by: str | None = Field(default=None, description="The handle of who last set it.")
    signed_in: int = Field(
        description="Accounts with a session still open, SysOp's and administrators' among them: "
        "how far the drain has come."
    )
    online: int = Field(
        description="Accounts with the app open now (checked in within the last 90 seconds)."
    )


class DrainChange(Contract):
    draining: bool
    reason: Annotated[StoredText, Field(min_length=1, max_length=200)]


class AccountDeletion(Contract):
    """Why the account is deleted (v0.4.1), kept in the audit log, which outlives the account:
    describe the request, not the person."""

    reason: Annotated[StoredText, Field(min_length=3, max_length=200)]


class AccountReset(Contract):
    """What SysOp's reset of an account cleared (v0.4.5), and the account as Administration now
    lists it: no handle, 0 wins, the welcome grant's tokens and no alliance."""

    account: AdminUser
    decks: int = Field(description="Decks moved to the trash.")
    cards: int = Field(description="Copies of cards the library held for good, now cleared.")
    packs: int = Field(description="Unopened packs, now cleared.")
    wins: int = Field(description="The wins it had, now 0.")
    tokens: int = Field(description="The tokens it had, now the welcome's 1,000.")


class AuditActor(Contract):
    id: UUID | None
    label: str


class AuditEntry(Contract):
    id: UUID
    occurred_at: datetime
    action: str
    actor: AuditActor | None
    target: AuditActor | None
    source_address: str | None
    details: dict[str, str | int | bool | None | list[str]]


class AuditPage(Contract):
    items: list[AuditEntry]
    next_cursor: str | None


# A game's format. Two-Headed Giant (v0.5.0, early) plays Legacy decks: decks and format versions
# keep Legacy and Commander. Since v0.5.1 human tables and the public queues play it too. King's
# Table (v0.8.7, api/kings_table.py) plays Legacy or Commander decks, as its settings choose, at
# tables and the practice table only.
GameFormatId = Literal["legacy", "commander", "two_headed_giant", "kings_table"]
TableFormatId = Literal["legacy", "commander", "two_headed_giant", "kings_table"]
KingsTableLife = Literal["all_20", "all_40", "generals_20_kings_40"]
KingsTableRole = Literal["king", "general"]


# A game's turn limit (v0.9.7, the owner's rule): unless its request names one, 40 turns for each
# player. The limit counts the game's turns, each player's own in turn order, so a duel stops after
# 80, a Commander table of three after 120, of four after 160, and King's Table's six after 240.
# Two-Headed Giant's two teams take their turns together (805), so its 80 turns are 40 for each
# player. Until v0.9.7 every game stopped after 60 turns, and the most a request could ask was 200.
TURNS_PER_PLAYER = 40
MAX_TURN_CAP = 400
TURN_CAP_TEXT = (
    "The game's turn limit: it ends with no result at the untap step after this many turns, "
    "counting every player's. Left out (since v0.9.7): 40 turns for each player, so 80 in a duel "
    "and in Two-Headed Giant (whose teams take their turns together), 120 or 160 at a Commander "
    "table of three or four, 240 at King's Table. At most 400 (200 before v0.9.7)."
)


def default_turn_cap(fmt: str, seats: int) -> int:
    """The turn limit of a game of the format with so many seats, bots included, when nobody
    named one: 40 turns for each player who takes turns."""
    return TURNS_PER_PLAYER * (2 if fmt == "two_headed_giant" else seats)


class KingsTableSettings(Contract):
    """King's Table's settings (v0.8.7), chosen by the host or the practice player before the
    game and fixed once it starts. The engine takes them as they are."""

    deck_format: Literal["legacy", "commander"] = Field(
        default="commander",
        description="Every deck's format, with its own legality and banned list: commander is "
        "100-card singleton with a commander, for the Generals too.",
    )
    life: KingsTableLife = Field(
        default="all_40",
        description="Starting life, whatever the deck format would give: all_20, all_40, or "
        "generals_20_kings_40.",
    )
    king_attacks_anyone: bool = Field(
        default=False,
        description="House rule: a King may attack any opposing General, not only those in range, "
        "and the other King only once one of that King's Generals is defeated (the guard, part "
        "of the rule since v1.1.0).",
    )
    guarded_kings: bool = Field(
        default=False,
        description='The house rule\'s guard (v0.9.7, "Generals guard their King"), a setting of '
        "its own until v1.1.0. Since then always the same as king_attacks_anyone: a value sent is "
        "ignored, and the settings answer the house rule's.",
    )

    @model_validator(mode="after")
    def _guard_is_the_house_rules(self) -> "KingsTableSettings":
        # v1.1.0, the owner's rule: under the house rule a King never attacks the other King while
        # both of that King's Generals stand. Rows and requests from before say what they said.
        self.guarded_kings = self.king_attacks_anyone
        return self


class KingsTableChange(Contract):
    """A change to a King's Table table's settings (v0.8.7); a setting left out stays."""

    deck_format: Literal["legacy", "commander"] | None = None
    life: KingsTableLife | None = None
    king_attacks_anyone: bool | None = None
    guarded_kings: bool | None = Field(
        default=None,
        description="Accepted and ignored since v1.1.0: the guard is the house rule's own.",
    )


KINGS_TABLE_SEAT_TEXT = (
    "King's Table (v0.8.7): 0 team A's Left General, 1 team A's King, 2 team A's Right General, "
    "3 team B's Right General, 4 team B's King, 5 team B's Left General."
)
FixtureDeck = Literal[
    "legacy-mono-red-burn",
    "legacy-mono-green-creatures",
    "legacy-mono-white-weenie",
    "legacy-mono-blue-skies",
    "commander-mono-white-soldiers",
    "commander-mono-blue-flyers",
    "commander-mono-red-raiders",
    "commander-mono-green-stompers",
]
DECK_LIST = Field(
    default=None,
    min_length=1,
    max_length=60_000,
    description="SysOp only (cards.any): one card per line, any card in the game.",
)
# The table options a deck may need by its cards' legality in the format (v0.4.5), and since
# v0.6.2 by the cards the engine plays as stand-ins.
TableOption = Literal["banned", "not_legal", "stand_in"]


class TableRules(Contract):
    """Which cards a table's decks may hold by their legality in its format (v0.4.5), and since
    v0.6.2 whether they may hold cards the engine plays as stand-ins; the format's deck rules apply
    whatever these say. Casual rules allow all three; tournament rules none."""

    banned: bool = Field(description="Cards banned in the format.")
    not_legal: bool = Field(
        description="Cards not legal in the format: Un-cards, playtest and digital-only cards."
    )
    stand_in: bool = Field(
        default=None,  # type: ignore[assignment]
        description="Cards the game has no rules for yet, which play as stand-ins with their "
        "cost, types, power and toughness (v0.6.2). Left out, it follows the other two: allowed "
        "when both are, as a client from before v0.6.2 meant casual rules.",
    )

    @model_validator(mode="after")
    def _stand_in(self) -> "TableRules":
        if self.stand_in is None:
            self.stand_in = self.banned and self.not_legal
        return self


def casual() -> TableRules:
    """A new table's rules, and a new practice game's: every card, whatever its legality, and the
    stand-ins (v0.6.2)."""
    return TableRules(banned=True, not_legal=True, stand_in=True)


# One game, or (v0.5.0, Legacy only) a best-of-three match with sideboards (api/matches.py).
BestOf = Literal[1, 3]
BEST_OF_TEXT = (
    "Since v0.5.0, Legacy only: 3 plays a best-of-three match, with sideboarding between its "
    "games (docs/matches.md)."
)


class SeatChoice(Contract):
    """A bot seat's deck: a fixture deck of the game's format, one of your own decks, or a deck
    list (SysOp)."""

    deck: FixtureDeck | None = None
    deck_id: UUID | None = None
    deck_list: str | None = DECK_LIST


class PracticeGameRequest(Contract):
    """A practice game: your seat first, then the bots in turn order; at King's Table (v0.8.7)
    your chosen seat, the bots in the others."""

    format: GameFormatId = "legacy"
    deck: FixtureDeck | None = None
    deck_id: UUID | None = Field(
        default=None, description="One of your own decks: the game binds to a revision of it."
    )
    deck_list: str | None = DECK_LIST
    bots: list[SeatChoice] | None = Field(
        default=None,
        min_length=1,
        max_length=5,
        description="One bot in Legacy; one to three in Commander (default three); three in "
        "Two-Headed Giant: your teammate, then the two opponents; five at King's Table (v0.8.7), "
        "in seat order without yours. A King's Table bot left without a deck plays one of the "
        "engine's fixture decks of the deck format.",
    )
    bot_skill: int = Field(default=4, ge=1, le=6)
    turn_cap: int | None = Field(default=None, ge=1, le=MAX_TURN_CAP, description=TURN_CAP_TEXT)
    rules: TableRules = Field(
        default_factory=casual,
        description="Which cards the game's own decks may hold by their legality; casual unless "
        "told otherwise.",
    )
    best_of: BestOf = Field(default=1, description=BEST_OF_TEXT)
    seat: int | None = Field(
        default=None,
        ge=0,
        le=5,
        description=f"{KINGS_TABLE_SEAT_TEXT} Your seat; team A's King (1) when left out. "
        "Refused in other formats.",
    )
    kings_table: KingsTableSettings | None = Field(
        default=None,
        description="King's Table (v0.8.7): its settings, the defaults when left out. Refused in "
        "other formats.",
    )
    starter: bool = Field(
        default=False,
        description="Since v1.0.0: a starter-deck game (docs/tables.md), in Legacy or Commander: "
        "deck_id is a starter deck bought for one (POST /starter-decks/purchases), which plays "
        "as it came under casual rules, and each bot plays a starter deck of the same kind, so "
        "bots names none. Refused while the workflow is not the account's to reach.",
    )
    sandbox: bool = Field(
        default=False,
        description="Since v1.0.0: a sandbox game (docs/games.md). deck_id is one of your "
        "sandbox decks, which may hold cards you do not own; a bot may play one too. One game, "
        "by casual rules, in Legacy or Commander. It earns nothing and is counted apart "
        "(the mode sandbox). Refused while the sandbox is not the account's to reach.",
    )
    passive: bool = Field(
        default=False,
        description="Since v1.0.0, a sandbox game only: the bots do nothing but draw, pass and "
        "discard, from the start (goldfishing). The player switches them in the game too.",
    )


class PracticeFormat(Contract):
    id: GameFormatId
    name: str
    bots: list[int]
    default_bots: int
    decks: list[FixtureDeck]
    best_of: list[int] = Field(
        default_factory=lambda: [1],
        description="Since v0.5.0: 1, and 3 in Legacy for a best-of-three match.",
    )
    kings_table: KingsTableSettings | None = Field(
        default=None,
        description="King's Table (v0.8.7): the default settings; null in other formats. Its "
        "decks are the fixture decks of both deck formats.",
    )
    decks_by_format: dict[Literal["legacy", "commander"], list[FixtureDeck]] | None = Field(
        default=None,
        description="King's Table (v0.8.8): its fixture decks by the deck format its settings "
        "choose, so each list fits it; null in other formats.",
    )
    turn_caps: dict[int, int] = Field(
        default_factory=dict,
        description="Since v0.9.7: the turn limit a game takes when its request names none, by "
        "its number of bots: 40 turns for each player (Two-Headed Giant's teams take their turns "
        "together, so its 80 turns are 40 each).",
    )


class PracticeOptions(Contract):
    formats: list[PracticeFormat]
    deck_lists: bool = Field(description="Whether this account may seat deck lists (cards.any).")
    own_decks: bool = Field(
        default=False, description="Whether this account may play its own decks (decks.edit)."
    )
    max_turn_cap: int = Field(
        default=MAX_TURN_CAP, description="Since v0.9.7: the longest turn limit a game may ask."
    )


class GameSeat(Contract):
    seat: int
    player: Literal["human", "bot"]
    handle: str | None
    portrait: str | None = Field(
        default=None,
        description="A player's allied Planeswalker, whose portrait stands for them; since v0.8.0 "
        "also a campaign opponent's (a bot seat, whose handle is then the opponent's name).",
    )
    deck: str | None = Field(
        description="Your own seat's deck (\"custom\" for a deck list); other seats' decks are "
        "private, except to SysOp."
    )
    left: Literal["conceded", "removed", "eliminated"] | None = Field(
        default=None,
        description="A player's seat out of a table's game that went on without it (v0.4.0): it "
        "conceded, the others removed it while it was away, or it lost.",
    )
    team: int | None = Field(
        default=None, description="King's Table (v0.8.7): 0 or 1, seat // 3; null elsewhere."
    )
    role: KingsTableRole | None = Field(
        default=None, description="King's Table (v0.8.7): king or general; null elsewhere."
    )
    starting_life: int | None = Field(
        default=None,
        description="King's Table (v0.8.7): the seat's starting life under the game's settings.",
    )
    sleeve: str | None = Field(
        default=None,
        description="The picture on the backs of a human seat's cards (v0.8.9, api/sleeves.py), "
        "a path on this site; null: the official card back.",
    )
    player_id: UUID | None = Field(
        default=None,
        description="A human seat's player, for their profile (v0.8.9); null for a bot, and for "
        "SysOp to anyone else.",
    )


class GameResult(Contract):
    kind: str = Field(
        description="completed, turn_limit, closed, idle_timeout, humans_eliminated or error"
    )
    winner_seat: int | None
    winner_seats: list[int] = Field(
        default_factory=list,
        description="Every winning seat (v0.5.0): the winner, or in Two-Headed Giant the winning "
        "team, whose first seat is winner_seat.",
    )
    draw: bool
    turns: int
    conceded_seats: list[int]
    winner_team: int | None = Field(
        default=None,
        description="King's Table (v0.8.7): the winning team, 0 or 1, whose every seat is in "
        "winner_seats, a General eliminated before the end too; null for a draw, for no winner and "
        "in other formats.",
    )


MatchStatus = Literal["playing", "sideboarding", "finished", "closed"]


class CampaignRef(Contract):
    """The campaign encounter a game was played for (v0.8.0, api/campaign.py)."""

    encounter: int
    opponent: str = Field(description="The opponent's roster ID, which names their portrait.")
    name: str = Field(description="The opponent's name.")
    title: str = Field(description="The encounter's title.")
    hints: bool = Field(description="Whether the tutorial's hints are on in this duel.")
    deck: Literal["own", "loaner", "learn"]
    finale: Literal["private", "public"] | None = Field(
        description="The final encounter's opponent: the owner's own finale (its commander and "
        "the incarnation in reserve), or the public stand-in; null before the finale."
    )
    outcome: Literal["won", "lost", "draw", "unfinished"] | None = Field(
        description="How the duel ended for you, once its end is recorded."
    )
    challenge: bool = Field(
        default=False,
        description="The Apex Unbound challenge (v0.9.3): the finale again, for its badge alone.",
    )
    seat: int = Field(
        default=0,
        description="Your seat (v0.9.6): 0 in a duel, King A's (1) at ward 15's court. Only the "
        "campaign's own player sees the reference; friends at the court see a table's game.",
    )


class GameMatch(Contract):
    """The best-of-three match a game is part of (v0.5.0), as it stands now."""

    id: UUID
    best_of: int
    game: int = Field(description="This game's number in the match, from 1.")
    status: MatchStatus
    wins: list[int] = Field(description="Each seat's game wins so far, by seat.")
    winner_seat: int | None
    draw: bool


class SuspendedPlayer(Contract):
    seat: int
    handle: str | None
    you: bool
    needed: bool = Field(
        description="Whether the player is still in the game, and so must be back and ready "
        "for it to be played on; a player who conceded, was removed or lost is not."
    )
    ready: bool = Field(description="Back at the table and ready to play on.")


class SuspendedTable(Contract):
    """A private table whose game its players suspended together (v1.0.0, api/saves.py): it is
    played on once every player still in it is back at the table and ready."""

    code: str = Field(description="The table's code: #tables/<code>.")
    format: GameFormatId
    host: str | None = Field(description="The host's handle: the save counts as one of theirs.")
    you_host: bool
    save_id: UUID = Field(description="The save; its owner, the host, may discard it.")
    game_id: UUID
    saved_at: datetime
    expires_at: datetime = Field(
        description="When the save runs out: the game then ends interrupted, with no result."
    )
    turn: int | None
    players: list[SuspendedPlayer]


class GameTableRef(Contract):
    """The table a table's game was started at (v1.0.0), for its players and the staff."""

    code: str = Field(description="The table's code: #tables/<code>.")
    suspendable: bool = Field(
        description="Whether its players may suspend the game together to play it on later: a "
        "private table's single game (not a queue's, not a match's)."
    )


class GameSummary(Contract):
    id: UUID
    kind: Literal["practice", "table"] = Field(
        default="practice",
        description="A practice game against bots, or a human table's game (v0.4.0).",
    )
    format: GameFormatId
    status: Literal["active", "finished", "interrupted", "saved"] = Field(
        description="Running, over with a result, over without one, or since v1.0.0 saved by "
        "its player to be played on later (GET /saves): a saved game runs nowhere and has no "
        "end yet."
    )
    seats: list[GameSeat]
    your_seat: int | None
    bot_skill: int
    turn_cap: int
    created_at: datetime
    finished_at: datetime | None
    result: GameResult | None
    tokens: int | None = Field(
        default=None,
        description="Tokens the game paid you (v0.4.0); null while it runs or without a seat.",
    )
    match: GameMatch | None = Field(
        default=None, description="Its best-of-three match (v0.5.0); null for a single game."
    )
    campaign: CampaignRef | None = Field(
        default=None,
        description="The campaign encounter it was played for (v0.8.0); null for any other game.",
    )
    kings_table: KingsTableSettings | None = Field(
        default=None,
        description="King's Table (v0.8.7): the settings the game started with; null in other "
        "formats.",
    )
    passive_bots: bool | None = Field(
        default=None,
        description="SysOp, and since v0.8.7 administrators (games.passive_bots): whether this "
        "game's bots are passive (they draw, pass and discard to hand size). Since v0.9.7 the "
        "game counts as any other; until then nothing about it paid out once they had been. "
        "Null for everyone else, and for a game where the viewer may not switch them: one that "
        "is not their own running practice or campaign game with them its only human seat.",
    )
    sandbox: bool = Field(
        default=False,
        description="Since v1.0.0: a sandbox game (docs/games.md): it earns nothing and leaves "
        "nothing in the record, and its player restarts it and switches its bots.",
    )
    spectating: bool = Field(
        default=False,
        description="Since v1.0.0: you watch this game as a spectator (docs/tables.md): you "
        "see what every seat sees and nothing else, and you act on nothing.",
    )
    spectator_delay: int = Field(
        default=0,
        description="How far behind the game a spectator's view runs, in seconds: 0 where "
        "spectators were invited, 60 where anyone may watch. Said to its spectators.",
    )
    coaching: int | None = Field(
        default=None,
        description="Since v1.0.0: the seat you coach in this game (docs/games.md), whose "
        "player lets you see what they see. You act on nothing. Null for everyone else.",
    )
    inspectable: bool = Field(
        default=False,
        description="Whether the viewer sees this game's concealed information, every hand and "
        "library (SysOp; since v0.8.9 an administrator, except in a game they play with another "
        "person).",
    )
    table: GameTableRef | None = Field(
        default=None,
        description="Since v1.0.0: a table's game names its table, to its own players and the "
        "staff; null for any other game.",
    )


class BotsSetting(Contract):
    """The switch between normal and passive bots: SysOp's (v0.8.6) and administrators' (v0.8.7)."""

    passive: StrictBool


class GameState(Contract):
    game: GameSummary
    snapshot: dict[str, Any] | None = Field(
        description="The seat's engine snapshot, unchanged "
        "(contracts/engine-seat-view.schema.json); null once the engine no longer holds the game."
    )


class CardNames(Contract):
    names: list[str]


# Chat (v0.4.4, api/chat.py and api/table_chat.py): what a problem report keeps of a message it
# reports. Here, beside the other shared contracts, since both the chat and the reports need them.

ChatKind = Literal["direct", "table"]


class ReportedMessageRef(Contract):
    """The message a report is about: a friend's (direct) or a table chat's."""

    kind: ChatKind
    id: UUID


class ChatPerson(Contract):
    id: UUID | None
    handle: str | None


class ChatLine(Contract):
    """One message of a reported chat, as the reporter saw it."""

    id: UUID
    sender: ChatPerson | None = Field(description="Null for an alliance's event.")
    channel: Literal["direct", "table", "allies", "spectators"]
    kind: Literal["text", "emote", "event"]
    body: str = Field(description="The text; an emote's or an event's name.")
    seats: list[int] = Field(
        default_factory=list,
        description="At a table: the sender's seat first, then the seats an allies-only message "
        "went to, or an event's two allies.",
    )
    created_at: datetime
    reported: bool = False


class ReportedChat(Contract):
    """A copy of a reported message and the messages before it that the reporter saw."""

    kind: ChatKind
    game_id: UUID | None = None
    reported_user: ChatPerson
    lines: list[ChatLine]
