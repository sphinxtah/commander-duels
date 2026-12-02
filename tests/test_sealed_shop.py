"""Leng's whole shelf (v1.0.2, the owner's request of 2026-12-01): every sealed product MTGJSON
describes, not only booster packs.

The test content folder holds a small catalogue of its own — a pack, a deck, a box, a case and a
bundle, all of the test set — and the fixture set file names the decklist they draw on. What is
checked here is the shape of the thing: that the catalogue loads, that a pack Leng already sold
keeps everything it had, that a fixed deck is handed over whole, and that a box and a case are
opened out into packs as they are bought.
"""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import test_shop
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session
from test_games import SERVICE_TOKEN, SYSOP_ADDRESS
from test_shop import Account, buy, engine, funded, url  # noqa: F401

from api import products, sales
from api.config import Settings
from api.main import create_app
from api.models import Pack, ShopProduct, WeeklySale
from catalog import boosters

CONTENT = Path(__file__).resolve().parent.parent / "content"
PACK = "11111111-1111-5111-8111-111111111111"
DECK = "22222222-2222-5222-8222-222222222222"
BOX = "33333333-3333-5333-8333-333333333333"
CASE = "44444444-4444-5444-8444-444444444444"
BUNDLE = "55555555-5555-5555-8555-555555555555"

# What the catalogue says of the test set's products: the shelf each sits on, and its value in
# US dollars, which the shop turns into tokens at 150 a dollar (v1.0.1).
CATALOGUE: list[dict[str, Any]] = [
    {
        "uuid": PACK,
        "set": "ZNR",
        "set_name": "Zendikar Rising",
        "name": "Zendikar Rising Draft Booster Pack",
        "category": "booster_pack",
        "subtype": "draft",
        "kind": "pack",
        "released": "2020-09-25",
        "card_count": 15,
        "usd": 4.97,
        "method": "market",
        "booster": "draft",
        "contents": {"packs": [{"set": "ZNR", "code": "draft"}]},
    },
    {
        "uuid": DECK,
        "set": "ZNR",
        "set_name": "Zendikar Rising",
        "name": "Zendikar Welcome Deck",
        "category": "deck",
        "subtype": "welcome",
        "kind": "deck",
        "released": "2020-09-25",
        "card_count": 10,
        "usd": 8.0,
        "method": "cards",
        "contents": {"decks": [{"set": "ZNR", "name": "Zendikar Welcome Deck"}]},
    },
    {
        "uuid": BOX,
        "set": "ZNR",
        "set_name": "Zendikar Rising",
        "name": "Zendikar Rising Draft Booster Box",
        "category": "booster_box",
        "subtype": "draft",
        "kind": "box",
        "released": "2020-09-25",
        "usd": 14.0,
        "method": "market",
        "contents": {"sealed": [{"uuid": PACK, "count": 3}]},
    },
    {
        "uuid": CASE,
        "set": "ZNR",
        "set_name": "Zendikar Rising",
        "name": "Zendikar Rising Booster Box Case",
        "category": "booster_case",
        "subtype": "draft",
        "kind": "box",
        "released": "2020-09-25",
        "usd": 28.0,
        "method": "contents",
        "contents": {"sealed": [{"uuid": BOX, "count": 2}]},
    },
    {
        "uuid": BUNDLE,
        "set": "ZNR",
        "set_name": "Zendikar Rising",
        "name": "Zendikar Rising Bundle",
        "category": "bundle",
        "subtype": "default",
        "kind": "bundle",
        "released": "2020-09-25",
        "usd": 20.0,
        "method": "market",
        "contents": {
            "sealed": [{"uuid": PACK, "count": 2}],
            "decks": [{"set": "ZNR", "name": "Zendikar Welcome Deck"}],
        },
    },
    # A component: the shop knows it, and does not shelve it.
    {
        "set": "ZNB",
        "set_name": "Zendikar Rising Bonus",
        "name": "Zendikar Rising Secret Lair Bonus Card",
        "category": "booster_pack",
        "subtype": "component",
        "kind": "special",
        "released": "2020-09-25",
        "booster": "bonus-test",
        "contents": {"packs": [{"set": "ZNB", "code": "bonus-test"}]},
        "on_sale": False,
    },
]


@pytest.fixture(scope="module")
def content(tmp_path_factory) -> Path:
    """The shop's own test content, with the sealed catalogue beside the price list."""
    folder = tmp_path_factory.mktemp("sealed-content")
    for name in ("planeswalkers.json", "pack-prices.json"):
        (folder / name).write_bytes((CONTENT / name).read_bytes())
    (folder / "pack-art.json").write_text(json.dumps(test_shop.ART), encoding="utf-8")
    (folder / "sealed-products.json").write_text(
        json.dumps({"as_of": "2026-12-01", "products": CATALOGUE}), encoding="utf-8"
    )
    return folder


@pytest.fixture(scope="module")
def collated(url: str, content: Path) -> str:  # noqa: F811
    """The test catalog with the fixture set file read as the job reads MTGJSON's: the pack's
    collation, and the fixed collation of the deck the catalogue's products hold."""
    database = create_engine(url)
    counts = boosters.load_local(database, test_shop.SET_FILES, str(content))
    # The pack, the deck and the bundle give cards of their own; the box and the case hold
    # products, and are ready without a collation of their own.
    assert counts["ready"] >= 5, counts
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
            db.execute(
                text("UPDATE shop_products SET on_sale = :no WHERE origin = 'lands'"), {"no": False}
            )
            db.commit()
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


def test_the_catalogue_names_every_kind_of_product(client):
    """Each row of content/sealed-products.json is a product, on the shelf it names, priced at
    the site's rate; a component is known and not sold."""
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        deck, box, case = row(db, DECK), row(db, BOX), row(db, CASE)
        assert (deck.shelf, deck.category, deck.subtype) == ("deck", "deck", "welcome")
        assert (deck.card_count, deck.usd, deck.usd_method) == (10, 8.0, "cards")
        # 150 tokens a US dollar, as every price in the shop has been since v1.0.1.
        assert (deck.price, deck.price_basis) == (products.rate_price(8.0), "rate")
        assert (box.price, case.price) == (products.rate_price(14.0), products.rate_price(28.0))
        assert box.shelf == "box" and box.booster is None
        # The pack Leng has sold since v0.4.0 is the catalogue's pack: one row, not two.
        pack = row(db, PACK)
        assert (pack.set_code, pack.booster, pack.origin) == ("ZNR", "draft", "price_list")
        assert pack.shelf == "pack"
        # Its price is the one the price list gave it; the catalogue did not move it.
        assert pack.price == products.rate_price(4.97)
        assert db.scalar(select(func.count()).select_from(ShopProduct)) > len(CATALOGUE)
        # A component is known and never shelved; a product Leng already sold stays on sale
        # whatever the catalogue calls it.
        component = db.scalars(select(ShopProduct).where(ShopProduct.set_code == "ZNB")).one()
        assert (component.on_sale, component.shelf) == (False, "special")
        listed = db.scalars(
            select(ShopProduct).where(ShopProduct.set_code == "ZNR", ShopProduct.booster == "set")
        ).one()
        assert listed.on_sale is True


def test_a_deck_is_sold_whole_and_opened_as_it_was_sealed(client):
    """A fixed deck's collation gives exactly what the list names, every copy of every card."""
    ada = funded(client, "ada-deck", 5_000)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        deck = row(db, DECK)
        deck_id, price = deck.id, deck.price
        assert deck.data_status == "ready" and deck.collation_id is not None
        assert deck.pack_size == 10
    bought = buy(ada, deck_id)
    assert bought.status_code == 201, bought.text
    assert bought.json()["tokens"] == price
    # Nothing else came with it: a deck holds no other product.
    assert bought.json()["holds"] == [] and bought.json()["openable"] is True
    opened = ada.send("POST", f"/api/v1/shop/packs/{bought.json()['pack']}/open")
    assert opened.status_code == 200, opened.text
    cards = opened.json()["cards"]
    counted: dict[str, int] = {}
    for card in cards:
        counted[card["name"]] = counted.get(card["name"], 0) + 1
    assert counted == {
        "Kenrith, the Returned King": 1,
        "Lightning Bolt": 2,
        "Counterspell": 1,
        "Mountain": 6,
    }
    assert len(cards) == 10
    # The foil the list names is given as a foil.
    assert [card["finish"] for card in cards if card["name"] == "Counterspell"] == ["foil"]


def test_a_box_and_a_case_are_opened_out_as_they_are_bought(client):
    """The owner's decision: what a box holds lands in the inventory, pack by pack. A case of
    two boxes of three packs is six packs, and neither the box nor the case is an item."""
    ada = funded(client, "ada-box", 20_000)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        case_id = row(db, CASE).id
        box_id, pack_id = row(db, BOX).id, row(db, PACK).id
    bought = buy(ada, box_id)
    assert bought.status_code == 201, bought.text
    first = bought.json()
    assert first["openable"] is False
    # The row Leng has sold since v0.4.0 keeps its own name: the catalogue gave it an identity,
    # not new words.
    assert [(item["name"], item["count"]) for item in first["holds"]] == [
        ("Zendikar Rising Draft Booster", 3)
    ]
    inventory = {
        item["product"]["id"]: item["count"] for item in ada.get("/api/v1/shop").json()["inventory"]
    }
    assert inventory == {str(pack_id): 3}
    # The case: two boxes of three, opened out to six packs of the one product.
    assert buy(ada, case_id).status_code == 201
    inventory = {
        item["product"]["id"]: item["count"] for item in ada.get("/api/v1/shop").json()["inventory"]
    }
    assert inventory == {str(pack_id): 9}
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        # Every pack it handed over names the purchase it came in.
        receipts = db.scalars(
            select(Pack).where(Pack.user_id == ada.id, Pack.product_id.in_([box_id, case_id]))
        ).all()
        assert {pack.tokens for pack in receipts} == {
            products.rate_price(14.0),
            products.rate_price(28.0),
        }
        given = db.scalars(
            select(func.count())
            .select_from(Pack)
            .where(Pack.user_id == ada.id, Pack.grant_id.in_([pack.id for pack in receipts]))
        ).one()
        assert given == 9
    # A pack that came out of the box opens like any other.
    held = ada.get("/api/v1/shop").json()["inventory"][0]
    assert held["openable"] is True
    assert ada.send("POST", f"/api/v1/shop/packs/{held['next_pack']}/open").status_code == 200


def test_the_weeks_sale_comes_on_every_tab(client):
    """v1.0.4: the week's five may be on any shelf, and Leng's counter shows them on every tab,
    so the shop sends them whatever shelf is asked for."""
    ada = funded(client, "ada-sale-tabs", 1_000)

    def put_on_sale(ids: list[str]) -> None:
        with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
            db.scalars(select(WeeklySale)).one().product_ids = ids
            db.commit()

    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        deck_id = str(row(db, DECK).id)
    put_on_sale([deck_id])
    try:
        packs = ada.get("/api/v1/shop", shelf="pack").json()
        assert deck_id not in {product["id"] for product in packs["products"]}
        assert packs["sale"]["products"] == [deck_id]
        [held] = packs["sale_products"]
        assert (held["id"], held["shelf"]) == (deck_id, "deck")
        assert held["sale_price"] == sales.sale_price(held["price"])
        decks = ada.get("/api/v1/shop", shelf="deck").json()
        assert [product["id"] for product in decks["sale_products"]] == [deck_id]
        assert deck_id in {product["id"] for product in decks["products"]}
    finally:
        put_on_sale([])


def test_administration_lists_the_whole_catalogue(client):
    """v1.0.3: Administration's Card shop tab answered 500 as soon as one product of the sealed
    catalogue was in the shop: its contract named three origins, not `sealed`."""
    root = Account(client, "root-admin-list", kind="sysop")
    listed = root.get("/api/v1/admin/shop")
    assert listed.status_code == 200, listed.text
    by_name = {product["name"]: product for product in listed.json()["products"]}
    deck = by_name["Zendikar Welcome Deck"]
    assert (deck["origin"], deck["shelf"]) == ("sealed", "deck")
    assert by_name["Zendikar Rising Draft Booster Box"]["origin"] == "sealed"
    # The pack Leng sold before keeps its own origin, on its shelf.
    pack = by_name["Zendikar Rising Draft Booster"]
    assert (pack["origin"], pack["shelf"]) == ("price_list", "pack")


def test_a_box_whose_packs_cannot_open_is_not_sold(client):
    """v1.0.3: a box is ready as soon as it is known, so a pack inside it whose data is missing
    would never open. Buying the box is refused, and nothing is paid."""
    ada = funded(client, "ada-unready", 20_000)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        box_id, pack = row(db, BOX).id, row(db, PACK)
        status = pack.data_status
        pack.data_status = "missing"
        db.commit()
    try:
        before = ada.get("/api/v1/shop").json()["balance"]
        refused = buy(ada, box_id)
        assert refused.status_code == 409, refused.text
        assert refused.json()["code"] == "contents_not_ready"
        assert "Zendikar Rising Draft Booster" in refused.json()["message"]
        shop = ada.get("/api/v1/shop").json()
        assert shop["balance"] == before
        assert shop["inventory"] == []
    finally:
        with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
            row(db, PACK).data_status = status
            db.commit()
    assert buy(ada, box_id).status_code == 201


def test_a_bundle_gives_its_packs_and_its_own_cards(client):
    """A bundle holds packs and a deck of its own: the packs land in the inventory and the
    bundle's own cards are the pack it keeps."""
    ada = funded(client, "ada-bundle", 10_000)
    with Session(client.app.state.database) as db:  # type: ignore[attr-defined]
        bundle_id, pack_id = row(db, BUNDLE).id, row(db, PACK).id
    bought = buy(ada, bundle_id).json()
    assert bought["openable"] is True
    assert [(item["name"], item["count"]) for item in bought["holds"]] == [
        ("Zendikar Rising Draft Booster", 2)
    ]
    inventory = {
        item["product"]["id"]: item["count"] for item in ada.get("/api/v1/shop").json()["inventory"]
    }
    assert inventory == {str(pack_id): 2, str(bundle_id): 1}
    cards = ada.send("POST", f"/api/v1/shop/packs/{bought['pack']}/open").json()["cards"]
    assert len(cards) == 10


def test_the_shop_is_read_one_shelf_at_a_time(client):
    """Leng sells thousands of products (v1.0.2), so a request asks for one tab; the tabs are
    always counted."""
    ada = Account(client, "ada-shelves")
    view = ada.get("/api/v1/shop").json()
    assert view["shelf"] == "pack"
    assert [shelf["id"] for shelf in view["shelves"]] == [
        "pack",
        "deck",
        "box",
        "bundle",
        "special",
    ]
    counted = {shelf["id"]: shelf["count"] for shelf in view["shelves"]}
    assert counted["deck"] == 1 and counted["bundle"] == 1 and counted["box"] == 2
    assert {product["shelf"] for product in view["products"]} == {"pack"}
    decks = ada.get("/api/v1/shop", shelf="deck").json()
    assert [product["name"] for product in decks["products"]] == ["Zendikar Welcome Deck"]
    assert decks["products"][0]["card_count"] == 10
    boxes = ada.get("/api/v1/shop", shelf="box").json()
    held = {product["name"]: product["holds"] for product in boxes["products"]}
    assert [(row["name"], row["count"]) for row in held["Zendikar Rising Draft Booster Box"]] == [
        ("Zendikar Rising Draft Booster", 3)
    ]
    assert ada.get("/api/v1/shop", shelf="nowhere").status_code == 422
