"""Whether the doors are open (v1.0.2, the owner's request of 2026-12-01).

Until v1.0.2 a first Google sign-in could create an account waiting for SysOp's approval
(`signup_policy` in api/config.py). The site is open now: a first sign-in creates an active
player, and nobody waits for anything.

Because an open door can let in more than the server can carry, SysOp and administrators close
it from Administration, with one switch, and open it again. The switch is a site setting, so it
takes effect at once across every process and survives a restart; the configured policy is what
a site with no setting starts from.

Drain mode (v1.0.3, the owner's request of 2026-12-01) is the second switch, independent of the
first: while it is on nobody signs in at all, not even an account that already exists, except
SysOp and administrators, who must always be able to get back in to turn it off. Every session
already open stays live until it signs out or reaches its normal expiry, so games, tables and
auctions run on; turning drain off opens the server again, and leaves the signups switch however
it was set.
"""

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.identity import roles_of
from api.models import SiteSetting, User

if TYPE_CHECKING:  # pragma: no cover - import cycle at runtime only
    from api.config import Settings

SETTING = "signups.open"
DRAIN = "signins.drain"
DRAIN_WORDS = (
    "Commander Duels is not taking sign-ins just now. Players already signed in keep playing. "
    "Try again later."
)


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


def draining(db: Session) -> bool:
    """Whether drain mode is on. Off unless SysOp or an administrator turned it on; a database
    that is not ready yet answers off, as the signups switch answers its configured policy."""
    try:
        found = db.get(SiteSetting, DRAIN)
    except SQLAlchemyError:
        db.rollback()
        return False
    return found is not None and found.value is True


def drain_exempt(db: Session, user: User | None) -> bool:
    """Who still signs in while the server drains: SysOp and administrators, so whoever can turn
    drain off can always get back in to do it (the owner's choice, 2026-12-01). A first sign-in
    has no account yet, and is never exempt."""
    if user is None:
        return False
    return user.kind == "sysop" or "administrator" in roles_of(db, user)


def set_drain(db: Session, on: bool, actor: object, now: datetime) -> None:
    """Turns drain mode on or off. The caller audits the change and commits."""
    found = db.get(SiteSetting, DRAIN)
    if found is None:
        db.add(SiteSetting(key=DRAIN, value=on, updated_by=actor, updated_at=now))
        return
    found.value = on
    found.updated_by = actor  # type: ignore[assignment]
    found.updated_at = now
