"""Migration 0059, every price in the shop cut to three tenths (v1.0.1, the owner's request of
2026-12-01: "if a pack is currently 1000 tokens, it should now be 300 tokens. That goes for
decks, too"): what the upgrade does to a shop as v1.0.0 left it, and that it goes back.

The starter decks' prices and the basic land packs' own are not in the database: the end of this
file checks them where they are, in the content and the code.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import test_account_data
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from test_account_data import Account as Rows

from api import lands, products

database = test_account_data.database

BEFORE = "0058_static_prices"
T0 = datetime(2026, 11, 30, 12, tzinfo=UTC)
REASON = "The cut to three tenths (v1.0.1): 150 tokens a US dollar."

# Set, booster, origin, what it costs as v1.0.0 left it, the dollars behind that, how it came
# about, whether staff set it: one product of every kind.
SHOP: list[tuple[str, str, str, int | None, float | None, str | None, bool]] = [
    # Priced at v1.0.0's rate: a cut price is the product's value at the new rate, the halves
    # upwards (1,048.5 and 745.5).
    ("TRK", "play", "price_list", 3_495, 6.99, "rate", False),
    ("ZNR", "draft", "price_list", 2_485, 4.97, "rate", False),
    ("LEA", "starter", "price_list", 48_366_760, 96_733.52, "rate", False),
    # Staff's own number, and the 500 tokens of a product nobody priced.
    ("NEW", "play", "mtgjson", 1_250, None, "manual", True),
    ("NEW", "collector", "mtgjson", 500, None, "legacy", False),
    # The smallest prices: nothing costs less than a token, and a token stays one.
    ("ODD", "draft", "mtgjson", 5, None, "manual", True),
    ("ODD", "play", "mtgjson", 1, None, "manual", True),
    # A product with no price has none afterwards; a land pack's own price is the code's.
    ("UNP", "play", "mtgjson", None, None, None, False),
    ("LANDS", "basic-lands", "lands", None, None, None, False),
    ("LANDS", "plains", "lands", 75, None, "manual", True),
]

AFTER: dict[tuple[str, str], int | None] = {
    ("TRK", "play"): 1_049,
    ("ZNR", "draft"): 746,
    ("LEA", "starter"): 14_510_028,
    ("NEW", "play"): 375,
    ("NEW", "collector"): 150,
    ("ODD", "draft"): 2,
    ("ODD", "play"): 1,
    ("UNP", "play"): None,
    ("LANDS", "basic-lands"): None,
    ("LANDS", "plains"): 23,
}


def shop(engine) -> dict[tuple[str, str], tuple]:
    with engine.connect() as connection:
        return {
            (row.set_code, row.booster): tuple(row)[2:]
            for row in connection.execute(
                text(
                    "SELECT set_code, booster, price, price_usd, price_basis, priced_by "
                    "FROM shop_products"
                )
            )
        }


def rate(engine) -> object:
    with engine.connect() as connection:
        return connection.execute(
            text("SELECT value FROM site_settings WHERE key = 'shop.tokens_per_usd'")
        ).scalar()


def record(engine) -> dict[tuple[str, str], list[tuple]]:
    found: dict[tuple[str, str], list[tuple]] = {}
    with engine.connect() as connection:
        for row in connection.execute(
            text(
                "SELECT p.set_code, p.booster, c.old_price, c.new_price, c.price_usd, "
                "c.tokens_per_usd, c.basis, c.changed_by, c.reason FROM shop_price_changes c "
                "JOIN shop_products p ON p.id = c.product_id ORDER BY c.changed_at"
            )
        ):
            found.setdefault((row.set_code, row.booster), []).append(tuple(row)[2:])
    return found


def as_v1_0_0_left_it(engine) -> tuple[UUID, dict[tuple[str, str], UUID]]:
    rows = Rows(engine)
    staff = uuid4()
    rows.add("users", id=staff, handle="staff", display_name="Staff")
    ids: dict[tuple[str, str], UUID] = {}
    for code, booster, origin, price, usd, basis, by_staff in SHOP:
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
            price=price,
            price_usd=usd,
            price_basis=basis,
            priced_at=T0 if price is not None else None,
            priced_by=staff if by_staff else None,
        )
        if price is not None:
            # The row the upgrade to v1.0.0 left in the record, the system's.
            rows.add(
                "shop_price_changes",
                id=uuid4(),
                product_id=ids[code, booster],
                old_price=price,
                new_price=price,
                price_usd=usd,
                tokens_per_usd=500 if basis == "rate" else None,
                basis=basis,
                reason="The upgrade to static prices (v1.0.0): 500 tokens a US dollar.",
                changed_at=T0,
            )
    rows.write(engine)
    return staff, ids


def test_the_cut_to_three_tenths_and_back(database):
    config = Config("alembic.ini")
    command.upgrade(config, BEFORE)
    engine = create_engine(database)
    try:
        staff, ids = as_v1_0_0_left_it(engine)
        by = staff if engine.dialect.name == "postgresql" else staff.hex
        before = shop(engine)
        assert rate(engine) in (500, "500")

        command.upgrade(config, "head")
        after = shop(engine)
        assert {key: value[0] for key, value in after.items()} == AFTER
        # The dollars behind a price and how it came about are as they were.
        assert {key: value[1:3] for key, value in after.items()} == {
            key: value[1:3] for key, value in before.items()
        }
        # The rate is three tenths of what it was, and each price worked out at the old rate is
        # the API's own at the new one: nothing is left to recalculate.
        assert rate(engine) in (150, "150") and products.TOKENS_PER_USD == 150
        for code, booster, _, _, usd, basis, _ in SHOP:
            if basis == "rate":
                assert usd is not None and products.rate_price(usd) == AFTER[code, booster]
        # A price changed is the system's change; the token that stayed is still staff's.
        assert {key: value[3] for key, value in after.items() if value[3] is not None} == {
            ("ODD", "play"): by
        }
        # The record: one new row a price changed, with what it cost before.
        cut = {key: lines[-1] for key, lines in record(engine).items() if len(lines) == 2}
        assert cut == {
            (code, booster): (
                price,
                AFTER[code, booster],
                usd,
                150 if basis == "rate" else None,
                basis,
                None,
                REASON,
            )
            for code, booster, _, price, usd, basis, _ in SHOP
            if price is not None and price != AFTER[code, booster]
        }
        assert len(record(engine)["ODD", "play"]) == 1

        # A price staff set after the upgrade is theirs, whatever comes.
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE shop_products SET price = 999 "
                    "WHERE set_code = 'ODD' AND booster = 'draft'"
                )
            )

        # Back: every price still the upgrade's gets exactly what it cost, the upgrade's rows
        # leave the record, and the rate is v1.0.0's again.
        command.downgrade(config, BEFORE)
        back = shop(engine)
        assert {key: value[:3] for key, value in back.items()} == {
            key: value[:3] for key, value in before.items()
        } | {("ODD", "draft"): (999, None, "manual")}
        assert rate(engine) in (500, "500")
        assert all(len(lines) == 1 and lines[0][6] != REASON for lines in record(engine).values())

        # And forward again, to the same prices; the one staff changed meanwhile is cut as it is.
        command.upgrade(config, "head")
        assert {key: value[0] for key, value in shop(engine).items()} == AFTER | {
            ("ODD", "draft"): 300
        }
        assert rate(engine) in (150, "150")
    finally:
        engine.dispose()


def test_a_rate_staff_had_changed_is_cut_as_the_prices_are(database):
    config = Config("alembic.ini")
    command.upgrade(config, BEFORE)
    engine = create_engine(database)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("UPDATE site_settings SET value = '750' WHERE key = 'shop.tokens_per_usd'")
            )
        command.upgrade(config, "head")
        assert rate(engine) in (225, "225")
        command.downgrade(config, BEFORE)
        assert rate(engine) in (750, "750")
        # With no setting at all, the upgrade writes the rate the code has.
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM site_settings WHERE key = 'shop.tokens_per_usd'"))
        command.upgrade(config, "head")
        assert rate(engine) in (150, "150")
    finally:
        engine.dispose()


def test_the_prices_outside_the_database_are_cut_too():
    """A basic land pack's own price and the starter decks' are the code's and the content's."""
    assert {pack.booster: pack.price for pack in lands.PACKS} == {
        "basic-lands": 60,
        "basic-lands-w": 15,
        "basic-lands-u": 15,
        "basic-lands-b": 15,
        "basic-lands-r": 15,
        "basic-lands-g": 15,
    }
    content = Path(__file__).resolve().parent.parent / "content"
    decks = json.loads((content / "starter-deck-prices.json").read_bytes())["decks"]
    # What each cost in v1.0.0, at 500 tokens a dollar, and what it costs now.
    assert {
        deck["id"]: (products.rate_price(deck["tokens_usd"], 500), deck["tokens"]) for deck in decks
    } == {
        "starter_wu_v1": (363_500, 109_050),
        "starter_ub_v1": (572_790, 171_837),
        "starter_br_v1": (315_795, 94_739),
        "starter_rg_v1": (245_490, 73_647),
        "starter_gw_v1": (226_815, 68_045),
        "starter_wb_v1": (253_350, 76_005),
        "starter_ur_v1": (510_785, 153_236),
        "starter_bg_v1": (279_350, 83_805),
        "starter_rw_v1": (211_510, 63_453),
        "starter_gu_v1": (322_105, 96_632),
    }
    assert products.deck_prices(str(content)) == {deck["id"]: deck["tokens"] for deck in decks}
    assert all(deck["tokens"] == products.rate_price(deck["tokens_usd"]) for deck in decks)
    # Every pack in the price list: its value at 150 tokens a dollar is three tenths of what it
    # cost at 500, to the token.
    listing = products.price_list(str(content))
    assert listing is not None
    for row in listing.rows:
        assert row.usd is not None
        was = products.rate_price(row.usd, 500)
        assert products.rate_price(row.usd) == max(1, (was * 3 + 5) // 10), row
