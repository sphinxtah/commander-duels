"""v1.0.3: a booster name as long as MTGJSON's (api/products.py, docs/shop.md).

- shop_products.booster widens from 48 characters to 128. v1.0.2's migration meant to widen it
  (its notes say so) and only made it nullable, and the sealed catalogue holds booster names of
  up to 80 characters: a Secret Lair drop's bonus pack, such as
  "bonus-secret-lair-x-dungeons-and-dragons-death-is-in-the-eyes-of-the-beholder-ii". Adding the
  catalogue to the shop failed on the first of them, so not one sealed product was added.

Expand only. On PostgreSQL widening a varchar rewrites nothing. The downgrade leaves the column
wide: narrowing it would cut the names of products bought since, and the version before reads a
wider column as it reads its own. It forgets drain mode (signins.drain, a site setting of
v1.0.3's), which the version before does not know, so coming back to this one starts with it off.
"""

import sqlalchemy as sa
from alembic import op

revision = "0062_longer_booster_names"
down_revision = "0061_open_signups_and_bans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("shop_products") as batch:
        batch.alter_column(
            "booster",
            existing_type=sa.String(48),
            type_=sa.String(128),
            existing_nullable=True,
        )


def downgrade() -> None:
    op.execute("DELETE FROM site_settings WHERE key = 'signins.drain'")
