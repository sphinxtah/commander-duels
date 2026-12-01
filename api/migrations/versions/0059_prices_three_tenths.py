"""v1.0.1: every price in Leng's card shop cut to three tenths (api/products.py, docs/shop.md),
by the owner's request of 2026-12-01: "if a pack is currently 1000 tokens, it should now be 300
tokens. That goes for decks, too."

What it does, in this one transaction:

- shop_products.price: each stored price becomes ``ROUND(price x 0.3)``, a half upwards and
  never less than a token. How the price came about (``price_basis``) and the US dollars behind
  it (``price_usd``) stay; the change is the system's (``priced_by`` null).
- shop_price_changes: one row for each price changed, with what it cost before (``old_price``),
  which is the backup.
- site_settings ``shop.tokens_per_usd``: the rate becomes three tenths of what it is, 150 where
  it was 500, so that a product priced from now on costs what its like does. For the price
  list's values (whole cents) a price cut this way is exactly its value at the new rate.

Not in the database, and so changed in the code and the content of the same version: a basic
land pack's own price (api/lands.py: 60 tokens, 15 for one color) and the starter decks'
(content/starter-deck-prices.json). A land pack whose price staff had set is a stored price, and
is cut here with the others.

Nothing else is touched: no balance, no pack held or opened, no ledger entry, no quest, no
finished purchase. Data only: no column, table or constraint changes.

It goes back: every price that is still the one this upgrade gave gets exactly what it cost
before, from the record; a price changed since is left as it was set. The upgrade's rows leave
the record, and the rate is put back (500 where it is 150). When and by whom a price was last
changed is read again from the record's row before, so a price staff had set before v1.0.0
comes back as the system's.
"""

import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

import sqlalchemy as sa
from alembic import op

revision = "0059_prices_three_tenths"
down_revision = "0058_static_prices"
branch_labels = None
depends_on = None

SETTING = "shop.tokens_per_usd"
RATE = 150
REASON = "The cut to three tenths (v1.0.1): 150 tokens a US dollar."

PRODUCTS = sa.table(
    "shop_products",
    sa.column("id", sa.Uuid()),
    sa.column("price", sa.BigInteger()),
    sa.column("price_usd", sa.Float()),
    sa.column("price_basis", sa.String()),
    sa.column("priced_at", sa.DateTime(timezone=True)),
    sa.column("priced_by", sa.Uuid()),
)
CHANGES = sa.table(
    "shop_price_changes",
    sa.column("id", sa.Uuid()),
    sa.column("product_id", sa.Uuid()),
    sa.column("old_price", sa.BigInteger()),
    sa.column("new_price", sa.BigInteger()),
    sa.column("price_usd", sa.Float()),
    sa.column("tokens_per_usd", sa.Integer()),
    sa.column("basis", sa.String()),
    sa.column("reason", sa.Text()),
    sa.column("changed_by", sa.Uuid()),
    sa.column("changed_at", sa.DateTime(timezone=True)),
)
SETTINGS = sa.table(
    "site_settings",
    sa.column("key", sa.String()),
    sa.column("value", sa.JSON()),
    sa.column("updated_at", sa.DateTime(timezone=True)),
)


def three_tenths(tokens: int) -> int:
    cut = (Decimal(tokens) * 3 / 10).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(1, int(cut))


def ten_thirds(tokens: int) -> int:
    back = (Decimal(tokens) * 10 / 3).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(1, int(back))


def rate_now(bind: sa.Connection) -> int | None:
    value = bind.execute(sa.select(SETTINGS.c.value).where(SETTINGS.c.key == SETTING)).scalar()
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)

    before = rate_now(bind)
    rate = three_tenths(before) if before is not None else RATE
    if bind.execute(sa.select(SETTINGS.c.key).where(SETTINGS.c.key == SETTING)).first() is None:
        bind.execute(SETTINGS.insert().values(key=SETTING, value=rate, updated_at=now))
    else:
        bind.execute(
            SETTINGS.update().where(SETTINGS.c.key == SETTING).values(value=rate, updated_at=now)
        )

    rows = bind.execute(
        sa.select(
            PRODUCTS.c.id, PRODUCTS.c.price, PRODUCTS.c.price_usd, PRODUCTS.c.price_basis
        ).where(PRODUCTS.c.price.is_not(None))
    ).all()
    record = []
    for row in rows:
        price = three_tenths(row.price)
        if price == row.price:
            continue  # A price of one token: nothing lower to give it.
        basis = row.price_basis or "manual"
        bind.execute(
            PRODUCTS.update()
            .where(PRODUCTS.c.id == row.id)
            .values(price=price, priced_at=now, priced_by=None)
        )
        record.append(
            {
                "id": uuid.uuid4(),
                "product_id": row.id,
                "old_price": row.price,
                "new_price": price,
                "price_usd": row.price_usd,
                "tokens_per_usd": rate if basis == "rate" else None,
                "basis": basis,
                "reason": REASON,
                "changed_by": None,
                "changed_at": now,
            }
        )
    if record:
        op.bulk_insert(CHANGES, record)


def downgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(UTC)
    mine = bind.execute(
        sa.select(CHANGES.c.product_id, CHANGES.c.old_price, CHANGES.c.new_price).where(
            CHANGES.c.reason == REASON
        )
    ).all()
    bind.execute(CHANGES.delete().where(CHANGES.c.reason == REASON))
    for row in mine:
        earlier = bind.execute(
            sa.select(CHANGES.c.changed_at, CHANGES.c.changed_by)
            .where(CHANGES.c.product_id == row.product_id)
            .order_by(CHANGES.c.changed_at.desc())
            .limit(1)
        ).first()
        values: dict[str, object] = {"price": row.old_price}
        if earlier is not None:
            values.update(priced_at=earlier.changed_at, priced_by=earlier.changed_by)
        bind.execute(
            PRODUCTS.update()
            .where(PRODUCTS.c.id == row.product_id, PRODUCTS.c.price == row.new_price)
            .values(**values)
        )
    rate = rate_now(bind)
    if rate is not None:
        bind.execute(
            SETTINGS.update()
            .where(SETTINGS.c.key == SETTING)
            .values(value=ten_thirds(rate), updated_at=now)
        )
