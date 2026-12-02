"""v1.0.2: Leng's shelves hold every sealed product, not only booster packs
(content/sealed-products.json, api/products.py, docs/shop.md).

- shop_products.product_uuid: MTGJSON's sealed product uuid, which names a product across its
  data. The 398 packs Leng has sold since v0.4.0 keep their rows and gain their uuid, so no
  product is listed twice; basic land packs, which are the game's own, keep none.
- shop_products.shelf: the tab of the shop it sits on (pack, deck, box, bundle, special).
  Everything that exists before this upgrade is a pack.
- shop_products.category, .subtype: MTGJSON's own words for what the product is.
- shop_products.contents: what is inside it, normalised (packs, decks, cards, sealed, variable).
- shop_products.card_count: cards in the product, where MTGJSON says.
- shop_products.unplayable_count: how many of a fixed product's cards the engine cannot play
  yet, counted when its collation is built.
- shop_products.booster becomes nullable: a deck, a box, a bundle and a drop are not boosters.

Expand only, and it goes back: the columns are added and the booster name widened, so the
version before finds every row it had, with its prices, exactly as it left them. Products this
version adds stay in the table when the columns are dropped, where the older code reads them as
booster products with no booster name; the downgrade deletes them, since they were never its.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")

revision = "0060_sealed_products"
down_revision = "0059_prices_three_tenths"
branch_labels = None
depends_on = None

ORIGINS = "origin IN ('price_list', 'mtgjson', 'lands', 'sealed')"
SHELVES = "shelf IN ('pack', 'deck', 'box', 'bundle', 'special')"


def upgrade() -> None:
    with op.batch_alter_table("shop_products") as batch:
        batch.add_column(sa.Column("product_uuid", sa.String(36)))
        batch.add_column(sa.Column("shelf", sa.String(16), nullable=False, server_default="pack"))
        batch.add_column(sa.Column("category", sa.String(32)))
        batch.add_column(sa.Column("subtype", sa.String(32)))
        batch.add_column(
            sa.Column("contents", JSON, nullable=False, server_default=sa.text("'{}'"))
        )
        batch.add_column(sa.Column("card_count", sa.Integer()))
        batch.add_column(
            sa.Column("unplayable_count", sa.Integer(), nullable=False, server_default="0")
        )
        batch.alter_column("booster", existing_type=sa.String(48), nullable=True)
        batch.drop_constraint("ck_shop_products_origin", type_="check")
        batch.create_check_constraint("ck_shop_products_origin", ORIGINS)
        batch.create_check_constraint("ck_shop_products_shelf", SHELVES)
        batch.create_unique_constraint("uq_shop_products_product_uuid", ["product_uuid"])


def downgrade() -> None:
    # The products this version added are not the older version's; its booster name cannot be
    # null, and it knows nothing of a deck or a box. Since v1.0.3 they are found by their origin:
    # the catalogue's packs have booster names too (a Secret Lair drop's bonus pack), and left
    # behind they broke the older origin check below. What their openings hold goes with them;
    # a deck a player kept from one stays the player's, without its opening.
    mine = "SELECT id FROM shop_products WHERE origin = 'sealed' OR booster IS NULL"
    opened = (
        f"SELECT id FROM pack_openings WHERE product_id IN ({mine}) "
        f"OR pack_id IN (SELECT id FROM packs WHERE product_id IN ({mine}))"
    )
    op.execute(f"UPDATE decks SET opening_id = NULL WHERE opening_id IN ({opened})")
    op.execute(f"DELETE FROM pack_cards WHERE opening_id IN ({opened})")
    op.execute(f"DELETE FROM pack_openings WHERE id IN ({opened})")
    op.execute(f"DELETE FROM packs WHERE product_id IN ({mine})")
    op.execute(f"DELETE FROM shop_price_changes WHERE product_id IN ({mine})")
    op.execute(f"DELETE FROM booster_collations WHERE product_id IN ({mine})")
    op.execute(f"DELETE FROM shop_products WHERE id IN ({mine})")
    with op.batch_alter_table("shop_products") as batch:
        batch.drop_constraint("uq_shop_products_product_uuid", type_="unique")
        batch.drop_constraint("ck_shop_products_shelf", type_="check")
        batch.drop_constraint("ck_shop_products_origin", type_="check")
        batch.create_check_constraint(
            "ck_shop_products_origin", "origin IN ('price_list', 'mtgjson', 'lands')"
        )
        batch.alter_column("booster", existing_type=sa.String(48), nullable=False)
        batch.drop_column("unplayable_count")
        batch.drop_column("card_count")
        batch.drop_column("contents")
        batch.drop_column("subtype")
        batch.drop_column("category")
        batch.drop_column("shelf")
        batch.drop_column("product_uuid")
