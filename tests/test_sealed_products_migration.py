"""The sealed catalogue's own rows through the migrations (v1.0.3): up to the head, into the shop,
and back to v1.0.1.

v1.0.2 was tested on a catalogue of its own making, never on content/sealed-products.json, and
the committed file met three things its tests did not: its rows name their shelf "kind", a Secret
Lair drop's bonus pack has an 80-character booster name the column could not hold (0062 widens
it), and those packs have booster names, which 0060's way back did not look for. These rows are
taken from the committed file itself.
"""

import json
from datetime import UTC, date, datetime
from pathlib import Path

import test_account_data
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from api import products
from api.models import ShopProduct, SiteSetting
from api.signups import DRAIN

database = test_account_data.database

CONTENT = Path(__file__).resolve().parents[1] / "content"
V1_0_1 = "0059_prices_three_tenths"
V1_0_2 = "0061_open_signups_and_bans"
NOW = datetime(2026, 12, 1, 23, tzinfo=UTC)


def committed_rows() -> list[dict]:
    """The longest booster name in the catalogue, a deck and a box, as the file has them."""
    rows = json.loads((CONTENT / "sealed-products.json").read_text(encoding="utf-8"))["products"]
    longest = max((row for row in rows if row.get("booster")), key=lambda row: len(row["booster"]))
    deck = next(row for row in rows if row["kind"] == "deck" and row.get("usd"))
    box = next(row for row in rows if row["kind"] == "box" and row.get("usd"))
    return [longest, deck, box]


def test_the_committed_catalogue_is_read_whole() -> None:
    """Every row of the committed file is a product the shop can add, on the shelf it names."""
    raw = json.loads((CONTENT / "sealed-products.json").read_text(encoding="utf-8"))["products"]
    catalogue = products.sealed_list(str(CONTENT))
    assert catalogue is not None
    assert len(catalogue.rows) == len(raw) > 4000
    assert {row.shelf for row in catalogue.rows} == set(products.SHELVES)
    for shelf in products.SHELVES:
        assert sum(row.shelf == shelf for row in catalogue.rows) == sum(
            item["kind"] == shelf for item in raw
        )
    # Every booster name fits the column (0062).
    assert max(len(row.booster or "") for row in catalogue.rows) <= 128


def test_the_catalogue_goes_into_the_shop_and_back_out(database, tmp_path) -> None:
    rows = committed_rows()
    assert len(rows[0]["booster"]) > 48
    (tmp_path / "sealed-products.json").write_text(
        json.dumps({"as_of": "2026-12-01", "products": rows}), encoding="utf-8"
    )
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = create_engine(database)
    try:
        with Session(engine) as db, db.begin():
            # A pack v1.0.1 sold, which the way back keeps.
            db.add(
                ShopProduct(
                    set_code="ZNR",
                    booster="draft",
                    set_name="Zendikar Rising",
                    name="Zendikar Rising Draft Booster",
                    released=date(2020, 9, 25),
                    origin="price_list",
                    on_sale=True,
                    data_status="waiting",
                    unresolved=[],
                    unresolved_count=0,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
            db.add(SiteSetting(key=DRAIN, value=True, updated_at=NOW))
        products.ensure_products(engine, str(tmp_path))
        with Session(engine) as db:
            added = {
                (product.name, product.booster, product.shelf, product.origin)
                for product in db.scalars(select(ShopProduct))
            }
        assert {(row["name"], row.get("booster"), row["kind"], "sealed") for row in rows} <= added
        assert len(added) == 4

        # Back to v1.0.2: drain mode is forgotten, and the wide names stay whole.
        command.downgrade(config, V1_0_2)
        with Session(engine) as db:
            assert db.get(SiteSetting, DRAIN) is None
            assert rows[0]["booster"] in set(db.scalars(select(ShopProduct.booster)))
        # Back to v1.0.1: the catalogue's products go, whatever their booster name, and the pack
        # it sold stays.
        command.downgrade(config, V1_0_1)
        with engine.connect() as connection:
            left = connection.exec_driver_sql(
                "SELECT set_code, booster, origin FROM shop_products"
            ).all()
        assert [tuple(row) for row in left] == [("ZNR", "draft", "price_list")]
        command.upgrade(config, "head")
    finally:
        products._applied.clear()
        engine.dispose()
