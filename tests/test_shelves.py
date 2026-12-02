"""Leng's shelves (v1.0.4, the owner's decisions of 2026-12-01).

"All decks in the decks tab, even the classic ones. The goal is organization." Every deck is on
Decks: MTGJSON's decks, the classic Starter and Tournament Decks, the Guild Kits and the Premium
Deck Series, and a set, display or case of decks (he chose that too). And "You can leave out the
minimal packaging or sleeved versions as long as they have the same content."

The catalogue cannot be fetched again here, so its rules are scripts/sealed_products.py
`shelve`, which the full run applies and `--reshelve` applies to the committed file: the first
test holds the committed file to them.
"""

import copy
import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import test_account_data
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from api import products
from api.models import ShopProduct, User

database = test_account_data.database

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 2, 3, tzinfo=UTC)


def generator():
    spec = importlib.util.spec_from_file_location(
        "sealed_products", ROOT / "scripts" / "sealed_products.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def committed() -> list[dict]:
    return json.loads((ROOT / "content" / "sealed-products.json").read_text(encoding="utf-8"))[
        "products"
    ]


def test_the_committed_catalogue_is_shelved_by_the_rules() -> None:
    """The rules change nothing on the committed file: it was written by them."""
    rows = committed()
    assert generator().shelve(copy.deepcopy(rows)) == rows


def test_every_deck_is_on_decks_and_nothing_else_is() -> None:
    kinds = {row["name"]: row["kind"] for row in committed()}
    for deck in (
        # The classic ones, the owner's own words: on Bundles until v1.0.4.
        "Alpha Starter Deck",
        "Urza's Saga Tournament Pack",
        # Preconstructed decks MTGJSON files elsewhere.
        "Guilds of Ravnica Guild Kit Boros",
        "Premium Deck Series: Graveborn",
        # Sets and displays of decks: on Boxes until v1.0.4.
        "Commander 2011 Commander Decks Set of 5",
        "Duel Decks: Elves vs. Goblins Display",
        "Alpha Starter Deck Display",
        "Tempest Theme Deck Display",
    ):
        assert kinds[deck] == "deck", deck
    for name, shelf in (
        # A box of foil cards and sealed goods, a toolkit, a booster box and its case.
        ("Throne of Eldraine Deluxe Collection", "special"),
        ("Magic Deck Builder's Toolkit", "bundle"),
        ("Zendikar Rising Draft Booster Box", "box"),
        ("Zendikar Rising Draft Booster Box Case", "box"),
    ):
        assert kinds[name] == shelf, name


def test_no_packaging_twin_is_left() -> None:
    rows = committed()
    names = {row["name"] for row in rows}
    for twin in (
        "Theros Beyond Death Sleeved Collector Booster Pack",
        "Commander 2021 Commander Deck Lorehold Legacies Minimal Packaging",
        "Zendikar Rising Collector Booster Hanger Pack",
        "Strixhaven: School of Mages Collector Booster Hanger Pack",
    ):
        assert twin not in names, twin
    # Not twins: six boosters in a blister hold more than one; a case of hanger packs is kept,
    # and holds the plain Collector Boosters instead.
    assert "Battlebond Blister Pack" in names
    by_name = {row["name"]: row for row in rows}
    case = by_name["Ikoria: Lair of Behemoths Collector Booster Hanger Pack Case"]
    plain = by_name["Ikoria: Lair of Behemoths Collector Booster Pack"]
    assert case["contents"]["sealed"] == [{"uuid": plain["uuid"], "count": 120}]
    # One recipe, one product on sale: the twins were what shared one.
    on_sale = [
        (row["set"], row["booster"])
        for row in rows
        if row.get("booster") and row.get("on_sale", True)
    ]
    assert len(on_sale) == len(set(on_sale))


def test_a_twin_is_left_out_only_when_it_holds_the_same() -> None:
    shelve = generator().shelve
    plain = {
        "uuid": "a",
        "set": "TST",
        "name": "Test Collector Booster Pack",
        "kind": "pack",
        "category": "booster_pack",
        "contents": {"packs": [{"set": "TST", "code": "collector"}]},
    }
    same = {**plain, "uuid": "b", "name": "Test Collector Booster Pack Minimal Packaging"}
    wrapped = {**plain, "uuid": "c", "name": "Test Sleeved Collector Booster Pack"}
    wrapped["contents"] = {"sealed": [{"uuid": "a", "count": 1}]}
    other = {**plain, "uuid": "d", "name": "Test Sleeved Collector Booster Pack Bundle"}
    other["contents"] = {"sealed": [{"uuid": "a", "count": 4}]}
    box = {
        "uuid": "e",
        "set": "TST",
        "name": "Test Box",
        "kind": "box",
        "category": "booster_box",
        "contents": {"sealed": [{"uuid": "b", "count": 12}]},
    }
    kept = shelve([plain, same, wrapped, other, box])
    # The same contents, or just the plain pack: left out. Four of them: not the same.
    assert [row["uuid"] for row in kept] == ["a", "d", "e"]
    # What held a twin holds the plain product instead.
    assert box["contents"] == {"sealed": [{"uuid": "a", "count": 12}]}


def test_a_product_the_catalogue_no_longer_names_leaves_the_shelf(database, tmp_path) -> None:
    """A shop that held the twins before v1.0.4 takes them off sale; one that staff set
    themselves is left as they set it."""
    # Decks with no booster recipe, so that a twin is a product of its own, as it was in a v1.0.3
    # shop (one with a recipe is found by it, and is the plain product).
    rows = [row for row in committed() if row["kind"] == "deck" and not row.get("booster")][:2]
    twin = {**rows[0], "uuid": "99999999-9999-5999-8999-999999999999"}
    twin["name"] = f"{rows[0]['name']} Minimal Packaging"
    kept = {**rows[1], "uuid": "88888888-8888-5888-8888-888888888888"}
    kept["name"] = f"{rows[1]['name']} Minimal Packaging"
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(database)
    try:
        for listing in ([*rows, twin, kept], rows):
            (tmp_path / "sealed-products.json").write_text(
                json.dumps({"as_of": "2026-12-02", "products": listing}), encoding="utf-8"
            )
            if listing is rows:
                # An administrator put the second twin on sale themselves, as Administration's
                # switch leaves a product: changed by a person.
                with Session(engine) as db, db.begin():
                    person = User(display_name="Staff", status="active", created_at=NOW)
                    db.add(person)
                    db.flush()
                    chosen = db.scalars(
                        select(ShopProduct).where(ShopProduct.product_uuid == kept["uuid"])
                    ).one()
                    chosen.changed_by, chosen.changed_at = person.id, NOW
            products._applied.clear()
            products.ensure_products(engine, str(tmp_path))
        with Session(engine) as db:
            by_uuid = {product.product_uuid: product for product in db.scalars(select(ShopProduct))}
        gone = by_uuid[twin["uuid"]]
        assert (gone.on_sale, gone.sale_reason) == (False, "No longer in the sealed catalogue")
        assert by_uuid[kept["uuid"]].on_sale is True
        assert all(by_uuid[row["uuid"]].on_sale for row in rows)
    finally:
        products._applied.clear()
        engine.dispose()
