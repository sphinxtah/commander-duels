package com.commanderduels;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import mage.abilities.Ability;
import mage.abilities.SpellAbility;
import mage.abilities.TriggeredAbility;
import mage.cards.Card;
import mage.game.Game;
import mage.game.events.GameEvent;
import mage.game.permanent.Permanent;
import mage.game.stack.StackObject;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * King's Table (v1.1.2, the owner's report of 2026-12-19): his bot General cast Balance. Its King lost
 * three Swamps, his commander, Sheoldred and three cards from his hand; "he did more damage to me
 * than he did to the opponents". v1.0.8 and v1.0.9 guarded what a bot aims at a teammate; a spell
 * without targets was only weighed by the search. A General only assists its King: what it casts or
 * activates is now tried on a copy of the game first, whatever it is aimed at, and kept when a
 * teammate would be left with less.
 *
 * <p>Seats 0 to 5 are team A's Left General, King and Right General, then team B's Right General,
 * King and Left General; seat 1, team A's King, is a scripted human who passes, the others bots.
 * Seat 2 reaches its King and seat 3, the opposing General beside it. Needs ./db.
 */
class KingsTableSweepsTest {

    @BeforeAll
    static void loadCards() {
        assertTrue(CardDatabase.load().printings() > 50_000);
        Tables.actAsClient();
    }

    private static List<HumanGameRequest.Seat> seatsWithHumanKing() {
        List<String> decks = GameFormat.KINGS_TABLE_LEGACY.decks();
        List<HumanGameRequest.Seat> seats = new ArrayList<>();
        for (int seat = 0; seat < 6; seat++) {
            String deck = decks.get(seat % decks.size());
            seats.add(seat == 1 ? Tables.human(deck) : Tables.bot(deck));
        }
        return seats;
    }

    private static long count(Game game, UUID playerId, String name) {
        return game.getBattlefield().getAllActivePermanents(playerId).stream()
            .filter(permanent -> permanent.getName().equals(name)).count();
    }

    /**
     * The table of the report, small: the General with two Plains and Balance, its King with three
     * Swamps, two creatures and cards in hand, the opposing General in its range with more of
     * everything. What the probe saw of the King's board, and of Balance on the stack.
     */
    private static Map<String, Object> balanceAtTheTable(long seed, int skill, FairBot.Profile profile)
            throws Exception {
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(seed, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), skill, 2, 900,
            0, 2, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        Map<Integer, FairBot> bots = new ConcurrentHashMap<>();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Swamp", "Swamp", "Swamp", "Grizzly Bears", "Hill Giant")
            .battlefield(2, "Plains", "Plains")
            .hand(2, "Balance")
            .battlefield(3, "Plains", "Plains", "Plains", "Plains", "Serra Angel", "Savannah Lions", "Pillarfield Ox")
            .bots((seat, name, range, level, gameSeed) -> {
                FairBot bot = seat == 2 && profile != null
                    ? new FairBot(name, range, level, FairBot.seedFor(gameSeed, seat), FairBot.Budget.forSkill(level),
                        profile)
                    : new FairBot(name, range, level, FairBot.seedFor(gameSeed, seat));
                bots.put(seat, bot);
                return bot;
            })
            .setup((game, ids, seat, view) -> {
                var general = game.getPlayer(ids.get(2));
                general.getHand().removeIf(id -> !game.getCard(id).getName().equals("Balance"));
                seen.put("king's hand at first", game.getPlayer(ids.get(1)).getHand().size());
            })
            .probe((game, ids, seat, view) -> {
                UUID king = ids.get(1);
                long swamps = count(game, king, "Swamp");
                long creatures = count(game, king, "Grizzly Bears") + count(game, king, "Hill Giant");
                if (swamps == 3 && creatures == 2) {
                    seen.put("king's board", true);
                } else if (seen.containsKey("king's board")) {
                    seen.putIfAbsent("king's board lost", swamps + " Swamps, " + creatures + " creatures at "
                        + view.turn() + ":" + view.step());
                }
                seen.put("king's hand", game.getPlayer(king).getHand().size());
                for (StackObject object : game.getStack()) {
                    if (object.getName().equals("Balance")) {
                        seen.put("Balance cast by", ids.indexOf(object.getControllerId()));
                    }
                }
                seen.put("Balance in hand", game.getPlayer(ids.get(2)).getHand().getCards(game).stream()
                    .anyMatch(card -> card.getName().equals("Balance")));
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 6, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        seen.put("spared", bots.get(2).stats().spared());
        seen.put("naive plays", bots.get(2).stats().naivePlays());
        System.out.println("Seen " + new TreeMap<>(seen));
        return seen;
    }

    @Test
    void aBotGeneralNeverBalancesItsKingsBoardAway() throws Exception {
        // An amateur's habit casts what comes to hand: seat 2 starts, and its hand is Balance.
        Map<String, Object> seen = balanceAtTheTable(9311L, 2, new FairBot.Profile(2, 0, 0, 100, 0, 0, 0));

        assertTrue(seen.containsKey("king's board"), "the King's board was there: " + seen);
        assertFalse(seen.containsKey("Balance cast by"), "seat 2 cast Balance: " + seen);
        assertFalse(seen.containsKey("king's board lost"), "the King lost his board: " + seen);
        assertEquals(seen.get("king's hand at first"), seen.get("king's hand"), "the King kept his hand: " + seen);
        assertEquals(true, seen.get("Balance in hand"), "Balance stayed in the General's hand: " + seen);
    }

    @Test
    void aSearchingBotGeneralKeepsBalanceToo() throws Exception {
        // Skill 6 is XMage's search with no habits. The opposing General would lose two Plains and
        // three creatures, its King a Swamp and two: the search's own reckoning is not asked.
        Map<String, Object> seen = balanceAtTheTable(9312L, 6, null);

        assertTrue(seen.containsKey("king's board"), "the King's board was there: " + seen);
        assertFalse(seen.containsKey("Balance cast by"), "seat 2 cast Balance: " + seen);
        assertFalse(seen.containsKey("king's board lost"), "the King lost his board: " + seen);
    }

    @Test
    void aBotGeneralStillSweepsWhatIsNotItsTeams() throws Exception {
        // The same habit with Wrath of God, and a King with lands only: nothing of a teammate's is
        // lost, so the General casts it and the opposing General's creatures die.
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9313L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 2, 2, 900, 0,
            2, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Swamp", "Swamp", "Swamp")
            .battlefield(2, "Plains", "Plains", "Plains", "Plains")
            .hand(2, "Wrath of God")
            .battlefield(3, "Serra Angel", "Savannah Lions")
            .bots((seat, name, range, level, gameSeed) -> seat == 2
                ? new FairBot(name, range, level, FairBot.seedFor(gameSeed, seat), FairBot.Budget.forSkill(level),
                    new FairBot.Profile(level, 0, 0, 100, 0, 0, 0))
                : new FairBot(name, range, level, FairBot.seedFor(gameSeed, seat)))
            .setup((game, ids, seat, view) -> game.getPlayer(ids.get(2)).getHand()
                .removeIf(id -> !game.getCard(id).getName().equals("Wrath of God")))
            .probe((game, ids, seat, view) -> {
                long creatures = count(game, ids.get(3), "Serra Angel") + count(game, ids.get(3), "Savannah Lions");
                if (creatures == 2) {
                    seen.put("creatures", true);
                } else if (seen.containsKey("creatures")) {
                    seen.putIfAbsent("creatures died", view.turn() + ":" + view.step());
                }
                seen.put("king's swamps", count(game, ids.get(1), "Swamp"));
                for (StackObject object : game.getStack()) {
                    if (object.getName().equals("Wrath of God")) {
                        seen.put("Wrath cast by", ids.indexOf(object.getControllerId()));
                    }
                }
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 6, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Seen " + new TreeMap<>(seen));

        assertEquals(2, seen.get("Wrath cast by"), "seat 2 cast Wrath of God: " + seen);
        assertTrue(seen.containsKey("creatures died"), "the opposing General's creatures died: " + seen);
        assertEquals(3L, seen.get("king's swamps"), "the King's lands are untouched: " + seen);
    }

    @Test
    void theGuardJudgesWhatSweeps() throws Exception {
        // Seat 2, a bot General, with a hand of spells that are aimed at nobody and Nevinyrral's Disk
        // on the battlefield; its King (seat 1, human) has two Swamps, Grizzly Bears, a Sol Ring and
        // his hand, and holds a Wrath of God himself; seat 3, the opposing General, a Hill Giant.
        List<String> kept = List.of("Balance", "Wrath of God", "Armageddon", "Wheel of Fortune", "Plague Wind",
            "Timetwister", "Pyroclasm");
        List<String> cast = List.of("Flashfires", "Glorious Charge", "Howling Mine", "Serra Angel", "Divination");
        List<String> permanents = List.of("Grave Pact", "Winter Orb", "Fleshbag Marauder");
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9314L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 6, 1, 900, 0,
            1, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        List<String> hand = new ArrayList<>(kept);
        hand.addAll(cast);
        hand.addAll(permanents);
        hand.addAll(List.of("Earthquake", "Prosperity"));
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Swamp", "Swamp", "Grizzly Bears", "Sol Ring")
            .hand(1, "Wrath of God")
            .battlefield(2, "Plains", "Plains", "Nevinyrral's Disk")
            .hand(2, hand.toArray(String[]::new))
            .battlefield(3, "Hill Giant")
            .probe((game, ids, seat, view) -> {
                UUID king = ids.get(1);
                UUID general = ids.get(2);
                Permanent disk = permanent(game, general, "Nevinyrral's Disk");
                if (permanent(game, king, "Grizzly Bears") == null || disk == null
                        || inHand(game, general, "Prosperity") == null || inHand(game, king, "Wrath of God") == null
                        || seen.putIfAbsent("done", true) != null) {
                    return;
                }
                String before = sides(game, king);
                for (String name : kept) {
                    seen.put(name, String.valueOf(AllyGuard.sweeps(spell(inHand(game, general, name), general, 0), game)));
                }
                for (String name : cast) {
                    seen.put(name, String.valueOf(AllyGuard.sweeps(spell(inHand(game, general, name), general, 0), game)));
                }
                for (String name : permanents) {
                    seen.put(name, String.valueOf(AllyGuard.sweeps(spell(inHand(game, general, name), general, 0), game)));
                }
                // X is the X it is cast for: Earthquake for nothing takes nothing, for two it does.
                seen.put("Earthquake for 0",
                    String.valueOf(AllyGuard.sweeps(spell(inHand(game, general, "Earthquake"), general, 0), game)));
                seen.put("Earthquake for 2",
                    String.valueOf(AllyGuard.sweeps(spell(inHand(game, general, "Earthquake"), general, 2), game)));
                seen.put("Prosperity for 2",
                    String.valueOf(AllyGuard.sweeps(spell(inHand(game, general, "Prosperity"), general, 2), game)));
                // An activated ability: the Disk's, which is tried; and what a permanent must do is never stopped.
                Ability blast = disk.getAbilities(game).stream()
                    .filter(ability -> ability.isNonManaActivatedAbility()).findFirst().orElseThrow().copy();
                blast.setControllerId(general);
                seen.put("the Disk", String.valueOf(AllyGuard.sweeps(blast, game)));
                Ability pact = inHand(game, general, "Grave Pact").getAbilities(game).stream()
                    .filter(ability -> ability instanceof TriggeredAbility).findFirst().orElseThrow().copy();
                pact.setControllerId(general);
                seen.put("Grave Pact's trigger", String.valueOf(AllyGuard.sweeps(pact, game)));
                // The trials changed nothing in the game itself.
                seen.put("before", before);
                seen.put("after", sides(game, king));

                // The game refuses the bot's cast and counts it; the bot's own activation is stopped;
                // the human King's Wrath of God is his own business, his General's Bears or not.
                FairBot bot = (FairBot) game.getPlayer(general);
                long spared = bot.stats().spared();
                long keptBefore = AllyGuard.kept();
                seen.put("refused for the bot",
                    refusedCast(game, spell(inHand(game, general, "Balance"), general, 0)));
                seen.put("refused for the bot, Flashfires",
                    refusedCast(game, spell(inHand(game, general, "Flashfires"), general, 0)));
                seen.put("refused for the human",
                    refusedCast(game, spell(inHand(game, king, "Wrath of God"), king, 0)));
                seen.put("the Disk activated", bot.activateAbility((mage.abilities.ActivatedAbility) disk
                    .getAbilities(game).stream().filter(ability -> ability.isNonManaActivatedAbility()).findFirst()
                    .orElseThrow(), game));
                seen.put("the Disk stays", permanent(game, general, "Nevinyrral's Disk") != null);
                seen.put("spared", bot.stats().spared() - spared);
                seen.put("kept", AllyGuard.kept() - keptBefore);
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 4, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Seen " + new TreeMap<>(seen));

        for (String name : kept) {
            assertTrue(String.valueOf(seen.get(name)).startsWith("trial: "), name + " is kept: " + seen);
        }
        assertTrue(String.valueOf(seen.get("Wrath of God")).contains("Grizzly Bears"), seen.toString());
        assertTrue(String.valueOf(seen.get("Armageddon")).contains("Swamp"), seen.toString());
        for (String name : cast) {
            assertEquals("null", seen.get(name), name + " takes nothing from the King: " + seen);
        }
        for (String name : permanents) {
            assertEquals("wording", seen.get(name), name + " is read by its wording: " + seen);
        }
        assertEquals("null", seen.get("Earthquake for 0"), seen.toString());
        assertTrue(String.valueOf(seen.get("Earthquake for 2")).startsWith("trial: "), seen.toString());
        assertEquals("null", seen.get("Prosperity for 2"), "cards for everyone: " + seen);
        assertTrue(String.valueOf(seen.get("the Disk")).startsWith("trial: "), seen.toString());
        assertEquals("null", seen.get("Grave Pact's trigger"), "a trigger is never stopped: " + seen);
        assertEquals(seen.get("before"), seen.get("after"), "a trial leaves the game as it was: " + seen);
        assertEquals(true, seen.get("refused for the bot"), seen.toString());
        assertEquals(false, seen.get("refused for the bot, Flashfires"), seen.toString());
        assertEquals(false, seen.get("refused for the human"), "humans decide for themselves: " + seen);
        assertEquals(false, seen.get("the Disk activated"), seen.toString());
        assertEquals(true, seen.get("the Disk stays"), seen.toString());
        assertEquals(2L, seen.get("spared"), "the cast and the activation: " + seen);
        assertEquals(2L, seen.get("kept"), seen.toString());
    }

    @Test
    void theWordingOfAPermanentThatSweeps() {
        for (String text : List.of(
                "Whenever a creature you control dies, each other player sacrifices a creature of their choice.",
                "When {this} enters, each player sacrifices a creature of their choice.",
                "At the beginning of each player's upkeep, that player sacrifices a permanent of their choice for "
                    + "each soot counter on {this}.",
                "As long as {this} is untapped, players can't untap more than one land during their untap steps.",
                "Players skip their untap steps.",
                "nonbasic lands are Mountains.",
                "All creatures lose all abilities and have base power and toughness 1/1.",
                "all creatures get -1/-1.",
                "Creatures with power 3 or greater don't untap during their controllers' untap steps.",
                "Creatures with power greater than the number of cards in your hand can't attack.",
                "Creatures without flying can't attack.",
                "Each player can't cast more than one spell each turn.",
                "Noncreature spells cost {1} more to cast.",
                "Activated abilities of artifacts can't be activated.",
                "When {this} enters, exile all graveyards.",
                "At the beginning of each player's upkeep, {this} deals 2 damage to that player.",
                "Whenever a player taps a land for mana, {this} deals 1 damage to that player.",
                "Whenever a player casts a spell, that player discards a card.",
                "When {this} enters, it deals 2 damage to each creature with flying and each player.",
                "When {this} enters, destroy all creatures you don't control.",
                "When {this} dies, destroy all nonland permanents. They can't be regenerated.",
                "Artifacts and lands enter tapped.",
                "At the beginning of your upkeep, each player sacrifices a creature and each opponent loses 1 "
                    + "life.")) {
            assertTrue(AllyGuard.sweepsByWording(text), text);
        }
        for (String text : List.of(
                "At the beginning of each player's draw step, if {this} is untapped, that player draws an "
                    + "additional card.",
                "Whenever you draw a card, you gain 2 life. Whenever an opponent draws a card, they lose 2 life.",
                "Whenever {this} or another creature you control dies, each opponent sacrifices a creature.",
                "When {this} dies, each opponent loses 5 life. You gain life equal to the life lost this way.",
                "At the beginning of each opponent's upkeep, that player sacrifices a creature of their choice.",
                "When {this} enters, creatures your opponents control get -2/-2 until end of turn.",
                "Other creatures you control get +2/+2. Creatures your opponents control get -2/-2.",
                "creatures you control get +1/+1.",
                "Creatures can't attack you unless their controller pays {2} for each creature they control "
                    + "that's attacking you.",
                "artifacts, creatures, and lands your opponents control enter tapped.",
                "At the beginning of each end step, if an opponent lost 2 or more life this turn, you may put a "
                    + "quest counter on {this}.",
                "Whenever {this} becomes blocked, each creature blocking it gets -1/-1 until end of turn.",
                "At the beginning of each player's upkeep, if that player has no cards in hand, you draw a card "
                    + "and you lose 1 life.",
                "{this} gets +1/+1 for each creature your opponents control.",
                "all creatures have haste.",
                "When {this} enters, each player searches their library for up to two basic land cards, puts them "
                    + "onto the battlefield, then shuffles.",
                "All Slivers have \"{T}: This permanent deals 1 damage to target attacking or blocking creature.\"",
                "Flying <i>(This creature can't be blocked except by creatures with flying or reach.)</i>",
                "Whenever {this} deals damage to an opponent, remove all -1/-1 counters from it.",
                "{T}: Add {C}{C}.",
                "")) {
            assertFalse(AllyGuard.sweepsByWording(text), text);
        }
        // What reaches beyond a target, for a search's copies.
        for (String text : List.of("destroy all creatures", "each player discards their hand, then draws seven cards",
                "creatures you control get +2/+2 until end of turn", "destroy the rest",
                "{this} deals 3 damage to each creature you don't control")) {
            assertTrue(AllyGuard.reaches(text), text);
        }
        for (String text : List.of("draw two cards", "destroy target creature", "counter target spell",
                "search your library for a card, put that card into your hand, then shuffle")) {
            assertFalse(AllyGuard.reaches(text), text);
        }
    }

    private static Permanent permanent(Game game, UUID playerId, String name) {
        return game.getBattlefield().getAllActivePermanents(playerId).stream()
            .filter(permanent -> permanent.getName().equals(name)).findFirst().orElse(null);
    }

    private static Card inHand(Game game, UUID playerId, String name) {
        return game.getPlayer(playerId).getHand().getCards(game).stream()
            .filter(card -> card.getName().equals(name)).findFirst().orElse(null);
    }

    /** The card's spell as the player would cast it, for X when it has one. */
    private static SpellAbility spell(Card card, UUID playerId, int x) {
        SpellAbility spell = card.getSpellAbility().copy();
        spell.setControllerId(playerId);
        if (x > 0) {
            spell.getManaCostsToPay().setX(x, x);
        }
        return spell;
    }

    /** What the player has that a sweep could take: life, hand, graveyard, library and permanents. */
    private static String sides(Game game, UUID playerId) {
        var player = game.getPlayer(playerId);
        return player.getLife() + " life, " + player.getHand().size() + " in hand, " + player.getGraveyard().size()
            + " in the graveyard, " + player.getLibrary().size() + " in the library, "
            + game.getBattlefield().getAllActivePermanents(playerId).stream().map(Permanent::getName).sorted().toList();
    }

    /** Whether the game refuses the casting of the spell, as XMage asks once its choices are made. */
    private static boolean refusedCast(Game game, SpellAbility spell) {
        return game.replaceEvent(GameEvent.getEvent(GameEvent.EventType.CAST_SPELL_LATE, spell.getId(), spell,
            spell.getControllerId()), spell);
    }
}
