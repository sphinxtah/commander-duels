"""Administration's activity report (v1.0.5, api/activity.py; the owner's request of 2026-12-03).

"A page in Administration that shows me historical signup data, game result data, etc. … a full
report page with filters so I can investigate any user activity … current user account counts,
last signins, when they joined."

One small site with a history of its own is built here row by row, at moments chosen so that the
day a thing happened on depends on the zone it is read in, and read back through every route: on
SQLite and on PostgreSQL, since the live site is PostgreSQL's and the report's queries (the
aggregates, the ordering by a row's id, the moments compared) are where the two differ.
"""

import csv
import io
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import test_account_data
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_games import Account, build, connect

from api.identity import utcnow
from api.models import (
    Auction,
    AuctionBid,
    AuditEvent,
    BoosterCollation,
    CardConcept,
    CardPrinting,
    CatalogRevision,
    Deck,
    DeckRevision,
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
)

database = test_account_data.database

PATH = "/api/v1/admin/activity"
BOM = chr(0xFEFF)
PHOENIX = "America/Phoenix"
NOVEMBER = {"from": "2026-10-30", "to": "2026-11-14"}


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=UTC)


def dummy(column: Any) -> Any:
    kind = datetime if type(column.type).__name__ == "UtcDateTime" else column.type.python_type
    if kind is UUID:
        return uuid4()
    return {
        str: "x",
        bool: False,
        int: 0,
        float: 0.0,
        datetime: at(1, 0),
        date: date(2026, 11, 1),
    }.get(kind, {})


def row(model: Any, **values: Any) -> Any:
    """A row with what the test says of it, and something in every other column that must hold
    a value: the tables a purchase or an auction hangs on have many, none of which matter here."""
    for column in model.__table__.columns:
        optional = (
            column.nullable or column.default is not None or column.server_default is not None
        )
        if column.name not in values and not optional:
            values[column.name] = dummy(column)
    return model(**values)


class Site:
    """The accounts and their history."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.root = Account(client, "sysop", kind="sysop")
        self.eve, self.mod, self.ada = (Account(client, name) for name in ("eve", "mod", "ada"))
        with self.db() as db:
            db.add(RoleGrant(user_id=self.eve.id, role="administrator", granted_at=utcnow()))
            db.add(RoleGrant(user_id=self.mod.id, role="moderator", granted_at=utcnow()))
            # Ada joined at ten in the evening of 31 October in Arizona, which is 1 November's
            # fifth hour in UTC.
            ada = db.get_one(User, self.ada.id)
            ada.created_at = at(1, 5)
            people = {
                "bob": {"created_at": at(10, 18), "last_seen_at": utcnow() - timedelta(days=2)},
                "zed": {"created_at": at(2, 12, month=9), "status": "banned", "ban_reason": "Rude"},
                "old": {"created_at": at(3, 12, month=9), "status": "deleted", "handle": None},
            }
            for name, more in people.items():
                values = {
                    "handle": name,
                    "normalized_handle": name if more.get("handle", name) else None,
                    "display_name": "=cmd()" if name == "zed" else name,
                    "status": "active",
                    "onboarding": "complete",
                } | more
                db.add(User(**values))
            db.flush()
            self.bob, self.zed, self.old = (
                db.scalars(select(User.id).where(User.display_name == name)).one()
                for name in ("bob", "=cmd()", "old")
            )
            self.fill(db)
            db.commit()

    def db(self) -> Session:
        return Session(self.client.app.state.database, expire_on_commit=False)  # type: ignore[attr-defined]

    def fill(self, db: Session) -> None:
        ada, bob, root, eve = self.ada.id, self.bob, self.root.id, self.eve.id
        db.add(
            ExternalIdentity(
                user_id=ada,
                issuer="g",
                subject="ada",
                email="ada@example.com",
                email_verified=True,
                created_at=at(1, 5),
                last_login_at=at(12, 20),
            )
        )
        db.add(
            ExternalIdentity(
                user_id=bob,
                issuer="g",
                subject="bob",
                email="bob@example.com",
                created_at=at(10, 18),
                last_login_at=at(10, 18),
            )
        )

        def audited(
            action: str, moment: datetime, actor: UUID | None, target: UUID | None, **details: Any
        ) -> None:
            db.add(
                AuditEvent(
                    occurred_at=moment,
                    actor_id=actor,
                    action=action,
                    target_user_id=target,
                    source_address="203.0.113.7" if actor != root else "10.20.0.5",
                    details=details,
                )
            )

        audited("auth.google_signup", at(1, 5), ada, ada, status="active")
        # As a first sign-in writes them: the account made, and then signed in.
        audited("auth.google_login", at(1, 5) + timedelta(seconds=1), ada, ada)
        audited("auth.google_login", at(10, 18), bob, bob)
        # Three in the morning of the 11th in UTC is eight in the evening of the 10th in Arizona.
        audited("auth.google_login", at(11, 3), ada, ada)
        audited("auth.logout", at(11, 6), ada, ada)
        audited("auth.google_login", at(12, 20), ada, ada)
        audited("auth.google_login_refused", at(12, 23), None, self.zed, reason="account_disabled")
        audited("auth.google_login_failed", at(13, 1), None, None, reason="bad_signature")
        audited("auth.sysop_login", at(13, 2), root, root)
        audited("admin.user_banned", at(14, 9), eve, self.zed, reason="Rude", until=None)
        audited("economy.tokens_granted", at(14, 10), root, ada, amount=100, reason="Thanks")
        audited("profile.updated", at(14, 11), ada, ada)

        def game(
            finished: datetime, owner: UUID, kind: str, results: list[tuple[UUID, str]], bots: int
        ) -> UUID:
            played = Game(
                id=uuid4(),
                kind=kind,
                format="commander",
                status="finished",
                created_by=owner,
                created_at=finished - timedelta(minutes=23),
                finished_at=finished,
                bot_skill=1,
                turn_cap=60,
            )
            db.add(played)
            db.flush()
            for seat, (player, outcome) in enumerate(results):
                db.add(
                    PlayerResult(
                        game_id=played.id,
                        seat=seat,
                        user_id=player,
                        outcome=outcome,
                        format="commander",
                        kind=kind,
                        seats=len(results) + bots,
                        players=len(results),
                        bots=bots,
                        bot_skill=1 if bots else None,
                        turns=14,
                        started_at=finished - timedelta(minutes=23),
                        finished_at=finished,
                        policy="test",
                        mode=kind,
                    )
                )
            return played.id

        # Four in the morning of the 11th in UTC: nine in the evening of the 10th in Arizona.
        table = game(at(11, 4), ada, "table", [(ada, "win"), (bob, "loss")], bots=1)
        game(at(12, 21), ada, "practice", [(ada, "loss")], bots=3)
        own = game(at(13, 15), root, "practice", [(root, "win")], bots=1)

        def tokens(user: UUID, kind: str, amount: int, moment: datetime, **more: Any) -> None:
            db.add(
                TokenEntry(
                    user_id=user,
                    kind=kind,
                    amount=amount,
                    key=uuid4().hex,
                    policy="test",
                    created_at=moment,
                    **more,
                )
            )

        tokens(ada, "welcome", 5000, at(1, 5))
        tokens(ada, "human_win", 50, at(11, 4), game_id=table)
        tokens(ada, "pack", -746, at(12, 22), reason="Zendikar Rising Draft Booster Pack")
        tokens(ada, "grant", 100, at(14, 10), reason="Thanks", actor_id=root)
        tokens(root, "bot_win", 10, at(13, 15), game_id=own)

        product = row(
            ShopProduct,
            name="Zendikar Rising Draft Booster Pack",
            set_code="ZNR",
            booster="draft",
            origin="price_list",
        )
        db.add(product)
        db.flush()
        collation = row(BoosterCollation, product_id=product.id)
        bought = row(
            Pack,
            user_id=ada,
            product_id=product.id,
            source="purchase",
            tokens=746,
            created_at=at(12, 22),
        )
        db.add_all([collation, bought])
        db.flush()
        # What a box put in the inventory is its contents, not a purchase: never in the report.
        db.add(
            row(
                Pack,
                user_id=ada,
                product_id=product.id,
                source="purchase",
                grant_id=bought.id,
                created_at=at(12, 22),
            )
        )
        db.add(
            row(
                PackOpening,
                pack_id=bought.id,
                user_id=ada,
                product_id=product.id,
                collation_id=collation.id,
                created_at=at(12, 22, 5),
            )
        )
        deck = row(Deck, owner_id=bob, format="commander")
        db.add(deck)
        db.flush()
        revision = row(DeckRevision, deck_id=deck.id, format="commander", number=1)
        db.add(revision)
        db.flush()
        db.add(
            row(
                StarterPurchase,
                user_id=bob,
                deck_id=deck.id,
                revision_id=revision.id,
                format="commander",
                title="Draconic Dissent",
                tokens=9000,
                created_at=at(12, 23),
            )
        )

        catalog = row(CatalogRevision)
        db.add(catalog)
        db.flush()
        concept = row(
            CardConcept, name="Black Lotus", first_revision=catalog.id, changed_revision=catalog.id
        )
        db.add(concept)
        db.flush()
        printing = row(
            CardPrinting,
            concept_id=concept.id,
            first_revision=catalog.id,
            changed_revision=catalog.id,
        )
        db.add(printing)
        db.flush()
        # Sold and bought are one row at one moment: two events that a page's edge must not part.
        sold = Auction(
            seller_id=ada,
            concept_id=concept.id,
            printing_id=printing.id,
            finish="foil",
            starting_bid=100,
            buy_now=500,
            duration="24h",
            status="sold",
            current_bid=500,
            high_bidder_id=bob,
            bid_count=2,
            buyer_id=bob,
            sold_price=500,
            request_key=uuid4().hex,
            created_at=at(13, 10),
            ends_at=at(14, 10),
            ended_at=at(13, 12),
        )
        db.add(sold)
        db.flush()
        self.auction = sold.id
        for amount, moment, now, status in (
            (150, at(13, 11), False, "returned"),
            (500, at(13, 12), True, "won"),
        ):
            db.add(
                AuctionBid(
                    auction_id=sold.id,
                    bidder_id=bob,
                    amount=amount,
                    buy_now=now,
                    status=status,
                    request_key=uuid4().hex,
                    created_at=moment,
                )
            )


@pytest.fixture
def site(database: str) -> Iterator[Site]:
    command.upgrade(Config("alembic.ini"), "head")
    with connect(build(database, None)) as client:
        yield Site(client)


def read(account: Account, path: str, **params: Any) -> Any:
    answer = account.http.get(
        f"{PATH}{path}", params=params, headers={"cookie": f"__Host-cd_session={account.token}"}
    )
    assert answer.status_code == 200, answer.text
    return answer.json()


def refused(account: Account, path: str, **params: Any) -> tuple[int, str]:
    answer = account.http.get(
        f"{PATH}{path}", params=params, headers={"cookie": f"__Host-cd_session={account.token}"}
    )
    return answer.status_code, answer.json()["code"]


def kinds(found: dict[str, Any]) -> list[str]:
    return [event["kind"] for event in found["items"]]


def timeline(account: Account, limit: int = 200, **params: Any) -> list[dict[str, Any]]:
    """Every page of a timeline, in the order it comes."""
    found: list[dict[str, Any]] = []
    cursor = None
    for _ in range(200):
        more = {"cursor": cursor} if cursor else {}
        page = read(account, "/events", limit=limit, **params, **more)
        found.extend(page["items"])
        cursor = page["next_cursor"]
        if cursor is None:
            return found
    raise AssertionError("the timeline never ends")


def test_the_report_is_for_those_who_read_the_audit_log(site: Site) -> None:
    for path in (
        "/overview",
        "/trends",
        "/accounts",
        "/events",
        "/accounts.csv",
        "/events.csv",
        f"/accounts/{site.ada.id}",
    ):
        assert refused(site.ada, path) == (403, "forbidden"), path
        assert refused(site.mod, path) == (403, "forbidden"), path
        for reader in (site.eve, site.root):
            answer = reader.get(f"{PATH}{path}")
            assert answer.status_code == 200, (path, answer.text)
    assert site.client.get(f"{PATH}/overview").status_code == 401


def test_the_overview_counts_the_accounts_as_they_stand(site: Site) -> None:
    found = read(site.eve, "/overview")
    # SysOp is no account of the count; the deleted one is counted apart.
    assert found["accounts"] == {
        "total": 5,
        "active": 4,
        "banned": 1,
        "disabled": 0,
        "pending": 0,
        "denied": 0,
        "deleted": 1,
    }
    assert (found["administrators"], found["moderators"]) == (1, 1)
    # The oldest account is Zed's, of 2 September.
    assert found["since"] == "2026-09-02T12:00:00Z"
    # Eve, the moderator and Ada hold sessions; Bob and Zed never signed in here.
    assert found["signed_in"] == 3
    # Bob was seen two days ago: within the week, not within the day.
    assert found["seen"]["week"] - found["seen"]["day"] == 1
    # Eve and the moderator were made a moment ago; the history's accounts long before.
    assert found["joined"]["day"] == 2
    # Active accounts that never finished a game: Eve and the moderator.
    assert found["never_played"] == 2
    assert read(site.root, "/overview")["accounts"] == found["accounts"]


def by_start(found: dict[str, Any]) -> dict[str, dict[str, int]]:
    return {
        point["start"]: {name: count for name, count in point.items() if name != "start" and count}
        for point in found["points"]
        if any(count for name, count in point.items() if name != "start")
    }


def test_the_trends_are_counted_in_the_days_of_the_readers_zone(site: Site) -> None:
    arizona = read(site.eve, "/trends", tz=PHOENIX, **NOVEMBER)
    assert (arizona["start"], arizona["end"], arizona["bucket"]) == (
        "2026-10-30",
        "2026-11-14",
        "day",
    )
    assert [point["start"] for point in arizona["points"]][:3] == [
        "2026-10-30",
        "2026-10-31",
        "2026-11-01",
    ]
    assert len(arizona["points"]) == 16
    assert by_start(arizona) == {
        "2026-10-31": {"signups": 1, "sign_ins": 1, "accounts_signed_in": 1},
        # Bob's first sign-in, Ada's of that evening, and the table's game they both played.
        "2026-11-10": {
            "signups": 1,
            "sign_ins": 2,
            "accounts_signed_in": 2,
            "games": 1,
            "players": 2,
        },
        "2026-11-12": {"sign_ins": 1, "accounts_signed_in": 1, "games": 1, "players": 1},
        # SysOp's own game is a game; SysOp is no player of the count.
        "2026-11-13": {"games": 1},
    }
    assert arizona["totals"] == {
        "start": "2026-10-30",
        "signups": 2,
        "sign_ins": 4,
        "accounts_signed_in": 2,
        "games": 3,
        "players": 2,
    }
    # The same moments in UTC's days: Ada joined on 1 November, and the table's game was the 11th's.
    utc = by_start(read(site.eve, "/trends", tz="UTC", **NOVEMBER))
    assert utc["2026-11-01"] == {"signups": 1, "sign_ins": 1, "accounts_signed_in": 1}
    assert utc["2026-11-11"] == {"sign_ins": 1, "accounts_signed_in": 1, "games": 1, "players": 2}
    assert "2026-10-31" not in utc
    # Weeks start on Sunday, as the site's do; a month is its calendar month.
    weeks = read(site.eve, "/trends", tz=PHOENIX, bucket="week", **NOVEMBER)
    assert [point["start"] for point in weeks["points"]] == [
        "2026-10-25",
        "2026-11-01",
        "2026-11-08",
    ]
    assert weeks["points"][2] | {"start": ""} == {
        "start": "",
        "signups": 1,
        "sign_ins": 3,
        "accounts_signed_in": 2,
        "games": 3,
        "players": 2,
    }
    months = read(site.eve, "/trends", tz=PHOENIX, bucket="month", **NOVEMBER)
    assert [(point["start"], point["signups"]) for point in months["points"]] == [
        ("2026-10-01", 1),
        ("2026-11-01", 1),
    ]
    # With no range: the last thirty days, to today.
    assert len(read(site.eve, "/trends")["points"]) == 30
    assert refused(site.eve, "/trends", tz="Mars/Olympus") == (422, "invalid_time_zone")
    assert refused(site.eve, "/trends", **{"from": "2026-11-14", "to": "2026-11-01"}) == (
        422,
        "invalid_range",
    )
    assert refused(site.eve, "/trends", **{"from": "2020-01-01", "to": "2026-11-01"}) == (
        422,
        "range_too_long",
    )
    assert (
        len(
            read(site.eve, "/trends", bucket="month", **{"from": "2020-01-01", "to": "2026-11-01"})[
                "points"
            ]
        )
        == 83
    )


def handles(found: dict[str, Any]) -> list[str | None]:
    return [line["handle"] for line in found["items"]]


def test_the_accounts_are_listed_with_their_history_and_filtered(site: Site) -> None:
    found = read(site.eve, "/accounts")
    # Newest first; SysOp is not among them, and neither is the deleted account.
    assert found["total"] == 5
    assert handles(found)[2:] == ["bob", "ada", "zed"]
    assert set(handles(found)[:2]) == {"eve", "mod"}
    ada = next(line for line in found["items"] if line["handle"] == "ada")
    assert ada | {"id": ""} == {
        "id": "",
        "handle": "ada",
        "display_name": "ada",
        "email": "ada@example.com",
        "status": "active",
        "roles": [],
        "created_at": "2026-11-01T05:00:00Z",
        "last_sign_in_at": "2026-11-12T20:00:00Z",
        "last_seen_at": None,
        "sign_ins": 3,
        "games": 2,
        "wins": 1,
        "losses": 1,
        "draws": 0,
        "last_game_at": "2026-11-12T21:00:00Z",
        "tokens": 4404,
        "banned_until": None,
    }
    eve = next(line for line in found["items"] if line["handle"] == "eve")
    assert (eve["roles"], eve["games"], eve["tokens"], eve["last_sign_in_at"]) == (
        ["administrator"],
        0,
        0,
        None,
    )

    def listed(**params: Any) -> list[str | None]:
        return handles(read(site.eve, "/accounts", **params))

    assert listed(q="AD") == ["ada"]
    assert listed(q="bob@example") == ["bob"]
    assert listed(status="banned") == ["zed"]
    assert listed(status="deleted") == [None]
    assert listed(role="administrator") == ["eve"]
    assert listed(role="moderator") == ["mod"]
    assert listed(role="player") == ["bob", "ada", "zed"]
    assert listed(played="yes") == ["bob", "ada"]
    assert set(listed(played="no")) == {"eve", "mod", "zed"}
    # Seen two days ago: within the week, and not within the day.
    assert "bob" in listed(seen="week") and "bob" not in listed(seen="day")
    # The accounts made a moment ago by the test, and Zed, were never seen at all.
    assert set(listed(seen="never")) == {"eve", "mod", "ada", "zed"}
    assert listed(seen="older_month") == []
    # Ada joined on 31 October in Arizona and on 1 November in UTC.
    late_october = {"joined_from": "2026-10-01", "joined_to": "2026-10-31"}
    assert listed(tz=PHOENIX, **late_october) == ["ada"]
    assert listed(tz="UTC", **late_october) == []
    assert listed(joined_to="2026-09-30") == ["zed"]
    # Sorted by what the report works out, either way; an account with nothing to sort by is last.
    assert listed(sort="tokens")[0] == "ada"
    assert listed(sort="games")[:2] == ["ada", "bob"]
    assert listed(sort="sign_ins")[:2] == ["ada", "bob"]
    assert listed(sort="last_sign_in")[:2] == ["ada", "bob"]
    assert listed(sort="last_sign_in", order="asc")[:2] == ["bob", "ada"]
    assert listed(sort="handle", order="asc") == ["ada", "bob", "eve", "mod", "zed"]
    assert (listed(sort="last_seen")[0], listed(sort="last_seen", order="asc")[0]) == ("bob", "bob")
    # A page at a time, with the whole count.
    first = read(site.eve, "/accounts", sort="handle", order="asc", limit=2)
    second = read(site.eve, "/accounts", sort="handle", order="asc", limit=2, offset=2)
    assert (first["total"], handles(first), handles(second), second["offset"]) == (
        5,
        ["ada", "bob"],
        ["eve", "mod"],
        2,
    )
    assert refused(site.eve, "/accounts", tz="nowhere") == (422, "invalid_time_zone")
    # SysOp reads the same list: its own account is no player's.
    assert set(handles(read(site.root, "/accounts"))) == {"eve", "mod", "bob", "ada", "zed"}


def test_one_accounts_summary(site: Site) -> None:
    ada = read(site.eve, f"/accounts/{site.ada.id}")
    assert {
        name: ada[name]
        for name in (
            "handle", "email", "email_verified", "first_sign_in_at", "live_sessions", "games",
            "no_results", "games_by_format", "tokens", "tokens_earned", "tokens_spent",
            "packs_bought", "packs_opened", "decks_bought", "auctions_listed", "auctions_sold",
            "auctions_won", "bids",
        )
    } == {
        "handle": "ada",
        "email": "ada@example.com",
        "email_verified": True,
        "first_sign_in_at": "2026-11-01T05:00:00Z",
        "live_sessions": 1,
        "games": 2,
        "no_results": 0,
        "games_by_format": {"commander": 2},
        "tokens": 4404,
        "tokens_earned": 5150,
        "tokens_spent": 746,
        "packs_bought": 1,
        "packs_opened": 1,
        "decks_bought": 0,
        "auctions_listed": 1,
        "auctions_sold": 1,
        "auctions_won": 0,
        "bids": 0,
    }  # fmt: skip
    bob = read(site.eve, f"/accounts/{site.bob}")
    assert (bob["decks_bought"], bob["auctions_won"], bob["bids"], bob["losses"]) == (1, 1, 2, 1)
    zed = read(site.eve, f"/accounts/{site.zed}")
    assert (zed["status"], zed["ban_reason"], zed["sign_ins"]) == ("banned", "Rude", 0)
    # SysOp's account is SysOp's own to look at, and nobody's else.
    assert refused(site.eve, f"/accounts/{site.root.id}") == (404, "http_404")
    assert refused(site.eve, f"/accounts/{uuid4()}") == (404, "http_404")
    own = read(site.root, f"/accounts/{site.root.id}")
    assert (own["games"], own["wins"], own["tokens"]) == (1, 1, 10)


def test_an_accounts_whole_timeline(site: Site) -> None:
    found = read(site.eve, "/events", user=str(site.ada.id))
    assert found["next_cursor"] is None
    # Newest first; what happened at one moment comes in the order of its sources: what staff
    # did before the tokens it gave, a game before the tokens it paid, the tokens before the pack.
    assert [(event["at"][5:16], event["kind"]) for event in found["items"]] == [
        ("11-14T11:00", "profile.updated"),
        ("11-14T10:00", "economy.tokens_granted"),
        ("11-14T10:00", "tokens_grant"),
        ("11-13T12:00", "auction_sold"),
        ("11-13T10:00", "auction_listed"),
        ("11-12T22:05", "pack_opened"),
        ("11-12T22:00", "tokens_pack"),
        ("11-12T22:00", "pack_bought"),
        ("11-12T21:00", "game_lost"),
        ("11-12T20:00", "signed_in"),
        ("11-11T06:00", "signed_out"),
        ("11-11T04:00", "game_won"),
        ("11-11T04:00", "tokens_human_win"),
        ("11-11T03:00", "signed_in"),
        ("11-01T05:00", "signed_in"),
        ("11-01T05:00", "signed_up"),
        ("11-01T05:00", "tokens_welcome"),
    ]
    by_kind = {event["kind"]: event for event in found["items"]}
    assert len(found["items"]) == 17
    won = by_kind["game_won"]
    assert (
        won["summary"] == "Won a Commander game · 2 players and 1 bot · 14 turns · 23 min · table"
    )
    assert (won["group"], won["account"]["label"], won["tokens"], won["game_id"] is not None) == (
        "games",
        "ada",
        None,
        True,
    )
    assert (
        by_kind["game_lost"]["summary"]
        == "Lost a Commander game · 1 player and 3 bots · 14 turns · 23 min · practice"
    )
    assert (by_kind["tokens_pack"]["tokens"], by_kind["tokens_pack"]["summary"]) == (
        -746,
        "Bought at Leng's Card Shop: Zendikar Rising Draft Booster Pack",
    )
    assert (
        by_kind["pack_bought"]["summary"]
        == "Bought Zendikar Rising Draft Booster Pack (ZNR) for 746 tokens"
    )
    assert by_kind["pack_opened"]["summary"] == "Opened Zendikar Rising Draft Booster Pack (ZNR)"
    assert by_kind["auction_listed"]["summary"] == (
        "Listed Black Lotus (foil) for auction: starting bid 100, buy now 500, 24h"
    )
    sold = by_kind["auction_sold"]
    assert (sold["summary"], sold["other"]["label"]) == (
        "Sold Black Lotus (foil) at auction for 500 tokens",
        "bob",
    )
    assert by_kind["signed_up"]["source_address"] == "203.0.113.7"
    # What SysOp did to the account is the site administrator's, with no id and no address.
    granted = by_kind["economy.tokens_granted"]
    assert granted["account"] == {"id": None, "label": "Site administrator"}
    assert (granted["other"]["label"], granted["source_address"], granted["summary"]) == (
        "ada",
        None,
        "Gave or took tokens",
    )
    assert granted["details"] == {"amount": 100, "reason": "Thanks"}
    assert by_kind["tokens_grant"]["other"] == {"id": None, "label": "Site administrator"}
    # SysOp reads its own name and its own address there.
    mine = {
        event["kind"]: event for event in read(site.root, "/events", user=str(site.ada.id))["items"]
    }
    assert mine["economy.tokens_granted"]["account"]["label"] == "SysOp"
    assert mine["economy.tokens_granted"]["source_address"] == "10.20.0.5"


def test_the_timeline_of_everyone_filtered_and_paged(site: Site) -> None:
    whole = timeline(site.eve)
    # Newest first, and every event once whatever the page's size: the auction sold and bought
    # share a row and a moment, and so do a game's two results.
    assert [event["at"] for event in whole] == sorted(
        (event["at"] for event in whole), reverse=True
    )
    ids = [event["id"] for event in whole]
    assert len(set(ids)) == len(ids) == 26
    for size in (1, 2, 3, 7):
        assert [event["id"] for event in timeline(site.eve, limit=size)] == ids
    # SysOp is in none of it for an administrator: not its game, its tokens or its sign-in.
    assert not any(event["account"] and event["account"]["label"] == "SysOp" for event in whole)
    assert sum(event["group"] == "games" for event in whole) == 3
    assert not any(event["kind"] == "tokens_bot_win" for event in whole)
    assert [event["kind"] for event in whole if event["group"] == "sign_ins"].count(
        "signed_in"
    ) == 4
    # A sign-in that failed names nobody; a refused one, the account it was refused to.
    failed = next(event for event in whole if event["kind"] == "sign_in_failed")
    assert (failed["account"], failed["summary"]) == (None, "A sign-in failed (bad signature)")
    turned_away = next(event for event in whole if event["kind"] == "sign_in_refused")
    assert (turned_away["account"]["label"], turned_away["summary"]) == (
        "zed",
        "Sign-in refused (account disabled)",
    )
    banned = next(event for event in whole if event["kind"] == "admin.user_banned")
    assert (banned["account"]["label"], banned["other"]["label"], banned["summary"]) == (
        "eve",
        "zed",
        "Suspended the account",
    )
    # SysOp sees its own beside them.
    everything = timeline(site.root)
    assert len(everything) == 29
    assert {event["kind"] for event in everything} - {event["kind"] for event in whole} == {
        "tokens_bot_win"
    }

    def asked(**params: Any) -> list[str]:
        return [event["kind"] for event in timeline(site.eve, **params)]

    # The table's two results are one moment's, of one source: either may come first.
    games = asked(group="games")
    assert (games[0], sorted(games[1:])) == ("game_lost", ["game_lost", "game_won"])
    assert asked(kind="game_won") == ["game_won"]
    assert asked(group="auctions") == [
        "auction_sold",
        "auction_won",
        "auction_bid",
        "auction_bid",
        "auction_listed",
    ]
    assert asked(group="shop") == ["deck_bought", "pack_opened", "pack_bought"]
    assert asked(group="tokens") == [
        "tokens_grant",
        "tokens_pack",
        "tokens_human_win",
        "tokens_welcome",
    ]
    assert asked(group="audit") == [
        "profile.updated",
        "economy.tokens_granted",
        "admin.user_banned",
    ]
    assert asked(kind="admin.user_banned") == ["admin.user_banned"]
    # A kind narrows its own group and leaves the others whole.
    mixed = asked(group=["tokens", "games"], kind="tokens_pack")
    assert (mixed[:2], sorted(mixed[2:])) == (
        ["tokens_pack", "game_lost"],
        ["game_lost", "game_won"],
    )
    assert asked(group="sign_ins", kind=["signed_up", "signed_out"]) == ["signed_out", "signed_up"]
    # One day of Arizona's: the evening of the 10th there is the morning of the 11th in UTC.
    evening = asked(tz=PHOENIX, **{"from": "2026-11-10", "to": "2026-11-10"})
    assert (evening[0], sorted(evening[1:3]), evening[3:]) == (
        "signed_out",
        ["game_lost", "game_won"],
        ["tokens_human_win", "signed_in", "signed_in"],
    )
    assert asked(tz="UTC", **{"from": "2026-11-10", "to": "2026-11-10"}) == ["signed_in"]
    # Bob's side of the auction and of the table.
    assert asked(user=str(site.bob)) == [
        "auction_won",
        "auction_bid",
        "auction_bid",
        "deck_bought",
        "game_lost",
        "signed_in",
    ]
    assert refused(site.eve, "/events", kind="nothing_of_the_kind") == (422, "unknown_kind")
    assert refused(site.eve, "/events", cursor="bm90IGEgY3Vyc29y") == (422, "invalid_cursor")
    assert refused(site.eve, "/events", user=str(site.root.id)) == (404, "http_404")
    assert refused(site.eve, "/events", **{"from": "2026-11-14", "to": "2026-11-01"}) == (
        422,
        "invalid_range",
    )


def sheet(answer: Any) -> list[list[str]]:
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == "text/csv; charset=utf-8"
    assert answer.headers["content-disposition"].startswith('attachment; filename="')
    text = answer.content.decode("utf-8")
    assert text.startswith(BOM)
    return list(csv.reader(io.StringIO(text.removeprefix(BOM))))


def test_the_report_is_downloaded_as_a_file_and_the_download_is_audited(site: Site) -> None:
    rows = sheet(site.eve.get(f"{PATH}/accounts.csv", sort="handle", order="asc", tz=PHOENIX))
    assert rows[0][:6] == ["Handle", "Name", "Email", "Status", "Roles", "Joined"]
    assert [line[0] for line in rows[1:]] == ["ada", "bob", "eve", "mod", "zed"]
    ada = rows[1]
    # Joined at ten in the evening of 31 October, as Arizona's clock says it.
    assert ada[2:6] == ["ada@example.com", "active", "", "2026-10-31T22:00:00-07:00"]
    assert ada[8:13] + ada[14:] == ["3", "2", "1", "1", "0", "4404"]
    # A name a spreadsheet would run as a formula is made plain text.
    assert rows[5][1] == "'=cmd()"
    assert [
        line[0] for line in sheet(site.eve.get(f"{PATH}/accounts.csv", status="banned"))[1:]
    ] == ["zed"]

    events = sheet(
        site.eve.get(f"{PATH}/events.csv", user=str(site.ada.id), group="tokens", tz=PHOENIX)
    )
    assert events[0] == [
        "When",
        "Group",
        "Kind",
        "Account",
        "Other account",
        "What",
        "Tokens",
        "Address",
        "Details",
    ]
    assert [(line[0], line[2], line[3], line[6]) for line in events[1:]] == [
        ("2026-11-14T03:00:00-07:00", "tokens_grant", "ada", "100"),
        ("2026-11-12T15:00:00-07:00", "tokens_pack", "ada", "-746"),
        ("2026-11-10T21:00:00-07:00", "tokens_human_win", "ada", "50"),
        ("2026-10-31T22:00:00-07:00", "tokens_welcome", "ada", "5000"),
    ]
    assert len(sheet(site.eve.get(f"{PATH}/events.csv"))) == 30
    with site.db() as db:
        exported = db.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "admin.activity_exported")
            .order_by(AuditEvent.occurred_at)
        ).all()
    assert [
        (event.actor_id, event.details["report"], event.details["rows"]) for event in exported
    ] == [
        (site.eve.id, "accounts", 5),
        (site.eve.id, "accounts", 1),
        (site.eve.id, "events", 4),
        (site.eve.id, "events", 29),
    ]
    assert exported[2].target_user_id == site.ada.id
    # The downloads are themselves on record, in the report they came from.
    assert (
        kinds(read(site.eve, "/events", kind="admin.activity_exported"))
        == ["admin.activity_exported"] * 4
    )
