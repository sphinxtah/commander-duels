"""v1.0.6: every deck on Leng's Decks tab can be kept together as a deck (api/pack_decks.py).

- booster_collations.decks: a fixed product's deck lists, each card with its zone (commander,
  main, side), as the booster data job reads them from MTGJSON. Null for the collations before
  this version: the worker queues a run of the job on its first start after the deploy, for the
  deck products whose collation has none (catalog/boosters.py, ensure_collated).
- shop_products.deck_lists: what the shop shows of each list before a purchase (its format, its
  cards, the format's minimum).
- decks.opening_list: which list of the opening a deck holds, for a product of several.

Expand only, every column nullable: the version before reads the tables as it reads its own. The
downgrade drops the three columns.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0063_pack_deck_lists"
down_revision = "0062_longer_booster_names"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("booster_collations") as batch:
        batch.add_column(sa.Column("decks", JSON, nullable=True))
    with op.batch_alter_table("shop_products") as batch:
        batch.add_column(sa.Column("deck_lists", JSON, nullable=True))
    with op.batch_alter_table("decks") as batch:
        batch.add_column(sa.Column("opening_list", sa.String(128), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("decks") as batch:
        batch.drop_column("opening_list")
    with op.batch_alter_table("shop_products") as batch:
        batch.drop_column("deck_lists")
    with op.batch_alter_table("booster_collations") as batch:
        batch.drop_column("decks")
