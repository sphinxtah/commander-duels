"""v1.0.2: the doors open, and a ban closes them on one account (api/signups.py, api/admin.py,
docs/identity.md), by the owner's request of 2026-12-01.

- users.status gains 'banned'. SysOp and administrators ban an account for a time or for good;
  a time-ban lifts itself once it passes.
- users.banned_until, users.ban_reason: when the ban ends, and why it was given.
- Every account still waiting for approval becomes active, and every account that was denied
  becomes active too: approval is gone, so neither status means anything any more, and nobody
  is left shut out by a queue that no longer exists. An account the owner does not want back
  is banned, which is the new way to say so.

Expand only, and it goes back: the columns are dropped and a banned account becomes disabled,
which is what the version before understands.
"""

import sqlalchemy as sa
from alembic import op

revision = "0061_open_signups_and_bans"
down_revision = "0060_sealed_products"
branch_labels = None
depends_on = None

STATUSES = "status IN ('active', 'pending', 'denied', 'disabled', 'banned', 'deleted')"
BEFORE = "status IN ('active', 'pending', 'denied', 'disabled', 'deleted')"


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("banned_until", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("ban_reason", sa.Text()))
        batch.drop_constraint("ck_users_status", type_="check")
        batch.create_check_constraint("ck_users_status", STATUSES)
    # The queue is gone: everyone in it is let in, and so is everyone it turned away.
    op.execute(
        "UPDATE users SET status = 'active', privilege_version = privilege_version + 1 "
        "WHERE status IN ('pending', 'denied')"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE users SET status = 'disabled', privilege_version = privilege_version + 1 "
        "WHERE status = 'banned'"
    )
    op.execute("DELETE FROM site_settings WHERE key = 'signups.open'")
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("ck_users_status", type_="check")
        batch.create_check_constraint("ck_users_status", BEFORE)
        batch.drop_column("ban_reason")
        batch.drop_column("banned_until")
