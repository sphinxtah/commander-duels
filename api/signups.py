"""Whether the doors are open (v1.0.2, the owner's request of 2026-12-01).

Until v1.0.2 a first Google sign-in could create an account waiting for SysOp's approval
(`signup_policy` in api/config.py). The site is open now: a first sign-in creates an active
player, and nobody waits for anything.

Because an open door can let in more than the server can carry, SysOp and administrators close
it from Administration, with one switch, and open it again. The switch is a site setting, so it
takes effect at once across every process and survives a restart; the configured policy is what
a site with no setting starts from.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.models import SiteSetting

if TYPE_CHECKING:  # pragma: no cover - import cycle at runtime only
    from api.config import Settings

SETTING = "signups.open"


def signups_open(db: Session, settings: "Settings | None" = None) -> bool:
    """Whether a first sign-in may create an account now: the setting where SysOp or an
    administrator has set one, and otherwise what the deployment configured.

    The sign-in page asks this before anything else, so a database that is not ready yet — a
    first boot, a deploy mid-migration — answers with the configured policy rather than an
    error: the page is drawn, and a sign-in that reaches a closed door is turned away there."""
    try:
        found = db.get(SiteSetting, SETTING)
    except SQLAlchemyError:
        db.rollback()
        found = None
    if found is not None and isinstance(found.value, bool):
        return found.value
    return settings is None or settings.signup_policy == "open"


def set_signups(db: Session, open_now: bool, actor: object, now: datetime) -> None:
    """Opens or closes the doors. The caller audits the change and commits."""
    found = db.get(SiteSetting, SETTING)
    if found is None:
        db.add(SiteSetting(key=SETTING, value=open_now, updated_by=actor, updated_at=now))
        return
    found.value = open_now
    found.updated_by = actor  # type: ignore[assignment]
    found.updated_at = now
