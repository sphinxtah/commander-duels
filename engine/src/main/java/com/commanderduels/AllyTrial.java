package com.commanderduels;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicLong;
import mage.abilities.Ability;
import mage.abilities.SpellAbility;
import mage.abilities.costs.VariableCost;
import mage.cards.Card;
import mage.constants.Zone;
import mage.counters.Counter;
import mage.counters.CounterType;
import mage.game.Game;
import mage.game.permanent.Permanent;
import mage.game.stack.StackObject;
import mage.player.ai.SimulatedPlayer2;
import mage.players.Player;

/**
 * King's Table (v1.0.9, the owner's report of 2026-12-18): a bot General aimed Oko, Thief of Crowns'
 * +1 at its King's Voltaic Key, which lost its ability and became a 3/3 Elk. XMage labels that
 * effect a benefit, so v1.0.8's guard, which read the label, let it through, and to the search an
 * Elk on its own side was worth more than a Food.
 *
 * <p>A label is XMage's hint to its AI, not what the card does. So what a bot aims at a teammate is
 * played out here on a copy of the game, and everything the teammates had before is compared with
 * what they have after. Anything less is a loss, and the aim is refused ({@link AllyGuard}):
 *
 * <ul>
 *   <li>a teammate: less life, a smaller hand or a card gone from it other than onto the battlefield
 *       (v1.1.2: a hand shuffled away and drawn again is not the hand they had), cards gone from the
 *       library other than drawn, more poison or rad counters, out of the game;
 *   <li>a permanent they control: gone, under another's control, phased out, newly tapped, turned
 *       face down or over, renamed, of other types or colour, without an ability it had, weaker (a
 *       creature's power or toughness), more damaged, with fewer counters of a kind or with new ones
 *       that are not plainly good, without something that was attached to it, or under one more
 *       restriction or requirement (can't attack, must block);
 *   <li>a spell or ability of theirs on the stack: gone, or aimed elsewhere;
 *   <li>a card in their graveyard: anywhere but there, their hand or the battlefield under their
 *       control.
 * </ul>
 *
 * <p>The trial applies the spell's or ability's effects with the targets chosen so far; it pays no
 * cost and resolves nothing else. A permanent spell's own arrival (an Aura's attachment) is therefore
 * not seen: those are read by label and wording. A trial of an aim at a teammate that cannot be run
 * counts as a loss.
 *
 * <p>v1.1.2 (the owner's report of 2026-12-19: his bot General's Balance took three of his lands, his
 * commander, another creature and three cards from his hand): the same trial judges what is aimed at
 * no teammate at all ({@link AllyGuard#sweeps}). Every mode a spell was cast with is tried, with the X it was cast
 * for. There a trial that cannot be run settles nothing, and the spell is cast: a bot that could no
 * longer cast a card because its trial fails would be a worse teammate than one that sometimes errs.
 */
final class AllyTrial {
    private AllyTrial() {}

    /** Counters that are plainly good to be given. Any other new counter is a loss. */
    private static final Set<String> GOOD_COUNTERS = Set.of(
        CounterType.P1P1.getName(), CounterType.SHIELD.getName(), CounterType.LOYALTY.getName(),
        CounterType.DEFENSE.getName(), CounterType.CHARGE.getName(), CounterType.FLYING.getName(),
        CounterType.FIRST_STRIKE.getName(), CounterType.DOUBLE_STRIKE.getName(), CounterType.DEATHTOUCH.getName(),
        CounterType.HEXPROOF.getName(), CounterType.INDESTRUCTIBLE.getName(), CounterType.LIFELINK.getName(),
        CounterType.MENACE.getName(), CounterType.REACH.getName(), CounterType.TRAMPLE.getName(),
        CounterType.VIGILANCE.getName());

    /** A trial runs nothing inside itself: what its copy's players choose is read by label and wording. */
    private static final ThreadLocal<Boolean> RUNNING = ThreadLocal.withInitial(() -> Boolean.FALSE);

    private static final AtomicLong TRIALS = new AtomicLong();
    private static final AtomicLong LOSSES = new AtomicLong();
    private static final AtomicLong FAILURES = new AtomicLong();
    private static final AtomicLong NANOS = new AtomicLong();

    static boolean running() {
        return RUNNING.get();
    }

    /** How many trials this process has run, how many found a loss, and how many could not be run. */
    static long trials() {
        return TRIALS.get();
    }

    static long losses() {
        return LOSSES.get();
    }

    static long failures() {
        return FAILURES.get();
    }

    /** The time the trials have taken together, in milliseconds. */
    static long millis() {
        return NANOS.get() / 1_000_000;
    }

    /** What a teammate has, as far as an effect can take it away. */
    private record Seat(int life, int hand, int library, int poison, int rad, boolean out) {
        static Seat of(Player player) {
            return new Seat(player.getLife(), player.getHand().size(), player.getLibrary().size(),
                player.getCountersCount(CounterType.POISON), player.getCountersCount(CounterType.RAD),
                player.hasLost() || player.hasLeft());
        }

        String lossTo(Seat after) {
            if (after.out && !out) {
                return "out of the game";
            }
            if (after.life < life) {
                return "life " + life + " to " + after.life;
            }
            if (after.hand < hand) {
                return "hand " + hand + " to " + after.hand;
            }
            if (library - after.library > Math.max(0, after.hand - hand)) {
                return "library " + library + " to " + after.library;
            }
            if (after.poison > poison || after.rad > rad) {
                return "poison or rad counters";
            }
            return null;
        }
    }

    /** A permanent as its controller has it. */
    private record Thing(UUID controller, String name, boolean phasedIn, boolean tapped, boolean faceDown,
                         boolean transformed, String types, String colour, boolean creature, int power,
                         int toughness, int damage, Map<String, Integer> counters, Set<UUID> attachments,
                         List<String> abilities, int bounds) {
        static Thing of(Permanent permanent, Game game) {
            Map<String, Integer> counters = new HashMap<>();
            for (Counter counter : permanent.getCounters(game).values()) {
                counters.put(counter.getName(), counter.getCount());
            }
            List<String> abilities = new ArrayList<>();
            for (Ability ability : permanent.getAbilities(game)) {
                abilities.add(String.valueOf(ability.getRule()));
            }
            String types = new TreeSet<>(permanent.getSuperType(game).stream().map(Enum::name).toList())
                + " " + new TreeSet<>(permanent.getCardType(game).stream().map(Enum::name).toList())
                + " " + new TreeSet<>(permanent.getSubtype(game).stream().map(Enum::name).toList());
            int bounds = game.getContinuousEffects().getApplicableRestrictionEffects(permanent, game).size()
                + game.getContinuousEffects().getApplicableRequirementEffects(permanent, false, game).size();
            return new Thing(permanent.getControllerId(), permanent.getName(), permanent.isPhasedIn(),
                permanent.isTapped(), permanent.isFaceDown(game), permanent.isTransformed(), types,
                String.valueOf(permanent.getColor(game)), permanent.isCreature(game),
                permanent.getPower().getValue(), permanent.getToughness().getValue(), permanent.getDamage(),
                counters, new HashSet<>(permanent.getAttachments()), abilities, bounds);
        }

        String lossTo(Thing after) {
            if (after == null) {
                return "gone";
            }
            if (!controller.equals(after.controller)) {
                return "under another's control";
            }
            if (phasedIn && !after.phasedIn) {
                return "phased out";
            }
            if (!tapped && after.tapped) {
                return "tapped";
            }
            if (faceDown != after.faceDown || transformed != after.transformed || !name.equals(after.name)) {
                return "turned into something else";
            }
            if (!types.equals(after.types) || !colour.equals(after.colour)) {
                return "types " + types + " to " + after.types;
            }
            List<String> left = new ArrayList<>(after.abilities);
            for (String ability : abilities) {
                if (!left.remove(ability)) {
                    return "without an ability";
                }
            }
            if (creature && (after.power < power || after.toughness < toughness)) {
                return power + "/" + toughness + " to " + after.power + "/" + after.toughness;
            }
            if (after.damage > damage) {
                return "damaged";
            }
            for (Map.Entry<String, Integer> counter : counters.entrySet()) {
                if (after.counters.getOrDefault(counter.getKey(), 0) < counter.getValue()) {
                    return "fewer " + counter.getKey() + " counters";
                }
            }
            for (Map.Entry<String, Integer> counter : after.counters.entrySet()) {
                if (counter.getValue() > counters.getOrDefault(counter.getKey(), 0)
                        && !GOOD_COUNTERS.contains(counter.getKey())) {
                    return "given " + counter.getKey() + " counters";
                }
            }
            if (!after.attachments.containsAll(attachments)) {
                return "without something attached to it";
            }
            if (after.bounds > bounds) {
                return "restricted";
            }
            return null;
        }
    }

    /** A spell or ability on the stack: whose it is and what it is aimed at. */
    private record Cast(UUID controller, Set<UUID> targets) {
        static Cast of(StackObject object) {
            Set<UUID> targets = new HashSet<>();
            if (object.getStackAbility() != null) {
                object.getStackAbility().getAllSelectedTargets().forEach(target -> targets.addAll(target.getTargets()));
            }
            return new Cast(object.getControllerId(), targets);
        }
    }

    /** Everything the allies have, by what it is. */
    private record Sides(Map<UUID, Seat> seats, Map<UUID, Thing> things, Map<UUID, Cast> casts,
                         Map<UUID, UUID> buried, Map<UUID, UUID> held) {
        static Sides of(Game game, Set<UUID> allies) {
            Map<UUID, Seat> seats = new HashMap<>();
            Map<UUID, Thing> things = new HashMap<>();
            Map<UUID, Cast> casts = new HashMap<>();
            Map<UUID, UUID> buried = new HashMap<>();
            Map<UUID, UUID> held = new HashMap<>();
            for (UUID allyId : allies) {
                Player ally = game.getPlayer(allyId);
                if (ally == null) {
                    continue;
                }
                seats.put(allyId, Seat.of(ally));
                for (Permanent permanent : game.getBattlefield().getAllPermanents()) {
                    if (allyId.equals(permanent.getControllerId())) {
                        things.put(permanent.getId(), Thing.of(permanent, game));
                    }
                }
                for (UUID cardId : ally.getGraveyard()) {
                    buried.put(cardId, allyId);
                }
                for (UUID cardId : ally.getHand()) {
                    held.put(cardId, allyId);
                }
            }
            for (StackObject object : game.getStack()) {
                if (allies.contains(object.getControllerId())) {
                    casts.put(object.getId(), Cast.of(object));
                }
            }
            return new Sides(seats, things, casts, buried, held);
        }
    }

    /**
     * What an ally of the ability's controller would lose if its effects were applied now, with the
     * targets chosen so far, in words for a log; null when nothing. Inside another trial: null. A
     * trial that cannot be run is a loss.
     */
    static String loss(Game game, Ability ability, Set<UUID> allies) {
        return loss(game, ability, allies, true);
    }

    /**
     * As {@link #loss(Game, Ability, Set)}; a trial that cannot be run is a loss only when
     * {@code unrunIsLoss}, and otherwise settles nothing (null).
     */
    static String loss(Game game, Ability ability, Set<UUID> allies, boolean unrunIsLoss) {
        if (RUNNING.get()) {
            return null;
        }
        RUNNING.set(Boolean.TRUE);
        TRIALS.incrementAndGet();
        long started = System.nanoTime();
        String loss;
        try {
            loss = tried(game, ability, allies);
        } catch (RuntimeException | StackOverflowError failure) {
            FAILURES.incrementAndGet();
            loss = unrunIsLoss ? "the trial could not be run: " + failure : null;
        } finally {
            RUNNING.set(Boolean.FALSE);
            NANOS.addAndGet(System.nanoTime() - started);
        }
        if (loss != null) {
            LOSSES.incrementAndGet();
        }
        return loss;
    }

    private static String tried(Game game, Ability ability, Set<UUID> allies) {
        Sides before = Sides.of(game, allies);
        Game sim = game.createSimulationForAI();
        for (Player copied : new ArrayList<>(sim.getState().getPlayers().values())) {
            if (copied instanceof SimulatedPlayer2) {
                continue;
            }
            // As XMage's own search does: every seat of the copy answers by itself, a human's too.
            Player original = game.getState().getPlayers().get(copied.getId()).copy();
            SimulatedPlayer2 player = new SimulatedPlayer2(copied, copied.getId().equals(ability.getControllerId()));
            player.restore(original);
            sim.getState().getPlayers().put(copied.getId(), player);
        }
        Ability probe = ability.copy();
        announceX(probe);
        if (probe instanceof SpellAbility) {
            // A spell resolves one mode at a time (XMage's Spell does the walking): each mode it was
            // cast with is tried, not only the one that happens to be active.
            for (UUID modeId : new ArrayList<>(probe.getModes().getSelectedModes())) {
                probe.getModes().setActiveMode(modeId);
                probe.resolve(sim);
            }
        } else {
            probe.resolve(sim);
        }
        // The events of the resolution are handled and every continuous effect applied again. No
        // state-based action is needed: what would die of it shows as weaker or damaged already.
        sim.processAction();

        for (Map.Entry<UUID, Seat> seat : before.seats.entrySet()) {
            Player ally = sim.getPlayer(seat.getKey());
            String loss = ally == null ? "out of the game" : seat.getValue().lossTo(Seat.of(ally));
            if (loss != null) {
                return "a teammate: " + loss;
            }
        }
        for (Map.Entry<UUID, Thing> thing : before.things.entrySet()) {
            Permanent permanent = sim.getPermanent(thing.getKey());
            String loss = thing.getValue().lossTo(permanent == null ? null : Thing.of(permanent, sim));
            if (loss != null) {
                return thing.getValue().name + ": " + loss;
            }
        }
        for (Map.Entry<UUID, Cast> cast : before.casts.entrySet()) {
            StackObject object = sim.getStack().getStackObject(cast.getKey());
            if (object == null || !cast.getValue().equals(Cast.of(object))) {
                return "a teammate's spell or ability: " + (object == null ? "gone" : "aimed elsewhere");
            }
        }
        for (Map.Entry<UUID, UUID> card : before.held.entrySet()) {
            Zone zone = sim.getState().getZone(card.getKey());
            Player ally = sim.getPlayer(card.getValue());
            if (zone == Zone.HAND && ally != null && ally.getHand().contains(card.getKey())) {
                continue;
            }
            Permanent permanent = zone == Zone.BATTLEFIELD ? sim.getPermanent(card.getKey()) : null;
            if (permanent == null || !card.getValue().equals(permanent.getControllerId())) {
                // Not named: a hand is its player's own knowledge.
                return "a teammate: a card out of their hand";
            }
        }
        for (Map.Entry<UUID, UUID> card : before.buried.entrySet()) {
            Zone zone = sim.getState().getZone(card.getKey());
            if (zone == Zone.GRAVEYARD || zone == Zone.HAND) {
                continue;
            }
            Permanent permanent = zone == Zone.BATTLEFIELD ? sim.getPermanent(card.getKey()) : null;
            if (permanent == null || !card.getValue().equals(permanent.getControllerId())) {
                Card buried = game.getCard(card.getKey());
                return (buried == null ? "a card" : buried.getName()) + ": out of a teammate's graveyard";
            }
        }
        return null;
    }

    /**
     * The X a search's option was listed for, said as XMage says it when the spell is cast: an
     * effect reads X from the ability's cost tags, which an option that has only its mana cost set
     * does not carry yet (Earthquake for 5 would be tried as Earthquake for nothing).
     */
    private static void announceX(Ability probe) {
        Map<String, Object> tags = probe.getCostsTagMap();
        if (tags != null && tags.containsKey("X")) {
            return;
        }
        List<VariableCost> variable = probe.getManaCostsToPay().getVariableCosts();
        if (!variable.isEmpty() && variable.get(0).getAmount() > 0) {
            probe.setCostsTag("X", variable.get(0).getAmount());
        }
    }
}
