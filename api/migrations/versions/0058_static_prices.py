"""v1.0.0: static prices in Leng's card shop (api/products.py, docs/shop.md), by the owner's
scope of 2026-11-30.

- shop_products.price, price_usd, price_basis, priced_at, priced_by: each product's own price in
  tokens, the one a purchase pays, kept apart from its market price, with the US dollar value it
  was worked out from, how it came about, when and by whom.
- shop_price_changes: every change of a price, the first of them this upgrade's.
- site_settings ``shop.tokens_per_usd``: the rate a price is worked out at, 500 tokens a dollar.

What it does to the prices, in this one transaction:

- the 23 products the scope names are given the prices it names, the two Star Trek boosters from
  the maker's suggested prices, which the catalog had no market price for;
- every other product with a market price costs that price at 500 tokens a dollar, to the nearest
  token, whatever an administrator had set before;
- a product with no market price keeps what it cost: the price an administrator set, or the 500
  tokens an unpriced product cost (marked ``legacy``, for an administrator to review);
- a basic land pack keeps its own price (200 tokens, or 50 for one color), unless an
  administrator had set another.

Nothing else is touched: no balance, no pack held or opened, no ledger entry, no quest. What each
product cost on the curve until now is the ``old_price`` of its first row in shop_price_changes,
which is the backup the scope asks for.

Expand only, and it goes back: the curve read ``usd`` and ``price_override``, and this leaves
both exactly as they stood, so the version before finds its prices as it left them once the new
columns, the new table and the setting are dropped. Prices set after this upgrade go with them.
"""

import math
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

import sqlalchemy as sa
from alembic import op

revision = "0058_static_prices"
down_revision = "0057_spectators"
branch_labels = None
depends_on = None

RATE = 500
SETTING = "shop.tokens_per_usd"
REASON = "The upgrade to static prices (v1.0.0): 500 tokens a US dollar."

# The scope's 23, by set and booster: the US dollar value and the price it names.
NAMED: dict[tuple[str, str], tuple[float, int]] = {
    ("TRK", "play"): (6.99, 3_495),
    ("TRK", "collector"): (37.99, 18_995),
    ("MSH", "jumpstart"): (8.22, 4_110),
    ("TLE", "jumpstart"): (5.56, 2_780),
    ("J25", "jumpstart"): (5.56, 2_780),
    ("LTR", "jumpstart-v2"): (24.12, 12_060),
    ("LTR", "jumpstart"): (20.20, 10_100),
    ("MOM", "jumpstart"): (12.27, 6_135),
    ("ONE", "jumpstart"): (8.75, 4_375),
    ("J22", "jumpstart"): (9.80, 4_900),
    ("BRO", "jumpstart"): (7.56, 3_780),
    ("DMU", "jumpstart"): (7.01, 3_505),
    ("JMP", "jumpstart"): (6.93, 3_465),
    ("S99", "default"): (73.30, 36_650),
    ("TMP", "starter"): (285.98, 142_990),
    ("5ED", "starter"): (131.79, 65_895),
    ("MIR", "starter"): (267.44, 133_720),
    ("ICE", "starter"): (199.03, 99_515),
    ("4ED", "starter"): (188.52, 94_260),
    ("3ED", "starter"): (934.92, 467_460),
    ("2ED", "starter"): (9_200.00, 4_600_000),
    ("LEB", "starter"): (36_275.05, 18_137_525),
    ("LEA", "starter"): (96_733.52, 48_366_760),
}

BASES = "price_basis IS NULL OR price_basis IN ('rate', 'manual', 'legacy')"

# What a product cost until now, for the record alone: the curve this upgrade retires.
_EXPONENT = math.log(150_000 / 500) / math.log(343.28 / 6.07)
_MARKDOWNS = {"lea": 0.25, "leb": 0.25, "2ed": 0.25, "arn": 0.25}


def _two_figures(value: float) -> int:
    if value < 10:
        return 10
    step = int(10 ** max(0, math.floor(math.log10(value)) - 1))
    return max(10, int(math.floor(value / step + 0.5)) * step)


def _land(booster: str) -> int:
    return 200 if booster == "basic-lands" else 50


def cost_before(
    set_code: str, booster: str, origin: str, usd: float | None, override: int | None
) -> int:
    if override is not None:
        return override
    if origin == "lands":
        return _land(booster)
    if usd is not None and usd > 0:
        price = _two_figures(500 * (usd / 6.07) ** _EXPONENT)
        markdown = _MARKDOWNS.get(set_code.lower())
        return _two_figures(price * markdown) if markdown is not None else price
    return 500


def at_rate(usd: float) -> int:
    tokens = (Decimal(str(usd)) * RATE).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(1, int(tokens))


def upgrade() -> None:
    with op.batch_alter_table("shop_products") as batch:
        batch.add_column(sa.Column("price", sa.BigInteger()))
        batch.add_column(sa.Column("price_usd", sa.Float()))
        batch.add_column(sa.Column("price_basis", sa.String(16)))
        batch.add_column(sa.Column("priced_at", sa.DateTime(timezone=True)))
        batch.add_column(
            sa.Column(
                "priced_by",
                sa.Uuid(),
                sa.ForeignKey("users.id", name="fk_shop_products_priced_by_users"),
            )
        )
        batch.create_check_constraint("ck_shop_products_static_price", "price IS NULL OR price > 0")
        batch.create_check_constraint("ck_shop_products_price_basis", BASES)
    changes = op.create_table(
        "shop_price_changes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("shop_products.id"), nullable=False),
        sa.Column("old_price", sa.BigInteger()),
        sa.Column("new_price", sa.BigInteger()),
        sa.Column("price_usd", sa.Float()),
        sa.Column("tokens_per_usd", sa.Integer()),
        sa.Column("basis", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("changed_by", sa.Uuid(), sa.ForeignKey("users.id")),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shop_price_changes_product_id", "shop_price_changes", ["product_id"])

    bind = op.get_bind()
    now = datetime.now(UTC)
    products = sa.table(
        "shop_products",
        sa.column("id", sa.Uuid()),
        sa.column("set_code", sa.String()),
        sa.column("booster", sa.String()),
        sa.column("origin", sa.String()),
        sa.column("usd", sa.Float()),
        sa.column("price_override", sa.BigInteger()),
        sa.column("changed_by", sa.Uuid()),
        sa.column("changed_at", sa.DateTime(timezone=True)),
        sa.column("price", sa.BigInteger()),
        sa.column("price_usd", sa.Float()),
        sa.column("price_basis", sa.String()),
        sa.column("priced_at", sa.DateTime(timezone=True)),
        sa.column("priced_by", sa.Uuid()),
    )
    rows = bind.execute(
        sa.select(
            products.c.id,
            products.c.set_code,
            products.c.booster,
            products.c.origin,
            products.c.usd,
            products.c.price_override,
            products.c.changed_by,
            products.c.changed_at,
        )
    ).all()
    record = []
    for row in rows:
        before = cost_before(row.set_code, row.booster, row.origin, row.usd, row.price_override)
        named = NAMED.get((row.set_code.upper(), row.booster))
        actor, when = None, now
        if named is not None:
            usd, price, basis = named[0], named[1], "rate"
        elif row.origin == "lands":
            if row.price_override is None:
                continue  # Its own price, which the code keeps.
            usd, price, basis = None, row.price_override, "manual"
            actor, when = row.changed_by, row.changed_at or now
        elif row.usd is not None and row.usd > 0:
            usd, price, basis = row.usd, at_rate(row.usd), "rate"
        elif row.price_override is not None:
            usd, price, basis = None, row.price_override, "manual"
            actor, when = row.changed_by, row.changed_at or now
        else:
            usd, price, basis = None, 500, "legacy"
        bind.execute(
            products.update()
            .where(products.c.id == row.id)
            .values(price=price, price_usd=usd, price_basis=basis, priced_at=when, priced_by=actor)
        )
        record.append(
            {
                "id": uuid.uuid4(),
                "product_id": row.id,
                "old_price": before,
                "new_price": price,
                "price_usd": usd,
                "tokens_per_usd": RATE if basis == "rate" else None,
                "basis": basis,
                "reason": REASON,
                "changed_by": None,
                "changed_at": now,
            }
        )
    if record:
        op.bulk_insert(changes, record)

    settings = sa.table(
        "site_settings",
        sa.column("key", sa.String()),
        sa.column("value", sa.JSON()),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    if bind.execute(sa.select(settings.c.key).where(settings.c.key == SETTING)).first() is None:
        bind.execute(settings.insert().values(key=SETTING, value=RATE, updated_at=now))


def downgrade() -> None:
    op.execute(f"DELETE FROM site_settings WHERE key = '{SETTING}'")
    op.drop_index("ix_shop_price_changes_product_id", table_name="shop_price_changes")
    op.drop_table("shop_price_changes")
    with op.batch_alter_table("shop_products") as batch:
        batch.drop_constraint("ck_shop_products_price_basis", type_="check")
        batch.drop_constraint("ck_shop_products_static_price", type_="check")
        batch.drop_constraint("fk_shop_products_priced_by_users", type_="foreignkey")
        batch.drop_column("priced_by")
        batch.drop_column("priced_at")
        batch.drop_column("price_basis")
        batch.drop_column("price_usd")
        batch.drop_column("price")
