"""The owner's price estimates (v1.0.5, his request of 2026-12-03).

"Set these 96 estimated static token prices using 150 tokens/USD. Record the reason as
`Catalog-based pricing estimate`. Keep existing sale, release, and card-data checks. Leave all
other products unchanged." Six more followed the same evening: 102.

The committed file is read whole here, and applied to a shop built from the committed catalogue
on SQLite and PostgreSQL, since a loader tested only on fixtures of its own has agreed with them
and not with the file before (v1.0.3)."""

import importlib.util
import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import test_account_data
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from api import products
from api.models import Base, ShopPriceChange, ShopProduct, User

database = test_account_data.database

ROOT = Path(__file__).resolve().parents[1]
CONTENT = ROOT / "content"
NOW = datetime(2026, 12, 4, 2, tzinfo=UTC)
REASON = "Catalog-based pricing estimate"
# The one product of the owner's list that the catalogue left out in v1.0.4 (a packaging twin):
# the live shop still holds its row, off sale, and it is found there by its set and name.
TWIN = ("MSH", "Marvel Super Heroes Collector Booster Pack Minimal Packaging")
# What the owner's list said of a few of them, as he wrote it.
ASKED = {
    ("SLD", "Secret Lair Drop Rise of the Polygons Foil"): 6735,
    ("TDM", "Tarkir: Dragonstorm Prerelease Booster Temur"): 1002,
    ("RQS", "Rivals Quick Start Set"): 76091,
    ("FWB", "Foreign White Border Booster Box Case"): 11236968,
    ("BRO", "Land Station 2022"): 3750,
    ("VIS", "Multiverse Gift Box"): 75000,
    ("TRK", "Star Trek Beginner Box Case"): 13122,
    TWIN: 6333,
}


def script():
    spec = importlib.util.spec_from_file_location(
        "price_estimates", ROOT / "scripts" / "price_estimates.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def committed() -> dict:
    return json.loads((CONTENT / "price-estimates.json").read_text(encoding="utf-8"))


def catalogue() -> dict[tuple[str, str], dict]:
    rows = json.loads((CONTENT / "sealed-products.json").read_text(encoding="utf-8"))["products"]
    return {(row["set"], row["name"]): row for row in rows}


def test_the_committed_estimates_are_the_owners_102() -> None:
    content = committed()
    listed = products.estimates(str(CONTENT))
    assert listed is not None
    # Every row of the file is read: none is passed over for its shape.
    assert len(listed.rows) == len(content["products"]) == 102
    assert listed.rate == 150
    assert {row.reason for row in listed.rows} == {REASON}
    assert script().problems(content) == []
    by_name = {(row.set_code, row.name): row for row in listed.rows}
    assert len(by_name) == 102
    for name, tokens in ASKED.items():
        assert by_name[name].tokens == tokens
    # Each stands for a whole number of cents at 150 tokens a dollar, and that value gives
    # exactly the tokens he asked for: working the price out again changes nothing.
    for row in listed.rows:
        assert row.usd is not None
        assert products.rate_price(row.usd, listed.rate) == row.tokens


def test_an_estimate_is_only_for_a_product_the_catalogue_cannot_value() -> None:
    """An estimate beside a market value would never be used (the catalogue prices first), and
    would say two things of one product."""
    known = catalogue()
    listed = products.estimates(str(CONTENT))
    assert listed is not None
    missing = [
        (row.set_code, row.name) for row in listed.rows if (row.set_code, row.name) not in known
    ]
    assert missing == [TWIN]
    for row in listed.rows:
        found = known.get((row.set_code, row.name))
        if found is None:
            continue
        assert not found.get("usd"), f"{row.name} has a value in the catalogue"
        assert row.uuid == found.get("uuid")


def shop_of(engine) -> dict[tuple[str, str], ShopProduct]:
    with Session(engine) as db:
        return {
            (product.set_code, product.name): product for product in db.scalars(select(ShopProduct))
        }


def kept(product: ShopProduct) -> tuple:
    """What an estimate must leave alone: the sale, the release, the booster data."""
    return (
        product.on_sale,
        product.sale_reason,
        product.released,
        product.data_status,
        product.collation_id,
        product.shelf,
        product.usd,
    )


def priced(product: ShopProduct) -> tuple:
    return (product.price, product.price_basis, product.price_usd, product.price_reason)


def test_the_estimates_price_their_products_and_nothing_else(database, tmp_path) -> None:
    """A shop holding the whole catalogue, as the live one does, brought up to the estimates: the
    102 are priced as asked, with the reason in the record; every other product is as it was;
    and no sale, release or booster data changed."""
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(database)
    for name in ("pack-prices.json", "sealed-products.json"):
        shutil.copy(CONTENT / name, tmp_path / name)
    try:
        products._applied.clear()
        products.ensure_products(engine, str(tmp_path))
        # The twin's row, as a shop upgraded from v1.0.3 holds it: off sale, never priced.
        with Session(engine) as db, db.begin():
            db.add(
                ShopProduct(
                    set_code=TWIN[0],
                    booster=None,
                    set_name="Marvel Super Heroes",
                    name=TWIN[1],
                    released=date(2026, 6, 26),
                    origin="sealed",
                    shelf="pack",
                    contents={},
                    on_sale=False,
                    sale_reason="No longer in the sealed catalogue",
                    data_status="waiting",
                    unresolved=[],
                    unresolved_count=0,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
        before = shop_of(engine)
        listed = products.estimates(str(CONTENT))
        assert listed is not None
        names = {(row.set_code, row.name) for row in listed.rows}
        assert all(before[name].price is None for name in names)

        shutil.copy(CONTENT / "price-estimates.json", tmp_path / "price-estimates.json")
        products._applied.clear()
        products.ensure_products(engine, str(tmp_path))
        after = shop_of(engine)

        assert set(after) == set(before)
        for row in listed.rows:
            product = after[row.set_code, row.name]
            assert priced(product) == (row.tokens, "rate", row.usd, REASON)
            assert product.priced_by is None
            # The sale, the release and the card data are what they were.
            assert kept(product) == kept(before[row.set_code, row.name])
        for name, product in after.items():
            if name not in names:
                assert priced(product) == priced(before[name])
                assert kept(product) == kept(before[name])
                assert product.updated_at == before[name].updated_at

        # Priced is not sold: nothing here has its booster data yet, the sixteen the catalogue
        # keeps off the shelf are still off it, and so is the twin.
        today = date(2026, 12, 4)
        assert not any(products.selling(after[name], today) for name in names)
        off = [name for name in names if not after[name].on_sale]
        assert len(off) == 17 and TWIN in off

        with Session(engine) as db:
            record = db.scalars(
                select(ShopPriceChange).where(
                    ShopPriceChange.product_id.in_([after[name].id for name in names])
                )
            ).all()
        assert len(record) == 102
        assert {change.reason for change in record} == {REASON}
        assert {(change.basis, change.tokens_per_usd, change.changed_by) for change in record} == {
            ("rate", 150, None)
        }
        assert all(change.old_price is None for change in record)
        assert sum(change.new_price for change in record) == sum(row.tokens for row in listed.rows)

        # Read again, in a new process: nothing is priced twice.
        products._applied.clear()
        products.ensure_products(engine, str(tmp_path))
        with Session(engine) as db:
            assert (
                len(
                    db.scalars(
                        select(ShopPriceChange).where(ShopPriceChange.reason == REASON)
                    ).all()
                )
                == 102
            )
    finally:
        products._applied.clear()
        engine.dispose()


def test_an_estimate_never_replaces_a_price_that_is_there(database, tmp_path) -> None:
    """The file is read at every start and whenever it changes: a price an administrator has
    set since, and a later batch, must not undo each other."""
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(database)
    rows = [row for row in catalogue().values() if not row.get("usd") and row.get("uuid")][:3]
    staffs, waiting, later = rows
    (tmp_path / "sealed-products.json").write_text(
        json.dumps({"as_of": "2026-12-03", "products": rows}), encoding="utf-8"
    )

    def estimate(*batch: tuple[dict, int, float | None]) -> None:
        (tmp_path / "price-estimates.json").write_text(
            json.dumps(
                {
                    "tokens_per_usd": 150,
                    "reason": REASON,
                    "products": [
                        {
                            "set": row["set"],
                            "name": row["name"],
                            "uuid": row["uuid"],
                            "usd": usd,
                            "tokens": tokens,
                        }
                        for row, tokens, usd in batch
                    ],
                }
            ),
            encoding="utf-8",
        )
        products._applied.clear()
        products.ensure_products(engine, str(tmp_path))

    try:
        products._applied.clear()
        products.ensure_products(engine, str(tmp_path))
        with Session(engine) as db, db.begin():
            person = User(display_name="Staff", status="active", created_at=NOW)
            db.add(person)
            db.flush()
            chosen = db.scalars(
                select(ShopProduct).where(ShopProduct.product_uuid == staffs["uuid"])
            ).one()
            products.set_price(
                db,
                chosen,
                777,
                basis="manual",
                usd=None,
                rate=None,
                reason="Mine",
                actor=person.id,
                now=NOW,
            )
        # 1,000 tokens is no whole number of cents at 150: a price in tokens alone, an
        # administrator's own number as far as the shop can tell.
        estimate((staffs, 900, 6.0), (waiting, 1000, None))
        shop = shop_of(engine)
        assert priced(shop[staffs["set"], staffs["name"]])[:2] == (777, "manual")
        assert priced(shop[waiting["set"], waiting["name"]]) == (1000, "manual", None, REASON)
        assert shop[later["set"], later["name"]].price is None
        # A second batch, and the first one's number changed in the file: the product priced
        # from the first keeps what it was given.
        estimate((staffs, 900, 6.0), (waiting, 3000, 20.0), (later, 1500, 10.0))
        shop = shop_of(engine)
        assert shop[staffs["set"], staffs["name"]].price == 777
        assert shop[waiting["set"], waiting["name"]].price == 1000
        assert priced(shop[later["set"], later["name"]]) == (1500, "rate", 10.0, REASON)
    finally:
        products._applied.clear()
        engine.dispose()


def test_a_row_that_names_two_products_or_none_prices_nothing(tmp_path) -> None:
    engine = create_engine(f"sqlite:///{tmp_path}/shop.db")
    Base.metadata.create_all(engine)

    def product(booster: str, name: str) -> ShopProduct:
        return ShopProduct(
            set_code="ZNR",
            booster=booster,
            set_name="Zendikar Rising",
            name=name,
            origin="sealed",
            shelf="pack",
            contents={},
            on_sale=True,
            data_status="waiting",
            unresolved=[],
            unresolved_count=0,
            created_at=NOW,
            updated_at=NOW,
        )

    listed = products.EstimateList(
        as_of=None,
        digest="-",
        rate=150,
        rows=(
            products.EstimateRow(None, "ZNR", "Twice", 300, 2.0, REASON),
            products.EstimateRow(None, "ZNR", "Nowhere", 300, 2.0, REASON),
            products.EstimateRow(None, "ZNR", "Once", 300, 2.0, REASON),
        ),
    )
    try:
        with Session(engine) as db, db.begin():
            db.add_all([product("a", "Twice"), product("b", "Twice"), product("c", "Once")])
            db.flush()
            assert products.apply_estimates(db, listed, NOW) == 1
        shop = shop_of(engine)
        assert shop["ZNR", "Once"].price == 300
        with Session(engine) as db:
            twice = db.scalars(select(ShopProduct).where(ShopProduct.name == "Twice")).all()
        assert [found.price for found in twice] == [None, None]
    finally:
        engine.dispose()


def test_the_script_reads_a_list_as_administration_names_products(tmp_path) -> None:
    module = script()
    assert module.parsed(
        "Rivals Quick Start Set (RQS) = 76091\n\nMultiverse Gift Box (VIS) = 75,000\n"
    ) == [
        ("Rivals Quick Start Set", "RQS", 76091),
        ("Multiverse Gift Box", "VIS", 75000),
    ]
    # A name with brackets of its own keeps them: the set code is the last pair.
    assert module.parsed("SLD Elusive Elves (early, through February 2024) (SLD) = 300") == [
        ("SLD Elusive Elves (early, through February 2024)", "SLD", 300)
    ]
    # At 150 a dollar a cent is a token and a half: two counts in three are a whole number of cents.
    assert module.usd_of(1002, 150) == 6.68
    assert module.usd_of(2468, 150) == 16.45
    assert module.usd_of(1000, 150) is None
    for refused in ("Rivals Quick Start Set = 5", "A (X1) = 5B (X2) = 6", "Free (ZNR) = 0"):
        with pytest.raises(SystemExit):
            module.parsed(refused)
    # A batch added to the file: a product listed again takes its new number.
    content, unknown = module.added(
        {"products": [{"set": "RQS", "name": "Rivals Quick Start Set", "usd": 1.0, "tokens": 150}]},
        [("Rivals Quick Start Set", "RQS", 76091), ("Nothing Of The Kind", "ZZZ", 300)],
        date(2026, 12, 3),
    )
    assert unknown == ["Nothing Of The Kind (ZZZ)"]
    assert [(row["name"], row["tokens"], row["usd"]) for row in content["products"]] == [
        ("Rivals Quick Start Set", 76091, 507.27),
        ("Nothing Of The Kind", 300, 2.0),
    ]
    assert "uuid" in content["products"][0] and "uuid" not in content["products"][1]
    assert module.problems(content) == []
    content["products"][1]["usd"] = 2.5
    assert module.problems(content) == [
        "Nothing Of The Kind (ZZZ): 2.5 US dollars at 150 is not 300 tokens"
    ]
