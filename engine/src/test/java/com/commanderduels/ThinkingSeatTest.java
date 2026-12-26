package com.commanderduels;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import mage.constants.RangeOfInfluence;
import mage.game.Game;
import mage.player.ai.SimulationNode2;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * Whose decision the table is told it waits for (v1.1.6, the owner's report of 2026-12-25 with a
 * picture of King's Table: Bot 1's turn, and Bot 6, the seat before it, "showing to be thinking").
 *
 * <p>XMage announces a round of priority before it gives anyone priority, and says nothing as
 * priority passes from one bot to the next. The views named whoever had priority last, the last
 * player to pass in the step before, for as long as the next bot searched. Here every search takes
 * most of a second, and while each runs the test reads what a player at the table was last shown.
 */
class ThinkingSeatTest {
    /** How long every search takes at least, and when in it the table's view is read. */
    private static final long SEARCH_MILLIS = 900;
    private static final long LOOK_MILLIS = 600;

    @BeforeAll
    static void loadCards() {
        assertTrue(CardDatabase.load().printings() > 50_000);
        Tables.actAsClient();
    }

    /** One look at the table while a bot searches. */
    private record Look(int turn, String step, int active, int searching, Integer shown, int shownTurn,
                        String shownStep) {
        boolean right() {
            return shown != null && shown == searching && shownTurn == turn && step.equals(shownStep);
        }
    }

    /** A bot whose every search lasts, and is looked at. */
    static final class Slow extends FairBot {
        private static final long serialVersionUID = 1L;
        private final transient java.util.function.Consumer<Slow> look;
        private transient volatile Thread began;

        Slow(String name, RangeOfInfluence range, int skill, long seed, java.util.function.Consumer<Slow> look) {
            super(name, range, skill, seed);
            this.look = look;
        }

        /** The priority the bot was given, as its game stands. */
        transient volatile Game asked;

        @Override
        public boolean priority(Game game) {
            asked = game;
            return super.priority(game);
        }

        /** Every response is a search, whatever the bot holds. */
        @Override
        boolean nothingToPlay(Game game) {
            return false;
        }

        @Override
        protected Integer addActionsTimed() {
            began = null;
            return super.addActionsTimed();
        }

        @Override
        protected int addActions(SimulationNode2 node, int depth, int alpha, int beta) {
            if (began == null) {
                began = Thread.currentThread();
                try {
                    Thread.sleep(LOOK_MILLIS);
                    look.accept(this);
                    Thread.sleep(SEARCH_MILLIS - LOOK_MILLIS);
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                }
            }
            return super.addActions(node, depth, alpha, beta);
        }
    }

    private static void check(HumanGameRequest request) throws Exception {
        Map<String, SeatView> newest = new ConcurrentHashMap<>();
        List<Look> looks = new CopyOnWriteArrayList<>();
        List<String> opened = new CopyOnWriteArrayList<>();
        Set<String> steps = ConcurrentHashMap.newKeySet();
        Map<UUID, Integer> seatOf = new ConcurrentHashMap<>();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request);
        scenario.probe((game, ids, seat, view) -> {
            for (int index = 0; index < ids.size(); index++) {
                seatOf.putIfAbsent(ids.get(index), index);
            }
            newest.put("table", view);
            // The first view of a step in which players get priority names the turn's player: they
            // are the first to have it.
            if (view.stack().isEmpty() && steps.add(view.turn() + ":" + view.step())
                    && Set.of("precombat_main", "begin_combat", "postcombat_main", "end_turn").contains(view.step())
                    && !view.activeSeat().equals(view.prioritySeat())) {
                opened.add(view.turn() + ":" + view.step() + " of seat " + view.activeSeat() + " opened with seat "
                    + view.prioritySeat());
            }
        });
        scenario.bots((seat, name, range, skill, botSeed) ->
            new Slow(name, range, skill, FairBot.seedFor(botSeed, seat), bot -> {
                Game game = bot.asked;
                SeatView view = newest.get("table");
                if (view != null) {
                    looks.add(new Look(game.getTurnNum(), game.getTurnStepType().name().toLowerCase(java.util.Locale.ROOT),
                        seatOf.get(game.getActivePlayerId()), seatOf.get(bot.getId()), view.prioritySeat(), view.turn(),
                        view.step()));
                }
            }));
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 8, new Tables.Coverage());
        scenario.settle();
        List<Look> wrong = looks.stream().filter(look -> !look.right()).toList();
        System.out.println(request.format() + ": " + looks.size() + " searches looked at, " + wrong.size() + " shown wrong, by "
            + new TreeSet<>(looks.stream().map(Look::searching).toList()) + "; steps opened wrong " + opened.size());
        wrong.stream().limit(8).forEach(look -> System.out.println("  " + look));
        opened.stream().limit(8).forEach(line -> System.out.println("  " + line));
        assertTrue(scenario.failures.isEmpty(), "leaks, wrong views or XMage errors: " + scenario.failures);
        assertTrue(looks.size() >= request.seats().size(), "the bots searched: " + looks);
        assertEquals(List.of(), wrong, "the table was shown another player while a bot searched");
        assertEquals(List.of(), opened, "a step opened with another player than the turn's");
    }

    @Test
    void aFourPlayerTableIsShownTheBotThatSearches() throws Exception {
        List<HumanGameRequest.Seat> seats = new ArrayList<>();
        seats.add(Tables.human("commander-mono-blue-flyers"));
        for (String deck : List.of("commander-mono-green-stompers", "commander-mono-red-raiders",
            "commander-mono-white-soldiers")) {
            seats.add(Tables.bot(deck));
        }
        check(new HumanGameRequest(9161L, GameFormat.COMMANDER, seats, 2, 4, 900, 0, 0));
    }

    /** His table: six seats, a King's turn after the General before them has passed last. */
    @Test
    void aKingsTableIsShownTheBotThatSearches() throws Exception {
        List<String> decks = GameFormat.KINGS_TABLE_LEGACY.decks();
        List<HumanGameRequest.Seat> seats = new ArrayList<>();
        for (int seat = 0; seat < 6; seat++) {
            String deck = decks.get(seat % decks.size());
            seats.add(seat == 1 ? Tables.human(deck) : Tables.bot(deck));
        }
        check(new HumanGameRequest(9162L, GameFormat.KINGS_TABLE_LEGACY, seats, 2, 3, 900, 0, 1, null,
            new KingsTableRules(false, KingsTableRules.ALL_20, false)));
    }
}
