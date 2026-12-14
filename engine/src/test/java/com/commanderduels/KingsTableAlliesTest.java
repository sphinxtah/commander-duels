package com.commanderduels;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicBoolean;
import mage.abilities.SpellAbility;
import mage.cards.Card;
import mage.constants.Outcome;
import mage.game.Game;
import mage.game.events.GameEvent;
import mage.game.permanent.Permanent;
import mage.game.stack.StackObject;
import mage.target.Target;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * King's Table (v1.0.8, the owner's report of 2026-12-14): a bot General destroyed one of its King's
 * creatures with a spell, and in another game countered its King's spell. A General only assists its
 * King. Seats 0 to 5 are team A's Left General, King and Right General, then team B's Right
 * General, King and Left General; seat 1, team A's King, is a scripted human, the others bots. The
 * cards are put onto the battlefield and into hands in turn 1's main phase. Needs ./db.
 */
class KingsTableAlliesTest {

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

    /**
     * The King's own spell, cast once in the given turn, and his mana paid from his lands; every other
     * prompt as {@link TwoHeadedGiantAuditTest#passing}.
     */
    private static Tables.Policy kingCasts(String card, int turn) {
        Tables.Policy pass = TwoHeadedGiantAuditTest.passing(false);
        AtomicBoolean cast = new AtomicBoolean();
        return (seat, prompt, view) -> {
            if (seat == 1 && "priority".equals(prompt.kind()) && view.turn() == turn && !cast.get()) {
                var spell = ScriptedPlayer.byAction(prompt.options(), "cast").stream()
                    .filter(option -> option.label() != null && option.label().contains(card)).findFirst();
                if (spell.isPresent()) {
                    cast.set(true);
                    return spell.get().id();
                }
            }
            if ("pay_mana".equals(prompt.kind())) {
                var sources = ScriptedPlayer.byAction(prompt.options(), "tap_source");
                if (!sources.isEmpty()) {
                    return sources.get(0).id();
                }
            }
            return pass.choose(seat, prompt, view);
        };
    }

    /** The seat of whoever controls or owns the object, or -1. */
    private static int holderSeat(Game game, List<UUID> ids, UUID objectId) {
        UUID holder = AllyGuard.holder(game, objectId);
        return holder == null ? -1 : ids.indexOf(holder);
    }

    @Test
    void aBotGeneralNeverCountersItsKingsSpell() throws Exception {
        // Pyroclasm would kill each General's Bears: by its own reckoning a General is better off
        // countering it, which is what XMage's AI did. Both Generals of team A hold Counterspell.
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9301L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 6, 2, 900, 0,
            1, null, rules);
        Map<String, Integer> counters = new ConcurrentHashMap<>();
        AtomicBoolean pyroclasm = new AtomicBoolean();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Mountain", "Mountain")
            .hand(1, "Pyroclasm")
            .battlefield(0, "Island", "Island", "Grizzly Bears")
            .hand(0, "Counterspell")
            .battlefield(2, "Island", "Island", "Grizzly Bears")
            .hand(2, "Counterspell")
            .probe((game, ids, seat, view) -> {
                for (StackObject object : game.getStack()) {
                    if (object.getName().equals("Pyroclasm")) {
                        pyroclasm.set(true);
                    }
                    if (object.getName().equals("Counterspell") && object.getStackAbility() != null) {
                        for (UUID target : object.getStackAbility().getAllSelectedTargets().stream()
                                .flatMap(t -> t.getTargets().stream()).toList()) {
                            counters.put(ids.indexOf(object.getControllerId()) + "->" + holderSeat(game, ids, target),
                                1);
                        }
                    }
                }
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, kingCasts("Pyroclasm", 1), 6, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Counterspells " + counters + "; counts " + new java.util.TreeMap<>(scenario.count));

        assertTrue(pyroclasm.get(), "the King cast Pyroclasm");
        assertFalse(counters.containsKey("0->1"), "seat 0 countered its King's spell: " + counters);
        assertFalse(counters.containsKey("2->1"), "seat 2 countered its King's spell: " + counters);
        // Turn 2's board was counted (the Generals' Islands are on it), and their Bears are gone.
        assertEquals(2, scenario.count.get("2:Island:0"), "turn 2 was counted: " + scenario.count);
        assertEquals(null, scenario.count.get("2:Grizzly Bears:0"), "the Pyroclasm resolved");
        assertEquals(null, scenario.count.get("2:Grizzly Bears:2"), "the Pyroclasm resolved");
    }

    @Test
    void aBotGeneralNeverDestroysItsKingsCreature() throws Exception {
        // Seat 2 starts, holding only Doom Blade with two Swamps. In its range (seats 1 and 3) the one
        // creature is its King's Bears. An amateur's habit casts what comes to hand, and XMage then
        // picks the only target there is by itself: the King's Bears died.
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9302L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 1, 2, 900, 0,
            2, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        Map<Integer, FairBot> bots = new ConcurrentHashMap<>();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Grizzly Bears")
            .battlefield(2, "Swamp", "Swamp")
            .hand(2, "Doom Blade")
            .bots((seat, name, range, skill, seed) -> {
                // Every main-phase priority plays what comes to hand (the naive habit at 100).
                FairBot bot = seat == 2
                    ? new FairBot(name, range, skill, FairBot.seedFor(seed, seat), FairBot.Budget.forSkill(skill),
                        new FairBot.Profile(skill, 0, 0, 100, 0, 0, 0))
                    : new FairBot(name, range, skill, FairBot.seedFor(seed, seat));
                bots.put(seat, bot);
                return bot;
            })
            .setup((game, ids, seat, view) -> {
                var general = game.getPlayer(ids.get(2));
                general.getHand().removeIf(id -> !game.getCard(id).getName().equals("Doom Blade"));
            })
            .probe((game, ids, seat, view) -> {
                boolean bears = game.getBattlefield().getAllActivePermanents(ids.get(1)).stream()
                    .anyMatch(permanent -> permanent.getName().equals("Grizzly Bears"));
                if (bears) {
                    seen.put("bears", true);
                } else if (seen.containsKey("bears")) {
                    seen.put("bears lost", view.turn() + ":" + view.step());
                }
                for (StackObject object : game.getStack()) {
                    if (object.getName().equals("Doom Blade") && object.getStackAbility() != null) {
                        for (UUID target : object.getStackAbility().getTargets().stream()
                                .flatMap(t -> t.getTargets().stream()).toList()) {
                            seen.put("blade " + ids.indexOf(object.getControllerId()) + "->"
                                + holderSeat(game, ids, target), true);
                        }
                    }
                }
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 6, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Seen " + seen + "; naive plays " + bots.get(2).stats().naivePlays());

        assertTrue(seen.containsKey("bears"), "the King's Bears were on the battlefield: " + seen);
        assertFalse(seen.containsKey("blade 2->1"), "seat 2 aimed Doom Blade at its King's Bears: " + seen);
        assertFalse(seen.containsKey("bears lost"), "the King's Bears died: " + seen);
    }

    @Test
    void theGuardsReadWhoseObjectIsAimedAt() throws Exception {
        // Seat 2, a bot General, holds Doom Blade and Giant Growth beside its Serra Angel; its King
        // (seat 1, human) has Grizzly Bears and a Doom Blade of his own. Seat 3 has no creature.
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9303L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 6, 1, 900, 0,
            1, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Grizzly Bears")
            .hand(1, "Doom Blade")
            .battlefield(2, "Serra Angel")
            .hand(2, "Doom Blade", "Giant Growth")
            .probe((game, ids, seat, view) -> {
                if (seen.containsKey("done")) {
                    return;
                }
                UUID king = ids.get(1);
                UUID general = ids.get(2);
                Permanent bears = permanent(game, king, "Grizzly Bears");
                Permanent angel = permanent(game, general, "Serra Angel");
                Card blade = inHand(game, general, "Doom Blade");
                Card growth = inHand(game, general, "Giant Growth");
                Card kingsBlade = inHand(game, king, "Doom Blade");
                if (bears == null || angel == null || blade == null || growth == null || kingsBlade == null) {
                    return;
                }
                seen.put("done", true);
                // The General's own choice for its Doom Blade: XMage took the least valuable of its
                // side's creatures, the King's Bears; now its own Angel.
                FairBot bot = (FairBot) game.getPlayer(general);
                SpellAbility spell = blade.getSpellAbility().copy();
                Target target = spell.getTargets().get(0).copy();
                target.clearChosen();
                bot.chooseTarget(Outcome.DestroyPermanent, target, spell, game);
                seen.put("choice", target.getTargets().contains(angel.getId()) ? "angel"
                    : target.getTargets().contains(bears.getId()) ? "bears" : "none " + target.getTargets());
                seen.put("spared", bot.stats().spared());
                seen.put("blade at bears", AllyGuard.hindersAlly(aimed(blade, bears, game), game));
                seen.put("blade at angel", AllyGuard.hindersAlly(aimed(blade, angel, game), game));
                seen.put("growth at bears", AllyGuard.hindersAlly(aimed(growth, bears, game), game));
                seen.put("refused for the bot", refused(game, aimed(blade, bears, game)));
                seen.put("refused for the bot, at its own", refused(game, aimed(blade, angel, game)));
                seen.put("refused for the human", refused(game, aimed(kingsBlade, angel, game)));
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 4, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Seen " + new java.util.TreeMap<>(seen));

        assertEquals("angel", seen.get("choice"), seen.toString());
        assertEquals(1L, seen.get("spared"), seen.toString());
        assertEquals(true, seen.get("blade at bears"), seen.toString());
        assertEquals(false, seen.get("blade at angel"), "its own creature is not an ally's: " + seen);
        assertEquals(false, seen.get("growth at bears"), "a good effect helps: " + seen);
        assertEquals(true, seen.get("refused for the bot"), seen.toString());
        assertEquals(false, seen.get("refused for the bot, at its own"), seen.toString());
        assertEquals(false, seen.get("refused for the human"), "humans decide for themselves: " + seen);
    }

    private static Permanent permanent(Game game, UUID playerId, String name) {
        return game.getBattlefield().getAllActivePermanents(playerId).stream()
            .filter(permanent -> permanent.getName().equals(name)).findFirst().orElse(null);
    }

    private static Card inHand(Game game, UUID playerId, String name) {
        return game.getPlayer(playerId).getHand().getCards(game).stream()
            .filter(card -> card.getName().equals(name)).findFirst().orElse(null);
    }

    /** The card's spell, its first target chosen as the given permanent. */
    private static SpellAbility aimed(Card card, Permanent permanent, Game game) {
        SpellAbility spell = card.getSpellAbility().copy();
        spell.getTargets().get(0).clearChosen();
        spell.getTargets().get(0).add(permanent.getId(), game);
        return spell;
    }

    /** Whether the game refuses the spell's targets, as XMage asks after they are chosen. */
    private static boolean refused(Game game, SpellAbility spell) {
        return game.replaceEvent(new GameEvent(GameEvent.EventType.TARGETS_VALID, spell.getSourceId(), spell,
            spell.getControllerId()), spell);
    }
}
