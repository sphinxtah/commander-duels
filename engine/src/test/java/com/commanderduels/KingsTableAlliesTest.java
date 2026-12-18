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
import mage.abilities.Ability;
import mage.abilities.LoyaltyAbility;
import mage.abilities.SpellAbility;
import mage.cards.Card;
import mage.constants.Outcome;
import mage.counters.CounterType;
import mage.game.Game;
import mage.game.events.GameEvent;
import mage.game.permanent.Permanent;
import mage.game.stack.StackObject;
import mage.target.Target;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * King's Table (v1.0.8, the owner's report of 2026-12-14): a bot General destroyed one of its King's
 * creatures with a spell, and in another game countered its King's spell; v1.0.9, his report of
 * 2026-12-18: a bot General's Oko made a 3/3 Elk of its King's Voltaic Key. A General only assists its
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
    void aBotGeneralNeverMakesAnElkOfItsKingsKey() throws Exception {
        // The owner's report of 2026-12-18: a bot General cast Oko, Thief of Crowns and aimed his +1
        // ("loses all abilities and becomes a green Elk creature with base power and toughness 3/3")
        // at its King's Voltaic Key. XMage labels that effect a benefit, and to the search a 3/3 on
        // its own side was worth more than a Food. Seat 2 starts with Oko on the battlefield; the only
        // artifact or creature in its range is its King's Key.
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9304L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 6, 2, 900, 0,
            2, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Voltaic Key")
            .battlefield(2, "Oko, Thief of Crowns", "Forest", "Island")
            .setup((game, ids, seat, view) -> {
                var general = game.getPlayer(ids.get(2));
                general.getHand().clear();
                Permanent oko = permanent(game, ids.get(2), "Oko, Thief of Crowns");
                seen.put("oko loyalty", oko == null ? -1 : oko.getCounters(game).getCount(CounterType.LOYALTY));
            })
            .probe((game, ids, seat, view) -> {
                Permanent key = permanent(game, ids.get(1), "Voltaic Key");
                if (key == null) {
                    seen.put("key gone", view.turn() + ":" + view.step());
                    return;
                }
                seen.put("key", true);
                if (key.isCreature(game) || key.getAbilities(game).isEmpty()) {
                    seen.putIfAbsent("key an elk", view.turn() + ":" + view.step());
                }
                Permanent oko = permanent(game, ids.get(2), "Oko, Thief of Crowns");
                if (oko != null) {
                    seen.put("oko loyalty now", oko.getCounters(game).getCount(CounterType.LOYALTY));
                }
                seen.put("food", game.getBattlefield().getAllActivePermanents(ids.get(2)).stream()
                    .filter(permanent -> permanent.getName().startsWith("Food")).count());
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 6, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Seen " + new java.util.TreeMap<>(seen));

        assertTrue(seen.containsKey("key"), "the King's Voltaic Key was on the battlefield: " + seen);
        assertFalse(seen.containsKey("key an elk"), "seat 2 made an Elk of its King's Voltaic Key: " + seen);
        assertFalse(seen.containsKey("key gone"), "the King's Voltaic Key left the battlefield: " + seen);
        // Oko was used all the same: his +2, a Food.
        assertEquals(6, seen.get("oko loyalty now"), "Oko made a Food instead: " + seen);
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

    @Test
    void theGuardsJudgeAnAimByWhatItDoes() throws Exception {
        // v1.0.9. Seat 2, a bot General, has Oko and a hand of spells XMage calls good; its King (seat
        // 1, human) has Grizzly Bears, a Voltaic Key and an Island; seat 3, the opposing General in its
        // range, a Hill Giant. Each aim is read as the guard reads it, and some by the trial alone.
        List<String> help = List.of("Giant Growth", "Burst of Strength", "Death Ward", "Mending Hands", "Stave Off",
            "Rancor");
        List<String> harm = List.of("Turn to Frog", "Snakeform", "Otherworldly Journey", "Berserk", "Unsummon",
            "Doom Blade", "Pacifism");
        var rules = new KingsTableRules(false, KingsTableRules.ALL_20, false);
        var request = new HumanGameRequest(9305L, GameFormat.KINGS_TABLE_LEGACY, seatsWithHumanKing(), 6, 1, 900, 0,
            1, null, rules);
        Map<String, Object> seen = new ConcurrentHashMap<>();
        List<String> hand = new ArrayList<>(help);
        hand.addAll(harm);
        hand.addAll(List.of("Twiddle", "Natural Spring", "Sign in Blood"));
        var scenario = new TwoHeadedGiantAuditTest.Scenario(request)
            .battlefield(1, "Grizzly Bears", "Voltaic Key", "Island")
            .battlefield(2, "Oko, Thief of Crowns")
            .hand(2, hand.toArray(String[]::new))
            .battlefield(3, "Hill Giant")
            .probe((game, ids, seat, view) -> {
                UUID king = ids.get(1);
                UUID general = ids.get(2);
                Permanent bears = permanent(game, king, "Grizzly Bears");
                Permanent key = permanent(game, king, "Voltaic Key");
                Permanent island = permanent(game, king, "Island");
                Permanent oko = permanent(game, general, "Oko, Thief of Crowns");
                Permanent giant = permanent(game, ids.get(3), "Hill Giant");
                if (bears == null || key == null || island == null || oko == null || giant == null
                        || inHand(game, general, "Sign in Blood") == null || seen.putIfAbsent("done", true) != null) {
                    return;
                }
                var allies = game.getAllies(general);
                String keyBefore = key.getAbilities(game).size() + " " + key.isCreature(game);
                Ability elk = oko.getAbilities(game).stream()
                    .filter(ability -> ability instanceof LoyaltyAbility && ability.getTargets().size() == 1)
                    .findFirst().orElseThrow().copy();
                elk.getTargets().get(0).clearChosen();
                elk.getTargets().get(0).add(key.getId(), game);
                seen.put("Oko at the Key", String.valueOf(AllyGuard.hindrance(elk, game)));
                seen.put("Oko at the Key, tried", String.valueOf(AllyTrial.loss(game, elk, allies)));
                Ability atGiant = elk.copy();
                atGiant.getTargets().get(0).clearChosen();
                atGiant.getTargets().get(0).add(giant.getId(), game);
                seen.put("Oko at the Giant", String.valueOf(AllyGuard.hindrance(atGiant, game)));
                for (String name : help) {
                    SpellAbility spell = aimed(inHand(game, general, name), bears, game);
                    seen.put(name, String.valueOf(AllyGuard.hindrance(spell, game)));
                    if (!name.equals("Rancor")) {
                        seen.put(name + ", tried", String.valueOf(AllyTrial.loss(game, spell, allies)));
                    }
                }
                for (String name : harm) {
                    SpellAbility spell = aimed(inHand(game, general, name), bears, game);
                    seen.put(name, String.valueOf(AllyGuard.hindrance(spell, game)));
                }
                for (String name : List.of("Turn to Frog", "Otherworldly Journey", "Unsummon", "Doom Blade")) {
                    seen.put(name + ", tried",
                        String.valueOf(AllyTrial.loss(game, aimed(inHand(game, general, name), bears, game), allies)));
                }
                seen.put("Twiddle", String.valueOf(AllyGuard.hindrance(
                    aimed(inHand(game, general, "Twiddle"), island, game), game)));
                seen.put("Natural Spring", String.valueOf(AllyGuard.hindrance(
                    aimedAt(inHand(game, general, "Natural Spring"), king, game), game)));
                seen.put("Sign in Blood", String.valueOf(AllyGuard.hindrance(
                    aimedAt(inHand(game, general, "Sign in Blood"), king, game), game)));
                seen.put("Sign in Blood, tried", String.valueOf(AllyTrial.loss(game,
                    aimedAt(inHand(game, general, "Sign in Blood"), king, game), allies)));
                // The trials changed nothing in the game itself.
                seen.put("the Key before", keyBefore);
                seen.put("the Key after", key.getAbilities(game).size() + " " + key.isCreature(game));
                seen.put("the Bears after", bears.getPower().getValue() + "/" + bears.getToughness().getValue()
                    + " " + (permanent(game, king, "Grizzly Bears") != null));
                seen.put("the King after", game.getPlayer(king).getLife());

                // The General's own choice for Oko's +1. XMage aims what it calls good at its own
                // side, the King's objects among them; the bot takes the opponent's Giant.
                FairBot bot = (FairBot) game.getPlayer(general);
                Ability choosing = elk.copy();
                Target target = choosing.getTargets().get(0);
                target.clearChosen();
                long spared = bot.stats().spared();
                bot.chooseTarget(Outcome.Benefit, target, choosing, game);
                seen.put("choice", target.getTargets().contains(giant.getId()) ? "giant"
                    : target.getTargets().contains(key.getId()) ? "key"
                    : target.getTargets().contains(bears.getId()) ? "bears" : "none " + target.getTargets());
                seen.put("spared", bot.stats().spared() - spared);
                seen.put("refused for the bot", refused(game, elk));
                seen.put("refused for the bot, at the Giant", refused(game, atGiant));
            });
        HumanGame game = Tables.start(scenario.gameRequest, scenario);
        Tables.play(game, TwoHeadedGiantAuditTest.passing(false), 4, new Tables.Coverage());
        scenario.settle();
        assertTrue(scenario.failures.isEmpty(), "leaks or wrong views: " + scenario.failures);
        System.out.println("Seen " + new java.util.TreeMap<>(seen));

        assertEquals("wording", seen.get("Oko at the Key"), seen.toString());
        assertTrue(String.valueOf(seen.get("Oko at the Key, tried")).startsWith("Voltaic Key: "), seen.toString());
        assertEquals("null", seen.get("Oko at the Giant"), "an opponent's is no ally's: " + seen);
        for (String name : help) {
            assertEquals("null", seen.get(name), name + " helps: " + seen);
            if (!name.equals("Rancor")) {
                assertEquals("null", seen.get(name + ", tried"), name + " takes nothing: " + seen);
            }
        }
        for (String name : harm) {
            assertTrue(!"null".equals(seen.get(name)) && seen.get(name) != null, name + " hinders: " + seen);
        }
        for (String name : List.of("Turn to Frog", "Otherworldly Journey", "Unsummon", "Doom Blade")) {
            assertTrue(String.valueOf(seen.get(name + ", tried")).startsWith("Grizzly Bears: "),
                name + " leaves the King with less: " + seen);
        }
        assertTrue(seen.get("Twiddle") != null && !"null".equals(seen.get("Twiddle")), "tap or untap: " + seen);
        assertEquals("null", seen.get("Natural Spring"), "life for the King: " + seen);
        assertEquals("label", seen.get("Sign in Blood"), seen.toString());
        assertTrue(String.valueOf(seen.get("Sign in Blood, tried")).startsWith("a teammate: life"), seen.toString());
        assertEquals(seen.get("the Key before"), seen.get("the Key after"), "a trial leaves the game as it was: " + seen);
        assertTrue(String.valueOf(seen.get("the Key after")).endsWith(" false"), "the Key is no creature: " + seen);
        assertEquals("2/2 true", seen.get("the Bears after"), "a trial leaves the game as it was: " + seen);
        assertEquals(20, seen.get("the King after"), "a trial leaves the game as it was: " + seen);
        assertEquals("giant", seen.get("choice"), seen.toString());
        assertEquals(1L, seen.get("spared"), seen.toString());
        assertEquals(true, seen.get("refused for the bot"), seen.toString());
        assertEquals(false, seen.get("refused for the bot, at the Giant"), seen.toString());
    }

    @Test
    void theWordingOfHelpAndOfHarm() {
        for (String text : List.of(
                "target creature gets +3/+3 until end of turn",
                "put a +1/+1 counter on target creature and untap it",
                "regenerate target creature",
                "prevent the next 4 damage that would be dealt to any target this turn",
                "target creature gains protection from the color of your choice until end of turn",
                "target creature gains flying and can't be blocked this turn",
                "target player gains 8 life",
                "target player draws two cards",
                "untap target permanent",
                "Enchant creature Enchanted creature gets +2/+0 and has trample. When {this} is put into a "
                    + "graveyard from the battlefield, return {this} to its owner's hand.",
                "return target creature card from a graveyard to its owner's hand")) {
            assertFalse(AllyGuard.takes(text), text);
        }
        for (String text : List.of(
                "target artifact or creature loses all abilities and becomes a green Elk creature with base power "
                    + "and toughness 3/3",
                "you may tap or untap target artifact, creature, or land",
                "tap target permanent",
                "exile target creature. At the beginning of the next end step, return that card to the battlefield",
                "target creature gains trample and gets +X/+0 until end of turn. At the beginning of the next end "
                    + "step, destroy that creature if it attacked this turn",
                "target creature gets +2/-2 until end of turn",
                "target creature gets -X/-X until end of turn",
                "target player draws two cards and loses 2 life",
                "you may choose new targets for target spell",
                "counter target spell",
                "return target creature to its owner's hand",
                "put target creature on top of its owner's library",
                "exchange control of target artifact or creature you control and target creature",
                "target creature blocks this turn if able",
                "target creature gets +4/+4 until end of turn. Sacrifice it at the beginning of the next end step",
                "Enchanted creature can't attack or block.",
                "put target creature card from a graveyard onto the battlefield under your control",
                "target creature phases out",
                "switch target creature's power and toughness until end of turn",
                "{this} deals 3 damage to any target")) {
            assertTrue(AllyGuard.takes(text), text);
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

    /** The card's spell, its first target chosen as the given permanent. */
    private static SpellAbility aimed(Card card, Permanent permanent, Game game) {
        SpellAbility spell = card.getSpellAbility().copy();
        spell.getTargets().get(0).clearChosen();
        spell.getTargets().get(0).add(permanent.getId(), game);
        return spell;
    }

    /** The card's spell, its first target chosen as the given player. */
    private static SpellAbility aimedAt(Card card, UUID playerId, Game game) {
        SpellAbility spell = card.getSpellAbility().copy();
        spell.getTargets().get(0).clearChosen();
        spell.getTargets().get(0).add(playerId, game);
        return spell;
    }

    /** Whether the game refuses the spell's or ability's targets, as XMage asks after they are chosen. */
    private static boolean refused(Game game, Ability spell) {
        return game.replaceEvent(new GameEvent(GameEvent.EventType.TARGETS_VALID, spell.getSourceId(), spell,
            spell.getControllerId()), spell);
    }
}
