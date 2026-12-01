"""Pace at a table (v1.0.0, the specification's section 27; docs/engine/large-boards.md).

A table's players agree on a pace, a word of its Rule Zero profile; a pace policy says what the
word means in numbers (api/table_profiles.py). Since v1.0.0 the game holds a table to it, in the
one way the owner chose (decisions 45 and 46 of the plan, 2026-11-30): **it names and it
nudges, and nothing else.**

- The table always shows who it is waiting for: every player with a decision open. That needs
  no policy, and is the pending-choice indicator of every table's game.
- Past the policy's first time (Steady 60 seconds, Brisk 30, Relaxed never) the table says how
  long it has waited for that player.
- Past its second (twice the first) each other player may nudge them, once for that wait. A
  nudge is a notice on the player's own screen. It passes nothing, concedes nothing and moves
  nothing: no pace policy ever does.
- A player who needs more time says so in their account's settings ("I need more time"): both
  times are doubled for them, and their plate says so to the table, so nobody nudges them early.

How long the table has waited for a player counts from the later of the moment their decision
opened and the last thing they did. A player taking a long turn one answer at a time is not
waited for; one who has stopped is. The clock is the hub's own (api/games.py), kept in memory:
after a restart every wait starts again, which only ever gives a player more time.

This module is the part the hub does not need a running game for: reading what a game's table
agreed to and which of its players asked for more time.
"""

from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from api import watching
from api.models import GameSeat, User
from api.table_profiles import PACE_POLICIES, PacePolicy

# The account preference behind "I need more time" (api/schemas.py, Preferences).
MORE_TIME = "more_time"


def policy_of(pace: str | None) -> PacePolicy | None:
    return PACE_POLICIES.get(pace) if pace else None


def wants_more_time(user: User) -> bool:
    return bool((user.preferences or {}).get(MORE_TIME))


def of_game(database: Engine, game_id: UUID) -> tuple[str | None, set[int]]:
    """The pace the game's table agreed to (None where it named none, or the game has no table:
    a queue's), and the seats whose players asked for more time."""
    with Session(database) as db:
        table = watching.table_of(db, game_id)
        seats = db.execute(
            select(GameSeat.seat, User)
            .join(User, User.id == GameSeat.user_id)
            .where(GameSeat.game_id == game_id)
        ).all()
        return (
            table.pace if table is not None else None,
            {seat for seat, user in seats if wants_more_time(user)},
        )
