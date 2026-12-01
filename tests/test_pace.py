"""Pace at a table (v1.0.0, api/pace.py; the owner's decisions 45 and 46): the table says who it
waits for; past its pace's first time it says for how long; past the second the others may nudge
that player, once each; a player who asked for more time gets twice both, and the table is told;
and nothing ever passes, concedes or moves for anyone."""

import time
from contextlib import ExitStack
from typing import Any
from uuid import UUID

import pytest
import test_tables
from fastapi.testclient import TestClient
from test_games import Tab
from test_tables import Account, TableGame, client, commander_table, content, engine, opened, url

from api import pace, table_profiles
from api.games import GameHub, LiveGame

# The table tests' database, engine and client, as fixtures here.
__all__ = ["client", "content", "engine", "url"]

STEADY = {"intent": "upgraded", "pace": "steady"}


class PacedGame(TableGame):
    """A table's game whose seats are asked only when the test says: ``asking`` names the seats
    with a decision open (None: every seat, as a mulligan asks everyone)."""

    asking: set[int] | None = None

    def seat_snapshot(self, seat: int, log_from: int | None) -> dict[str, Any]:
        snapshot = super().seat_snapshot(seat, log_from)
        if (
            self.asking is not None
            and seat not in self.asking
            and snapshot["status"] == "your_prompt"
        ):
            snapshot["status"] = "waiting"
            snapshot["prompt"] = None
        return snapshot


@pytest.fixture(autouse=True)
def paced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(test_tables, "TableGame", PacedGame)


def live(client: TestClient, game_id: str) -> LiveGame:
    hub: GameHub = client.app.state.games  # type: ignore[attr-defined]
    return hub.games[UUID(game_id)]


def ask(fake: PacedGame, *seats: int) -> None:
    """The engine now asks these seats and no other."""
    fake.asking = set(seats)
    fake.revision += 1


def waited(client: TestClient, game_id: str, seat: int, seconds: float) -> None:
    """As if the table had already waited this long for the seat."""
    found = live(client, game_id).seats[seat]
    assert found.asked_since is not None
    found.asked_since = time.monotonic() - seconds


def pace_of(tab: Tab, **match: Any) -> dict[str, Any]:
    """The next pace message in which the seats waited for are these, each as given."""
    for _ in range(200):
        message = tab.until("pace")
        waiting = {entry["seat"]: entry for entry in message["waiting"]}
        if set(waiting) == {int(seat) for seat in match} and all(
            all(waiting[int(seat)].get(key) == value for key, value in wanted.items())
            for seat, wanted in match.items()
        ):
            return message
    raise AssertionError(f"no pace message waiting for {match}")


def test_the_policies_are_held_to_by_naming_and_nudging():
    steady, brisk, relaxed = (
        table_profiles.PACE_POLICIES[word] for word in ("steady", "brisk", "relaxed")
    )
    assert (steady.notice_seconds, steady.nudge_seconds, steady.enforced) == (60, 120, True)
    assert (brisk.notice_seconds, brisk.nudge_seconds, brisk.enforced) == (30, 60, True)
    assert (relaxed.notice_seconds, relaxed.nudge_seconds, relaxed.enforced) == (None, None, False)
    # More time for a player who asks: twice both.
    assert steady.thresholds(extended=True) == (120, 240)
    assert relaxed.thresholds(extended=True) == (None, None)
    assert pace.policy_of(None) is None and pace.policy_of("steady") is steady


def test_the_table_says_who_it_waits_for_and_the_others_nudge(client, engine):
    ada, bob, cara = (Account(client, name, admin=True) for name in ("ada", "bob", "cara"))
    code = commander_table(client, ada, [bob, cara], profile=STEADY)
    game_id = ada.send("POST", f"/api/v1/tables/{code}/start").json()["game_id"]
    fake = engine.games[game_id]
    seen: list[str] = []
    with ExitStack() as stack:
        ada_tab = opened(ada, game_id, seen, stack)
        bob_tab = opened(bob, game_id, seen, stack)
        cara_tab = opened(cara, game_id, seen, stack)
        # As the game starts everyone is asked (their opening hands): the table waits for all
        # three, and says what its pace means.
        first = pace_of(ada_tab, **{"0": {}, "1": {}, "2": {}})
        assert (first["pace"], first["notice_seconds"], first["nudge_seconds"]) == (
            "steady",
            60,
            120,
        )
        assert (first["extended_factor"], first["more_time"]) == (2, [])
        # Then Bob alone has a decision open.
        ask(fake, 1)
        told = pace_of(cara_tab, **{"1": {"nudged_by": []}})
        assert 0 <= told["waiting"][0]["for_ms"] < 5_000
        pace_of(ada_tab, **{"1": {}})
        pace_of(bob_tab, **{"1": {}})

        # Too soon to nudge him, and nobody nudges themselves or a player not waited for.
        def nudge(tab: Tab, seat: int) -> None:
            tab.socket.send_json({"type": "nudge", "seat": seat})

        nudge(ada_tab, 1)
        early = ada_tab.until("error")
        assert (early["code"], early["seat"]) == ("not_nudgeable", 1)
        waited(client, game_id, 1, 121)
        nudge(bob_tab, 1)
        assert bob_tab.until("error")["code"] == "not_nudgeable"
        nudge(ada_tab, 2)
        assert ada_tab.until("error")["code"] == "not_nudgeable"
        nudge(ada_tab, 7)
        assert ada_tab.until("error")["code"] == "not_nudgeable"
        ada_tab.socket.send_json({"type": "nudge", "seat": "1"})
        assert ada_tab.until("error")["code"] == "invalid_message"

        # Past the pace's second time each other player nudges him once: a notice on his
        # screen, and nothing else. The table sees who has nudged.
        nudge(ada_tab, 1)
        assert bob_tab.until("nudged") == {"type": "nudged", "by": 0}
        noted = pace_of(cara_tab, **{"1": {"nudged_by": [0]}})
        assert noted["waiting"][0]["for_ms"] >= 121_000
        nudge(ada_tab, 1)
        assert ada_tab.until("error")["code"] == "already_nudged"
        nudge(cara_tab, 1)
        assert bob_tab.until("nudged")["by"] == 2
        pace_of(ada_tab, **{"1": {"nudged_by": [0, 2]}})
        # A nudge passed nothing, conceded nothing and moved nothing: the game is where it was.
        revision = fake.revision
        assert (fake.out, fake.conceded_by, fake.result) == ([], [], None)

        # Bob does something: the table waits for him from now, and may be nudged again only
        # after as long again.
        bob_tab.command(live(client, game_id).seats[1].snapshot or {})
        bob_tab.until("command_result", status=200)
        again = pace_of(ada_tab, **{"1": {"nudged_by": []}})
        assert again["waiting"][0]["for_ms"] < 5_000
        assert fake.revision == revision + 1
        nudge(ada_tab, 1)
        assert ada_tab.until("error")["code"] == "not_nudgeable"

        # The game moves on to Cara: nobody waits for Bob any more.
        ask(fake, 2)
        pace_of(bob_tab, **{"2": {"nudged_by": []}})
        ask(fake)
        assert pace_of(ada_tab)["waiting"] == []
    # A nudge names its seat, never a card or a hand: nothing leaked.
    assert "Secret of seat 1" not in "\n".join(
        line for line in seen if '"type": "nudged"' in line or '"type": "pace"' in line
    )


def test_a_player_who_asked_for_more_time_has_twice_as_long(client, engine):
    ada, bob = (Account(client, name, admin=True) for name in ("ada", "bob"))
    # Bob's setting, saved to his account before the game.
    saved = bob.send("PATCH", "/api/v1/me", {"preferences": {"more_time": True}})
    assert saved.status_code == 200 and saved.json()["preferences"]["more_time"] is True
    assert ada.get("/api/v1/me").json()["preferences"]["more_time"] is False
    code = commander_table(client, ada, [bob], profile={"intent": "competitive", "pace": "brisk"})
    game_id = ada.send("POST", f"/api/v1/tables/{code}/start").json()["game_id"]
    fake = engine.games[game_id]
    with ExitStack() as stack:
        ada_tab = opened(ada, game_id, [], stack)
        bob_tab = opened(bob, game_id, [], stack)
        ask(fake, 1)
        told = pace_of(ada_tab, **{"1": {}})
        # The table is told: his plate says so, and nobody expects a nudge to work early.
        assert (told["pace"], told["nudge_seconds"], told["more_time"]) == ("brisk", 60, [1])
        # Brisk lets the others nudge after 60 seconds; for him it is 120.
        waited(client, game_id, 1, 90)
        ada_tab.socket.send_json({"type": "nudge", "seat": 1})
        assert ada_tab.until("error")["code"] == "not_nudgeable"
        waited(client, game_id, 1, 121)
        ada_tab.socket.send_json({"type": "nudge", "seat": 1})
        assert bob_tab.until("nudged")["by"] == 0

        # Changed in the middle of a game, the setting holds from then on, either way.
        bob.send("PATCH", "/api/v1/me", {"preferences": {"more_time": False}})
        for _ in range(200):
            if pace_of(ada_tab, **{"1": {}})["more_time"] == []:
                break
        else:
            raise AssertionError("the table never heard that Bob needs no more time")
        ada.send("PATCH", "/api/v1/me", {"preferences": {"more_time": True}})
        for _ in range(200):
            if pace_of(bob_tab, **{"1": {}})["more_time"] == [0]:
                break
        else:
            raise AssertionError("the table never heard that Ada needs more time")


def test_a_relaxed_table_and_one_with_no_pace_name_who_they_wait_for_and_never_nudge(
    client, engine
):
    ada, bob = (Account(client, name, admin=True) for name in ("ada", "bob"))
    for profile in ({"intent": "learning", "pace": "relaxed"}, None):
        extra = {"profile": profile} if profile else {}
        code = commander_table(client, ada, [bob], **extra)
        game_id = ada.send("POST", f"/api/v1/tables/{code}/start").json()["game_id"]
        fake = engine.games[game_id]
        with ExitStack() as stack:
            ada_tab = opened(ada, game_id, [], stack)
            ask(fake, 1)
            told = pace_of(ada_tab, **{"1": {}})
            assert told["pace"] == (profile["pace"] if profile else None)
            assert (told["notice_seconds"], told["nudge_seconds"]) == (None, None)
            waited(client, game_id, 1, 100_000)
            ada_tab.socket.send_json({"type": "nudge", "seat": 1})
            refused = ada_tab.until("error")
            assert (refused["code"], refused["message"]) == (
                "not_nudgeable",
                "This table's pace has no nudges.",
            )
            # Conceded, so that the next table's game can start.
            bob_tab = opened(bob, game_id, [], stack)
            assert test_tables.concede(bob_tab, game_id)["status"] == 200
        test_tables.until_finished(ada, game_id)
