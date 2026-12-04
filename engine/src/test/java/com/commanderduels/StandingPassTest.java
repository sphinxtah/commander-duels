package com.commanderduels;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import mage.constants.RangeOfInfluence;
import mage.game.Game;
import mage.players.Player;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * A stack worked down without a search for each thing on it (v1.0.5, the owner's report of
 * 2026-12-03: "The stack took 5 seconds between each effect that cleared the stack when I cast
 * Peer Into the Abyss on my opponent … The engine needs to know that if a bot opponent can't do
 * anything the first time, it gets skipped for the rest of the items").
 *
 * <p>Underworld Dreams puts a trigger on the stack for each card an opponent draws, and after each
 * one resolves every player has priority again. A bot searched each time, for its share of a round
 * of responses: a round of the table's bots a trigger. Here a player with Underworld Dreams casts
 * Windfall in the first turn at a table of three bots: eight cards for each, twenty-four triggers.
 */
class StandingPassTest {
    private static final int TRIGGERS = 24;

    @BeforeAll
    static void loadCards() {
        assertTrue(CardDatabase.load().printings() > 50_000);
        Tables.actAsClient();
    }

    /** A bot that always has something it could play, so that every response of its is a search. */
    static final class Restless extends FairBot {
        private static final long serialVersionUID = 1L;

        Restless(String name, RangeOfInfluence range, int skill, long seed) {
            super(name, range, skill, seed);
        }

        @Override
        boolean nothingToPlay(Game game) {
            return false;
        }
    }

    /**
     * What the table's bots have done so far, added up: searches, responses passed with nothing to
     * play, passes stood by, and a weaker player's slips (a response passed unsearched, by chance).
     */
    private record Tally(long searches, long idle, long stood, long slips) {
        static Tally of(Game game) {
            long searches = 0;
            long idle = 0;
            long stood = 0;
            long slips = 0;
            for (Player player : game.getPlayers().values()) {
                if (player instanceof FairBot bot) {
                    searches += bot.stats().searches();
                    idle += bot.stats().idle();
                    stood += bot.stats().stood();
                    slips += bot.stats().slips();
                }
            }
            return new Tally(searches, idle, stood, slips);
        }

        /** What was done since an earlier tally. */
        Tally since(Tally earlier) {
            return new Tally(searches - earlier.searches, idle - earlier.idle, stood - earlier.stood,
                slips - earlier.slips);
        }
    }

    /** What the bots did from the triggers going on the stack until the stack was empty again. */
    private Tally windfall(long seed, boolean restless) throws Exception {
        List<HumanGameRequest.Seat> seats = new ArrayList<>();
        seats.add(Tables.human("commander-mono-blue-flyers"));
        for (String deck : List.of("commander-mono-green-stompers", "commander-mono-red-raiders",
            "commander-mono-white-soldiers")) {
            seats.add(Tables.bot(deck));
        }
        Map<String, Tally> seen = new ConcurrentHashMap<>();
        // Seat 0 takes the first turn: its cards are on the battlefield in its first main phase.
        var scenario = new TwoHeadedGiantAuditTest.Scenario(
            new HumanGameRequest(seed, GameFormat.COMMANDER, seats, 4, 1, 900, 0, 0))
            .battlefield(0, "Underworld Dreams", "Island", "Island", "Island")
            .hand(0, "Windfall")
            .probe((Game game, List<UUID> seatIds, int seat, SeatView view) -> {
                if (seat != 0) {
                    return;
                }
                if (game.getStack().size() == TRIGGERS) {
                    // Seat 0 has priority first, with every trigger on the stack: no bot has
                    // been asked about them yet.
                    seen.putIfAbsent("before", Tally.of(game));
                } else if (game.getStack().isEmpty() && seen.containsKey("before")) {
                    seen.putIfAbsent("after", Tally.of(game));
                }
            });
        if (restless) {
            scenario.bots((seat, name, range, skill, botSeed) ->
                new Restless(name, range, skill, FairBot.seedFor(botSeed, seat)));
        }
        Tables.Policy pass = TwoHeadedGiantAuditTest.passing(false);
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, (seat, prompt, view) -> {
            if (seat != 0 || view.turn() != 1) {
                return pass.choose(seat, prompt, view);
            }
            if (prompt.kind().equals("pay_mana")) {
                return prompt.options().stream().filter(option -> option.action().equals("tap_source")
                    || option.action().equals("use_pool")).findFirst().orElse(prompt.options().get(0)).id();
            }
            if (prompt.kind().equals("priority") && view.stack().isEmpty() && "precombat_main".equals(view.step())) {
                var cast = prompt.options().stream()
                    .filter(option -> option.action().equals("cast") && "Windfall".equals(option.label())).findFirst();
                if (cast.isPresent()) {
                    return cast.get().id();
                }
            }
            return pass.choose(seat, prompt, view);
        }, 6, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks, wrong views or XMage errors: " + scenario.failures);
        assertTrue(seen.containsKey("before") && seen.containsKey("after"),
            "Windfall resolved with Underworld Dreams out, and the stack emptied: " + seen);
        return seen.get("after").since(seen.get("before"));
    }

    @Test
    void aBotWithNothingToPlayIsNotAskedToSearch() throws Exception {
        // In the first turn no bot has a land: none of them can answer anything.
        Tally done = windfall(9151L, false);
        System.out.println("Three bots with nothing to play, " + TRIGGERS + " triggers: " + done);
        // Each bot had priority once with all the triggers on the stack, and again after each
        // but the last resolved. The first time it found nothing it could play; after that it
        // stood by its pass without looking again. Nothing was searched.
        assertEquals(new Tally(0, 3, 3L * (TRIGGERS - 1), 0), done);
    }

    @Test
    void aBotStandsByThePassItSearchedFor() throws Exception {
        // Bots that always have something they could play: each searches the triggers once,
        // passes, and stands by that pass for every trigger after it. Before v1.0.5 each searched
        // at every priority it did not let slip: some sixty searches, and a round's wait each time.
        Tally done = windfall(9152L, true);
        System.out.println("Three bots that could answer, " + TRIGGERS + " triggers: " + done);
        assertEquals(3, done.searches(), "each bot searched the triggers once");
        assertEquals(0, done.idle());
        // Every other priority of theirs: stood by, but for the few a weaker player let slip
        // before its search.
        assertEquals(3L * TRIGGERS, done.searches() + done.stood() + done.slips(), done.toString());
        assertTrue(done.stood() >= 3L * (TRIGGERS - 3), done.toString());
    }
}
