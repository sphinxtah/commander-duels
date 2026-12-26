package com.commanderduels;

import java.lang.management.ManagementFactory;
import java.lang.management.MemoryPoolMXBean;
import java.lang.management.MemoryType;
import java.lang.management.MemoryUsage;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.Deque;
import java.util.HashSet;
import java.util.LinkedList;
import java.util.List;
import java.util.Random;
import java.util.Set;
import java.util.TreeMap;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.BooleanSupplier;
import java.util.Map;
import mage.MageItem;
import mage.MageObject;
import mage.abilities.Ability;
import mage.abilities.ActivatedAbility;
import mage.abilities.Mode;
import mage.abilities.PlayLandAbility;
import mage.abilities.SpellAbility;
import mage.abilities.costs.Cost;
import mage.abilities.costs.common.SacrificeTargetCost;
import mage.abilities.costs.common.SacrificeXTargetCost;
import mage.abilities.effects.Effect;
import mage.abilities.effects.SearchEffect;
import mage.cards.Card;
import mage.choices.Choice;
import mage.constants.CardType;
import mage.constants.Outcome;
import mage.constants.PhaseStep;
import mage.constants.RangeOfInfluence;
import mage.constants.Zone;
import mage.game.Game;
import mage.game.combat.Combat;
import mage.game.combat.CombatGroup;
import mage.game.permanent.Permanent;
import mage.game.stack.StackAbility;
import mage.game.stack.StackObject;
import mage.player.ai.ComputerPlayerControllableProxy;
import mage.player.ai.PossibleTargetsSelector;
import mage.player.ai.SimulationNode2;
import mage.player.ai.score.GameStateEvaluator2;
import mage.players.Player;
import mage.players.PlayerImpl;
import mage.target.Target;
import mage.target.TargetAmount;
import mage.util.ThreadUtils;
import mage.util.XmageThreadFactory;
import org.apache.log4j.Logger;

/**
 * The bot of Commander Duels: XMage's "Computer - mad" AI, playing with only its seat's information
 * (AI02) and a bounded search for each decision (AI05). Difficulty comes from XMage's search depth
 * and think time for the skill (AI01) and, since v0.7.1, from the habits of a weaker player
 * ({@link Profile}), never from concealed cards.
 *
 * <ul>
 *   <li>XMage's skill changes little that a player feels: its search is four actions deep at every
 *       skill up to 4 and its attacks, blocks, targets and choices are the same heuristics at every
 *       skill, so the owner found level 1 playing like level 6 (v0.6.5, v0.7.1). A low skill now
 *       plays like an amateur: it lets chances pass, casts what comes to hand instead of what the
 *       search prefers, holds attackers back or sends them into bad blocks, and leaves attacks
 *       unblocked when no lethal blow is coming. Each habit's share falls steeply with the skill and
 *       is gone at 6; the shares are in {@link Profile#forSkill}.</li>
 *   <li>Every search starts from a determinized copy ({@link Determinizer}): other players' hands
 *       and libraries are dealt again from their pooled cards, and the bot's own library is
 *       shuffled. The search's own copies derive from that one, so nothing in it sees the real
 *       concealed cards. The random source is seeded from the game's seed and the seat.</li>
 *   <li>XMage continues a planned chain of actions when the game still matches the search's
 *       expectation, comparing a fingerprint that includes every hand's cards. Determinized copies
 *       never match that, so this bot compares a fingerprint with other players' hands as counts and
 *       its own hand in full (what its seat can see) of the real game and of the planned node.</li>
 *   <li>Each search gets {@link Budget#thinkMillis()} on its own thread. When the budget runs out the
 *       search is cancelled, and the bot waits up to {@link #STOP_GRACE_MILLIS} for it to stop
 *       before reading its tree; it then plays the best action found so far, or passes if there is
 *       none. A search that does not stop in time is abandoned and the bot passes, so a decision
 *       never reads a tree that another thread is still writing.</li>
 *   <li>Every bot in the engine shares one pool of search threads, one per processor unless
 *       {@code CD_ENGINE_AI_THREADS} says otherwise (v0.4.1; XMage's own pool has five). The budget
 *       starts when the search does: time spent waiting for a free thread, when many games run at
 *       once, is not thinking time. A search still waiting after {@link #QUEUE_WAIT_MILLIS} never
 *       starts, and the bot passes.</li>
 *   <li>XMage's choice of a creature type walks the bot's library from the top, following its
 *       concealed order; this bot walks it in name order.</li>
 *   <li>Since v0.8.6 a game may make its bots passive ({@link #followPassive}), for SysOp's tests of
 *       campaign and card mechanics: the bot keeps its opening hand, passes every priority, attacks
 *       and blocks with nothing and says no to every optional choice. What the rules still make it
 *       do (its draw, the discard to hand size, a mandatory trigger's targets) is XMage's AI as
 *       before.</li>
 *   <li>Since v0.9.8 a search keeps few copies of the game alive. XMage tried every card a search
 *       effect could find by copying the game for each one at once and keeping each one's line of
 *       play until the last was scored: hundreds of copies at the campaign's court, and the engine's
 *       heap. The cards are tried one at a time, one for each name ({@link #resolve}), a line that
 *       is not the best is let go as soon as it is scored ({@link #minimaxAB}), and a search ends,
 *       as when its budget runs out, when the heap fills while it runs ({@link #heapFull}). XMage
 *       made the same pile of copies for the options of a triggered ability, near 900 at the
 *       court; XMage patch 0017 has the simulation try twelve of them at most.</li>
 * </ul>
 *
 * See docs/engine/fair-bots.md for the audit of XMage's AI code behind these changes. Not final
 * since v0.6.1: a test scripts one bot's spell (TurnControlTest).
 */
class FairBot extends ComputerPlayerControllableProxy {
    private static final long serialVersionUID = 1L;
    private static final Logger LOG = Logger.getLogger(FairBot.class);
    /** How long a cancelled search may take to stop before the bot gives up on its result. */
    static final long STOP_GRACE_MILLIS = 2_000;
    /**
     * A search whose root copy took this long, or that starts while the heap's old generation is
     * this full after its last collection, looks only {@link #LIGHT_DEPTH} plies ahead (v0.9.3).
     * XMage copies the whole game, watchers' lists of every spell cast included, into each node: in
     * a combo turn of the campaign finale one copy took seconds, the search could not stop between
     * nodes, and the engine's heap ran out.
     */
    static final long HEAVY_COPY_MILLIS = 200;
    static final double HEAP_PRESSURE = 0.70;
    static final int LIGHT_DEPTH = 2;
    /**
     * A search ends, as when its budget runs out, when the heap's old generation is this full while
     * it runs (v0.9.8): after its last collection, or (the higher share) at this moment, when no
     * collection has yet counted what the search holds. The v0.9.3 guard above acts only as a search
     * starts; at the campaign's court a search that started on a quiet heap filled it by itself, and
     * the engine exits when its heap runs out, which interrupts every game it runs.
     */
    static final double HEAP_FULL = 0.80;
    static final double HEAP_FULL_NOW = 0.90;
    /** How often a running search's wait looks at the heap. */
    static final long HEAP_CHECK_MILLIS = 100;
    /**
     * How long a decision runs before the table is told whose it is (v1.1.6, {@link #showDecision}):
     * most are over sooner, and a view for each would be some dozens a turn that nobody can read.
     */
    static final long SHOW_MILLIS = 200;
    /** XMage's own count of a search's nodes past which it reports an error (private there). */
    private static final int MAX_NODES_ERROR = 5100;
    /**
     * How long the bots of a table think between them when they answer (v0.9.14, the owner's report
     * of 2026-11-14): a round of responses. A search has a bot's whole budget, twelve seconds at
     * skill 4, and every priority a bot gets starts one; late in a four-seat Commander game each
     * runs to its limit, so one spell of a player's waited for three bots in turn, a minute and
     * more at turn 27. A bot now has its whole budget only for its own turn with nothing on the
     * stack. Any other decision, a response to a spell or an ability or a priority in another
     * player's turn, has its share of one round: this long divided among the table's bots, at least
     * {@link #RESPONSE_FLOOR_MILLIS} and never more than its budget. Alone against one player a bot
     * answers as before, with its whole budget: there the wait does not multiply, and the
     * campaign's duels are measured with it.
     */
    static final long RESPONSE_ROUND_MILLIS = 6_000;
    static final long RESPONSE_FLOOR_MILLIS = 1_000;
    /** How long a decision waits for a free search thread before the bot passes instead. */
    static final long QUEUE_WAIT_MILLIS = 60_000;
    /** XMage's own pool for its AI has five threads; a busy engine needs one per processor. */
    static final int SEARCH_THREADS = searchThreads(System.getenv("CD_ENGINE_AI_THREADS"),
        Runtime.getRuntime().availableProcessors());
    private static final ThreadPoolExecutor SEARCHES = searchPool();

    /** The wall-clock time one decision's search may take. */
    record Budget(long thinkMillis) implements java.io.Serializable {
        Budget {
            if (thinkMillis < 0) {
                throw new IllegalArgumentException("thinkMillis must not be negative");
            }
        }

        /** XMage's own limit for a skill level, three seconds per level, from skill 4 up; a lower
         * skill thinks one second per level (v0.7.1), which also spares the server. */
        static Budget forSkill(int skill) {
            int level = Math.max(1, skill);
            return new Budget(TimeUnit.SECONDS.toMillis(level < 4 ? level : 3L * level));
        }
    }

    /**
     * The habits of a weaker player, as shares in percent of the decisions they touch (v0.7.1). Each
     * is a base share scaled by {@code ((6 - skill) / 5) ^ 1.5}: the whole share at skill 1, about
     * 72% of it at 2, 46% at 3, 25% at 4, 9% at 5 and none at 6, so the default table bot (skill 4)
     * stays a decent player and skill 6 is XMage's AI unchanged.
     *
     * @param passMain     own main phase with an empty stack: lets the chance pass (30 at skill 1)
     * @param passResponse any other priority, mostly responses: passes without searching (70)
     * @param naive        own main phase: plays a random land or castable spell instead of searching (50)
     * @param timid        each attacker the AI would send is held back (35)
     * @param reckless     each creature the AI would keep home attacks anyway (30)
     * @param noBlock      declares no blockers at all, unless the attack would be lethal (45)
     */
    record Profile(int skill, int passMain, int passResponse, int naive, int timid, int reckless, int noBlock)
            implements java.io.Serializable {
        static final int MAX_SKILL = 6;

        static Profile forSkill(int skill) {
            int level = Math.max(1, Math.min(MAX_SKILL, skill));
            double scale = Math.pow((MAX_SKILL - level) / 5.0, 1.5);
            return new Profile(level, share(30, scale), share(70, scale), share(50, scale),
                share(35, scale), share(30, scale), share(45, scale));
        }

        private static int share(int base, double scale) {
            return (int) Math.round(base * scale);
        }

        /** XMage's AI as it is: nothing lets a decision slip. */
        boolean sharp() {
            return passMain == 0 && passResponse == 0 && naive == 0 && timid == 0 && reckless == 0 && noBlock == 0;
        }
    }

    /** What a bot's searches did, shared with its copies: for tests and diagnostics. */
    static final class Stats implements java.io.Serializable {
        private static final long serialVersionUID = 1L;
        private final AtomicLong samples = new AtomicLong();
        private final AtomicLong searches = new AtomicLong();
        private final AtomicLong completed = new AtomicLong();
        private final AtomicLong timedOut = new AtomicLong();
        private final AtomicLong failed = new AtomicLong();
        private final AtomicLong abandoned = new AtomicLong();
        private final AtomicLong longestMillis = new AtomicLong();
        // Every search's thinking time, added up (v0.9.10): the engine's decision time per game.
        private final AtomicLong searchMillis = new AtomicLong();
        private final AtomicLong longestWaitMillis = new AtomicLong();
        private final AtomicLong unstarted = new AtomicLong();
        // The weaker player's habits (v0.7.1).
        private final AtomicLong slips = new AtomicLong();
        private final AtomicLong naivePlays = new AtomicLong();
        private final AtomicLong heldBack = new AtomicLong();
        private final AtomicLong recklessAttacks = new AtomicLong();
        private final AtomicLong unblocked = new AtomicLong();
        private final AtomicLong continued = new AtomicLong();
        // A passive bot's decisions (v0.8.6).
        private final AtomicLong passive = new AtomicLong();
        // A King's Table General's pressed attacks (v0.9.0).
        private final AtomicLong pressed = new AtomicLong();
        // Searches kept shallow for a heavy game or a full heap (v0.9.3).
        private final AtomicLong light = new AtomicLong();
        // Pacts not cast because their upkeep cost could not be paid (v0.9.3).
        private final AtomicLong pacts = new AtomicLong();
        // Searches ended because the heap filled, and search effects' cards tried one at a time (v0.9.8).
        private final AtomicLong heapStops = new AtomicLong();
        private final AtomicLong finds = new AtomicLong();
        private final AtomicLong found = new AtomicLong();
        // Sacrifice outlets a search left out of its options (v0.9.8).
        private final AtomicLong outlets = new AtomicLong();
        // Searches that had a response's share of a round, not the bot's whole budget (v0.9.14).
        private final AtomicLong responses = new AtomicLong();
        // Priorities passed without a search while the stack was worked down (v1.0.5): with
        // nothing the bot could play, and standing by a pass it had searched for.
        private final AtomicLong idle = new AtomicLong();
        private final AtomicLong stood = new AtomicLong();
        // King's Table (v1.0.8): options a search left out and targets put back because they
        // would have hindered an ally; since v1.1.2 also spells and abilities the bot was kept
        // from because they would have swept its own team.
        private final AtomicLong spared = new AtomicLong();

        /** Determinized copies made: one per search. */
        long samples() {
            return samples.get();
        }

        long searches() {
            return searches.get();
        }

        long completed() {
            return completed.get();
        }

        /** Searches cut off by the budget. */
        long timedOut() {
            return timedOut.get();
        }

        /** Searches that ended with an error in XMage's simulation code. */
        long failed() {
            return failed.get();
        }

        /** Cut-off searches that did not stop within the grace period: the bot passed instead. */
        long abandoned() {
            return abandoned.get();
        }

        /** The longest a single search decision took, from start to a usable result. */
        long longestMillis() {
            return longestMillis.get();
        }

        /** Every search's thinking time, added up (v0.9.10). */
        long searchMillis() {
            return searchMillis.get();
        }

        /**
         * The numbers an operator reads per game (v0.9.10, the isolated engine's metrics): how long
         * the bots thought, how many searches the budget or a full heap cut off, and how often a bot
         * fell back to a legal move without a finished search. Budget fallbacks are counted apart
         * from a weaker player's habits, which are its skill and not a shortage.
         */
        java.util.Map<String, Long> metrics() {
            java.util.Map<String, Long> metrics = new java.util.LinkedHashMap<>();
            metrics.put("searches", searches());
            metrics.put("completed", completed());
            metrics.put("search_millis", searchMillis());
            metrics.put("longest_search_millis", longestMillis());
            metrics.put("cut_off_by_budget", timedOut());
            metrics.put("cut_off_by_heap", heapStops());
            metrics.put("kept_shallow", light());
            metrics.put("response_searches", responses.get());
            metrics.put("nothing_to_play", idle.get());
            metrics.put("stood_by_passes", stood.get());
            metrics.put("passed_unsearched", abandoned() + unstarted());
            metrics.put("failed", failed());
            metrics.put("weaker_habits", slips() + naivePlays() + heldBack() + recklessAttacks() + unblocked());
            metrics.put("passive_decisions", passive());
            metrics.put("allies_spared", spared());
            return metrics;
        }

        /** The longest a search waited for a free search thread before it started. */
        long longestWaitMillis() {
            return longestWaitMillis.get();
        }

        /** Searches that found no free thread within {@link #QUEUE_WAIT_MILLIS}: the bot passed. */
        long unstarted() {
            return unstarted.get();
        }

        /** Priorities a weaker player let pass unsearched (v0.7.1). */
        long slips() {
            return slips.get();
        }

        /** Main-phase plays made without the search (v0.7.1). */
        long naivePlays() {
            return naivePlays.get();
        }

        /** Attackers held back, creatures sent in anyway, and attacks left unblocked (v0.7.1). */
        long heldBack() {
            return heldBack.get();
        }

        long recklessAttacks() {
            return recklessAttacks.get();
        }

        long unblocked() {
            return unblocked.get();
        }

        /**
         * Decisions a passive bot made without XMage's AI (v0.8.6): priorities passed, attacks and
         * blocks declared empty, opening hands kept and optional choices declined.
         */
        long passive() {
            return passive.get();
        }

        /** Creatures a King's Table General sent at an opposing General beside it (v0.9.0). */
        long pressed() {
            return pressed.get();
        }

        /** Searches that looked only {@link #LIGHT_DEPTH} plies ahead (v0.9.3). */
        long light() {
            return light.get();
        }

        /** Plans dropped because they cast a Pact the bot could not pay for (v0.9.3). */
        long pacts() {
            return pacts.get();
        }

        /** Searches ended because the heap filled while they ran (v0.9.8): the bot played its best so far. */
        long heapStops() {
            return heapStops.get();
        }

        /** Search effects whose cards a search tried one at a time (v0.9.8). */
        long finds() {
            return finds.get();
        }

        /** The cards those search effects tried: one for each name the search could find. */
        long found() {
            return found.get();
        }

        /** Sacrifice outlets the searches left out of their options (v0.9.8): {@link #isSacrificeOutlet}. */
        long outlets() {
            return outlets.get();
        }

        @Override
        public String toString() {
            return searches() + " searches, " + completed() + " completed, " + timedOut() + " cut off by the budget, "
                + abandoned() + " abandoned, " + unstarted() + " unstarted, " + failed() + " failed; longest "
                + longestMillis() + " ms, longest wait " + longestWaitMillis() + " ms; habits: " + slips()
                + " slips, " + naivePlays() + " naive plays, " + heldBack() + " held back, " + recklessAttacks()
                + " reckless attacks, " + unblocked() + " unblocked; " + passive() + " passive decisions; "
                + pressed() + " pressed attacks; " + light() + " light searches, " + pacts() + " unpayable Pacts held; "
                + heapStops() + " stopped by a full heap, " + finds() + " search effects trying " + found() + " cards; "
                + outlets() + " sacrifice outlets left alone; " + spared() + " aims kept off an ally";
        }

        /**
         * King's Table (v1.0.8): a search's options left out, and targets put back, because they
         * would have hindered an ally ({@link AllyGuard}).
         */
        long spared() {
            return spared.get();
        }

        /** Decisions that continued a planned chain of actions instead of searching again. */
        long continued() {
            return continued.get();
        }

        /** Responses passed at once because the bot had nothing it could play (v1.0.5). */
        long idle() {
            return idle.get();
        }

        /** Responses passed at once because the bot stood by a pass it had searched for (v1.0.5). */
        long stood() {
            return stood.get();
        }
    }

    // Since v0.9.9 a bot's budget, habits, statistics and generator are kept with it in a game's
    // checkpoint (Checkpoint): a game that goes on after an interruption has the bots it had, and
    // each draws what it would have drawn.
    private Random random;
    private final Budget budget;
    /** The habits of this bot's skill (v0.7.1; before, v0.6.5 let a flat share of priorities pass). */
    private final Profile profile;
    private final Stats stats;
    /**
     * The game's switch for passive bots (v0.8.6), one object for every bot at the table, shared by
     * reference with every copy XMage makes and every stand-in this bot makes, so a change reaches
     * each of them at its next decision. A bot no game has given one keeps its own, always off.
     */
    private transient AtomicBoolean passive = new AtomicBoolean();
    /**
     * The cards a search effect may still find (v0.9.8), between {@link #resolve}, which makes the
     * first, and the {@link #minimaxAB} that follows it for the same node and makes the others one
     * at a time. Only the thread running this bot's search touches it.
     */
    private transient Finds finds;
    /** The thinking time of the decision under way (v0.9.14), set as priority comes; 0 before one. */
    private transient long thinkNowMillis;
    /** The game whose decision under way the table has not been told of (v1.1.6); null otherwise. */
    private transient Game unshown;
    /**
     * The pass this bot stands by while the stack is worked down (v1.0.5): what it had searched and
     * left unanswered, and what it had to answer with. Only the bot at the table keeps one: a copy
     * XMage makes starts with none, and the game keeps its own player objects through every state
     * it restores.
     */
    private transient Standing standing;

    /**
     * A pass with something on the stack, which a search ended in or which was all the bot could
     * do: the turn and step it was made in, what was on the stack by kind ({@link #kindOf}), and the
     * bot's means then ({@link #means}).
     */
    private record Standing(int turn, PhaseStep step, Set<String> declined, int means) {}

    /** A search effect on a node's stack, and the cards it may find that the search has not tried. */
    private record Finds(SimulationNode2 node, StackAbility search, int depth, Deque<UUID> cards) {}

    FairBot(String name, RangeOfInfluence range, int skill, long seed) {
        this(name, range, skill, seed, Budget.forSkill(skill));
    }

    FairBot(String name, RangeOfInfluence range, int skill, long seed, Budget budget) {
        this(name, range, skill, seed, budget, Profile.forSkill(skill));
    }

    FairBot(String name, RangeOfInfluence range, int skill, long seed, Budget budget, Profile profile) {
        super(name, range, skill);
        this.random = new Random(seed);
        this.budget = budget;
        this.profile = profile;
        this.stats = new Stats();
    }

    /** XMage copies players with every saved state; a copy shares the original's random source and statistics. */
    FairBot(FairBot bot) {
        super(bot);
        this.random = bot.random;
        this.budget = bot.budget;
        this.profile = bot.profile;
        this.stats = bot.stats;
        this.passive = bot.passive;
        // XMage's own copy constructor leaves these at zero.
        this.maxThinkTimeSecs = bot.maxThinkTimeSecs;
        this.maxNodes = bot.maxNodes;
    }

    /**
     * A stand-in for a player whose turn this bot controls (723.5, v0.6.1, patch 0008): a fair bot
     * with that player's identity, zones and life, deciding each of their decisions as XMage's AI
     * decides for the player it plays, with this bot's skill, budget, search threads and random
     * source. Its searches redeal what that player may not see, as this bot's own do.
     */
    private FairBot(PlayerImpl playerUnderControl, FairBot controller) {
        super(playerUnderControl, controller);
        this.random = controller.random;
        this.budget = controller.budget;
        this.profile = controller.profile;
        this.stats = controller.stats;
        this.passive = controller.passive;
    }

    /**
     * Follows the game's switch for passive bots (v0.8.6) instead of this bot's own. The game calls
     * it once, when it seats the bot and before XMage has copied it: copies and stand-ins take the
     * switch they find.
     */
    void followPassive(AtomicBoolean gameSwitch) {
        this.passive = gameSwitch;
    }

    /**
     * For the copy of this bot in a checkpoint (v0.9.9): gives it what a copy otherwise shares with
     * its original, as it stands now, since a checkpoint is written, on another thread, after the
     * game has moved on. The generator: apart from the one the bot at the table goes on drawing
     * from. XMage's list of the free actions this bot has taken this turn: the bot at the table
     * adds to its own while this one is being written.
     */
    void detach(java.util.Map<Random, Random> made) {
        this.actionCache = new java.util.HashSet<>(this.actionCache);
        Random shared = this.random;
        Random own = made.get(shared);
        if (own == null) {
            try {
                var bytes = new java.io.ByteArrayOutputStream(128);
                try (var out = new java.io.ObjectOutputStream(bytes)) {
                    out.writeObject(shared);
                }
                try (var in = new java.io.ObjectInputStream(new java.io.ByteArrayInputStream(bytes.toByteArray()))) {
                    own = (Random) in.readObject();
                }
            } catch (java.io.IOException | ClassNotFoundException e) {
                throw new IllegalStateException(e);
            }
            made.put(shared, own);
        }
        this.random = own;
    }

    /** A bot read back from a checkpoint (v0.9.9) follows its own switch until its game gives it one. */
    private void readObject(java.io.ObjectInputStream in) throws java.io.IOException, ClassNotFoundException {
        in.defaultReadObject();
        this.passive = new AtomicBoolean();
    }

    /**
     * Whether this decision is a passive bot's (v0.8.6): the switch is on, the game is the real one
     * (a search's copies play on as XMage's AI would), and the bot decides for itself. XMage's
     * {@code isGameUnderControl} is false while another player controls this bot's turn (723.5),
     * when the decision is that player's to make, and true for a stand-in this bot makes to decide
     * for a player whose turn it controls: a passive bot passes for that player too.
     */
    private boolean passiveNow(Game game) {
        if (passive.get() && !game.isSimulation() && isGameUnderControl()) {
            stats.passive.incrementAndGet();
            return true;
        }
        return false;
    }

    /**
     * Whether this decision may show a weaker player's habits (v0.7.1): the bot is not sharp and
     * decides for itself. While another player controls this bot's turn (723.5) XMage's
     * {@code isGameUnderControl} is false and the decision is that player's: it is never slipped,
     * held back or left unblocked for them (v0.8.8).
     */
    private boolean habitsNow() {
        return !profile.sharp() && isGameUnderControl();
    }

    /**
     * A weaker player's priority (v0.7.1): some chances pass unsearched, most of all responses on
     * other players' turns, and in its own main phases it sometimes plays what comes to hand
     * instead of what the search would choose. Skill 6 is XMage's AI as it is.
     *
     * <p>A passive bot (v0.8.6) passes every priority without searching: it plays no land, casts
     * nothing and activates nothing. It still draws, and discards to its hand size in the cleanup
     * step: XMage does both without asking for priority.
     */
    @Override
    public boolean priority(Game game) {
        if (passiveNow(game)) {
            pass(game);
            return false;
        }
        // The stack being worked down (v1.0.5): a bot that cannot answer, or that has already
        // searched what is there and passed, does not search again for each thing that resolves.
        boolean responding = respondingNow(game);
        if (!responding) {
            standing = null;
        } else if (standsBy(game)) {
            stats.stood.incrementAndGet();
            pass(game);
            return false;
        } else if (nothingToPlay(game)) {
            // Found once, and stood by like a searched pass: what it could play is not listed
            // again for each thing that resolves.
            stats.idle.incrementAndGet();
            standing = new Standing(game.getTurnNum(), game.getTurnStepType(), kindsOnStack(game), means(game));
            pass(game);
            return false;
        }
        thinkNowMillis = thinkMillis(game);
        if (habitsNow()) {
            boolean ownMain = game.getActivePlayerId() != null && game.getActivePlayerId().equals(playerId)
                && game.getStack().isEmpty() && isMainPhase(game);
            if (chance(ownMain ? profile.passMain() : profile.passResponse())) {
                stats.slips.incrementAndGet();
                pass(game);
                return false;
            }
            if (ownMain && chance(profile.naive()) && playNaively(game)) {
                stats.naivePlays.incrementAndGet();
                return true;
            }
        }
        unshown = game.isSimulation() ? null : game;
        if (!responding) {
            return super.priority(game);
        }
        List<UUID> stackBefore = stackIds(game);
        int meansBefore = means(game);
        boolean searched = super.priority(game);
        // A search that put nothing on the stack and spent nothing was a pass: the bot stands by
        // it. One that acted is asked again, as before.
        standing = searched && stackBefore.equals(stackIds(game)) && meansBefore == means(game)
            ? new Standing(game.getTurnNum(), game.getTurnStepType(), kindsOnStack(game), meansBefore)
            : null;
        return searched;
    }

    /**
     * Whether this priority is a response in the real game that this bot decides for itself: there
     * is something on the stack, the game is not a search's copy, and nobody else controls this
     * bot's turn (723.5: then the decision is theirs).
     */
    private boolean respondingNow(Game game) {
        return !game.isSimulation() && isGameUnderControl() && !game.getStack().isEmpty();
    }

    /**
     * Whether the bot stands by its pass (v1.0.5, the owner's report of
     * 2026-12-03: Peer into the Abyss with Underworld Dreams out put some forty triggers on the
     * stack, and every bot at the table searched again for each one that resolved, five seconds a
     * trigger; he asked that a bot that cannot do anything the first time be skipped for the rest).
     * It does while the turn and step are the same, everything on the stack is of a kind
     * it has already left unanswered, and it has nothing new to answer with: the same hand, the
     * same permanents tapped and untapped, the same graveyard and mana. A spell or an ability of
     * another kind, another target, a card drawn or a permanent untapped, and it searches again.
     */
    private boolean standsBy(Game game) {
        Standing stand = standing;
        return stand != null && stand.turn() == game.getTurnNum() && stand.step() == game.getTurnStepType()
            && stand.means() == means(game) && stand.declined().containsAll(kindsOnStack(game));
    }

    /**
     * Whether the bot has nothing it could play now (v1.0.5): XMage lists no spell and no ability
     * for it but mana abilities, which answer nothing by themselves. A search would only find the
     * pass, after simulating the stack down for as long as its share of the round allows.
     */
    boolean nothingToPlay(Game game) {
        for (ActivatedAbility ability : getPlayable(game, true)) {
            if (!ability.isManaAbility()) {
                return false;
            }
        }
        return true;
    }

    private static List<UUID> stackIds(Game game) {
        List<UUID> ids = new ArrayList<>();
        for (StackObject object : game.getStack()) {
            ids.add(object.getId());
        }
        return ids;
    }

    private static Set<String> kindsOnStack(Game game) {
        Set<String> kinds = new HashSet<>();
        for (StackObject object : game.getStack()) {
            kinds.add(kindOf(object, game));
        }
        return kinds;
    }

    /**
     * What a spell or an ability on the stack is, to a bot deciding whether to answer it: its
     * source, its words, and whom or what it is aimed at, by its targets and by its effects'
     * pointers ("that player", which is no target). Forty triggers of one Underworld Dreams on one
     * player are one kind; the same trigger on another player is another, and so is a second copy
     * of a spell, which is another card.
     */
    static String kindOf(StackObject object, Game game) {
        StringBuilder kind = new StringBuilder().append(object.getSourceId()).append('|');
        Ability ability = object.getStackAbility();
        if (ability == null) {
            return kind.append(object.getId()).toString();
        }
        kind.append(ability.getRule()).append('|');
        for (Target target : ability.getTargets()) {
            kind.append(target.getTargets()).append(';');
        }
        for (Effect effect : ability.getAllEffects()) {
            try {
                kind.append(effect.getTargetPointer().getTargets(game, ability)).append(';');
            } catch (RuntimeException e) {
                // A pointer that cannot say yet whom it points at: the words and the targets stand.
                kind.append('?');
            }
        }
        return kind.toString();
    }

    /**
     * What the bot has to answer with, as one number: the cards in its hand and its graveyard, each
     * of its permanents with whether it is tapped, and the mana in its pool. Not its life, nor
     * anything of another player's: a stack that only changes those leaves its answers what they
     * were.
     */
    private int means(Game game) {
        int permanents = 0;
        for (Permanent permanent : game.getBattlefield().getAllActivePermanents(playerId)) {
            permanents += permanent.getId().hashCode() * (permanent.isTapped() ? 31 : 17);
        }
        return java.util.Objects.hash(new HashSet<>(getHand()), new HashSet<>(getGraveyard()), permanents,
            getManaPool().getMana().toString());
    }

    /**
     * The Pacts (v0.9.3): free now, their cost due at the caster's next upkeep or the game is lost,
     * by the mana value of that cost. XMage's AI casts them without counting it: the campaign
     * finale's stand-in countered a Bonesplitter with Pact of Negation on turn one and lost on turn
     * two at 40 life.
     */
    static final Map<String, Integer> PACTS = Map.of("Pact of Negation", 5, "Pact of the Titan", 5,
        "Slaughter Pact", 3, "Summoner's Pact", 3, "Intervention Pact", 3);

    /** XMage's action, unless its plan casts a Pact whose upkeep cost this bot could not pay. */
    @Override
    protected void act(Game game) {
        if (actions != null && actions.stream().anyMatch(ability -> unpayablePact(ability, game))) {
            actions.clear();
            stats.pacts.incrementAndGet();
        }
        super.act(game);
    }

    /**
     * XMage's pruning of a search's options, without the sacrifice outlets (v0.9.8): the search no
     * longer considers them, for any player in it.
     *
     * <p>XMage's AI feeds its board to an ability paid for by sacrificing another permanent. The
     * difficulty harness's trace showed it twice. Daretti's commander, Slobad, Goblin Tinkerer
     * ("Sacrifice an artifact: Target artifact gains indestructible until end of turn"), sacrificed
     * his artifacts one after another, each to make itself indestructible, and the references won 59
     * of the last 60 duels measured against him. Liliana's, Yawgmoth, Thran Physician ("Pay 1 life,
     * Sacrifice another creature: …"), sacrificed Phyrexian Obliterator, then Archfiend of Depravity,
     * for a -1/-1 counter and a card each.
     */
    @Override
    protected void optimize(Game game, List<Ability> allActions) {
        int before = allActions.size();
        allActions.removeIf(FairBot::isSacrificeOutlet);
        stats.outlets.addAndGet(before - allActions.size());
        spareAllies(game, allActions);
        super.optimize(game, allActions);
    }

    /**
     * King's Table (v1.0.8): the search leaves out every option that would hinder an ally of the
     * player whose option it is ({@link AllyGuard#hindersAlly}): Counterspell aimed at the King's
     * spell, Doom Blade at the King's creature, and since v1.0.9 Oko's +1 at the King's Voltaic Key,
     * whatever XMage calls it. The game would refuse those targets anyway; leaving them out spares
     * the search the line of play.
     */
    private void spareAllies(Game game, List<Ability> allActions) {
        if (!AllyGuard.guards(game)) {
            return;
        }
        int before = allActions.size();
        // v1.1.2: an activated ability that would sweep its own team (Nevinyrral's Disk, Pestilence)
        // is left out here. A spell that would is refused by the game as the copy casts it, with the
        // X and the modes it is then cast for.
        allActions.removeIf(action -> AllyGuard.hindersAlly(action, game)
            || (!(action instanceof SpellAbility) && AllyGuard.sweeps(action, game) != null));
        stats.spared.addAndGet(before - allActions.size());
    }

    /** King's Table (v1.1.2): the game kept this bot from a spell or ability that would have swept its team. */
    void sparedAnAlly() {
        stats.spared.incrementAndGet();
    }

    /**
     * King's Table (v1.1.2): an activated ability is stopped here when it would sweep the bot's own
     * team ({@link AllyGuard#keeps}): XMage asks the game nothing before an ability without targets
     * is paid for, as it does for a spell. Only in the real game and for the bot's own decisions; a
     * search's copies never list such an ability ({@link #spareAllies(Game, List)}).
     */
    @Override
    public boolean activateAbility(ActivatedAbility ability, Game game) {
        if (ability != null && !(ability instanceof SpellAbility) && ability.isNonManaActivatedAbility()
                && !game.isSimulation() && isGameUnderControl() && AllyGuard.guards(game)) {
            Ability asked = ability.copy();
            asked.setControllerId(getId());
            if (AllyGuard.keeps(game, asked)) {
                return false;
            }
        }
        return super.activateAbility(ability, game);
    }

    /**
     * An activated ability paid for by sacrificing another permanent: "Sacrifice an artifact: …",
     * "Sacrifice two creatures: …". Not a mana ability (Phyrexian Tower: XMage pays with those, it
     * does not search them), not a spell with a sacrifice among its costs (Diabolic Intent), and not
     * a permanent that sacrifices itself (Mind Stone, Evolving Wilds, a Treasure).
     */
    static boolean isSacrificeOutlet(Ability ability) {
        if (!ability.isNonManaActivatedAbility()) {
            return false;
        }
        for (Cost cost : ability.getCosts()) {
            if (cost instanceof SacrificeTargetCost || cost instanceof SacrificeXTargetCost) {
                return true;
            }
        }
        return false;
    }

    /** A Pact cast whose upkeep cost is more than the mana sources this bot controls. */
    boolean unpayablePact(Ability ability, Game game) {
        if (!(ability instanceof SpellAbility)) {
            return false;
        }
        MageObject source = game.getObject(ability.getSourceId());
        Integer cost = source == null ? null : PACTS.get(source.getName());
        if (cost == null) {
            return false;
        }
        long sources = game.getBattlefield().getAllActivePermanents(playerId).stream()
            .filter(permanent -> !permanent.getAbilities().getActivatedManaAbilities(Zone.BATTLEFIELD).isEmpty())
            .count();
        return sources < cost;
    }

    private static boolean isMainPhase(Game game) {
        PhaseStep step = game.getTurnStepType();
        return step == PhaseStep.PRECOMBAT_MAIN || step == PhaseStep.POSTCOMBAT_MAIN;
    }

    /** True with the given chance in percent. */
    private boolean chance(int percent) {
        return percent > 0 && random.nextInt(100) < percent;
    }

    /**
     * Plays a land when one can be played (an amateur still makes land drops), otherwise one of
     * the spells it could cast, chosen at random, with XMage's usual targets and payment. False
     * when there is nothing of the kind to play: the search decides as usual.
     */
    private boolean playNaively(Game game) {
        List<ActivatedAbility> lands = new ArrayList<>();
        List<ActivatedAbility> spells = new ArrayList<>();
        for (ActivatedAbility ability : getPlayable(game, true)) {
            if (ability instanceof PlayLandAbility) {
                lands.add(ability);
            } else if (ability instanceof SpellAbility) {
                spells.add(ability);
            }
        }
        List<ActivatedAbility> pool = !lands.isEmpty() ? lands : spells;
        if (pool.isEmpty()) {
            return false;
        }
        ActivatedAbility pick = pool.get(random.nextInt(pool.size()));
        if (!activateAbility(pick, game)) {
            return false;
        }
        if (pick.isUsesStack()) {
            // As XMage's act(): the spell is on the stack, and priority passes with it there.
            pass(game);
        }
        return true;
    }

    /**
     * A weaker player's attack (v0.7.1): XMage's choice of attackers, then some of them held back
     * and some of the creatures it kept home sent in anyway, so lethal attacks are missed and
     * creatures run into blocks. XMage checks the requirements and restrictions afterwards, as it
     * does for its own choices.
     *
     * <p>A passive bot (v0.8.6) declares no attackers. A creature that must attack if able still
     * does: XMage declares it before it asks (508.1d), as the rules require.
     *
     * <p>At King's Table (v0.9.0) a General then presses the attack ({@link #pressAsGeneral}).
     */
    @Override
    public void selectAttackers(Game game, UUID attackingPlayerId) {
        if (passiveNow(game)) {
            return;
        }
        super.selectAttackers(game, attackingPlayerId);
        if (game.getCombat() == null) {
            return;
        }
        if (habitsNow()) {
            weakerAttack(game);
        }
        pressAsGeneral(game);
    }

    /** The weaker player's habits in an attack (v0.7.1): some attackers held back, some sent in. */
    private void weakerAttack(Game game) {
        for (UUID attackerId : new ArrayList<>(game.getCombat().getAttackers())) {
            Permanent attacker = game.getPermanent(attackerId);
            if (attacker != null && attacker.isControlledBy(playerId) && chance(profile.timid())) {
                game.getCombat().removeAttacker(attackerId, game);
                stats.heldBack.incrementAndGet();
            }
        }
        if (profile.reckless() == 0) {
            return;
        }
        UUID defenderId = defenderFor(game);
        if (defenderId == null) {
            return;
        }
        Set<UUID> attacking = new HashSet<>(game.getCombat().getAttackers());
        for (Permanent idle : getAvailableAttackers(defenderId, game)) {
            if (!attacking.contains(idle.getId()) && chance(profile.reckless())) {
                declareAttacker(idle.getId(), defenderId, game, false);
                if (game.getCombat().getAttackers().contains(idle.getId())) {
                    stats.recklessAttacks.incrementAndGet();
                }
            }
        }
    }

    /**
     * A King's Table General presses the attack (v0.9.0, the owner's choice after a game where
     * the bot Generals never fought and, with the house rule off, the Kings could never attack).
     * XMage's AI is cautious at a multiplayer table; a General's purpose is to fight the opposing
     * Generals beside it. So each creature XMage kept home that may attack an opposing General
     * (never a King: the King is for the house rule and a fallen General) attacks the one with the
     * least life, unless that player has an untapped creature that could block it, kill it and
     * live: then it would be badly outmatched, and stays home. Kings and other formats' bots play
     * as before.
     */
    private void pressAsGeneral(Game game) {
        KingsTable table = GameFormat.kingsTableOf(game);
        if (table == null || table.isKing(playerId) || !isGameUnderControl()) {
            return;
        }
        int team = table.teamOf(playerId);
        List<UUID> generals = game.getCombat().getDefenders().stream()
            .filter(defenderId -> game.getPlayer(defenderId) != null && !table.isKing(defenderId))
            .filter(defenderId -> table.teamOf(defenderId) >= 0 && table.teamOf(defenderId) != team)
            .sorted(Comparator.comparingInt((UUID defenderId) -> game.getPlayer(defenderId).getLife()))
            .toList();
        if (generals.isEmpty()) {
            return;
        }
        Set<UUID> attacking = new HashSet<>(game.getCombat().getAttackers());
        for (UUID defenderId : generals) {
            for (Permanent idle : getAvailableAttackers(defenderId, game)) {
                if (attacking.contains(idle.getId()) || !idle.canAttack(defenderId, game)
                    || outmatched(game, idle, defenderId)) {
                    continue;
                }
                declareAttacker(idle.getId(), defenderId, game, false);
                if (game.getCombat().getAttackers().contains(idle.getId())) {
                    attacking.add(idle.getId());
                    stats.pressed.incrementAndGet();
                }
            }
        }
    }

    /** Whether the defending player has an untapped creature that could block the attacker, kill it
     * and survive. */
    static boolean outmatched(Game game, Permanent attacker, UUID defendingPlayerId) {
        int power = Math.max(0, attacker.getPower().getValue());
        int toughness = attacker.getToughness().getValue();
        for (Permanent blocker : game.getBattlefield().getAllActivePermanents(defendingPlayerId)) {
            if (!blocker.isCreature(game) || blocker.isTapped() || !blocker.canBlock(attacker.getId(), game)) {
                continue;
            }
            if (blocker.getPower().getValue() >= toughness && blocker.getToughness().getValue() > power) {
                return true;
            }
        }
        return false;
    }

    /**
     * The player the attack already goes at, else the first opponent still in the game; in a game
     * with its own attack rules (King's Table, v0.8.7), the first the combat lets this player attack.
     */
    private UUID defenderFor(Game game) {
        for (CombatGroup group : game.getCombat().getGroups()) {
            if (!group.getAttackers().isEmpty() && game.getPlayer(group.getDefenderId()) != null) {
                return group.getDefenderId();
            }
        }
        Set<UUID> defenders = game.getCombat().getDefenders();
        for (UUID opponentId : game.getOpponents(playerId, true)) {
            if (!game.attacksOnlyNamedPlayers() || defenders.contains(opponentId)) {
                return opponentId;
            }
        }
        if (game.attacksOnlyNamedPlayers()) {
            for (UUID defenderId : defenders) {
                if (game.getPlayer(defenderId) != null) {
                    return defenderId;
                }
            }
        }
        return null;
    }

    /**
     * A weaker player's blocks (v0.7.1): sometimes none at all, unless the attack as declared would
     * take all of this player's life, when even an amateur blocks.
     *
     * <p>A passive bot (v0.8.6) blocks with nothing, even a lethal attack. A creature that must
     * block still does: XMage adds a computer player's required blocks after it chooses (509.1c).
     */
    @Override
    public void selectBlockers(Ability source, Game game, UUID defendingPlayerId) {
        if (passiveNow(game)) {
            return;
        }
        if (habitsNow() && chance(profile.noBlock()) && incomingPower(game) < getLife()) {
            stats.unblocked.incrementAndGet();
            return;
        }
        super.selectBlockers(source, game, defendingPlayerId);
    }

    /** The power of every attacking creature: at least what an unblocked attack would deal. */
    private int incomingPower(Game game) {
        int power = 0;
        for (UUID attackerId : game.getCombat().getAttackers()) {
            Permanent attacker = game.getPermanent(attackerId);
            if (attacker != null) {
                power += Math.max(0, attacker.getPower().getValue());
            }
        }
        return power;
    }

    /**
     * King's Table (v1.0.8): XMage's choice of targets, but never an ally's object for an effect that
     * hinders ({@link #spareAllies(boolean, Outcome, Target, Ability, Game)}).
     */
    @Override
    public boolean chooseTarget(Outcome outcome, Target target, Ability source, Game game) {
        return spareAllies(super.chooseTarget(outcome, target, source, game), outcome, target, source, game);
    }

    @Override
    public boolean choose(Outcome outcome, Target target, Ability source, Game game,
                          Map<String, java.io.Serializable> options) {
        return spareAllies(super.choose(outcome, target, source, game, options), outcome, target, source, game);
    }

    @Override
    public boolean chooseTargetAmount(Outcome outcome, TargetAmount target, Ability source, Game game) {
        return spareAllies(super.chooseTargetAmount(outcome, target, source, game), outcome, target, source, game);
    }

    /**
     * King's Table (v1.0.8): when XMage chose an ally's object for a harmful effect, which it does
     * once it has no opponent's object left to choose (it takes its own side's least valuable, allies'
     * included), that choice is put back and the rest of XMage's candidates are taken in their
     * order instead, an ally's never: an opponent's, then this bot's own. A choice that cannot be
     * completed without an ally's object stays incomplete, so the spell is not cast and a triggered
     * ability does nothing. Not while another player controls this bot (723.5): then the choice is
     * theirs.
     *
     * <p>v1.0.9: the same for an effect XMage calls good and that hinders all the same, by its
     * wording or when tried on a copy of the game ({@link AllyGuard#hindrance}): Oko, Thief of
     * Crowns' +1, which XMage aims at its own side's objects, the King's Voltaic Key among them. Such
     * an effect is then aimed as the harmful one it is: at an opponent's object first.
     */
    private boolean spareAllies(boolean chosen, Outcome outcome, Target target, Ability source, Game game) {
        if (!isGameUnderControl() || !AllyGuard.guards(game)) {
            return chosen;
        }
        UUID chooser = target.getAffectedAbilityControllerId(getId());
        List<UUID> aimed = target.getTargets().stream().filter(id -> AllyGuard.isAllys(game, chooser, id)).toList();
        if (aimed.isEmpty()) {
            return chosen;
        }
        boolean harmful = AllyGuard.harmful(outcome);
        if (!harmful && !(aimsThrough(source, target) && AllyGuard.hindersAlly(source, game))) {
            return chosen;
        }
        stats.spared.incrementAndGet();
        aimed.forEach(target::remove);
        Outcome as = harmful ? outcome : Outcome.Detriment;
        PossibleTargetsSelector others = new PossibleTargetsSelector(as, target, chooser, source, game);
        others.findNewTargets(null);
        List<MageItem> candidates = new ArrayList<>(others.getGoodTargets());
        candidates.addAll(others.getBadTargets());
        for (MageItem item : candidates) {
            if (enough(target)) {
                break;
            }
            UUID id = item.getId();
            if (target.contains(id) || AllyGuard.isAllys(game, chooser, id)) {
                continue;
            }
            if (target instanceof TargetAmount amount) {
                amount.addTarget(id, amount.getAmountRemaining(), source, game);
            } else if (target.isNotTarget()) {
                target.add(id, game);
            } else {
                target.addTarget(id, source, game);
            }
        }
        return enough(target);
    }

    /** Whether the target being chosen is one of the spell's or ability's own (not a choice made as it resolves). */
    private static boolean aimsThrough(Ability source, Target target) {
        if (source == null) {
            return false;
        }
        for (UUID modeId : source.getModes().getSelectedModes()) {
            Mode mode = source.getModes().get(modeId);
            if (mode != null && mode.getTargets().stream().anyMatch(own -> own == target)) {
                return true;
            }
        }
        return false;
    }

    /**
     * Whether a harmful choice has what it needs, as XMage's own choice stops (as few as it may):
     * a target at least, as many as the least it takes, and all of an amount divided.
     */
    private static boolean enough(Target target) {
        if (target.getTargets().isEmpty() || target.getSize() < target.getMinNumberOfTargets()) {
            return false;
        }
        return !(target instanceof TargetAmount amount) || amount.getAmountRemaining() == 0;
    }

    /** A passive bot (v0.8.6) keeps its opening hand. */
    @Override
    public boolean chooseMulligan(Game game) {
        if (passiveNow(game)) {
            return false;
        }
        return super.chooseMulligan(game);
    }

    /**
     * A passive bot (v0.8.6) answers every yes-or-no question with no, as the engine answers for a
     * player nobody is left to decide for ({@link Prompts.Prompt#fallback}): it uses no optional
     * ability and pays no optional cost. XMage's AI says yes to nearly everything. One question is
     * answered yes: its commander goes back to the command zone (903.9), as any player would choose,
     * so a campaign test meets the commander again as the duel would.
     */
    @Override
    public boolean chooseUse(Outcome outcome, String message, Ability source, Game game) {
        if (passiveNow(game)) {
            return toCommandZone(message);
        }
        return super.chooseUse(outcome, message, source, game);
    }

    @Override
    public boolean chooseUse(Outcome outcome, String message, String secondMessage, String trueText,
                             String falseText, Ability source, Game game) {
        if (passiveNow(game)) {
            return toCommandZone(message);
        }
        return super.chooseUse(outcome, message, secondMessage, trueText, falseText, source, game);
    }

    /** XMage's question for a commander leaving the battlefield or the stack (its
     * CommanderReplacementEffect): "Move <commander> to command zone instead of your <zone>?". */
    static boolean toCommandZone(String message) {
        return message != null && message.contains(" to command zone instead of ");
    }

    Profile profile() {
        return profile;
    }

    @Override
    public FairBot copy() {
        return new FairBot(this);
    }

    @Override
    protected ComputerPlayerControllableProxy makeStandIn(PlayerImpl playerUnderControl) {
        return new FairBot(playerUnderControl, this);
    }

    /** A bot's random stream: the game's seed mixed with the bot's seat, so bots at one table differ. */
    static long seedFor(long gameSeed, int seat) {
        return gameSeed * 0x9E3779B97F4A7C15L + seat + 1;
    }

    Budget budget() {
        return budget;
    }

    /**
     * How long this decision's search may think (v0.9.14): the bot's budget in its own turn with
     * nothing on the stack, in a game of two players, and wherever it is the table's only bot; else
     * its share of a round of responses ({@link #RESPONSE_ROUND_MILLIS}). A game of two keeps the
     * budget even between two bots, so that the campaign's duels are measured as they are played.
     */
    long thinkMillis(Game game) {
        long whole = budget.thinkMillis();
        if (playerId.equals(game.getActivePlayerId()) && game.getStack().isEmpty()) {
            return whole;
        }
        if (game.getPlayers().size() <= 2) {
            return whole;
        }
        long bots = game.getPlayers().values().stream()
            .filter(player -> player instanceof FairBot && player.isInGame()).count();
        if (bots < 2) {
            return whole;
        }
        return Math.min(whole, Math.max(RESPONSE_FLOOR_MILLIS, RESPONSE_ROUND_MILLIS / bots));
    }

    Stats stats() {
        return stats;
    }

    /** The search's root copy, with the concealed zones dealt again from what this seat may know. */
    @Override
    protected Game createSimulation(Game game) {
        long copying = System.nanoTime();
        Game sim = super.createSimulation(game);
        lastCopyMillis = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - copying);
        Determinizer.redeal(sim, getId(), random);
        stats.samples.incrementAndGet();
        return sim;
    }

    /**
     * XMage's chain continuation, comparing what this seat can see. XMage records a fingerprint of
     * every hand's cards in each node it expands ({@code simulatePriority}) and compares it with the
     * real game. Here a node XMage expanded (one with a recorded fingerprint) is compared through
     * its own game, which the search leaves as it was when expanded: it works on copies.
     * Fingerprinting only that one node keeps the cost off the search, where rendering every
     * permanent's rules text at each node would double XMage's own cost.
     */
    @Override
    protected boolean getNextAction(Game game) {
        if (root == null || root.getChildren().isEmpty()) {
            return false;
        }
        SimulationNode2 test = root;
        root = root.getChildren().get(0);
        while (!root.getChildren().isEmpty() && !root.getPlayerId().equals(playerId)) {
            test = root;
            root = root.getChildren().get(0);
        }
        if (root.getPlayerId().equals(playerId) && root.getAbilities() != null && test.getGameValue() != 0
                && seatFingerprint(game) == seatFingerprint(test.getGame())) {
            actions = new LinkedList<>(root.getAbilities());
            combat = root.getCombat();
            stats.continued.incrementAndGet();
            return true;
        }
        return false;
    }

    /** How long the last search's root copy took, in milliseconds (v0.9.3). */
    private volatile long lastCopyMillis;

    /**
     * The heap's fullness after its last collection (v0.9.3): the old generation's (or every heap
     * pool's) collection usage against its maximum, 0 when the JVM reports none.
     */
    static double heapPressure() {
        return heapShare(true);
    }

    /**
     * How full the heap's old generation is (or every heap pool with a maximum): after its last
     * collection, or at this moment, which counts what no collection has yet looked at, garbage
     * included. 0 when the JVM reports none.
     */
    private static double heapShare(boolean afterCollection) {
        long used = 0;
        long max = 0;
        for (MemoryPoolMXBean pool : ManagementFactory.getMemoryPoolMXBeans()) {
            if (pool.getType() != MemoryType.HEAP || !pool.isCollectionUsageThresholdSupported()) {
                continue;
            }
            MemoryUsage usage = afterCollection ? pool.getCollectionUsage() : pool.getUsage();
            if (usage == null || usage.getMax() <= 0) {
                continue;
            }
            used += usage.getUsed();
            max += usage.getMax();
        }
        return max <= 0 ? 0 : (double) used / max;
    }

    /**
     * Whether the heap is filling up (v0.9.8), asked while a search runs: more than
     * {@link #HEAP_FULL} of the old generation was in use after its last collection, or more than
     * {@link #HEAP_FULL_NOW} is in use now. The second is the cruder reading, since it counts
     * garbage, so it asks for more; it is there for a search that fills the heap between two
     * collections. A search ended on a false alarm plays its best action so far, which costs a
     * move's quality; a heap that runs out costs the engine every game it is running.
     */
    static boolean heapFull() {
        return heapShare(true) > HEAP_FULL || heapShare(false) > HEAP_FULL_NOW;
    }

    /** The reading a running search asks for: {@link #heapFull}, unless a test puts its own here. */
    static volatile BooleanSupplier heapCheck = FairBot::heapFull;

    /**
     * A search effect of this bot's on the stack (a fetch land's ability, a creature that searches
     * as it enters the battlefield): XMage tries every card the search could find. It copies the
     * game for each of those cards at once, then scores them one after another and keeps each one's
     * whole line of play until the last is scored. At the campaign's court that was 365 copies of
     * the game alive at once early in a game and near 900 later: 3 GB of a 3 GB heap (v0.9.8; v0.9.7
     * had measured the heap running out without finding what filled it). Here only the first card's
     * copy is made, of the cards the search can really find ({@link #findable}); the
     * {@link #minimaxAB} that XMage calls next makes the others one at a time.
     */
    @Override
    protected void resolve(SimulationNode2 node, int depth, Game game) {
        StackObject top = game.getStack().getFirstOrNull();
        if (top instanceof StackAbility search && search.getControllerId().equals(playerId)) {
            SearchEffect effect = getSearchEffect(search);
            if (effect != null && !effect.getTarget().isChoiceCompleted(getId(), search, game, null)) {
                Deque<UUID> cards = findable(effect.getTarget().possibleTargets(search.getControllerId(),
                    search.getStackAbility(), game), search.getControllerId(), game);
                if (!cards.isEmpty()) {
                    stats.finds.incrementAndGet();
                    node.getChildren().add(found(node, depth, game, search, cards.poll()));
                    finds = new Finds(node, search, depth, cards);
                }
                return;
            }
        }
        super.resolve(node, depth, game);
    }

    /**
     * The cards a search effect's step tries, of those XMage names for it. XMage's target for a
     * card in a library names every card in the library of every player in range, though a search
     * is of one library, the searching player's own in nearly every card, and the others in a
     * search's copy are re-dealt guesses besides ({@link Determinizer}): at the court, up to five
     * libraries' worth of copies for one fetch land. So the step tries the named cards that are in
     * the searching player's own library, one for each name, in the names' order. Only when none
     * of them is there (a search of another player's library) does it try every card XMage named.
     */
    static Deque<UUID> findable(Set<UUID> named, UUID searcherId, Game game) {
        Player searcher = game.getPlayer(searcherId);
        Set<UUID> own = new HashSet<>();
        if (searcher != null) {
            for (UUID id : named) {
                if (searcher.getLibrary().getCard(id, game) != null) {
                    own.add(id);
                }
            }
        }
        if (!own.isEmpty()) {
            return oneOfEachName(own, game);
        }
        List<UUID> all = new ArrayList<>(named);
        all.sort(Comparator.comparing((UUID id) -> nameOf(id, game)).thenComparing(Comparator.naturalOrder()));
        return new ArrayDeque<>(all);
    }

    /** One card of each name, in the names' order: what a search of one library can tell apart. */
    static Deque<UUID> oneOfEachName(Set<UUID> cardIds, Game game) {
        Map<String, UUID> byName = new TreeMap<>();
        for (UUID id : cardIds) {
            String name = nameOf(id, game);
            UUID kept = byName.get(name);
            // The same card of a name whatever order the set came in: a seed repeats its game.
            if (kept == null || id.compareTo(kept) < 0) {
                byName.put(name, id);
            }
        }
        return new ArrayDeque<>(byName.values());
    }

    private static String nameOf(UUID cardId, Game game) {
        Card card = game.getCard(cardId);
        return card == null ? cardId.toString() : card.getName();
    }

    /** The game as it is once the search on the stack has found the card: XMage's own child node. */
    private SimulationNode2 found(SimulationNode2 node, int depth, Game game, StackAbility search, UUID cardId) {
        Game sim = game.createSimulationForAI();
        StackAbility ability = search.copy();
        getSearchEffect(ability).getTarget().addTarget(cardId, ability, sim);
        sim.getStack().push(sim, ability);
        SimulationNode2 child = new SimulationNode2(node, sim, depth, search.getControllerId());
        child.getTargets().add(cardId);
        stats.found.incrementAndGet();
        return child;
    }

    /**
     * XMage's minimax over a node's children, with its own cut-offs, letting go of every child that
     * is not the best so far as soon as it is scored (v0.9.8). XMage holds them all, each with the
     * game copies of its own best line, until the last is scored, and only then keeps the best.
     * After a search effect ({@link #resolve}) the children are the cards it may find, and those not
     * yet tried are made here, one at a time, so that a search holds two lines of play at most where
     * it held one for every card in the library.
     */
    @Override
    protected int minimaxAB(SimulationNode2 node, int depth, int alpha, int beta) {
        Finds more = finds != null && finds.node() == node ? finds : null;
        finds = null;
        UUID currentPlayerId = node.getGame().getPlayerList().get();
        boolean mine = currentPlayerId.equals(playerId);
        List<SimulationNode2> children = node.getChildren();
        SimulationNode2 bestChild = null;
        int best = -1;
        try {
            for (int index = 0; alpha < beta; index++) {
                if (index == children.size()) {
                    if (more == null || more.cards().isEmpty() || Thread.currentThread().isInterrupted()) {
                        break;
                    }
                    children.add(found(node, more.depth(), node.getGame(), more.search(), more.cards().poll()));
                }
                SimulationNode2 child = children.get(index);
                Combat childCombat = child.getCombat();
                if (SimulationNode2.getCount() > MAX_NODES_ERROR) {
                    throw new IllegalStateException("AI ERROR: too much nodes (possible actions)");
                }
                if (SimulationNode2.getCount() > maxNodes) {
                    break;
                }
                int val = addActions(child, depth - 1, alpha, beta);
                if (mine ? val > alpha : val < beta) {
                    if (mine) {
                        alpha = val;
                    } else {
                        beta = val;
                    }
                    if (best >= 0) {
                        children.set(best, null); // the line this one beats
                    }
                    bestChild = child;
                    best = index;
                    if (node.getCombat() == null) {
                        node.setCombat(childCombat);
                        bestChild.setCombat(childCombat);
                    }
                } else {
                    children.set(index, null);
                }
                // No need to look at other actions: the game is won, or lost.
                if (val == (mine ? GameStateEvaluator2.WIN_GAME_SCORE : GameStateEvaluator2.LOSE_GAME_SCORE)) {
                    break;
                }
            }
        } finally {
            // XMage's end state, whatever ended the loop: the best child alone.
            children.clear();
            if (bestChild != null) {
                children.add(bestChild);
            }
        }
        return mine ? alpha : beta;
    }

    /** XMage's state fingerprint with hands as counts, plus this bot's own hand. */
    private int seatFingerprint(Game game) {
        Player self = game.getPlayer(playerId);
        return (game.getState().getValue(false) + "|hand:" + (self == null ? "" : self.getHand())).hashCode();
    }

    /**
     * Runs the search within the budget. XMage's version also cancels a search that runs out of
     * time, but then reads the tree while the cancelled search may still be writing it.
     */
    @Override
    protected Integer addActionsTimed() {
        SimulationNode2 searched = root;
        finds = null;
        int depth = maxDepth;
        if (lastCopyMillis > HEAVY_COPY_MILLIS || heapPressure() > HEAP_PRESSURE) {
            depth = Math.min(depth, LIGHT_DEPTH);
            stats.light.incrementAndGet();
        }
        int searchDepth = depth;
        AtomicBoolean claimed = new AtomicBoolean();
        CountDownLatch began = new CountDownLatch(1);
        AtomicLong startedAt = new AtomicLong();
        CountDownLatch stopped = new CountDownLatch(1);
        FutureTask<Integer> search = new FutureTask<>(() -> {
            if (!claimed.compareAndSet(false, true)) {
                return null; // cancelled before it started
            }
            startedAt.set(System.nanoTime());
            began.countDown();
            try {
                return addActions(searched, searchDepth, Integer.MIN_VALUE, Integer.MAX_VALUE);
            } finally {
                stopped.countDown();
            }
        });
        long submitted = System.nanoTime();
        stats.searches.incrementAndGet();
        SEARCHES.execute(search);
        Integer score = null;
        boolean interrupted = false;
        AtomicBoolean heapFilled = new AtomicBoolean();
        try {
            // The budget is thinking time: it starts when a search thread takes the search. To the
            // table the wait for a thread is the bot's decision like the rest of it (v1.1.6).
            boolean taken = began.await(SHOW_MILLIS, TimeUnit.MILLISECONDS);
            if (!taken) {
                showDecision();
                taken = began.await(QUEUE_WAIT_MILLIS - SHOW_MILLIS, TimeUnit.MILLISECONDS);
            }
            if (taken) {
                score = awaitSearch(search, heapFilled);
                stats.completed.incrementAndGet();
            } else {
                stats.unstarted.incrementAndGet();
            }
        } catch (TimeoutException e) {
            if (heapFilled.get()) {
                stats.heapStops.incrementAndGet();
                LOG.warn("AI search for " + getName() + " ended: the heap is filling up; the bot plays its best "
                    + "action so far");
            } else {
                stats.timedOut.incrementAndGet();
            }
        } catch (InterruptedException e) {
            interrupted = true; // the game is being stopped
        } catch (ExecutionException e) {
            // XMage's own handling: log it and play the best action found before the error, if any.
            stats.failed.incrementAndGet();
            LOG.warn("AI search failed for " + getName() + ": " + e.getCause(), e.getCause());
        }
        if (!search.isDone()) {
            search.cancel(true);
            // The search checks for interruption at every node. Either it never started, or wait
            // for it to let go of the tree before the caller reads it.
            boolean idle = claimed.compareAndSet(false, true) || awaitStop(stopped);
            if (!idle) {
                stats.abandoned.incrementAndGet();
                LOG.warn("AI search for " + getName() + " did not stop within " + STOP_GRACE_MILLIS
                    + " ms of its budget; the bot passes");
                root = null;
            }
        }
        if (interrupted || Thread.currentThread().isInterrupted()) {
            // Pass, and keep the interrupt so XMage stops the game.
            root = null;
            Thread.currentThread().interrupt();
        }
        unshown = null; // made sooner than SHOW_MILLIS, or shown
        long started = startedAt.get();
        if (started != 0) {
            stats.longestWaitMillis.accumulateAndGet(TimeUnit.NANOSECONDS.toMillis(started - submitted), Math::max);
            long millis = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
            stats.longestMillis.accumulateAndGet(millis, Math::max);
            stats.searchMillis.addAndGet(millis);
        }
        return score == null ? 0 : score;
    }

    /**
     * Waits for the search to finish, up to the budget, in slices of {@link #HEAP_CHECK_MILLIS}
     * with a look at the heap between them (v0.9.8). A heap that is filling up ends the wait as the
     * budget does, and the caller then stops the search the same way and plays its best action so
     * far.
     */
    private Integer awaitSearch(FutureTask<Integer> search, AtomicBoolean heapFilled)
            throws InterruptedException, ExecutionException, TimeoutException {
        long slice = TimeUnit.MILLISECONDS.toNanos(HEAP_CHECK_MILLIS);
        // The decision's own time (v0.9.14); a search no priority started has the bot's budget.
        long think = thinkNowMillis > 0 ? thinkNowMillis : budget.thinkMillis();
        if (think < budget.thinkMillis()) {
            stats.responses.incrementAndGet();
        }
        long began = System.nanoTime();
        long deadline = began + TimeUnit.MILLISECONDS.toNanos(think);
        while (true) {
            long left = Math.max(0, deadline - System.nanoTime());
            try {
                return search.get(Math.min(left, slice), TimeUnit.NANOSECONDS);
            } catch (TimeoutException e) {
                if (left <= slice) {
                    throw e; // the budget ran out
                }
                if (heapCheck.getAsBoolean()) {
                    heapFilled.set(true);
                    throw e;
                }
                if (System.nanoTime() - began >= TimeUnit.MILLISECONDS.toNanos(SHOW_MILLIS)) {
                    showDecision();
                }
            }
        }
    }

    /**
     * Game thread, while a search runs on its own copies: tells the table, once a decision, that it
     * waits for this bot (v1.1.6, the owner's report of 2026-12-25: at King's Table the bot before
     * the one whose turn it was "is showing to be thinking"). XMage's announcement of a round of
     * priority comes before anyone has priority, and none follows as priority passes from one bot to
     * the next, so the views still named the last player to have had it.
     */
    private void showDecision() {
        Game game = unshown;
        if (game != null) {
            unshown = null;
            game.fireUpdatePlayersEvent();
        }
    }

    private static boolean awaitStop(CountDownLatch stopped) {
        try {
            return stopped.await(STOP_GRACE_MILLIS, TimeUnit.MILLISECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return false;
        }
    }

    /**
     * The spells that name a card to fetch it from their caster's own library (v0.9.3). XMage asks
     * every card-name choice with {@code Outcome.Detriment} and its AI answers at random from every
     * card name there is, so Demonic Consultation exiled the bot's whole library and lost it the
     * game at its next draw (the campaign finale's turn-two losses at 40 life).
     */
    static final Set<String> NAMES_OWN_LIBRARY = Set.of("Demonic Consultation", "Spoils of the Vault");

    /** The cards a bot names first for those spells: the finale's win with an empty library. */
    private static final List<String> PREFERRED_NAMES = List.of("Thassa's Oracle", "Laboratory Maniac",
        "Jace, Wielder of Mysteries");

    @Override
    public boolean choose(Outcome outcome, Choice choice, Game game) {
        String named = isGameUnderControl() ? ownLibraryName(choice, game) : null;
        if (named != null) {
            choice.setChoice(named);
            return true;
        }
        return super.choose(outcome, choice, game);
    }

    /**
     * A card name for a spell of this bot's that fetches the named card from its own library: one
     * the library holds (the bot knows its own deck list, never its order), the preferred names
     * first, then its costliest nonland card. Null for any other choice.
     */
    String ownLibraryName(Choice choice, Game game) {
        if (choice == null || choice.getChoices() == null || choice.getChoices().size() < 100
            || game.getStack().isEmpty()) {
            return null;
        }
        var resolving = game.getStack().getFirstOrNull();
        if (resolving == null || !playerId.equals(resolving.getControllerId())
            || !NAMES_OWN_LIBRARY.contains(resolving.getName())) {
            return null;
        }
        List<Card> library = new ArrayList<>(getLibrary().getCards(game));
        if (library.isEmpty()) {
            return null;
        }
        for (String name : PREFERRED_NAMES) {
            if (library.stream().anyMatch(card -> card.getName().equals(name)) && choice.getChoices().contains(name)) {
                return name;
            }
        }
        return library.stream()
            .filter(card -> !card.isLand(game) && choice.getChoices().contains(card.getName()))
            .max(Comparator.comparingInt(Card::getManaValue).thenComparing(Card::getName, Comparator.reverseOrder()))
            .or(() -> library.stream().filter(card -> choice.getChoices().contains(card.getName()))
                .min(Comparator.comparing(Card::getName)))
            .map(Card::getName)
            .orElse(null);
    }

    /**
     * XMage's rule (the first creature type among the hand's cards, then the library's) with the
     * library in name order rather than its concealed order. Choosing against opponents reads only
     * public zones and stays XMage's.
     */
    @Override
    protected boolean chooseCreatureType(Outcome outcome, Choice choice, Game game) {
        if (outcome == Outcome.Detriment) {
            return super.chooseCreatureType(outcome, choice, game);
        }
        List<Card> cards = new ArrayList<>();
        for (UUID cardId : getHand()) {
            Card card = game.getCard(cardId);
            if (card != null) {
                cards.add(card);
            }
        }
        List<Card> library = new ArrayList<>(getLibrary().getCards(game));
        library.sort(Comparator.comparing(Card::getName));
        cards.addAll(library);
        for (Card card : cards) {
            if (card.getCardType(game).contains(CardType.CREATURE) && !card.getSubtype(game).isEmpty()) {
                String type = card.getSubtype(game).get(0).toString();
                if (choice.getChoices().contains(type)) {
                    choice.setChoice(type);
                    break;
                }
            }
        }
        return choice.isChosen();
    }

    /** XMage's debug log of the board, without other players' hand cards (it names them). */
    @Override
    protected void printBattlefieldScore(Game game, UUID shownId) {
        Player shown = game.getPlayer(shownId);
        if (!LOG.isInfoEnabled() || shown == null) {
            return;
        }
        String hand = shownId.equals(playerId)
            ? shown.getHand().getCards(game).stream().map(Card::getName).toList().toString()
            : shown.getHand().size() + " cards";
        LOG.info("[" + shown.getName() + "] life " + shown.getLife() + ", score "
            + GameStateEvaluator2.evaluate(shownId, game).getTotalScore() + ", hand " + hand);
    }

    /** The pool's size: {@code CD_ENGINE_AI_THREADS} when it is a number from 1 to 256, else one per processor. */
    static int searchThreads(String configured, int processors) {
        if (configured != null && !configured.isBlank()) {
            try {
                return Math.max(1, Math.min(256, Integer.parseInt(configured.strip())));
            } catch (NumberFormatException e) {
                LOG.warn("CD_ENGINE_AI_THREADS is not a number: " + configured);
            }
        }
        return Math.max(1, processors);
    }

    private static ThreadPoolExecutor searchPool() {
        // XMage treats threads named with its AI prefix as game threads, as its simulations need.
        var pool = new ThreadPoolExecutor(SEARCH_THREADS, SEARCH_THREADS, 60, TimeUnit.SECONDS,
            new LinkedBlockingQueue<>(), new XmageThreadFactory(ThreadUtils.THREAD_PREFIX_AI_SIMULATION_MAD + " fair"));
        pool.allowCoreThreadTimeOut(true);
        return pool;
    }
}
