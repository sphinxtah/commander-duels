"""Migration 0058, static prices (v1.0.0, the owner's scope of 2026-11-30): what the upgrade
does to a shop that has products of every kind, and that it goes back.

The scope asks that the change of prices be one transaction with a backup, that it can be
undone, and that nothing a player has is touched. tests/test_account_data.py carries a whole
account (tokens, packs bought and opened, cards, quests) through every migration and back; this
test is about the prices themselves.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import test_account_data
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from test_account_data import Account as Rows

from api import products

database = test_account_data.database

BEFORE = "0057_spectators"
# Its own revision, not the head: v1.0.1's migration 0059 cuts these prices to three tenths
# (tests/test_prices_three_tenths_migration.py).
HERE = "0058_static_prices"
T0 = datetime(2026, 10, 21, 12, tzinfo=UTC)

# Set, booster, origin, market price, the price staff had set: one product of every kind.
SHOP: list[tuple[str, str, str, float | None, int | None]] = [
    # Named by the scope, with a market price and without one (the newest set's boosters).
    ("TMP", "starter", "price_list", 285.98, None),
    ("LEA", "starter", "price_list", 96_733.52, None),
    ("TRK", "play", "mtgjson", None, None),
    ("TRK", "collector", "mtgjson", None, 900),
    # Every other product: its market price at the rate, the curve and its markdown retired,
    # whatever staff had set.
    ("ZNR", "draft", "price_list", 4.97, None),
    ("FRA", "play", "price_list", 6.07, 700),
    ("LEA", "default", "price_list", 24_183.37, None),
    # No market price: what it cost stays, staff's price or the 500 of an unpriced product.
    ("NEW", "play", "mtgjson", None, 1_250),
    ("NEW", "collector", "mtgjson", None, None),
    # Basic land packs keep their own prices, unless staff had set another.
    ("LANDS", "basic-lands", "lands", None, None),
    ("LANDS", "plains", "lands", None, 75),
]

# What each costs after the upgrade: tokens, the dollars behind them, how it came about, and
# what it cost before (the backup: the first row of its price record).
AFTER: dict[tuple[str, str], tuple[int | None, float | None, str | None, int | None]] = {
    ("TMP", "starter"): (142_990, 285.98, "rate", 120_000),
    ("LEA", "starter"): (48_366_760, 96_733.52, "rate", 110_000_000),
    ("TRK", "play"): (3_495, 6.99, "rate", 500),
    ("TRK", "collector"): (18_995, 37.99, "rate", 900),
    ("ZNR", "draft"): (2_485, 4.97, "rate", 380),
    ("FRA", "play"): (3_035, 6.07, "rate", 700),
    ("LEA", "default"): (12_091_685, 24_183.37, "rate", 15_000_000),
    ("NEW", "play"): (1_250, None, "manual", 1_250),
    ("NEW", "collector"): (500, None, "legacy", 500),
    ("LANDS", "basic-lands"): (None, None, None, None),
    ("LANDS", "plains"): (75, None, "manual", 75),
}


def prices(engine) -> dict[tuple[str, str], tuple]:
    with engine.connect() as connection:
        return {
            (row.set_code, row.booster): tuple(row)[2:]
            for row in connection.execute(
                text(
                    "SELECT set_code, booster, price, price_usd, price_basis, priced_by, "
                    "usd, price_override FROM shop_products"
                )
            )
        }


def test_the_upgrade_to_static_prices_and_back(database):
    config = Config("alembic.ini")
    command.upgrade(config, BEFORE)
    engine = create_engine(database)
    try:
        rows = Rows(engine)
        staff = uuid4()
        rows.add("users", id=staff, handle="staff", display_name="Staff")
        ids: dict[tuple[str, str], UUID] = {}
        for code, booster, origin, usd, override in SHOP:
            ids[code, booster] = uuid4()
            rows.add(
                "shop_products",
                id=ids[code, booster],
                set_code=code,
                set_name=code,
                booster=booster,
                name=f"{code} {booster}",
                origin=origin,
                on_sale=True,
                data_status="ready",
                usd=usd,
                price_override=override,
                price_reason="Set by hand" if override else None,
                changed_by=staff if override else None,
                changed_at=T0 if override else None,
            )
        rows.write(engine)
        was = {(code, booster): (usd, override) for code, booster, _, usd, override in SHOP}

        command.upgrade(config, HERE)
        after = prices(engine)
        assert {key: value[:3] for key, value in after.items()} == {
            key: value[:3] for key, value in AFTER.items()
        }
        # Every price worked out is the scope's formula, and the API's own at the scope's rate.
        for key, (tokens, usd, basis, _) in AFTER.items():
            if basis == "rate":
                assert usd is not None and products.rate_price(usd, 500) == tokens, key
        # A price staff had set keeps who set it; the upgrade's own are the system's.
        by = staff if engine.dialect.name == "postgresql" else staff.hex
        assert {key: value[3] for key, value in after.items() if value[3] is not None} == {
            ("NEW", "play"): by,
            ("LANDS", "plains"): by,
        }
        # The market price and the retired staff price stand exactly as they stood.
        assert {key: value[4:] for key, value in after.items()} == was
        with engine.connect() as connection:
            record = {
                (row.set_code, row.booster): tuple(row)[2:]
                for row in connection.execute(
                    text(
                        "SELECT p.set_code, p.booster, c.old_price, c.new_price, c.price_usd, "
                        "c.tokens_per_usd, c.basis, c.reason FROM shop_price_changes c "
                        "JOIN shop_products p ON p.id = c.product_id"
                    )
                )
            }
            rate = connection.execute(
                text("SELECT value FROM site_settings WHERE key = 'shop.tokens_per_usd'")
            ).scalar()
        # One row a product priced, with what it cost before; none for the untouched land pack.
        reason = "The upgrade to static prices (v1.0.0): 500 tokens a US dollar."
        assert record == {
            key: (
                old,
                tokens,
                usd,
                500 if basis == "rate" else None,
                basis,
                reason,
            )
            for key, (tokens, usd, basis, old) in AFTER.items()
            if tokens is not None
        }
        assert rate in (500, "500")

        # Back: the columns, the record and the setting go, and the version before finds the
        # values its prices came from as it left them.
        command.downgrade(config, BEFORE)
        columns = {column["name"] for column in inspect(engine).get_columns("shop_products")}
        assert not columns & {"price", "price_usd", "price_basis", "priced_at", "priced_by"}
        assert "shop_price_changes" not in inspect(engine).get_table_names()
        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM site_settings WHERE key = 'shop.tokens_per_usd'")
                ).scalar()
                == 0
            )
            assert {
                (row.set_code, row.booster): (row.usd, row.price_override)
                for row in connection.execute(
                    text("SELECT set_code, booster, usd, price_override FROM shop_products")
                )
            } == was

        # And forward again, to the same prices.
        command.upgrade(config, HERE)
        assert {key: value[:3] for key, value in prices(engine).items()} == {
            key: value[:3] for key, value in AFTER.items()
        }
    finally:
        engine.dispose()


def test_a_rate_already_set_is_kept_by_the_upgrade(database):
    """The setting is added only where there is none: an upgrade run again, after a downgrade
    that could not finish, never resets a rate."""
    config = Config("alembic.ini")
    command.upgrade(config, BEFORE)
    engine = create_engine(database)
    try:
        rows = Rows(engine)
        rows.add("site_settings", key="shop.tokens_per_usd", value=750, updated_at=T0)
        rows.write(engine)
        command.upgrade(config, HERE)
        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT value FROM site_settings WHERE key = 'shop.tokens_per_usd'")
            ).scalar() in (750, "750")
    finally:
        engine.dispose()
