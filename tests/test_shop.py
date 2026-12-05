"""Leng's card shop (v0.4.0): the price curve, drawing packs from a collation, the booster data job
against a fake MTGJSON, and buying, opening and giving packs through the API.

The test collation is tests/fixtures/mtgjson/ZNR.json: a made-up set file whose Zendikar Rising
draft booster draws from the test catalog's printings. No test reaches the network."""

import hashlib
import json
import lzma
import os
import random
import shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import test_progression
from alembic import command
from alembic.config import Config
from catalog_fixtures import FIXTURES, bulk, database, engine_list, import_bulk
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, make_url, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from test_decks_api import starter
from test_games import SERVICE_TOKEN, SYSOP_ADDRESS
from test_progression import Account

from api import collation as collations
from api import lands, products, sales
from api import shop as shop_api
from api.collation import Collation, Layout, Sheet, SheetCard
from api.config import Settings
from api.identity import utcnow
from api.main import create_app
from api.models import (
    AuditEvent,
    BoosterCollation,
    BoosterSyncRun,
    CardConcept,
    CardPrinting,
    Deck,
    LibraryGrant,
    Pack,
    PackCard,
    PackOpening,
    ScheduledJob,
    ShopPriceChange,
    ShopProduct,
    TokenEntry,
    WeeklySale,
)
from catalog import boosters, sync

CONTENT = Path(__file__).resolve().parent.parent / "content"
SET_FILES = FIXTURES / "mtgjson"
SHOP_TABLES = ("pack_cards", "pack_openings", "packs")
RATE_SETTING = products.RATE_SETTING

url = test_progression.url
engine = test_progression.engine


@pytest.fixture(scope="module")
def content(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("shop-content")
    for name in ("planeswalkers.json", "pack-prices.json"):
        shutil.copy(CONTENT / name, folder / name)
    # Starter decks from the test catalog (v0.4.2); the last has no price, so it is not sold.
    decks = [
        starter(
            "starter_red_test", 1, "Red Test", [(1, "Kenrith, the Returned King"), (99, "Mountain")]
        ),
        starter(
            "starter_blue_test", 2, "Blue Test", [(1, "Thrasios, Triton Hero"), (99, "Island")]
        ),
        starter(
            "starter_karlach_test",
            3,
            "Karlach Test",
            [(1, "Karlach, Fury of Avernus"), (1, "Lightning Bolt"), (98, "Mountain")],
        ),
        starter(
            "starter_pir_test", 4, "Pir Test", [(1, "Pir, Imaginative Rascal"), (99, "Forest")]
        ),
    ]
    (folder / "starter-decks.json").write_text(
        json.dumps({"version": 1, "source": "tests", "decks": decks}), encoding="utf-8"
    )
    prices = [
        ("starter_red_test", 6.07),
        ("starter_blue_test", 3.0),
        ("starter_karlach_test", 18.21),
    ]
    (folder / "starter-deck-prices.json").write_text(
        json.dumps({"decks": [{"id": ident, "usd": usd} for ident, usd in prices]}),
        encoding="utf-8",
    )
    # Pack artwork (v0.4.3): the draft booster has a picture; the collector booster's entry names
    # a file elsewhere, so it is drawn in the browser like the set booster, which has none.
    (folder / "pack-art.json").write_text(json.dumps(ART), encoding="utf-8")
    return folder


def picture(name: str, width: int, height: int) -> dict[str, Any]:
    return {"src": f"/packs/{name}.webp", "width": width, "height": height}


ZNR_ART = {
    "small": picture("znr-draft-160", 92, 160),
    "large": picture("znr-draft-480", 276, 480),
    "origin": "tcgplayer",
}
ART = {
    "as_of": "2026-10-22",
    "products": [
        {
            "set": "ZNR",
            "booster": "draft",
            **ZNR_ART,
            "page": "https://www.tcgplayer.com/product/1",
        },
        {
            "set": "ZNR",
            "booster": "collector",
            "small": {"src": "https://elsewhere.example/znr.webp", "width": 92, "height": 160},
            "large": picture("znr-collector-480", 276, 480),
            "origin": "tcgplayer",
        },
    ],
    "generated": [{"set": "ZNR", "booster": "set", "reason": "None found."}],
    "symbols": {"ZNR": "/sets/znr.svg", "KHM": "javascript:alert(1)"},
}


@pytest.fixture(scope="module")
def collated(url: str, content: Path) -> str:
    """The test catalog with the fixture collation, read as the job reads MTGJSON's files."""
    database = create_engine(url)
    counts = boosters.load_local(database, SET_FILES, str(content))
    assert (counts["ready"], counts["revisions"]) == (1, 1)
    database.dispose()
    return url


@pytest.fixture
def client(collated: str, content: Path, engine, tmp_path):
    app = create_app(
        Settings(
            database_url=collated,
            content_dir=str(content),
            catalog_dir=str(tmp_path / "catalog"),
            sysop_networks="10.20.0.0/24",
            engine_service_token=SERVICE_TOKEN,
        )
    )
    app.state.engine_transport = httpx.MockTransport(engine)
    with TestClient(app, base_url="https://testserver", client=SYSOP_ADDRESS) as client:
        # The fixture's one product would always be in the weekly sale (v0.4.3): this week's sale
        # is kept empty, so prices are the shelf's, unless a test draws the week itself.
        with Session(app.state.database) as db:
            no_sale(db)
        # The basic land packs (v0.6.4) are kept off the shelf, so these tests see the fixture's
        # product alone; tests/test_land_packs.py puts them back.
        lands.ensure_land_packs(app.state.database)
        with Session(app.state.database) as db:
            db.execute(
                text("UPDATE shop_products SET on_sale = :no WHERE origin = 'lands'"), {"no": False}
            )
            db.commit()
        yield client
        with Session(app.state.database) as db:
            db.execute(text("DELETE FROM shop_weekly_sales"))
            # A deck saved from an opened pack refers to it (v0.9.8): the decks go first.
            db.execute(text("DELETE FROM decks"))
            for table in SHOP_TABLES:
                db.execute(text(f"DELETE FROM {table}"))
            # No product priced, whatever a test made of the prices (v1.0.0): the next test's
            # first request prices each from the price list at the rate, as a new site does.
            db.execute(text("DELETE FROM shop_price_changes"))
            db.execute(text("DELETE FROM site_settings WHERE key = :key"), {"key": RATE_SETTING})
            db.execute(text("DELETE FROM shop_products WHERE set_code = 'NEW'"))
            for product in db.scalars(select(ShopProduct)):
                product.price = product.price_usd = product.price_basis = None
                product.priced_at = product.priced_by = product.price_reason = None
                product.on_sale = True
                product.sale_reason = product.changed_by = product.changed_at = None
            db.execute(text("DELETE FROM scheduled_jobs"))
            for table in ("token_ledger", "audit_events", "library_grants", "decks"):
                db.execute(text(f"DELETE FROM {table}"))
            for table in ("role_grants", "sessions", "progress_ledger", "users"):
                db.execute(text(f"DELETE FROM {table}"))
            db.commit()


def no_sale(db: Session) -> None:
    db.add(
        WeeklySale(
            week_start=sales.week_of(utcnow())[0], product_ids=[], percent=20, created_at=utcnow()
        )
    )
    db.commit()


def fixture_product(client: TestClient, booster: str = "draft") -> ShopProduct:
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        return db.scalars(
            select(ShopProduct).where(ShopProduct.set_code == "ZNR", ShopProduct.booster == booster)
        ).one()


def funded(client: TestClient, handle: str, tokens: int) -> Account:
    account = Account(client, handle)
    root = Account(client, f"root-{handle}", kind="sysop")
    given = root.send(
        "POST",
        f"/api/v1/admin/users/{account.id}/tokens",
        {"amount": tokens, "reason": "Testing the shop"},
    )
    assert given.status_code == 200, given.text
    return account


def buy(account: Account, product: UUID | str, key: str | None = None) -> Any:
    return account.send(
        "POST", "/api/v1/shop/purchases", {"product": str(product), "key": key or uuid4().hex}
    )


# Prices.

ALPHA_BETA = [("LEA", "default"), ("LEA", "starter"), ("LEB", "default"), ("LEB", "starter")]


# The owner's scope of 2026-11-30: each product it names, its US dollars and its tokens, which
# are three tenths of the scope's since v1.0.1 (his request of 2026-12-01).
NAMED = [
    ("TRK", "play", 6.99, 1_049),
    ("TRK", "collector", 37.99, 5_699),
    ("MSH", "jumpstart", 8.22, 1_233),
    ("TLE", "jumpstart", 5.56, 834),
    ("J25", "jumpstart", 5.56, 834),
    ("LTR", "jumpstart-v2", 24.12, 3_618),
    ("LTR", "jumpstart", 20.20, 3_030),
    ("MOM", "jumpstart", 12.27, 1_841),
    ("ONE", "jumpstart", 8.75, 1_313),
    ("J22", "jumpstart", 9.80, 1_470),
    ("BRO", "jumpstart", 7.56, 1_134),
    ("DMU", "jumpstart", 7.01, 1_052),
    ("JMP", "jumpstart", 6.93, 1_040),
    ("S99", "default", 73.30, 10_995),
    ("TMP", "starter", 285.98, 42_897),
    ("5ED", "starter", 131.79, 19_769),
    ("MIR", "starter", 267.44, 40_116),
    ("ICE", "starter", 199.03, 29_855),
    ("4ED", "starter", 188.52, 28_278),
    ("3ED", "starter", 934.92, 140_238),
    ("2ED", "starter", 9_200.00, 1_380_000),
    ("LEB", "starter", 36_275.05, 5_441_258),
    ("LEA", "starter", 96_733.52, 14_510_028),
]


def test_a_price_is_a_dollar_value_at_150_tokens_a_dollar():
    """v1.0.0, the owner's scope: ROUND(usd x rate), to the nearest whole token, at least 1. The
    rate was 500 then, and is 150 since v1.0.1 cut every price to three tenths."""
    assert products.TOKENS_PER_USD == 150
    assert products.rate_price(6.99) == 1_049
    assert products.rate_price(4.97) == 746
    # The nearest whole token, a half upwards, whatever a float makes of the product.
    assert products.rate_price(0.01) == 2
    assert products.rate_price(0.03) == 5
    assert products.rate_price(1.115, 500) == 558
    assert products.rate_price(0.0001) == products.LOWEST == 1
    assert products.rate_price(4.97, 600) == 2_982
    assert products.valid_rate(150) and products.valid_rate(1) and products.valid_rate(100_000)
    assert not any(products.valid_rate(value) for value in (0, -5, 100_001, 499.5, "500", True))
    listing = products.price_list(str(CONTENT))
    assert listing is not None and len(listing.rows) == 398
    prices = {(row.set_code, row.booster): row for row in listing.rows}
    # Every product the scope names is in the list at the scope's dollars, and costs its tokens.
    assert len(NAMED) == 23
    for code, booster, usd, tokens in NAMED:
        assert prices[code, booster].usd == usd, (code, booster)
        assert products.rate_price(usd) == tokens, (code, booster)
    # Every other product: its market value at the same rate, with no curve and no markdown.
    assert products.rate_price(prices["FRA", "play"].usd or 0) == 911
    assert products.rate_price(prices["3ED", "default"].usd or 0) == 51_492
    assert [
        products.rate_price(prices[code, booster].usd or 0) for code, booster in ALPHA_BETA
    ] == [3_627_506, 14_510_028, 1_269_626, 5_441_258]
    assert all(row.usd and products.rate_price(row.usd) >= 1 for row in listing.rows)
    assert [(row.set_code, row.booster) for row in listing.rows[:4]] == ALPHA_BETA
    for code, booster in ALPHA_BETA:
        row = prices[code, booster]
        assert row.method in ("pack", "estimate") and row.released is not None, row
    # The newest set's two boosters came after the list was read: the maker's suggested prices.
    assert [(row.set_code, row.booster, row.method) for row in listing.rows[-2:]] == [
        ("TRK", "collector", "msrp"),
        ("TRK", "play", "msrp"),
    ]
    assert products.kind_of("theme-w") == "theme"
    assert products.kind_of("collector-special") == "collector"
    assert products.kind_of("default") == "booster"
    assert products.kind_of("vip") == "special"
    assert products.era_of(date(1994, 4, 11)) == "first"
    assert products.era_of(date(2024, 2, 9)) == "play"
    assert products.era_of(date(2020, 9, 25)) == "collector"


def test_a_product_costs_its_static_price_and_nothing_else():
    """The price is the stored one: the market value beside it changes nothing, an unpriced
    product costs nothing and is not sold, and the multipliers of before v1.0.0 are gone."""
    ready = {
        "on_sale": True,
        "data_status": "ready",
        "collation_id": uuid4(),
        "released": date(1993, 8, 5),
    }
    today = date(2026, 11, 30)
    for code, booster in ALPHA_BETA:
        product = ShopProduct(
            set_code=code,
            booster=booster,
            usd=8464.17,
            price=1_269_626,
            price_basis="rate",
            **ready,
        )
        # v0.6.1: Alpha and Beta are sold like any other set; v0.6.2's quarter price is retired.
        assert products.selling(product, today)
        assert products.price_of(product) == (1_269_626, "rate")
        assert products.era_of(product.released) == "first"
    moved = ShopProduct(
        set_code="ZNR", booster="draft", usd=99.0, price=746, price_usd=4.97, price_basis="rate"
    )
    assert products.price_of(moved) == (746, "rate")
    assert (products.reference_usd(moved), products.rate_price(99.0)) == (99.0, 14_850)
    staff = ShopProduct(
        set_code="LEA", booster="default", usd=24183.37, price=1_000, price_basis="manual", **ready
    )
    assert products.price_of(staff) == (1_000, "manual")
    kept = ShopProduct(set_code="NEW", booster="play", price=150, price_basis="legacy", **ready)
    assert products.price_of(kept) == (150, "legacy") and products.selling(kept, today)
    # The retired staff price of before v1.0.0 is read no more.
    unpriced = ShopProduct(set_code="NEW", booster="collector", price_override=750, **ready)
    assert products.price_of(unpriced) == (0, "unpriced")
    assert not products.priced(unpriced) and not products.selling(unpriced, today)
    assert products.reference_usd(unpriced) is None
    assert sales.sale_price(14_510_028) == 11_608_022


# Drawing.


def sheet_of(
    *cards: tuple[UUID, int], foil: bool = False, colors: str = "", **flags: bool
) -> Sheet:
    finish = "foil" if foil else "nonfoil"
    return Sheet(
        foil=foil,
        fixed=flags.get("fixed", False),
        balance_colors=flags.get("balance_colors", False),
        allow_duplicates=flags.get("allow_duplicates", False),
        cards=tuple(SheetCard(card, weight, colors, finish) for card, weight in cards),
    )


def ids(count: int) -> list[UUID]:
    return [uuid4() for _ in range(count)]


def test_packs_follow_the_layout_and_sheet_weights():
    commons, (rare, mythic) = ids(4), ids(2)
    collation = Collation(
        layouts=(
            Layout((("common", 2), ("rare", 1)), 3),
            Layout((("common", 2), ("mythic", 1)), 1),
        ),
        sheets={
            "common": sheet_of(*((card, 1) for card in commons)),
            "rare": sheet_of((rare, 3), (mythic, 1)),
            "mythic": sheet_of((mythic, 1)),
        },
    )
    rng = random.Random(20261021)
    packs = 20_000
    layouts: Counter[int] = Counter()
    seen: Counter[UUID] = Counter()
    for _ in range(packs):
        layout, pulled = collations.draw(collation, rng)
        layouts[layout] += 1
        assert len(pulled) == 3
        assert len({card.printing_id for card in pulled}) == 3
        seen.update(card.printing_id for card in pulled)
    assert layouts[0] / packs == pytest.approx(0.75, abs=0.015)
    # The rare slot: 3 in 4 rare, 1 in 4 mythic; and the mythic layout always a mythic.
    assert seen[rare] / packs == pytest.approx(0.75 * 0.75, abs=0.015)
    assert seen[mythic] / packs == pytest.approx(0.75 * 0.25 + 0.25, abs=0.015)
    # Two commons a pack, never the same twice: each common is in half the packs.
    for card in commons:
        assert seen[card] / packs == pytest.approx(0.5, abs=0.015)


def test_duplicates_foils_fixed_and_balanced_sheets():
    shared, other = ids(2)
    rng = random.Random(7)
    overlapping = Collation(
        layouts=(Layout((("common", 1), ("commonUncommon", 1), ("foil", 1)), 1),),
        sheets={
            "common": sheet_of((shared, 1)),
            "commonUncommon": sheet_of((shared, 100), (other, 1)),
            "foil": sheet_of((shared, 1), foil=True),
        },
    )
    for _ in range(200):
        _, pulled = collations.draw(overlapping, rng)
        # The same printing never twice in one finish; a foil copy of it may come too.
        assert [(card.printing_id, card.finish) for card in pulled] == [
            (shared, "nonfoil"),
            (other, "nonfoil"),
            (shared, "foil"),
        ]
    repeated = Collation(
        layouts=(Layout((("land", 3),), 1),),
        sheets={"land": sheet_of((shared, 1), allow_duplicates=True)},
    )
    assert [card.printing_id for card in collations.draw(repeated, rng)[1]] == [shared] * 3
    pair = ids(2)
    fixed = Collation(
        layouts=(Layout((("pair", 2), ("common", 1)), 1),),
        sheets={
            "pair": sheet_of((pair[0], 1), (pair[1], 1), fixed=True),
            "common": sheet_of((pair[0], 1), (other, 1)),
        },
    )
    for _ in range(50):
        assert [card.printing_id for card in collations.draw(fixed, rng)[1]] == [*pair, other]
    by_color = {color: ids(3) for color in "WUBRG"}
    balanced = Collation(
        layouts=(Layout((("common", 5),), 1),),
        sheets={
            "common": Sheet(
                foil=False,
                fixed=False,
                balance_colors=True,
                allow_duplicates=False,
                cards=tuple(
                    SheetCard(card, 1, color, "nonfoil")
                    for color, cards in by_color.items()
                    for card in cards
                ),
            )
        },
    )
    color_of = {card: color for color, cards in by_color.items() for card in cards}
    for _ in range(200):
        _, pulled = collations.draw(balanced, rng)
        assert sorted(color_of[card.printing_id] for card in pulled) == sorted("WUBRG")
    # Stored and read back, a collation is the same, with the same digest.
    layouts, sheets = balanced.to_json()
    again = collations.from_json(json.loads(json.dumps(layouts)), json.loads(json.dumps(sheets)))
    assert again == balanced and again.digest() == balanced.digest()
    with pytest.raises(ValueError):
        collations.from_json([{"contents": {"missing": 1}, "weight": 1}], sheets)


def test_a_withheld_card_gives_way_to_another_from_its_sheet():
    """A pack keeps its size and each slot its sheet, so its rarity odds, silently. Since v0.6.2
    only a card out of the game (a token, here) or out of reach is withheld: the engine's
    playing a card no longer matters. A sheet holding nothing else (a token's) gives nothing."""
    commons, (rare, gone_rare), token = ids(3), ids(2), uuid4()
    gone = commons[0]
    collation = Collation(
        layouts=(Layout((("common", 2), ("rare", 1), ("token", 1)), 1),),
        sheets={
            "common": sheet_of(*((card, 1) for card in commons)),
            "rare": sheet_of((rare, 1), (gone_rare, 3)),
            "token": sheet_of((token, 1)),
        },
    )
    withheld = frozenset({gone, gone_rare, token})
    rng = random.Random(20261022)
    for _ in range(2_000):
        _, pulled = collations.draw(collation, rng, withheld)
        assert [card.sheet for card in pulled] == ["common", "common", "rare"]
        assert not withheld & {card.printing_id for card in pulled}
        assert len({card.printing_id for card in pulled[:2]}) == 2
        assert pulled[2].printing_id == rare
    # With nothing withheld, the draw gives what it drew: the rare drawn three times in four.
    rares: Counter[UUID] = Counter(
        collations.draw(collation, rng)[1][2].printing_id for _ in range(2_000)
    )
    assert rares[gone_rare] / 2_000 == pytest.approx(0.75, abs=0.03)


def test_finishes_follow_the_sheet_and_the_printing():
    assert boosters.finish_of(False, "common", ("nonfoil", "foil")) == "nonfoil"
    assert boosters.finish_of(False, "specialGuest", ("foil",)) == "foil"
    assert boosters.finish_of(True, "foil", ("nonfoil", "foil")) == "foil"
    assert boosters.finish_of(True, "etchedFoil", ("etched",)) == "etched"
    assert boosters.finish_of(True, "foilRare", ("etched",)) == "etched"
    # Conflux's code is a reserved file name on Windows; MTGJSON serves it with an underscore.
    base = "https://mtgjson.com/api/v5"
    assert boosters.file_url(base, "CON") == f"{base}/CON_.json.xz"
    assert boosters.file_url(base, "ZNR") == f"{base}/ZNR.json.xz"


# The booster data job.


def compressed(content: dict[str, Any]) -> bytes:
    return lzma.compress(json.dumps(content).encode())


def fixture_set() -> dict[str, Any]:
    return json.loads((SET_FILES / "ZNR.json").read_text(encoding="utf-8"))


class FakeMtgjson:
    """MTGJSON's file host: .json.xz files by name, with ETags, answering If-None-Match."""

    def __init__(self, files: dict[str, dict[str, Any]]) -> None:
        self.files = {f"{name}.json.xz": compressed(content) for name, content in files.items()}
        self.requests: list[httpx.Request] = []
        self.status: int | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        assert request.url.host == "mtgjson.com"
        if self.status is not None:
            return httpx.Response(self.status)
        body = self.files.get(request.url.path.rsplit("/", 1)[-1])
        if body is None:
            return httpx.Response(404)
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        if request.headers.get("if-none-match") == tag:
            return httpx.Response(304, headers={"etag": tag})
        return httpx.Response(
            200,
            stream=httpx.ByteStream(body),
            headers={"etag": tag, "last-modified": "Wed, 21 Oct 2026 08:00:00 GMT"},
        )


@pytest.fixture
def job_content(tmp_path) -> Path:
    """A short price list from an earlier day, so a set released since can be found."""
    folder = tmp_path / "content"
    folder.mkdir()
    rows = [
        ("ZNR", "Zendikar Rising", "2020-09-25", "draft", 4.97),
        ("ZNR", "Zendikar Rising", "2020-09-25", "set", 7.94),
        ("3ED", "Revised Edition", "1994-04-11", "default", 343.28),
        ("LEA", "Limited Edition Alpha", "1993-08-05", "default", 30000.0),
    ]
    listing = {
        "as_of": "2026-01-01",
        "products": [
            {
                "set": code,
                "set_name": name,
                "released": released,
                "booster": booster,
                "name": f"{name} {booster}",
                "usd": usd,
                "method": "pack",
                "source": None,
            }
            for code, name, released, booster, usd in rows
        ],
    }
    (folder / "pack-prices.json").write_text(json.dumps(listing), encoding="utf-8")
    return folder


def job_world(tmp_path: Path, job_content: Path) -> tuple[Any, Settings]:
    engine = database(tmp_path)
    import_bulk(engine, tmp_path / "files", bulk(), engine_list())
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/catalog.db",
        catalog_dir=str(tmp_path / "catalog"),
        content_dir=str(job_content),
    )
    return engine, settings


def run_job(engine: Any, settings: Settings, host: FakeMtgjson) -> sync.Outcome:
    now = datetime.now(UTC)
    with Session(engine) as session, session.begin():
        job = boosters.request_now(session, uuid4(), now)
        assert job is not None
        session.flush()
        job.status, job.generation, job.lease_until = "running", 1, now + timedelta(minutes=5)
        claimed = sync.Claimed(job.id, 1, dict(job.payload))
    with httpx.Client(transport=httpx.MockTransport(host)) as http:
        outcome = boosters.handle(engine, settings, http, claimed, None, pause=0)
    sync.settle(engine, claimed, outcome, datetime.now(UTC))
    return outcome


def set_list(*sets: tuple[str, str, str]) -> dict[str, Any]:
    return {
        "meta": {"version": "5.3.0+fixture"},
        "data": [
            {"code": code, "name": code, "releaseDate": released, "type": kind}
            for code, released, kind in sets
        ],
    }


def test_the_job_collates_resolves_and_asks_only_for_changes(tmp_path, job_content):
    engine, settings = job_world(tmp_path, job_content)
    later = fixture_set()
    later["data"].update(code="TRK", name="Star Trek", releaseDate="2026-03-01")
    later["data"]["booster"] = {"play": later["data"]["booster"]["draft"]}
    later["data"]["booster"]["play"]["name"] = "Star Trek Play Booster"
    host = FakeMtgjson(
        {
            "ZNR": fixture_set(),
            "TRK": later,
            "SetList": set_list(
                ("TRK", "2026-03-01", "expansion"),
                ("YTRK", "2026-03-02", "alchemy"),
                ("OLD", "2025-12-01", "expansion"),
                ("FUT", "2099-01-01", "expansion"),
            ),
        }
    )
    assert run_job(engine, settings, host).code == "imported"
    with Session(engine) as db:
        found = {(row.set_code, row.booster): row for row in db.scalars(select(ShopProduct))}
        assert set(found) == {
            ("ZNR", "draft"),
            ("ZNR", "set"),
            ("3ED", "default"),
            ("LEA", "default"),
            ("TRK", "play"),
        }
        draft, play = found["ZNR", "draft"], found["TRK", "play"]
        assert (draft.data_status, draft.pack_size, draft.origin) == ("ready", 15, "price_list")
        # Alpha is a product like any other since v0.6.1; this host has no file for it.
        assert found["ZNR", "set"].data_status == found["3ED", "default"].data_status == "missing"
        assert found["LEA", "default"].data_status == "missing"
        # A set after the price list has no price (v1.0.0): it is never priced at nothing or by
        # a guess, and is not sold until an administrator prices it.
        assert (play.origin, play.name, play.data_status) == (
            "mtgjson",
            "Star Trek Play Booster",
            "ready",
        )
        assert products.price_of(play) == (0, "unpriced")
        assert (play.on_sale, products.selling(play, date(2026, 11, 30))) == (True, False)
        # The fixture's product was priced as the list first named it: $4.97 at 150 a dollar.
        assert (draft.price, draft.price_usd, draft.price_basis) == (746, 4.97, "rate")
        assert (draft.priced_by, products.selling(draft, date(2026, 11, 30))) == (None, True)
        collation = db.get_one(BoosterCollation, draft.collation_id)
        assert (collation.revision, collation.mtgjson_version, collation.cards) == (
            1,
            "5.3.0+fixture",
            44,
        )
        assert collation.sheets["foil"]["foil"] is True  # type: ignore[index]
        run = db.scalars(select(BoosterSyncRun)).one()
        assert run.status == "succeeded"
        assert run.stats["revisions"] == 2 and run.stats["discovered"] == ["TRK/play"]
    first = [request.url.path for request in host.requests]
    assert first[0] == "/api/v5/SetList.json.xz"
    assert {
        "/api/v5/ZNR.json.xz",
        "/api/v5/TRK.json.xz",
        "/api/v5/3ED.json.xz",
        "/api/v5/LEA.json.xz",
    } <= set(first)
    assert all(
        request.headers["user-agent"].startswith("CommanderDuels/") for request in host.requests
    )
    assert not any("if-none-match" in request.headers for request in host.requests)
    # The next run asks only for changes, and nothing changed: no new revision.
    host.requests.clear()
    assert run_job(engine, settings, host).code == "unchanged"
    asked = [request for request in host.requests if request.url.path.endswith("ZNR.json.xz")]
    assert asked and all("if-none-match" in request.headers for request in asked)
    with Session(engine) as db:
        assert (
            db.scalar(
                select(BoosterCollation.revision)
                .order_by(BoosterCollation.revision.desc())
                .limit(1)
            )
            == 1
        )
        latest = db.scalars(
            select(BoosterSyncRun).order_by(BoosterSyncRun.started_at.desc())
        ).first()
        assert latest is not None and latest.status == "unchanged"
        assert latest.stats["downloaded"] == [] and latest.stats["unchanged"] >= 2
    # A changed booster is a new revision; the old one stays for the packs it opened.
    changed = fixture_set()
    changed["data"]["booster"]["draft"]["boosters"][0]["weight"] = 5
    host.files["ZNR.json.xz"] = compressed(changed)
    assert run_job(engine, settings, host).code == "imported"
    with Session(engine) as db:
        revisions = db.scalars(
            select(BoosterCollation.revision)
            .join(ShopProduct, ShopProduct.id == BoosterCollation.product_id)
            .where(ShopProduct.set_code == "ZNR")
        ).all()
        assert sorted(revisions) == [1, 2]
    engine.dispose()


def test_unresolved_cards_keep_a_product_off_sale(tmp_path, job_content):
    engine, settings = job_world(tmp_path, job_content)
    broken = fixture_set()
    broken["data"]["cards"].append(
        {
            "uuid": "made-up-uuid",
            "name": "A Card From Tomorrow",
            "identifiers": {"scryfallId": str(uuid4())},
        }
    )
    broken["data"]["booster"]["draft"]["sheets"]["rareMythic"]["cards"]["made-up-uuid"] = 1
    host = FakeMtgjson({"ZNR": broken})
    run_job(engine, settings, host)
    with Session(engine) as db:
        draft = db.scalars(
            select(ShopProduct).where(ShopProduct.set_code == "ZNR", ShopProduct.booster == "draft")
        ).one()
        assert (draft.data_status, draft.unresolved_count, draft.collation_id) == (
            "unresolved",
            1,
            None,
        )
        assert draft.unresolved[0]["name"] == "A Card From Tomorrow"
        assert not products.selling(draft, date.today())
    engine.dispose()


def test_the_job_waits_retries_and_is_scheduled_weekly(tmp_path, job_content):
    empty = database(tmp_path)
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/catalog.db",
        catalog_dir=str(tmp_path / "catalog"),
        content_dir=str(job_content),
    )
    # Before the catalog's first import, the run waits without counting an attempt.
    outcome = run_job(empty, settings, FakeMtgjson({}))
    assert (outcome.status, outcome.code) == ("pending", "waiting_for_catalog")
    with Session(empty) as db:
        assert db.scalars(select(BoosterSyncRun)).all() == []
        assert db.scalars(select(ScheduledJob)).one().payload.get("attempt", 1) == 1
    empty.dispose()
    (tmp_path / "world").mkdir()
    engine, settings = job_world(tmp_path / "world", job_content)
    host = FakeMtgjson({"ZNR": fixture_set()})
    host.status = 503
    outcome = run_job(engine, settings, host)
    assert (outcome.status, outcome.code) == ("pending", "mtgjson_unavailable")
    with Session(engine) as db:
        run = db.scalars(select(BoosterSyncRun)).one()
        assert run.status == "failed" and run.next_attempt_at is not None
    # Weekly: this week's run and next week's, each once, due on Monday.
    now = datetime(2026, 10, 21, 12, tzinfo=UTC)
    boosters.ensure_scheduled(engine, settings, now)
    boosters.ensure_scheduled(engine, settings, now)
    with Session(engine) as db:
        weekly = db.scalars(
            select(ScheduledJob)
            .where(ScheduledJob.deduplication_key.like("booster_sync:2026-W%"))
            .order_by(ScheduledJob.due_at)
        ).all()
        assert [job.deduplication_key for job in weekly] == [
            "booster_sync:2026-W43",
            "booster_sync:2026-W44",
        ]
        assert [job.due_at.date() for job in weekly] == [date(2026, 10, 19), date(2026, 10, 26)]
        assert boosters.request_now(db, uuid4(), now) is None
    engine.dispose()


def test_products_without_booster_data_get_a_run_when_the_worker_starts(tmp_path, job_content):
    # v0.6.1: Alpha and Beta came with a deploy and waited for Monday's run.
    engine, settings = job_world(tmp_path, job_content)
    now = datetime(2026, 10, 24, 20, tzinfo=UTC)
    assert boosters.ensure_collated(engine, settings, now)
    # Once for the same products waiting: a start after a run that could not build them queues
    # nothing more.
    assert not boosters.ensure_collated(engine, settings, now)
    with Session(engine) as db:
        [job] = db.scalars(
            select(ScheduledJob).where(ScheduledJob.deduplication_key.like("%:waiting:%"))
        ).all()
        assert job.due_at.replace(tzinfo=UTC) == now and job.payload == {"trigger": "deploy"}
    # The worker claims and runs it as any other run.
    with Session(engine) as db, db.begin():
        job = db.get(ScheduledJob, job.id)
        job.status, job.generation, job.lease_until = "running", 1, now + timedelta(minutes=5)
        claimed = sync.Claimed(job.id, 1, dict(job.payload))
    host = FakeMtgjson({"ZNR": fixture_set()})
    with httpx.Client(transport=httpx.MockTransport(host)) as http:
        assert boosters.handle(engine, settings, http, claimed, None, pause=0).code == "imported"
    with Session(engine) as db:
        run = db.scalars(select(BoosterSyncRun)).one()
        assert run.trigger == "schedule"
        draft = db.scalars(
            select(ShopProduct).where(ShopProduct.set_code == "ZNR", ShopProduct.booster == "draft")
        ).one()
        assert draft.data_status == "ready"
    # With no catalog folder there is no booster data at all, and nothing to queue.
    off = Settings(database_url=settings.database_url, content_dir=settings.content_dir)
    assert not boosters.ensure_collated(engine, off, now)
    engine.dispose()


# Through the API.


def test_the_shop_lists_what_is_on_sale(client):
    ada = Account(client, "ada")
    view = ada.get("/api/v1/shop")
    assert view.status_code == 200
    shop = view.json()
    assert shop["balance"] == 0 and shop["inventory"] == []
    # Only the fixture's product is ready; the others wait for their booster data.
    [product] = shop["products"]
    assert product | {"id": None} == {
        "id": None,
        "set_code": "ZNR",
        "set_name": "Zendikar Rising",
        "name": "Zendikar Rising Draft Booster",
        "kind": "draft",
        # The tab it sits on (v1.0.2); MTGJSON's own words come with the sealed catalogue,
        # which these tests do not load.
        "shelf": "pack",
        "category": None,
        "subtype": None,
        "released": "2020-09-25",
        "booster": "draft",
        "era": "collector",
        "art": ZNR_ART,
        "symbol": "/sets/znr.svg",
        "price": 746,
        "price_basis": "rate",
        "pack_size": 15,
        "sale_price": None,
        # Pack supply (v0.8.9): Zendikar Rising's run is not known, so it never sells out.
        "sold_out": False,
        "card_count": None,
        "unplayable_count": 0,
        "holds": [],
        # A booster is no deck (v1.0.6).
        "decks": [],
    }
    # Every tab of the shop is counted, whichever one was read (v1.0.2).
    assert [shelf["id"] for shelf in shop["shelves"]] == [
        "pack",
        "deck",
        "box",
        "bundle",
        "special",
    ]
    assert shop["shelf"] == "pack"
    # The basic land packs' shelf first (v0.6.4), then the eras, newest first.
    assert [era["id"] for era in shop["eras"]][:3] == ["lands", "play", "collector"]
    assert shop["data"] == {
        "mtgjson_version": "5.3.0+fixture",
        "prices_as_of": "2026-10-21",
        "checked_at": None,
    }
    # Players never see a price in dollars.
    assert "usd" not in view.text


def test_buying_spends_once_per_key(client):
    ada = funded(client, "ada", 1_500)
    product = fixture_product(client).id
    first = buy(ada, product, "first-purchase")
    assert first.status_code == 201, first.text
    bought = first.json()
    assert (bought["tokens"], bought["balance"], bought["repeated"]) == (746, 754, False)
    again = buy(ada, product, "first-purchase").json()
    assert (again["pack"], again["balance"], again["repeated"]) == (bought["pack"], 754, True)
    assert buy(ada, product).json()["balance"] == 8
    short = buy(ada, product)
    assert (short.status_code, short.json()["code"]) == (409, "not_enough_tokens")
    reused = buy(ada, uuid4(), "first-purchase")
    assert (reused.status_code, reused.json()["code"]) == (409, "key_reused")
    assert buy(ada, uuid4()).status_code == 404
    assert (
        ada.send(
            "POST", "/api/v1/shop/purchases", {"product": str(product), "key": "x"}
        ).status_code
        == 422
    )
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        packs = db.scalars(select(Pack).where(Pack.user_id == ada.id)).all()
        assert len(packs) == 2
        spent = db.scalars(
            select(TokenEntry).where(TokenEntry.user_id == ada.id, TokenEntry.kind == "pack")
        ).all()
        assert {(entry.key, entry.amount) for entry in spent} == {
            (f"pack:{pack.id}", -746) for pack in packs
        }
    inventory = ada.get("/api/v1/shop").json()["inventory"]
    assert [
        (item["product"]["set_code"], item["count"], item["openable"]) for item in inventory
    ] == [("ZNR", 2, True)]


def test_the_weekly_sale(client):
    # v0.4.3: this week's five products (here the fixture's one) cost 20% less, shown at the
    # counter and on the shelf, and paid at purchase; a product off the shelf leaves the sale.
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        db.execute(text("DELETE FROM shop_weekly_sales"))
        db.commit()
    ada = funded(client, "ada", 5_000)
    product = fixture_product(client)
    shop = ada.get("/api/v1/shop").json()
    sale = shop["sale"]
    assert sale["percent"] == 20 and sale["products"] == [str(product.id)]
    starts, ends = (datetime.fromisoformat(sale[key]) for key in ("starts_at", "ends_at"))
    assert ends - starts == timedelta(days=7)
    # Sunday midnight in Arizona: 07:00 UTC.
    assert starts.astimezone(UTC).weekday() == 6 and starts.astimezone(UTC).hour == 7
    [shown] = shop["products"]
    # 20% off the static price, to the nearest token.
    assert (shown["price"], shown["sale_price"]) == (746, 597)
    bought = buy(ada, product.id).json()
    assert (bought["tokens"], bought["balance"]) == (597, 4_403)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        entry = db.scalars(
            select(TokenEntry).where(TokenEntry.user_id == ada.id, TokenEntry.kind == "pack")
        ).one()
        assert (entry.amount, entry.reason) == (
            -597,
            "Zendikar Rising Draft Booster (weekly sale, 20% off)",
        )
        assert db.scalar(select(func.count()).select_from(WeeklySale)) == 1
    # Taken off sale by the staff, it leaves the shelf and the sale.
    staff = Account(client, "staff", admin=True)
    off = staff.send(
        "PUT",
        f"/api/v1/admin/shop/products/{product.id}/sale",
        {"on_sale": False, "reason": "Testing the sale"},
    )
    assert off.status_code == 200, off.text
    after = ada.get("/api/v1/shop").json()
    assert after["sale"]["products"] == [] and after["products"] == []


def buy_deck(account: Account, deck: str) -> httpx.Response:
    return account.send("POST", "/api/v1/shop/decks", {"deck": deck})


def test_starter_decks_are_free_first_then_sold_once_each(client):
    # v0.4.2: the two starter decks chosen at onboarding cost nothing; after them, Leng sells the
    # others, each once, priced from the value of its cards.
    new = Account(client, "newcomer", onboarding="starters")
    root = Account(client, "root-newcomer", kind="sysop")
    give = {"amount": 1_000, "reason": "Stands in for the welcome grant"}
    root.send("POST", f"/api/v1/admin/users/{new.id}/tokens", give)
    view = new.get("/api/v1/shop").json()
    assert view["free_decks"] is True
    assert [(deck["id"], deck["price"], deck["owned"]) for deck in view["decks"]] == [
        ("starter_red_test", None, False),
        ("starter_blue_test", None, False),
        ("starter_karlach_test", None, False),
        ("starter_pir_test", None, False),
    ]
    # The commander's picture: the catalog's own printing where the chosen one is missing.
    assert all(deck["commander_printing_id"] for deck in view["decks"])
    refused = buy_deck(new, "starter_karlach_test")
    assert (refused.status_code, refused.json()["code"]) == (409, "starters_first")

    chosen = new.send(
        "POST", "/api/v1/me/starters", {"decks": ["starter_red_test", "starter_blue_test"]}
    )
    assert chosen.status_code == 201, chosen.text
    view = new.get("/api/v1/shop").json()
    assert (view["free_decks"], view["balance"]) == (False, 1_000)
    assert [(deck["id"], deck["price"], deck["owned"]) for deck in view["decks"]] == [
        # The value of each deck's cards at the rate, 150 tokens a dollar (v1.0.1), as a pack's is.
        ("starter_red_test", 911, True),
        ("starter_blue_test", 450, True),
        ("starter_karlach_test", 2_732, False),
        ("starter_pir_test", None, False),
    ]
    owned = buy_deck(new, "starter_red_test")
    assert (owned.status_code, owned.json()["code"]) == (409, "deck_owned")
    unpriced = buy_deck(new, "starter_pir_test")
    assert (unpriced.status_code, unpriced.json()["code"]) == (409, "not_on_sale")
    assert buy_deck(new, "starter_nobody").status_code == 404
    short = buy_deck(new, "starter_karlach_test")
    assert (short.status_code, short.json()["code"]) == (409, "not_enough_tokens")

    root.send("POST", f"/api/v1/admin/users/{new.id}/tokens", give | {"amount": 9_000})
    bought = buy_deck(new, "starter_karlach_test")
    assert bought.status_code == 201, bought.text
    purchase = bought.json()
    assert (purchase["tokens"], purchase["balance"], purchase["repeated"]) == (2_732, 7_268, False)
    decks = {deck["id"]: deck for deck in new.get("/api/v1/decks").json()}
    assert decks[purchase["deck"]]["title"] == "Karlach Test"
    # Its cards as a pack reveals them (v0.9.8): one per copy, the commander last. The Mountains'
    # edition came with the free red deck; the other two are new to the library.
    cards = purchase["cards"]
    assert [card["position"] for card in cards] == list(range(100))
    assert Counter(card["name"] for card in cards) == {
        "Mountain": 98,
        "Lightning Bolt": 1,
        "Karlach, Fury of Avernus": 1,
    }
    assert [(card["name"], card["commander"]) for card in cards if card["commander"]] == [
        ("Karlach, Fury of Avernus", True)
    ]
    assert cards[-1]["commander"]
    assert {card["name"] for card in cards if card["new"]} == {
        "Lightning Bolt",
        "Karlach, Fury of Avernus",
    }
    library = {item["card"]["name"]: item for item in new.get("/api/v1/library").json()["cards"]}
    assert library["Karlach, Fury of Avernus"]["sources"] == ["starter"]
    assert library["Lightning Bolt"]["copies"] == 1
    # A retry buys nothing more; the deck is owned from now on.
    again = buy_deck(new, "starter_karlach_test").json()
    assert (again["deck"], again["balance"], again["repeated"]) == (purchase["deck"], 7_268, True)
    assert len(again["cards"]) == 100 and not any(card["new"] for card in again["cards"])
    view = new.get("/api/v1/shop").json()
    assert [deck["owned"] for deck in view["decks"]] == [True, True, True, False]
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        spent = db.scalars(
            select(TokenEntry).where(TokenEntry.user_id == new.id, TokenEntry.amount < 0)
        ).all()
        assert [(entry.kind, entry.key, entry.amount, entry.reason) for entry in spent] == [
            ("pack", f"deck:{new.id}:starter_karlach_test", -2_732, "Starter deck: Karlach Test")
        ]


def test_a_starter_deck_bought_unbuilt_is_built_when_its_player_asks(client):
    """v0.9.8, the owner's request: the shop reveals a starter deck's cards, then asks whether to
    build it into a Commander deck or keep its cards loose. The purchase builds none; the deck
    comes from POST /decks, as a copy of a starter deck does."""
    ada = Account(client, "ada-unbuilt", onboarding="starters")
    root = Account(client, "root-unbuilt", kind="sysop")
    root.send(
        "POST", f"/api/v1/admin/users/{ada.id}/tokens", {"amount": 10_000, "reason": "Testing"}
    )
    chosen = ada.send(
        "POST", "/api/v1/me/starters", {"decks": ["starter_red_test", "starter_blue_test"]}
    )
    assert chosen.status_code == 201, chosen.text
    before = {deck["title"] for deck in ada.get("/api/v1/decks").json()}
    bought = ada.send(
        "POST", "/api/v1/shop/decks", {"deck": "starter_karlach_test", "build": False}
    )
    assert bought.status_code == 201, bought.text
    purchase = bought.json()
    assert (purchase["deck"], purchase["tokens"], purchase["repeated"]) == (None, 2_732, False)
    assert len(purchase["cards"]) == 100 and purchase["cards"][-1]["commander"]
    # The cards are the player's, loose: no deck was made.
    assert {deck["title"] for deck in ada.get("/api/v1/decks").json()} == before
    library = {item["card"]["name"]: item for item in ada.get("/api/v1/library").json()["cards"]}
    assert library["Karlach, Fury of Avernus"]["sources"] == ["starter"]
    assert library["Lightning Bolt"]["copies"] == 1
    assert [deck["owned"] for deck in ada.get("/api/v1/shop").json()["decks"]][2] is True
    # A retry answers the same: bought, and still no deck.
    again = ada.send(
        "POST", "/api/v1/shop/decks", {"deck": "starter_karlach_test", "build": False}
    ).json()
    assert (again["deck"], again["repeated"], again["balance"]) == (None, True, 7_268)
    # Built when asked: a Commander deck its library plays.
    built = ada.send(
        "POST",
        "/api/v1/decks",
        {
            "title": "Karlach Test",
            "format": "commander",
            "source": {"kind": "starter", "starter": "starter_karlach_test"},
        },
    )
    assert built.status_code == 201, built.text
    deck = built.json()
    assert (deck["format"], deck["card_count"], deck["playable"]) == ("commander", 100, True)
    assert (
        ada.send("POST", "/api/v1/shop/decks", {"deck": "starter_karlach_test"}).json()["deck"]
        == deck["id"]
    )


def test_a_deck_pack_is_kept_as_a_legacy_deck_or_as_its_cards(client, monkeypatch):
    """v0.9.8, the owner's request: a pack that is a deck (a Starter Deck, a Tournament Pack) asks
    whether to keep its cards together as a Legacy deck. Its cards are in the library either way;
    the deck is saved once per opening while it is among the account's decks."""
    ada = funded(client, "ada-decks", 50_000)
    bob = Account(client, "bob-decks")
    product = fixture_product(client)

    def opened() -> Any:
        pack = buy(ada, product.id).json()["pack"]
        answer = ada.send("POST", f"/api/v1/shop/packs/{pack}/open")
        assert answer.status_code == 200, answer.text
        return answer.json()

    # A booster is not a deck: nothing is offered, and nothing is saved.
    booster = opened()
    assert booster["deck"] is None
    refused = ada.send("POST", f"/api/v1/shop/openings/{booster['id']}/deck")
    assert (refused.status_code, refused.json()["code"]) == (409, "not_a_deck")

    # The fixture's product stands in for a Starter Deck.
    monkeypatch.setattr(shop_api, "kind_of", lambda booster: "starter")
    opening = opened()
    assert opening["product"]["kind"] == "starter"
    # Since v1.0.6 an offer names the deck and counts its cards against the format's least.
    offer = {"list": None, "name": product.name, "format": "legacy", "cards": 15, "minimum": 60}
    assert opening["deck"] == {**offer, "deck": None, "deck_title": None}
    assert opening["decks"] == [opening["deck"]]
    assert bob.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").status_code == 404
    assert ada.send("POST", f"/api/v1/shop/openings/{uuid4()}/deck").status_code == 404
    saved = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck")
    assert saved.status_code == 201, saved.text
    first = saved.json()
    assert (first["title"], first["format"], first["repeated"]) == (product.name, "legacy", False)
    # Every card the pack gave, in its edition, in the main deck.
    deck = ada.get(f"/api/v1/decks/{first['deck']}").json()
    assert (deck["format"], deck["source"], deck["card_count"]) == ("legacy", "pack", 15)
    held = Counter()
    for entry in deck["draft"]["entries"]:
        assert entry["location"] == "main"
        held[(entry["card_id"], entry["printing_id"])] += entry["quantity"]
    assert held == Counter((card["card_id"], card["printing_id"]) for card in opening["cards"])
    # Its cards joined the library when the pack opened: saving the deck granted nothing.
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        keys = set(db.scalars(select(LibraryGrant.grant_key).where(LibraryGrant.user_id == ada.id)))
        assert keys == {f"pack:{booster['id']}", f"pack:{opening['id']}"}
    # The opening names its deck from now on, and asking again answers with it.
    named = {**offer, "deck": first["deck"], "deck_title": product.name}
    assert ada.get(f"/api/v1/shop/openings/{opening['id']}").json()["deck"] == named
    again = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").json()
    assert (again["deck"], again["repeated"]) == (first["deck"], True)
    assert sum(1 for deck in ada.get("/api/v1/decks").json() if deck["source"] == "pack") == 1

    # A second pack of the same product takes the title's next number.
    other = opened()
    second = ada.send("POST", f"/api/v1/shop/openings/{other['id']}/deck").json()
    assert (second["title"], second["repeated"]) == (f"{product.name} 2", False)

    # A deck in the trash no longer counts: the opening offers its deck again.
    assert ada.send("DELETE", f"/api/v1/decks/{first['deck']}").status_code in (200, 204)
    assert ada.get(f"/api/v1/shop/openings/{opening['id']}").json()["deck"]["deck"] is None
    third = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").json()
    assert third["deck"] != first["deck"]
    assert (third["title"], third["repeated"]) == (product.name, False)


def test_opening_draws_once_and_grants_the_cards(client, monkeypatch):
    refreshed = []
    real = shop_api.refresh_decks

    def refresh(db: Session, user_id: UUID, library: Any) -> None:
        refreshed.append(user_id)
        real(db, user_id, library)

    monkeypatch.setattr(shop_api, "refresh_decks", refresh)
    ada = funded(client, "ada", 10_000)
    bob = Account(client, "bob")
    pack = buy(ada, fixture_product(client).id).json()["pack"]
    assert bob.send("POST", f"/api/v1/shop/packs/{pack}/open").status_code == 404
    opened = ada.send("POST", f"/api/v1/shop/packs/{pack}/open")
    assert opened.status_code == 200, opened.text
    opening = opened.json()
    cards = opening["cards"]
    assert len(cards) == 15 and opening["collation_revision"] == 1
    assert [card["position"] for card in cards] == list(range(15))
    # Since v0.6.2 a pack gives the card it drew: the test set's Temple of Khonshu, which the
    # engine lacks, is dealt as a stand-in, and nothing is replaced.
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        rows = db.execute(
            select(PackCard.replaced_printing_id, CardConcept.name, CardConcept.status)
            .join(CardConcept, CardConcept.id == PackCard.concept_id)
            .where(PackCard.opening_id == UUID(opening["id"]))
        ).all()
        assert all(printing is None for printing, _, _ in rows)
        assert {name for _, name, status in rows if status != "certified"} <= {"Temple of Khonshu"}
    assert all(card["stand_in"] == (card["name"] == "Temple of Khonshu") for card in cards)
    assert not any(card["extra"] for card in cards)
    # Revealed commons first, the rarest last, any foil after them.
    order = {"common": 0, "uncommon": 1, "rare": 2, "mythic": 3}
    plain = [order[card["rarity"]] for card in cards if card["finish"] == "nonfoil"]
    assert plain == sorted(plain)
    assert sum(1 for card in cards if card["sheet"] == "rareMythic") == 1
    lands = [card for card in cards if card["sheet"] == "land"]
    # Since v0.6.0 a basic land is granted like any card, so the first one is new.
    assert len(lands) == 1 and lands[0]["new"]
    assert refreshed == [ada.id]
    # The same pack asked for again is the same pack.
    again = ada.send("POST", f"/api/v1/shop/packs/{pack}/open").json()
    assert again == opening
    assert ada.get(f"/api/v1/shop/openings/{opening['id']}").json() == opening
    assert bob.get(f"/api/v1/shop/openings/{opening['id']}").status_code == 404
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        assert db.scalars(select(PackOpening)).one().id == UUID(opening["id"])
        grants = db.scalars(select(LibraryGrant).where(LibraryGrant.user_id == ada.id)).all()
        assert {grant.grant_key for grant in grants} == {f"pack:{opening['id']}"}
        assert {grant.source for grant in grants} == {"pack"}
        # Every card a deck may hold, since v0.6.0 basic lands too.
        kept = db.scalar(
            select(func.count())
            .select_from(PackCard)
            .join(CardConcept, CardConcept.id == PackCard.concept_id)
            .where(
                PackCard.opening_id == UUID(opening["id"]),
                CardConcept.deck_card.is_(True),
            )
        )
        assert kept and sum(grant.quantity for grant in grants) == kept
    library = ada.get("/api/v1/library").json()
    assert library["cards"] and all("pack" in card["sources"] for card in library["cards"])
    history = ada.get("/api/v1/shop/openings").json()
    assert [(item["id"], item["cards"]) for item in history] == [(opening["id"], 15)]
    assert history[0]["new_cards"] == sum(1 for card in cards if card["new"])
    assert ada.get("/api/v1/shop").json()["inventory"] == []
    # A second pack: the editions the first pack brought are no longer new (by edition since
    # v0.5.0).
    second = buy(ada, fixture_product(client).id).json()["pack"]
    more = ada.send("POST", f"/api/v1/shop/packs/{second}/open").json()["cards"]
    before = {card["printing_id"] for card in cards if card["sheet"] != "land"}
    for card in more:
        if card["printing_id"] in before:
            assert not card["new"]


def test_packs_opened_before_v062_grant_the_card_they_drew(client):
    """Migration 0029: a pack card that gave way to another from v0.4.5 to v0.6.1 (recorded in
    replaced_printing_id) grants the card drawn, in that card's finish, once, keeping the one
    given; a token drawn first grants nothing; the opening shows both, the card drawn first and
    the one given marked extra; an opening from before the account's reset counts for nothing."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "stand_ins_migration", Path("api/migrations/versions/0029_stand_ins.py")
    )
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    ada = funded(client, "ada", 10_000)
    pack = buy(ada, fixture_product(client).id).json()["pack"]
    opening = ada.send("POST", f"/api/v1/shop/packs/{pack}/open").json()
    opening_id = UUID(opening["id"])
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        temple = db.scalars(
            select(CardPrinting)
            .join(CardConcept, CardConcept.id == CardPrinting.concept_id)
            .where(CardConcept.name == "Temple of Khonshu")
        ).first()
        token = db.scalars(
            select(CardPrinting)
            .join(CardConcept, CardConcept.id == CardPrinting.concept_id)
            .where(CardConcept.deck_card.is_(False))
        ).first()
        given = db.scalars(
            select(PackCard)
            .join(CardConcept, CardConcept.id == PackCard.concept_id)
            .where(PackCard.opening_id == opening_id, CardConcept.status == "certified")
            .order_by(PackCard.position)
        ).first()
        assert given is not None
        given_name = db.get_one(CardConcept, given.concept_id).name
        assert temple is not None and token is not None
        temple_id, token_id = temple.id, token.id
        # As v0.4.5 recorded them: two more cards given, one in place of Temple of Khonshu, in
        # foil, and one in place of a token.
        for position, drawn in ((90, temple_id), (91, token_id)):
            db.add(
                PackCard(
                    opening_id=opening_id,
                    position=position,
                    printing_id=given.printing_id,
                    concept_id=given.concept_id,
                    finish="foil",
                    sheet="common",
                    new=False,
                    replaced_printing_id=drawn,
                )
            )
        db.commit()
    with client.app.state.database.begin() as connection:  # type: ignore[attr-defined]
        assert migration.grant_drawn(connection) == 1
    with client.app.state.database.begin() as connection:  # type: ignore[attr-defined]
        assert migration.grant_drawn(connection) == 0
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        drawn = db.scalars(
            select(LibraryGrant).where(LibraryGrant.grant_key == f"pack-drawn:{opening_id}")
        ).all()
        assert [(g.printing_id, g.finish, g.quantity, g.source) for g in drawn] == [
            (temple_id, "foil", 1, "pack")
        ]
    library = {item["card"]["name"]: item for item in ada.get("/api/v1/library").json()["cards"]}
    assert library["Temple of Khonshu"]["card"]["stand_in"] is True
    shown = ada.get(f"/api/v1/shop/openings/{opening_id}").json()["cards"]
    assert [card["position"] for card in shown] == list(range(len(shown)))
    names = [(card["name"], card["extra"], card["stand_in"]) for card in shown[-3:]]
    assert names == [
        ("Temple of Khonshu", False, True),
        (given_name, True, False),
        (given_name, False, False),
    ]
    history = ada.get("/api/v1/shop/openings").json()
    assert history[0]["cards"] == len(shown)
    # After a reset the opening, and the card it drew, no longer count.
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        from api.models import User

        db.get_one(User, ada.id).reset_at = utcnow()
        db.commit()
    names_after = {item["card"]["name"] for item in ada.get("/api/v1/library").json()["cards"]}
    assert "Temple of Khonshu" not in names_after
    assert ada.get("/api/v1/shop/openings").json() == []


def test_every_answer_naming_a_product_carries_its_pack_art(client):
    """v0.4.3: the shelf, the packs held, a purchase, an opening, the history and Administration
    all carry the product's picture and its set's symbol; a product without one carries null."""
    ada = funded(client, "ada", 10_000)
    bought = buy(ada, fixture_product(client).id).json()
    assert (bought["product"]["art"], bought["product"]["symbol"]) == (ZNR_ART, "/sets/znr.svg")
    assert bought["product"]["era"] == "collector" and bought["product"]["booster"] == "draft"
    [held] = ada.get("/api/v1/shop").json()["inventory"]
    assert held["product"]["art"] == ZNR_ART
    opening = ada.send("POST", f"/api/v1/shop/packs/{bought['pack']}/open").json()
    assert opening["product"]["art"] == ZNR_ART
    assert ada.get(f"/api/v1/shop/openings/{opening['id']}").json()["product"]["art"] == ZNR_ART
    [summary] = ada.get("/api/v1/shop/openings").json()
    assert (summary["product"]["art"], summary["product"]["symbol"]) == (ZNR_ART, "/sets/znr.svg")
    admin = Account(client, "admin", admin=True)
    everything = admin.get("/api/v1/admin/shop").json()["products"]
    listed = {item["booster"]: item for item in everything if item["set_code"] == "ZNR"}
    assert listed["draft"]["art"] == ZNR_ART
    # No picture, or one that is not a file of this site: the browser draws the pack.
    assert listed["set"]["art"] is None and listed["collector"]["art"] is None
    assert listed["set"]["symbol"] == "/sets/znr.svg"
    khm = [item["symbol"] for item in everything if item["set_code"] == "KHM"]
    assert khm and set(khm) == {None}


def test_the_pack_art_manifest_is_read_with_care(tmp_path):
    assert products.pack_art(str(tmp_path)) == products.ArtIndex()
    (tmp_path / "pack-art.json").write_text("{not json", encoding="utf-8")
    assert products.pack_art(str(tmp_path)).pictures == {}
    entries = [
        {"set": "ZNR", "booster": "draft", **ZNR_ART},
        {"set": "ZNR", "booster": "set", **ZNR_ART, "origin": "elsewhere"},
        {"set": "ZNR", "booster": "play", **ZNR_ART, "large": picture("../../x", 1, 1)},
        {"set": "ZNR", "booster": "six", **ZNR_ART, "small": picture("znr-six", 0, 160)},
        "not an entry",
    ]
    symbols = {"ZNR": "/sets/znr.svg", "CON": "/sets/con_.svg", "KHM": "/sets/../khm.svg"}
    path = tmp_path / "pack-art.json"
    path.write_text(json.dumps({"products": entries, "symbols": symbols}), encoding="utf-8")
    os.utime(path, (1, 2))
    art = products.pack_art(str(tmp_path))
    assert list(art.pictures) == [("ZNR", "draft")]
    found = art.picture("ZNR", "draft")
    assert found is not None and found.small.src == "/packs/znr-draft-160.webp"
    assert (found.large.width, found.large.height, found.origin) == (276, 480, "tcgplayer")
    assert art.picture("ZNR", "set") is None
    assert art.symbols == {"ZNR": "/sets/znr.svg", "CON": "/sets/con_.svg"}
    assert art.symbol("KHM") is None


def test_the_pack_art_covers_every_product_with_its_files():
    """content/pack-art.json (scripts/pack_art.py) names a picture, or the reason for none, for
    every product on the price list, and every file it names is in web/public."""
    public = CONTENT.parent / "web" / "public"
    manifest = json.loads((CONTENT / "pack-art.json").read_text(encoding="utf-8"))
    listing = json.loads((CONTENT / "pack-prices.json").read_text(encoding="utf-8"))
    wanted = Counter((item["set"], item["booster"]) for item in listing["products"])
    pictured = Counter((item["set"], item["booster"]) for item in manifest["products"])
    drawn = Counter((item["set"], item["booster"]) for item in manifest["generated"])
    assert pictured + drawn == wanted
    assert all(item["reason"] for item in manifest["generated"])
    total = 0
    for item in manifest["products"]:
        assert item["origin"] in ("tcgplayer", "wizards")
        assert item["page"].startswith("https://") and item["image"].startswith("https://")
        assert item["product_name"]
        assert item["small"]["height"] == 160 and 160 <= item["large"]["height"] <= 480
        for size in ("small", "large"):
            assert products.ART_FILE.match(item[size]["src"])
            file = public / item[size]["src"].lstrip("/")
            assert file.is_file(), file
            total += file.stat().st_size
    # About 20 MB at most for both sizes of every picture.
    assert total < 20_000_000
    named = {
        public / item[size]["src"].lstrip("/")
        for item in manifest["products"]
        for size in ("small", "large")
    }
    assert set((public / "packs").glob("*.webp")) == named
    for code, path in manifest["symbols"].items():
        assert code in {item["set"] for item in listing["products"]}
        assert products.SYMBOL_FILE.match(path)
        svg = (public / path.lstrip("/")).read_text(encoding="utf-8")
        assert svg.startswith("<svg") and "<script" not in svg and "href" not in svg


def test_sysop_gives_packs(client):
    ada = Account(client, "ada")
    root = Account(client, "sysop", kind="sysop")
    admin = Account(client, "admin", admin=True)
    product = str(fixture_product(client).id)
    path = f"/api/v1/admin/users/{ada.id}/packs"
    gift = {"product": product, "count": 3, "reason": "Testing the shop"}
    assert ada.send("POST", path, gift).status_code == 403
    assert admin.send("POST", path, gift).status_code == 403
    assert root.send("POST", path, gift | {"count": 101}).status_code == 422
    assert root.send("POST", path, gift | {"reason": "no"}).status_code == 422
    unread = str(fixture_product(client, "set").id)
    refused = root.send("POST", path, gift | {"product": unread})
    assert (refused.status_code, refused.json()["code"]) == (409, "pack_unavailable")
    given = root.send("POST", path, gift | {"key": "pack-grant-1"})
    assert given.status_code == 201
    assert given.json()["granted"] == 3 and given.json()["inventory"][0]["count"] == 3
    # A retry with the same key grants nothing more; the key with another grant is refused.
    again = root.send("POST", path, gift | {"key": "pack-grant-1"})
    assert again.status_code == 201
    assert again.json()["granted"] == 3 and again.json()["inventory"][0]["count"] == 3
    reused = root.send("POST", path, gift | {"key": "pack-grant-1", "count": 2})
    assert (reused.status_code, reused.json()["code"]) == (409, "key_reused")
    assert root.send("POST", f"/api/v1/admin/users/{root.id}/packs", gift).status_code == 201
    assert root.get(path).json()[0]["count"] == 3
    inventory = ada.get("/api/v1/shop").json()["inventory"]
    opened = ada.send("POST", f"/api/v1/shop/packs/{inventory[0]['next_pack']}/open")
    assert len(opened.json()["cards"]) == 15
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        events = [
            (event.target_user_id, event.details)
            for event in db.scalars(
                select(AuditEvent).where(AuditEvent.action == "shop.packs_granted")
            )
        ]
        assert len(events) == 2
        assert events[0][0] == ada.id
        assert {key: events[0][1][key] for key in ("count", "reason", "set", "booster")} == {
            "count": 3,
            "reason": "Testing the shop",
            "set": "ZNR",
            "booster": "draft",
        }
        packs = db.scalars(select(Pack).where(Pack.user_id == ada.id)).all()
        assert {(pack.source, pack.tokens, pack.actor_id) for pack in packs} == {
            ("grant", 0, root.id)
        }


def admin_rows(admin: Account) -> dict[tuple[str, str], dict[str, Any]]:
    view = admin.get("/api/v1/admin/shop").json()
    return {(item["set_code"], item["booster"]): item for item in view["products"]}


def test_staff_set_static_prices_and_take_products_off_sale(client):
    ada = funded(client, "ada", 20_000)
    admin = Account(client, "admin", admin=True)
    assert ada.get("/api/v1/admin/shop").status_code == 403
    view = admin.get("/api/v1/admin/shop").json()
    assert view["enabled"] is True and view["prices_as_of"] == "2026-10-21"
    assert len(view["products"]) == 398 + len(lands.PACKS)
    assert sum(item["origin"] == "lands" for item in view["products"]) == len(lands.PACKS)
    rows = {(item["set_code"], item["booster"]): item for item in view["products"]}
    # Every product with a market value costs it at 150 tokens a dollar, and its fields say so:
    # the market value, the reference value, the static price and the price at the rate, apart.
    listed = [item for item in view["products"] if item["origin"] != "lands"]
    assert all(
        item["price"] == item["calculated_price"] == products.rate_price(item["usd"])
        and item["price_usd"] == item["usd"]
        and (item["price_basis"], item["needs_review"], item["priced_by"]) == ("rate", False, None)
        and item["priced_at"]
        for item in listed
    )
    # The products the owner's scope names, each at its tokens.
    assert [
        (rows[code, booster]["price_usd"], rows[code, booster]["price"])
        for code, booster, _, _ in NAMED
    ] == [(usd, tokens) for _, _, usd, tokens in NAMED]
    # A basic land pack keeps its own price: no dollars stand behind it, and none are asked for.
    land = next(item for item in view["products"] if item["origin"] == "lands")
    assert (land["price_basis"], land["usd"], land["calculated_price"], land["needs_review"]) == (
        "fixed",
        None,
        None,
        False,
    )
    # Alpha and Beta are products as any other (v0.6.1), waiting here for their booster data.
    alpha = rows["LEA", "default"]
    assert (alpha["price"], alpha["selling"], alpha["data_status"]) == (
        3_627_506,
        False,
        "waiting",
    )
    row = rows["ZNR", "draft"]
    assert (row["usd"], row["price"], row["selling"], row["data_status"]) == (
        4.97,
        746,
        True,
        "ready",
    )
    assert (row["collation_revision"], row["mtgjson_version"]) == (1, "5.3.0+fixture")
    waiting = next(item for item in view["products"] if item["booster"] == "set")
    assert (waiting["selling"], waiting["data_status"]) == (False, "waiting")
    path = f"/api/v1/admin/shop/products/{row['id']}"
    assert ada.send("PUT", f"{path}/price", {"tokens": 1, "reason": "Mine"}).status_code == 403
    assert ada.get(f"{path}/prices").status_code == 403
    assert admin.send("PUT", f"{path}/price", {"tokens": 1234, "reason": "no"}).status_code == 422
    for tokens in (0, -5, 12.5):
        refused = admin.send("PUT", f"{path}/price", {"tokens": tokens, "reason": "Too cheap"})
        assert refused.status_code == 422, tokens
    # A price given in tokens: static, by the administrator, with no dollars behind it.
    changed = admin.send("PUT", f"{path}/price", {"tokens": 1234, "reason": "A test price"}).json()
    assert (changed["price"], changed["price_basis"], changed["price_usd"]) == (
        1234,
        "manual",
        None,
    )
    assert (changed["priced_by"], changed["usd"], changed["calculated_price"]) == (
        "admin",
        4.97,
        746,
    )
    assert ada.get("/api/v1/shop").json()["products"][0]["price"] == 1234
    assert buy(ada, row["id"]).json()["tokens"] == 1234
    # Worked out again at the rate, from its market value.
    back = admin.send("PUT", f"{path}/price", {"tokens": None, "reason": "Back to the rate"})
    assert (back.json()["price"], back.json()["price_basis"], back.json()["price_usd"]) == (
        746,
        "rate",
        4.97,
    )
    # From a value of the administrator's own, such as the maker's suggested price; and a price
    # in tokens with such a value recorded beside it.
    own = admin.send(
        "PUT", f"{path}/price", {"tokens": None, "reference_usd": 6.99, "reason": "The MSRP"}
    ).json()
    assert (own["price"], own["price_basis"], own["price_usd"], own["usd"]) == (
        1_049,
        "rate",
        6.99,
        4.97,
    )
    both = admin.send(
        "PUT", f"{path}/price", {"tokens": 1_100, "reference_usd": 6.99, "reason": "Rounded up"}
    ).json()
    assert (both["price"], both["price_basis"], both["price_usd"]) == (1_100, "manual", 6.99)
    for value in (0, -1, 10_000_001):
        bad = {"tokens": None, "reference_usd": value, "reason": "Not a value"}
        assert admin.send("PUT", f"{path}/price", bad).status_code == 422
    assert (
        admin.send("PUT", f"{path}/price", {"tokens": None, "reason": "Back to the rate"}).json()[
            "price"
        ]
        == 746
    )
    # The price record: every change, newest first, with what it was worked out from and by whom.
    record = admin.get(f"{path}/prices").json()
    assert [
        (
            line["old_price"],
            line["new_price"],
            line["reference_usd"],
            line["tokens_per_usd"],
            line["basis"],
            line["changed_by"],
            line["reason"],
        )
        for line in record
    ] == [
        (1_100, 746, 4.97, 150, "rate", "admin", "Back to the rate"),
        (1_049, 1_100, 6.99, None, "manual", "admin", "Rounded up"),
        (746, 1_049, 6.99, 150, "rate", "admin", "The MSRP"),
        (1234, 746, 4.97, 150, "rate", "admin", "Back to the rate"),
        (746, 1234, None, None, "manual", "admin", "A test price"),
        (
            None,
            746,
            4.97,
            150,
            "rate",
            None,
            "Priced from the price list as it was first named there.",
        ),
    ]
    assert all(line["changed_at"] for line in record)
    assert admin.get(f"/api/v1/admin/shop/products/{uuid4()}/prices").status_code == 404
    off = admin.send("PUT", f"{path}/sale", {"on_sale": False, "reason": "Testing a sale stop"})
    assert (off.json()["on_sale"], off.json()["selling"]) == (False, False)
    assert ada.get("/api/v1/shop").json()["products"] == []
    refused = buy(ada, row["id"])
    assert (refused.status_code, refused.json()["code"]) == (409, "not_on_sale")
    # A pack already held still opens.
    held = ada.get("/api/v1/shop").json()["inventory"][0]["next_pack"]
    assert ada.send("POST", f"/api/v1/shop/packs/{held}/open").status_code == 200
    assert admin.send("PUT", f"{path}/sale", {"on_sale": True, "reason": "Back on sale"}).json()[
        "selling"
    ]
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        events = list(
            db.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.like("shop.%"))
                .order_by(AuditEvent.occurred_at)
            )
        )
        changes = [
            (event.action, event.details["from"], event.details["to"], event.details["reason"])
            for event in events
        ]
        assert (events[2].details["basis"], events[2].details["reference_usd"]) == ("rate", 6.99)
        assert events[2].details["tokens_per_usd"] == 150 and events[2].actor_id == admin.id
    assert changes == [
        ("shop.price_changed", 746, 1234, "A test price"),
        ("shop.price_changed", 1234, 746, "Back to the rate"),
        ("shop.price_changed", 746, 1_049, "The MSRP"),
        ("shop.price_changed", 1_049, 1_100, "Rounded up"),
        ("shop.price_changed", 1_100, 746, "Back to the rate"),
        ("shop.sale_changed", True, False, "Testing a sale stop"),
        ("shop.sale_changed", False, True, "Back on sale"),
    ]
    # Staff manage them as any other product.
    alpha_price = admin.send(
        "PUT",
        f"/api/v1/admin/shop/products/{alpha['id']}/price",
        {"tokens": 50_000_000, "reason": "A test price for Alpha"},
    )
    assert (alpha_price.status_code, alpha_price.json()["price"]) == (200, 50_000_000)
    queued = admin.send("POST", "/api/v1/admin/shop/sync")
    assert queued.status_code == 202
    busy = admin.send("POST", "/api/v1/admin/shop/sync")
    assert (busy.status_code, busy.json()["code"]) == (409, "sync_busy")
    assert admin.get("/api/v1/admin/shop/runs").json() == []


def test_a_new_product_is_not_sold_until_an_administrator_prices_it(client):
    """v1.0.0, the scope's new product workflow: a product with no US dollar value has no price,
    is never sold at nothing, and goes on sale when an administrator prices it, from a value of
    their own at the rate or in tokens."""
    ada = funded(client, "ada", 10_000)
    admin = Account(client, "admin", admin=True)
    now = utcnow()
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        # As the booster data job adds a set that came out after the price list: ready to open,
        # with no market value.
        new = ShopProduct(
            set_code="NEW",
            set_name="A New Set",
            booster="play",
            name="A New Set Play Booster",
            released=date(2026, 11, 20),
            origin="mtgjson",
            on_sale=True,
            data_status="ready",
            collation_id=fixture_product(client).collation_id,
            pack_size=15,
            unresolved=[],
            unresolved_count=0,
            created_at=now,
            updated_at=now,
        )
        db.add(new)
        db.commit()
        new_id = new.id
    assert [item["set_code"] for item in ada.get("/api/v1/shop").json()["products"]] == ["ZNR"]
    refused = buy(ada, new_id)
    assert (refused.status_code, refused.json()["code"]) == (409, "not_on_sale")
    row = admin_rows(admin)["NEW", "play"]
    assert (row["price"], row["price_basis"], row["needs_review"]) == (0, "unpriced", True)
    assert (row["on_sale"], row["selling"], row["calculated_price"], row["priced_at"]) == (
        True,
        False,
        None,
        None,
    )
    # Administration counts it among what waits, for who manages the shop.
    assert admin.get("/api/v1/admin/counts").json()["unpriced_products"] == 1
    assert ada.get("/api/v1/admin/counts").json()["unpriced_products"] is None
    path = f"/api/v1/admin/shop/products/{new_id}"
    assert admin.get(f"{path}/prices").json() == []
    # Nothing to work a price out from: the administrator gives a value or a price.
    nothing = admin.send("PUT", f"{path}/price", {"tokens": None, "reason": "At the rate"})
    assert (nothing.status_code, nothing.json()["code"]) == (422, "no_reference")
    preview = admin.get("/api/v1/admin/shop/pricing/preview").json()
    assert (preview["changes"], preview["unchanged"], preview["no_reference"]) == ([], 398, 1)
    priced = admin.send(
        "PUT",
        f"{path}/price",
        {"tokens": None, "reference_usd": 6.99, "reason": "The maker's suggested price"},
    ).json()
    assert (priced["price"], priced["price_basis"], priced["price_usd"]) == (1_049, "rate", 6.99)
    assert (priced["selling"], priced["needs_review"], priced["usd"]) == (True, False, None)
    assert admin.get("/api/v1/admin/counts").json()["unpriced_products"] == 0
    # Without a market value, its price at the rate is worked out from its reference value.
    assert priced["calculated_price"] == 1_049
    assert (
        admin.send("PUT", f"{path}/price", {"tokens": None, "reason": "Once more"}).json()["price"]
        == 1_049
    )
    shelf = {item["set_code"]: item for item in ada.get("/api/v1/shop").json()["products"]}
    assert (shelf["NEW"]["price"], shelf["NEW"]["price_basis"]) == (1_049, "rate")
    bought = buy(ada, new_id).json()
    assert (bought["tokens"], bought["balance"]) == (1_049, 8_951)


def test_the_rate_is_one_setting_and_every_price_recalculates_only_when_confirmed(client):
    """v1.0.0: the rate is the site's, changed by staff and audited. A new rate changes no
    price; recalculating every product shows first what would change, and applies exactly that
    or nothing. What a player paid, holds and has stays as it was."""
    ada = funded(client, "ada", 10_000)
    admin = Account(client, "admin", admin=True)
    product = fixture_product(client).id
    assert buy(ada, product).json()["tokens"] == 746
    pricing = "/api/v1/admin/shop/pricing"
    for method, path, body in (
        ("GET", pricing, None),
        ("PUT", pricing, {"tokens_per_usd": 1, "reason": "A cheap shop"}),
        ("GET", f"{pricing}/preview", None),
        ("POST", f"{pricing}/recalculate", {"digest": "x", "confirm": True, "reason": "Mine"}),
    ):
        answer = ada.get(path) if method == "GET" else ada.send(method, path, body)
        assert answer.status_code == 403, path
    assert admin.get(pricing).json() == {
        "tokens_per_usd": 150,
        "default": 150,
        "updated_at": None,
        "updated_by": None,
    }
    nothing = admin.get(f"{pricing}/preview").json()
    assert (nothing["tokens_per_usd"], nothing["changes"]) == (150, [])
    assert (nothing["unchanged"], nothing["no_reference"]) == (398, 0)
    for rate in (0, -500, 100_001, 499.5):
        bad = admin.send("PUT", pricing, {"tokens_per_usd": rate, "reason": "Not a rate"})
        assert bad.status_code == 422, rate
    assert admin.send("PUT", pricing, {"tokens_per_usd": 600, "reason": "no"}).status_code == 422
    set_to = admin.send("PUT", pricing, {"tokens_per_usd": 600, "reason": "A dearer shop"}).json()
    assert (set_to["tokens_per_usd"], set_to["default"], set_to["updated_by"]) == (
        600,
        150,
        "admin",
    )
    # The new rate alone changed no price; each product shows what it would cost.
    row = admin_rows(admin)["ZNR", "draft"]
    assert (row["price"], row["calculated_price"], row["price_basis"]) == (746, 2_982, "rate")
    assert ada.get("/api/v1/shop").json()["products"][0]["price"] == 746
    preview = admin.get(f"{pricing}/preview").json()
    assert (preview["tokens_per_usd"], len(preview["changes"]), preview["unchanged"]) == (
        600,
        398,
        0,
    )
    line = next(item for item in preview["changes"] if item["product"] == str(product))
    assert (line["reference_usd"], line["price"], line["calculated"]) == (4.97, 746, 2_982)
    assert all(
        item["calculated"] == products.rate_price(item["reference_usd"], 600)
        for item in preview["changes"]
    )
    # Not without the administrator's confirmation, and never a preview that no longer holds.
    apply = f"{pricing}/recalculate"
    ask = {"digest": preview["digest"], "reason": "The new rate"}
    assert admin.send("POST", apply, ask).status_code == 422
    assert admin.send("POST", apply, ask | {"confirm": False}).status_code == 422
    admin.send(
        "PUT", f"/api/v1/admin/shop/products/{product}/price", {"tokens": 1234, "reason": "Mine"}
    )
    stale = admin.send("POST", apply, ask | {"confirm": True})
    assert (stale.status_code, stale.json()["code"]) == (409, "preview_stale")
    rows = admin_rows(admin)
    assert rows["ZNR", "draft"]["price"] == 1234
    assert rows["LEA", "default"]["price"] == 3_627_506
    again = admin.get(f"{pricing}/preview").json()
    assert again["digest"] != preview["digest"] and len(again["changes"]) == 398
    agreed = {"digest": again["digest"], "confirm": True, "reason": "The new rate"}
    done = admin.send("POST", apply, agreed)
    assert (done.status_code, done.json()) == (200, {"changed": 398, "tokens_per_usd": 600})
    rows = admin_rows(admin)
    assert all(
        item["price"] == products.rate_price(item["usd"], 600)
        and (item["price_basis"], item["price_usd"], item["priced_by"])
        == ("rate", item["usd"], "admin")
        for item in rows.values()
        if item["origin"] != "lands"
    )
    assert (rows["ZNR", "draft"]["price"], rows["LEA", "starter"]["price"]) == (2_982, 58_040_112)
    # The basic land packs keep their own prices.
    assert all(
        (item["price_basis"], item["priced_at"]) == ("fixed", None)
        for item in rows.values()
        if item["origin"] == "lands"
    )
    settled = admin.get(f"{pricing}/preview").json()
    assert (settled["changes"], settled["unchanged"]) == ([], 398)
    # The same preview applied twice changes nothing more: it no longer holds.
    assert admin.send("POST", apply, agreed).status_code == 409
    record = admin.get(f"/api/v1/admin/shop/products/{product}/prices").json()
    assert [(line["old_price"], line["new_price"], line["tokens_per_usd"]) for line in record] == [
        (1234, 2_982, 600),
        (746, 1234, None),
        (None, 746, 150),
    ]
    # What the player paid, holds and has is as it was; the next pack costs the new price.
    shop = ada.get("/api/v1/shop").json()
    assert (shop["balance"], shop["products"][0]["price"]) == (9_254, 2_982)
    assert [(item["product"]["set_code"], item["count"]) for item in shop["inventory"]] == [
        ("ZNR", 1)
    ]
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        pack = db.scalars(select(Pack).where(Pack.user_id == ada.id)).one()
        spent = db.scalars(
            select(TokenEntry).where(TokenEntry.user_id == ada.id, TokenEntry.kind == "pack")
        ).one()
        assert (pack.tokens, spent.amount) == (746, -746)
        audits = [
            (event.action, event.details)
            for event in db.scalars(
                select(AuditEvent)
                .where(AuditEvent.action.in_(["shop.rate_changed", "shop.prices_recalculated"]))
                .order_by(AuditEvent.occurred_at)
            )
        ]
    assert audits == [
        ("shop.rate_changed", {"from": 150, "to": 600, "reason": "A dearer shop"}),
        (
            "shop.prices_recalculated",
            {
                "changed": 398,
                "tokens_per_usd": 600,
                "digest": again["digest"],
                "reason": "The new rate",
            },
        ),
    ]
    assert buy(ada, product).json()["tokens"] == 2_982


def test_a_market_value_read_again_changes_no_price(client, content):
    """v1.0.0: the price list read again brings new market values and new products. It never
    overwrites a static price; it prices only a product that has none, at the site's rate."""
    admin = Account(client, "admin", admin=True)
    engine = client.app.state.database  # type: ignore[attr-defined]
    before = admin_rows(admin)
    now = utcnow()
    with Session(engine) as db:
        # A set the booster data job added before the list named it, still at the 150 tokens an
        # unpriced product costs since v1.0.1 (500 before v1.0.0, cut with every other price).
        db.add(
            ShopProduct(
                set_code="NEW",
                set_name="A New Set",
                booster="collector",
                name="A New Set Collector Booster",
                origin="mtgjson",
                on_sale=True,
                data_status="waiting",
                price=150,
                price_basis="legacy",
                unresolved=[],
                unresolved_count=0,
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()
    assert admin_rows(admin)["NEW", "collector"]["needs_review"] is True
    file = content / "pack-prices.json"
    original = file.read_bytes()
    listing = json.loads(original)
    listing["as_of"] = "2026-11-30"
    for item in listing["products"]:
        # Every market value moved: doubled.
        item["usd"] = round(item["usd"] * 2, 2)
    for booster, usd in (("play", 5.0), ("collector", 30.0)):
        listing["products"].append(
            {
                "set": "NEW",
                "set_name": "A New Set",
                "released": "2026-11-20",
                "booster": booster,
                "name": f"A New Set {booster.capitalize()} Booster",
                "usd": usd,
                "method": "pack",
                "source": None,
                "basis": "A test",
            }
        )
    try:
        # The site's own price list, read again: every request brings the products up to it.
        file.write_text(json.dumps(listing), encoding="utf-8")
        after = admin_rows(admin)
        assert admin.get("/api/v1/admin/shop").json()["prices_as_of"] == "2026-11-30"
        assert len(after) == len(before) + 2
        for key, was in before.items():
            row = after[key]
            assert (row["price"], row["price_usd"], row["price_basis"], row["priced_at"]) == (
                was["price"],
                was["price_usd"],
                was["price_basis"],
                was["priced_at"],
            ), key
            if was["origin"] != "lands":
                # The market value is the new one, shown beside the price it did not change.
                assert row["usd"] == round(was["usd"] * 2, 2)
                assert row["calculated_price"] == products.rate_price(row["usd"])
        # A product the list names for the first time is priced as it is named, by the system;
        # so is one that had only its price of before v1.0.0.
        assert [
            (
                after["NEW", kind]["price"],
                after["NEW", kind]["price_basis"],
                after["NEW", kind]["usd"],
            )
            for kind in ("play", "collector")
        ] == [(750, "rate", 5.0), (4_500, "rate", 30.0)]
        assert after["NEW", "collector"]["needs_review"] is False
        with Session(engine) as db:
            added = db.execute(
                select(
                    ShopPriceChange.old_price,
                    ShopPriceChange.new_price,
                    ShopPriceChange.price_usd,
                    ShopPriceChange.tokens_per_usd,
                    ShopPriceChange.changed_by,
                )
                .join(ShopProduct, ShopProduct.id == ShopPriceChange.product_id)
                .where(ShopProduct.set_code == "NEW")
                .order_by(ShopPriceChange.new_price)
            ).all()
            assert [tuple(row) for row in added] == [
                (None, 750, 5.0, 150, None),
                (150, 4_500, 30.0, 150, None),
            ]
            # Only those two were priced: no other product's record grew.
            grew = db.scalar(
                select(func.count())
                .select_from(ShopPriceChange)
                .where(ShopPriceChange.changed_at >= now)
            )
            assert grew == 2
        # Read once more, unchanged: nothing happens.
        assert admin_rows(admin) == after
    finally:
        # The fixture's own list back, for the tests after this one.
        file.write_bytes(original)
        products.ensure_products(engine, str(content))


# PostgreSQL: a pack opens once however many ask at once; a key buys once.


@pytest.mark.skipif(not os.getenv("CD_TEST_POSTGRES_URL"), reason="PostgreSQL URL not supplied")
def test_concurrent_opens_and_purchases_on_postgresql(monkeypatch, tmp_path, content):
    base = os.environ["CD_TEST_POSTGRES_URL"]
    schema = f"test_{uuid4().hex}"
    admin = create_engine(base, connect_args={"connect_timeout": 3})
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped = (
        make_url(base)
        .update_query_dict({"options": f"-csearch_path={schema}"})
        .render_as_string(hide_password=False)
    )
    monkeypatch.setenv("CD_DATABASE_URL", scoped)
    engine = create_engine(scoped, connect_args={"connect_timeout": 3})
    try:
        command.upgrade(Config("alembic.ini"), "head")
        import_bulk(engine, tmp_path / "files", bulk(), engine_list())
        assert boosters.load_local(engine, SET_FILES, str(content))["ready"] == 1
        # The basic land packs (v0.6.4) off the shelf, so the week's sale holds the fixture's.
        lands.ensure_land_packs(engine)
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE shop_products SET on_sale = false WHERE origin = 'lands'")
            )
        app = create_app(
            Settings(database_url=scoped, content_dir=str(content), sysop_networks="10.20.0.0/24")
        )
        with TestClient(app, base_url="https://testserver", client=SYSOP_ADDRESS) as http:
            ada = funded(http, "ada", 2_000)
            product = fixture_product(http).id
            with ThreadPoolExecutor(max_workers=4) as workers:
                bought = list(workers.map(lambda _: buy(ada, product, "same-key").json(), range(4)))
            assert len({item["pack"] for item in bought}) == 1
            # The four requests drew the week's sale at once (v0.4.3): one draw stood, and the
            # fixture's one product is in it, at 597 tokens rather than 746.
            assert {item["balance"] for item in bought} == {1_403}
            with Session(engine) as db:
                assert db.scalar(select(func.count()).select_from(WeeklySale)) == 1
            # Different keys at once never spend below zero: 1,403 buys two more packs.
            with ThreadPoolExecutor(max_workers=4) as workers:
                codes = sorted(workers.map(lambda _: buy(ada, product).status_code, range(4)))
            assert codes == [201, 201, 409, 409]
            pack = bought[0]["pack"]
            with ThreadPoolExecutor(max_workers=4) as workers:
                opened = list(
                    workers.map(
                        lambda _: ada.send("POST", f"/api/v1/shop/packs/{pack}/open").json(),
                        range(4),
                    )
                )
            assert len({item["id"] for item in opened}) == 1
            with Session(engine) as db:
                assert db.scalar(select(func.count()).select_from(PackOpening)) == 1
                grants = db.scalars(
                    select(LibraryGrant.grant_key).where(LibraryGrant.user_id == ada.id).distinct()
                ).all()
                assert grants == [f"pack:{opened[0]['id']}"]
            # A deck pack saved by four requests at once is one deck (v0.9.8), which names its
            # opening. The fixture's product stands in for a Starter Deck.
            monkeypatch.setattr(shop_api, "kind_of", lambda booster: "starter")
            with ThreadPoolExecutor(max_workers=4) as workers:
                saved = list(
                    workers.map(
                        lambda _: ada.send(
                            "POST", f"/api/v1/shop/openings/{opened[0]['id']}/deck"
                        ).json(),
                        range(4),
                    )
                )
            assert len({item["deck"] for item in saved}) == 1
            assert sorted(item["repeated"] for item in saved) == [False, True, True, True]
            with Session(engine) as db:
                assert db.scalars(select(Deck.opening_id)).all() == [UUID(opened[0]["id"])]
            # What a pack held stays recorded.
            for statement in (
                "UPDATE packs SET tokens = 0",
                "DELETE FROM pack_cards",
                "UPDATE pack_openings SET layout = 1",
                "DELETE FROM booster_collations",
            ):
                with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
                    connection.execute(text(statement))
        command.downgrade(Config("alembic.ini"), "base")
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
