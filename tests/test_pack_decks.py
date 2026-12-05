"""Every deck on Leng's Decks tab can be kept together as a deck (v1.0.6, the owner's request of
2026-12-05): "There are several Commander decks that don't give you the option to save as a
Commander deck." Until v1.0.6 only the price list's Starter Decks and Tournament Packs offered it.

The booster data job keeps each list a deck product gives, with every card's zone; a Commander
deck saves as one with its commander in the command zone, every other list as a Legacy deck with
its sideboard; a deck short of its format's least is saved all the same and marked short; a
product of several decks offers each apart (api/pack_decks.py). The fixture set file's deck lists
are made here from its own cards.
"""

import json
import shutil
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import test_shop
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from test_games import SERVICE_TOKEN, SYSOP_ADDRESS
from test_shop import buy, engine, funded, url  # noqa: F401

from api.config import Settings
from api.main import create_app
from api.models import BoosterCollation, PackOpening, ScheduledJob, ShopProduct
from api.pack_decks import ListedCard, PackList, entries_by_list, lists_of
from catalog import boosters

CONTENT = Path(__file__).resolve().parent.parent / "content"
COMMANDER = "61111111-1111-5111-8111-111111111111"
THEME = "62222222-2222-5222-8222-222222222222"
STARTER = "63333333-3333-5333-8333-333333333333"
BRAWL = "64444444-4444-5444-8444-444444444444"

# The fixture set's cards (tests/fixtures/mtgjson/ZNR.json), by MTGJSON uuid.
KENRITH = "d241ae15-7058-51e0-ab75-d31c61fcb8b4"
BOLT = "b6e310b3-193a-5088-9c9a-ce734fdf1b32"
COUNTERSPELL = "378dc15e-4799-5638-9754-426b0df25569"
MOUNTAIN = "560f8a96-ea39-59dd-ac26-c89b999f990e"
ISLAND = "0e1979c9-adac-5063-b96c-8b6cebc74a98"
FOREST = "a1e2cc89-f87b-5551-bd30-f67e983d6e0a"
ELVES = "ae06be18-af5c-50f8-a7f2-01e37cc188bc"
SOL_RING = "dda6e2c1-a923-5437-bc98-dc25202cef5d"


def listed(*rows: tuple[str, int]) -> list[dict[str, Any]]:
    return [{"uuid": uuid, "count": count, "isFoil": False} for uuid, count in rows]


def deck_list(
    name: str,
    kind: str,
    main: list[tuple[str, int]],
    commander: list[tuple[str, int]] | None = None,
    side: list[tuple[str, int]] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "type": kind,
        "code": "ZNR",
        "releaseDate": "2020-09-25",
        "sourceSetCodes": ["ZNR"],
        "commander": listed(*(commander or [])),
        # MTGJSON lists more beside a deck (a display commander, planes, tokens): no part of it.
        "displayCommander": listed(*(commander or [])),
        "planes": listed((FOREST, 2)),
        "mainBoard": listed(*main),
        "sideBoard": listed(*(side or [])),
    }


LISTS = [
    deck_list(
        "Kenrith's Court",
        "Commander Deck",
        [(SOL_RING, 1), (MOUNTAIN, 8)],
        commander=[(KENRITH, 1)],
        side=[(BOLT, 1)],
    ),
    deck_list("Bolt Theme", "Theme Deck", [(BOLT, 4), (MOUNTAIN, 36)], side=[(COUNTERSPELL, 1)]),
    deck_list(
        "Green Starter", "Spellslinger Starter Kit", [(ELVES, 4), (FOREST, 14), (MOUNTAIN, 2)]
    ),
    deck_list("Blue Starter", "Spellslinger Starter Kit", [(ISLAND, 18), (MOUNTAIN, 2)]),
    deck_list("Brawl Test", "Brawl Deck", [(MOUNTAIN, 59)], commander=[(KENRITH, 1)]),
]


def product(uuid: str, name: str, subtype: str, contents: dict[str, Any], **more: Any) -> Any:
    return {
        "uuid": uuid,
        "set": "ZNR",
        "set_name": "Zendikar Rising",
        "name": name,
        "category": more.pop("category", "deck"),
        "subtype": subtype,
        "kind": "deck",
        "released": "2020-09-25",
        "usd": 10.0,
        "method": "cards",
        "contents": contents,
        **more,
    }


def decks(*names: str) -> dict[str, Any]:
    return {"decks": [{"set": "ZNR", "name": name} for name in names]}


CATALOGUE = [
    product(
        COMMANDER, "Test Commander Deck Kenrith's Court", "commander", decks("Kenrith's Court")
    ),
    product(THEME, "Test Theme Deck Bolt Theme", "theme", decks("Bolt Theme")),
    product(
        STARTER,
        "Test Two-Player Starter Kit",
        "two_player_starter",
        # A bonus card no list names: it goes to the first deck's maybeboard.
        {
            **decks("Green Starter", "Blue Starter"),
            "cards": [{"uuid": SOL_RING, "finish": "nonfoil"}],
        },
        category="multiple_decks",
    ),
    product(BRAWL, "Test Brawl Deck", "brawl", decks("Brawl Test")),
]


@pytest.fixture(scope="module")
def set_files(tmp_path_factory) -> Path:
    """The fixture set file with this module's deck lists beside its own."""
    folder = tmp_path_factory.mktemp("deck-sets")
    data = json.loads((test_shop.SET_FILES / "ZNR.json").read_text(encoding="utf-8"))
    data["data"]["decks"] = [*data["data"]["decks"], *LISTS]
    (folder / "ZNR.json").write_text(json.dumps(data), encoding="utf-8")
    for other in test_shop.SET_FILES.iterdir():
        if other.name != "ZNR.json":
            shutil.copy(other, folder / other.name)
    return folder


@pytest.fixture(scope="module")
def content(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("deck-content")
    for name in ("planeswalkers.json", "pack-prices.json"):
        (folder / name).write_bytes((CONTENT / name).read_bytes())
    (folder / "pack-art.json").write_text(json.dumps(test_shop.ART), encoding="utf-8")
    (folder / "sealed-products.json").write_text(
        json.dumps({"as_of": "2026-12-05", "products": CATALOGUE}), encoding="utf-8"
    )
    return folder


@pytest.fixture(scope="module")
def collated(url: str, content: Path, set_files: Path) -> str:  # noqa: F811
    database = create_engine(url)
    boosters.load_local(database, set_files, str(content))
    database.dispose()
    return url


@pytest.fixture
def client(collated: str, content: Path, engine, tmp_path):  # noqa: F811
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
        with Session(app.state.database) as db:
            db.execute(text("DELETE FROM shop_weekly_sales"))
            db.commit()
            test_shop.no_sale(db)
        yield client
        with Session(app.state.database) as db:
            db.execute(text("DELETE FROM decks"))
            for table in ("pack_cards", "pack_openings", "packs", "library_grants"):
                db.execute(text(f"DELETE FROM {table}"))
            for table in ("token_ledger", "audit_events", "role_grants", "sessions", "users"):
                db.execute(text(f"DELETE FROM {table}"))
            db.commit()


def row(db: Session, uuid: str) -> ShopProduct:
    return db.scalars(select(ShopProduct).where(ShopProduct.product_uuid == uuid)).one()


def opened(client: TestClient, account: Any, uuid: str) -> dict[str, Any]:
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        found = row(db, uuid)
        assert found.data_status == "ready", (found.name, found.data_status, found.unresolved)
        product_id = found.id
    bought = buy(account, product_id)
    assert bought.status_code == 201, bought.text
    answer = account.send("POST", f"/api/v1/shop/packs/{bought.json()['pack']}/open")
    assert answer.status_code == 200, answer.text
    return answer.json()


def entries(account: Any, deck: str) -> tuple[dict[str, Any], Counter[tuple[str, str]]]:
    """A saved deck, and its cards by name and location."""
    found = account.get(f"/api/v1/decks/{deck}").json()
    names = {card_id: card["name"] for card_id, card in found["cards"].items()}
    held: Counter[tuple[str, str]] = Counter()
    for entry in found["draft"]["entries"]:
        held[(names[entry["card_id"]], entry["location"])] += entry["quantity"]
    return found, held


# The rules, apart from the shop.


def test_a_list_takes_its_format_and_its_places_from_its_zones():
    """Commander for a list with a command zone (not a Brawl deck's), Legacy for every other;
    a short list is short; each zone goes where its format keeps it."""
    a, b, c = (UUID(int=n) for n in (1, 2, 3))
    commander = PackList(
        "Court",
        "Commander Deck",
        (ListedCard(a, 1, "commander"), ListedCard(b, 98, "main"), ListedCard(c, 1, "side")),
    )
    assert (commander.format, commander.size, commander.minimum, commander.short) == (
        "commander",
        99,
        100,
        True,
    )
    brawl = PackList(
        "Brawl", "Brawl Deck", (ListedCard(a, 1, "commander"), ListedCard(b, 59, "main"))
    )
    assert (brawl.format, brawl.size, brawl.short) == ("legacy", 60, False)
    theme = PackList("Theme", "Theme Deck", (ListedCard(b, 40, "main"), ListedCard(c, 15, "side")))
    assert (theme.format, theme.size, theme.minimum, theme.short) == ("legacy", 40, 60, True)

    given = [(UUID(int=10), a), *[(UUID(int=20), b)] * 98, (UUID(int=30), c), (UUID(int=40), a)]
    [court] = entries_by_list([commander], given)
    placed = {(entry.card_id.int, entry.location): entry.quantity for entry in court}
    # The second copy of the commander's printing is more than the list names: a bonus card.
    assert placed == {
        (10, "commander"): 1,
        (20, "main"): 98,
        (30, "maybeboard"): 1,
        (40, "maybeboard"): 1,
    }
    [legacy] = entries_by_list([theme], [(UUID(int=20), b)] * 40 + [(UUID(int=30), c)] * 15)
    assert {(entry.location, entry.quantity) for entry in legacy} == {
        ("main", 40),
        ("sideboard", 15),
    }


def test_lists_share_the_cards_they_both_name_and_bad_rows_are_left_out():
    a, b = UUID(int=1), UUID(int=2)
    first = PackList("One", "", (ListedCard(a, 2, "main"), ListedCard(b, 1, "main")))
    second = PackList("Two", "", (ListedCard(a, 2, "main"),))
    one, two = entries_by_list([first, second], [(UUID(int=10), a)] * 3 + [(UUID(int=20), b)])
    assert sum(entry.quantity for entry in one) == 3 and sum(entry.quantity for entry in two) == 1
    assert lists_of(
        [
            {
                "name": "Kept",
                "cards": [[str(a), 2, "main"], ["not-a-uuid", 1, "main"], [str(b), 0, "main"]],
            },
            {"name": "Empty", "cards": [[str(a), 1, "planes"]]},
            "nonsense",
        ]
    ) == [PackList("Kept", "", (ListedCard(a, 2, "main"),))]


def test_the_job_keeps_each_lists_zones_and_type(set_files: Path):
    found = boosters.read_set("ZNR", set_files / "ZNR.json")
    court = found.decks["Kenrith's Court"]
    assert court.type == "Commander Deck"
    assert list(zip((entry[0] for entry in court.entries), court.zones, strict=True)) == [
        (KENRITH, "commander"),
        (SOL_RING, "main"),
        (MOUNTAIN, "main"),
        (BOLT, "side"),
    ]
    # The planes and the display commander are no part of the list.
    assert court.size == 11


# Through the shop.


def test_a_commander_deck_is_built_as_a_commander_deck(client):
    """The owner's report: a Commander deck from the Decks tab gave no way to keep it."""
    ada = funded(client, "ada-court", 20_000)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        found = row(db, COMMANDER)
        assert found.shelf == "deck" and found.deck_lists == [
            {"name": "Kenrith's Court", "format": "commander", "cards": 10, "minimum": 100}
        ]
    shelf = ada.get("/api/v1/shop", shelf="deck").json()["products"]
    listed = next(item for item in shelf if item["name"] == "Test Commander Deck Kenrith's Court")
    assert listed["decks"] == [
        {"name": "Kenrith's Court", "format": "commander", "cards": 10, "minimum": 100}
    ]

    opening = opened(client, ada, COMMANDER)
    offer = {
        "list": None,
        "name": "Test Commander Deck Kenrith's Court",
        "format": "commander",
        "cards": 10,
        "minimum": 100,
        "deck": None,
        "deck_title": None,
    }
    assert opening["decks"] == [offer] and opening["deck"] == offer
    saved = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck")
    assert saved.status_code == 201, saved.text
    first = saved.json()
    assert (first["format"], first["title"], first["repeated"]) == (
        "commander",
        "Test Commander Deck Kenrith's Court",
        False,
    )
    deck, held = entries(ada, first["deck"])
    assert held == Counter(
        {
            ("Kenrith, the Returned King", "commander"): 1,
            ("Sol Ring", "main"): 1,
            ("Mountain", "main"): 8,
            # Commander has no sideboard: what the list keeps beside the deck is in the maybeboard.
            ("Lightning Bolt", "maybeboard"): 1,
        }
    )
    assert deck["format"] == "commander" and deck["commanders"] == ["Kenrith, the Returned King"]
    # Ten cards of a hundred: kept, and it cannot start a game until it is finished.
    assert deck["legal"] is False and deck["playable"] is False
    again = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").json()
    assert (again["deck"], again["repeated"]) == (first["deck"], True)
    shown = ada.get(f"/api/v1/shop/openings/{opening['id']}").json()["decks"][0]
    assert (shown["deck"], shown["deck_title"]) == (first["deck"], first["title"])


def test_a_short_theme_deck_is_saved_as_an_incomplete_legacy_deck(client):
    """The owner's decision: a 40-card deck is saved, with the warning that it is incomplete
    and cannot be played until it is finished. Its sideboard is its sideboard."""
    ada = funded(client, "ada-theme", 20_000)
    opening = opened(client, ada, THEME)
    [offer] = opening["decks"]
    assert (offer["format"], offer["cards"], offer["minimum"]) == ("legacy", 40, 60)
    first = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").json()
    deck, held = entries(ada, first["deck"])
    assert held == Counter(
        {("Lightning Bolt", "main"): 4, ("Mountain", "main"): 36, ("Counterspell", "sideboard"): 1}
    )
    assert (deck["format"], deck["card_count"], deck["legal"], deck["playable"]) == (
        "legacy",
        40,
        False,
        False,
    )
    # What the editor says of it: the main deck is short of sixty.
    problems = " ".join(problem["message"] for problem in deck["validation"]["errors"])
    assert "60" in problems


def test_a_brawl_deck_is_a_legacy_deck_with_its_commander_in_the_main_deck(client):
    ada = funded(client, "ada-brawl", 20_000)
    opening = opened(client, ada, BRAWL)
    assert [(offer["format"], offer["cards"]) for offer in opening["decks"]] == [("legacy", 60)]
    first = ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").json()
    _, held = entries(ada, first["deck"])
    assert held == Counter({("Kenrith, the Returned King", "main"): 1, ("Mountain", "main"): 59})


def test_a_product_of_two_decks_saves_each_apart(client):
    """The owner's decision: a two-player starter kit's decks are saved one by one."""
    ada = funded(client, "ada-kit", 20_000)
    opening = opened(client, ada, STARTER)
    assert [(offer["list"], offer["name"], offer["cards"]) for offer in opening["decks"]] == [
        ("Green Starter", "Green Starter", 20),
        ("Blue Starter", "Blue Starter", 20),
    ]
    # The first deck only, for a page that asks without naming one.
    assert opening["deck"]["list"] == "Green Starter"
    path = f"/api/v1/shop/openings/{opening['id']}/deck"
    missing = ada.send("POST", f"{path}?list=Red%20Starter")
    assert (missing.status_code, missing.json()["code"]) == (404, "list_not_found")
    blue = ada.send("POST", f"{path}?list=Blue%20Starter").json()
    assert (blue["title"], blue["format"]) == (
        "Test Two-Player Starter Kit: Blue Starter",
        "legacy",
    )
    _, held = entries(ada, blue["deck"])
    assert held == Counter({("Island", "main"): 18, ("Mountain", "main"): 2})
    green = ada.send("POST", path).json()
    assert green["title"] == "Test Two-Player Starter Kit: Green Starter"
    _, held = entries(ada, green["deck"])
    # The kit's bonus card goes to its first deck's maybeboard.
    assert held == Counter(
        {
            ("Llanowar Elves", "main"): 4,
            ("Forest", "main"): 14,
            ("Mountain", "main"): 2,
            ("Sol Ring", "maybeboard"): 1,
        }
    )
    shown = ada.get(f"/api/v1/shop/openings/{opening['id']}").json()["decks"]
    assert [offer["deck"] for offer in shown] == [green["deck"], blue["deck"]]
    again = ada.send("POST", f"{path}?list=Blue%20Starter").json()
    assert (again["deck"], again["repeated"]) == (blue["deck"], True)


def test_a_deck_opened_before_its_lists_were_read_is_offered_once_they_are(client):
    """An opening drawn from a collation without lists (every deck opened before v1.0.6) finds
    them on the product's newer collation: the same cards."""
    ada = funded(client, "ada-before", 20_000)
    opening = opened(client, ada, THEME)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        found = row(db, THEME)
        current = db.get_one(BoosterCollation, found.collation_id)
        older = BoosterCollation(
            id=uuid4(),
            product_id=found.id,
            revision=current.revision + 1,
            mtgjson_version=current.mtgjson_version,
            source_sha256=current.source_sha256,
            digest="0" * 64,
            layouts=current.layouts,
            sheets=current.sheets,
            decks=None,
            cards=current.cards,
            created_at=current.created_at,
        )
        db.add(older)
        db.flush()
        db.get_one(PackOpening, UUID(opening["id"])).collation_id = older.id
        db.commit()
    [offer] = ada.get(f"/api/v1/shop/openings/{opening['id']}").json()["decks"]
    assert (offer["format"], offer["cards"]) == ("legacy", 40)
    assert ada.send("POST", f"/api/v1/shop/openings/{opening['id']}/deck").status_code == 201


def test_the_deploy_queues_the_job_for_decks_without_lists(client, content: Path, tmp_path):
    """A deck product collated before v1.0.6 has no lists: the worker's first start after the
    deploy queues the booster data job for it, once."""
    database = client.app.state.database  # type: ignore[attr-defined]
    settings = Settings(
        database_url=str(database.url), content_dir=str(content), catalog_dir=str(tmp_path)
    )
    now = datetime(2026, 12, 6, tzinfo=UTC)

    def jobs() -> int:
        with Session(database) as db:
            return len(
                db.scalars(select(ScheduledJob).where(ScheduledJob.kind == boosters.KIND)).all()
            )

    # Whatever this shop has waiting already (the price list's packs with no set file here).
    boosters.ensure_collated(database, settings, now)
    before = jobs()
    with Session(database) as db:
        collation = db.get_one(BoosterCollation, row(db, COMMANDER).collation_id)
        collation.decks = None
        db.commit()
    assert boosters.ensure_collated(database, settings, now) is True
    assert boosters.ensure_collated(database, settings, now) is False
    assert jobs() == before + 1
