package com.commanderduels;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;
import mage.abilities.TriggeredAbility;
import mage.game.Game;
import mage.game.stack.Spell;
import mage.game.stack.StackAbility;
import mage.game.stack.StackObject;

/**
 * What the engine answers for a seat on the seat's own standing instruction (v0.9.12, the
 * specification's section 14, large boards): the rest of a <b>batch declaration</b>,
 * <b>yields</b>, and since v1.0.0 (section 27) <b>repeats</b>. Each answers a prompt as it opens,
 * with an option the prompt itself offers, as the seat would have: XMage declares each attacker
 * or blocker, takes each pass and each target as it does one given by hand, so nothing here can
 * make a move the rules do not allow, and the journal keeps each as an ordinary answer, which a
 * game taken up again plays as it plays any other.
 *
 * <h2>Batch declarations</h2>
 * At a declare_attackers or declare_blockers prompt a seat names several of the creatures the
 * prompt offers, in one command, instead of one command a creature. The whole batch is checked
 * against the open prompt before any of it is declared: every object must be one the prompt
 * offers to declare (or, withdrawing, one already declared), and none twice. A batch that fails
 * that is refused whole and declares nothing.
 *
 * <p>XMage may ask a question after a declaration: which player, planeswalker or battle an
 * attacker attacks, which attacker a blocker blocks. A batch may carry the answer ({@code then});
 * one that does not leaves the first such question to the seat, and gives the seat's answer to
 * the questions that follow for the rest of the batch. A batch ends, with what it has declared
 * left declared, when the game asks anything else, when an answer it carries is not offered, or
 * when the seat answers anything but that question. It never confirms the declaration: Done
 * is the seat's own, and XMage checks the whole declaration then as it always does.
 *
 * <h2>Yields</h2>
 * A priority prompt with an object on top of the stack offers "yield": pass now, and pass again
 * each time priority comes with an object of the same source, the same words and the same
 * controller on top. A yield ends:
 * <ul>
 *   <li>when what the seat can do has changed since it yielded: the prompt's choices other than
 *       its passes are not the ones it had then (a card drawn, a land untapped, a new ability).
 *       The prompt is then the seat's to answer, and says why;</li>
 *   <li>at the end of the turn it was made in;</li>
 *   <li>when the seat cancels its passes (set_priority's cancel_passes).</li>
 * </ul>
 * Anything else on top of the stack is the seat's to answer, and leaves the yield as it is. A
 * yield never answers for a player whose turn the seat controls, and never anything but a
 * priority prompt.
 *
 * <p>Since v1.0.0 a priority prompt offers a second yield, <b>until the seat stops it</b> (the
 * owner's decision 52): it outlasts the turn. It ends when the seat gains a response it did not
 * have when it yielded (a spell it can now cast, an ability it can now use; mana abilities alone
 * are not one, and having less to do never ends it), and when the seat cancels its passes.
 *
 * <h2>Repeats (v1.0.0)</h2>
 * Identical triggers and copies ask the same question one after another: which target, yes or
 * no, which of them goes on the stack first. A seat may give its answer <b>for the rest of
 * them</b> ({@code payload.repeat}; the owner's decisions 50 and 51): the engine then answers
 * each later prompt that is the same question (the same kind and words, asked for an object of
 * the same source, words and controller on top of the stack) with the same answer, and each
 * later order_triggers prompt by putting a trigger of the same words first. A repeat is for the
 * group at hand and ends:
 * <ul>
 *   <li>when none of them waits any more: nothing of that source and words is on the stack or
 *       yet to be put there (for an order: no trigger of those words is left to order);</li>
 *   <li>when its answer is not offered (the target left, or is already chosen): the seat is
 *       asked, and told why;</li>
 *   <li>when the seat has priority with anything else on top of the stack, a response made
 *       since, or does anything there but pass;</li>
 *   <li>at the end of the turn, and when the seat cancels its passes.</li>
 * </ul>
 * It answers only that question, and once an object of the stack: a question the same object
 * asks again (an effect that offers to repeat itself) is the seat's, so a repeated yes cannot
 * run for ever. Anything else the game asks is the seat's, and does not end it: a group's order
 * and its targets are asked in turn. Never for a player whose turn the seat controls.
 *
 * <p>None of them is kept across a recovery: the journal holds the answers given, not the
 * instruction, so a game taken up again asks the seat from where the answers stop.
 */
final class Automation {
    /** The most objects one batch names: more than any board declares at once. */
    static final int MAX_BATCH = 250;
    static final Set<String> DECLARATIONS = Set.of("declare_attackers", "declare_blockers");
    /** The prompts an answer to which may be repeated for the rest of a group (v1.0.0). */
    static final Set<String> REPEATABLE = Set.of("choose_target", "yes_no", "order_triggers");
    /** The most repeats, and the most lasting yields, a seat holds at once; the oldest gives way. */
    static final int MAX_STANDING = 32;
    /** How many of the questions a seat last answered are remembered, to offer the next like one's repeat. */
    private static final int RECENT = 4;
    private static final Set<String> FIELDS = Set.of("objects", "declare", "then");
    private static final Set<String> FOLLOW_FIELDS = Set.of("object_id", "seat");

    /**
     * A batch as a seat sent it.
     *
     * @param objects the creatures, by their ids in the seat's view, in the order to declare them
     * @param declare true to declare them, false to withdraw them
     * @param then    the answer to the question XMage asks after each, or null
     */
    record Batch(List<String> objects, boolean declare, Follow then) {
        String fingerprint() {
            return objects + ":" + declare + ":" + (then == null ? "" : then.objectId() + "/" + then.seat());
        }
    }

    /** An answer to the question after a declaration: an object, or a player by seat. */
    record Follow(String objectId, Integer seat) {
        boolean is(PromptView.Option option) {
            return objectId != null ? objectId.equals(option.objectId())
                : option.objectId() == null && Objects.equals(seat, option.seat());
        }
    }

    /** A batch refused before any of it was declared. */
    static final class Refused extends Exception {
        private static final long serialVersionUID = 1L;

        Refused(String message) {
            super(message);
        }
    }

    /**
     * What to do with a prompt that has just opened.
     *
     * @param optionId  the option the engine answers with for the seat, or null to ask the seat
     * @param note      a line for the seat's messages (why a batch, a yield or a repeat ended), or null
     * @param automatic whose answer it is, as the journal marks it: batch, yield or repeat; null
     *                  when the seat is asked
     * @param repeat    when the seat is asked: that its answer may be given for the rest of the
     *                  like questions (the prompt's {@code repeat}), or null
     */
    record Step(String optionId, String note, String automatic, PromptView.Repeat repeat) {
        static final Step ASK = new Step(null, null, null, null);

        /** Whether the answer is a yield's pass. */
        boolean yielded() {
            return "yield".equals(automatic);
        }
    }

    /**
     * What a yield covers and when it was made.
     *
     * @param decisions for a yield of one turn: what the seat could do then ({@link #decisions})
     * @param responses for a lasting yield: the responses the seat had then ({@link #responses})
     */
    private record Yield(UUID controller, UUID source, String rule, String label, int turn, String decisions,
                         Set<String> responses) {
        boolean covers(Offer top) {
            return top.controller().equals(controller) && Objects.equals(top.source(), source)
                && top.rule().equals(rule);
        }

        /** It outlasts its turn (v1.0.0): until the seat stops it, or gains a response. */
        boolean lasting() {
            return responses != null;
        }

        boolean held(int now) {
            return lasting() || turn == now;
        }
    }

    /**
     * An object as a yield or a repeat names it: the object on top of the stack that a priority
     * prompt offers a yield to, and any object of the stack or trigger yet to be put there.
     *
     * @param label what the seat reads: the source's name
     */
    record Offer(UUID controller, UUID source, String rule, String label) {
        /** The same source, the same words and the same controller: one of the same group. */
        boolean same(Offer other) {
            return other != null && controller.equals(other.controller) && Objects.equals(source, other.source)
                && rule.equals(other.rule);
        }
    }

    /**
     * What waits as a prompt opens (v1.0.0): the stack's objects, the top first, and the asked
     * player's triggered abilities not yet on it.
     *
     * @param topId the id of the object on top of the stack, by which a repeat answers once an
     *              object; null with an empty stack, and where it is not known
     */
    record Table(List<Offer> stack, List<Offer> pending, UUID topId) {
        static final Table EMPTY = new Table(List.of(), List.of(), null);

        Table(List<Offer> stack, List<Offer> pending) {
            this(stack, pending, null);
        }

        static Table of(Offer top) {
            return top == null ? EMPTY : new Table(List.of(top), List.of());
        }

        Offer top() {
            return stack.isEmpty() ? null : stack.get(0);
        }

        /** Whether any of the group is on the stack or yet to be put there. */
        boolean holds(Offer group) {
            return stack.stream().anyMatch(group::same) || pending.stream().anyMatch(group::same);
        }

        /** How many of the group wait besides the one on top: under it, and yet to be put on the stack. */
        int more(Offer group) {
            long under = stack.stream().skip(1).filter(group::same).count();
            return (int) (under + pending.stream().filter(group::same).count());
        }
    }

    /** What a seat's view says of its standing instructions: the names it reads. */
    record Standing(List<String> yields, List<String> lasting, List<String> repeats) {
        static final Standing NONE = new Standing(List.of(), List.of(), List.of());
    }

    /**
     * A question a repeat is kept by: the prompt's kind and words, and the object on top of the
     * stack it is asked for. The order of triggers is asked for none: its group is the triggers
     * of one label.
     */
    private record Question(String promptId, int promptFor, String kind, String message, String detail,
                            Offer group, UUID topId) {
        boolean same(Question other) {
            return other != null && promptFor == other.promptFor && kind.equals(other.kind)
                && message.equals(other.message) && Objects.equals(detail, other.detail)
                && (group == null ? other.group == null : group.same(other.group));
        }
    }

    /**
     * An answer given for the rest of a group.
     *
     * @param code     the answer as the journal keeps it: an object, a player by seat, yes or no
     * @param label    for an order: the words of the trigger put first
     * @param says     what the seat reads in its view
     * @param answered the objects of the stack it has answered for. It answers once an object: a
     *                 question one object asks again (an effect that offers to repeat itself) is
     *                 the seat's, so a repeated yes cannot run for ever
     */
    private record Repeat(Question question, String action, String code, String label, Integer optionSeat,
                          int turn, String says, Set<UUID> answered) {
        boolean order() {
            return question.group() == null;
        }

        /** The option that gives this answer in a prompt asking the same question, or null. */
        PromptView.Option option(Prompts.Prompt prompt) {
            for (PromptView.Option option : prompt.view().options()) {
                if (!option.action().equals(action) || option.selected()) {
                    continue;
                }
                if (order() ? Objects.equals(label, option.label()) && Objects.equals(optionSeat, option.seat())
                        : Objects.equals(code, prompt.code(option.id()))) {
                    return option;
                }
            }
            return null;
        }
    }

    private static final class Pending {
        final String kind;
        final int promptFor;
        final Deque<String> left;
        final boolean declare;
        final int total;
        Follow then;
        /** The question after a declaration is the seat's to answer: its answer becomes {@code then}. */
        boolean asked;
        int declared;

        Pending(String kind, int promptFor, Batch batch) {
            this.kind = kind;
            this.promptFor = promptFor;
            this.left = new ArrayDeque<>(batch.objects());
            this.declare = batch.declare();
            this.total = batch.objects().size();
            this.then = batch.then();
        }
    }

    private final Map<Integer, Pending> batches = new HashMap<>();
    private final Map<Integer, List<Yield>> yields = new HashMap<>();
    private final Map<Integer, List<Repeat>> repeats = new HashMap<>();
    /** The repeatable question open for a seat now. */
    private final Map<Integer, Question> asked = new HashMap<>();
    /** The repeatable questions a seat last answered: the like one that follows may be repeated. */
    private final Map<Integer, Deque<Question>> recent = new HashMap<>();

    static Batch parse(JsonObject payload) throws JsonRequest.Invalid {
        JsonElement element = payload.get("batch");
        if (element == null || !element.isJsonObject()) {
            throw new JsonRequest.Invalid("payload.batch must be an object");
        }
        JsonObject batch = element.getAsJsonObject();
        JsonRequest.onlyFields(batch, FIELDS, "payload.batch.");
        String problem = "payload.batch.objects must be 1 to " + MAX_BATCH + " object ids, none twice";
        JsonElement listed = batch.get("objects");
        if (listed == null || !listed.isJsonArray() || listed.getAsJsonArray().isEmpty()
                || listed.getAsJsonArray().size() > MAX_BATCH) {
            throw new JsonRequest.Invalid(problem);
        }
        Set<String> objects = new LinkedHashSet<>();
        for (JsonElement item : listed.getAsJsonArray()) {
            if (!item.isJsonPrimitive() || !item.getAsJsonPrimitive().isString()) {
                throw new JsonRequest.Invalid(problem);
            }
            String id = item.getAsString();
            if (id.isEmpty() || id.length() > 64 || !objects.add(id)) {
                throw new JsonRequest.Invalid(problem);
            }
        }
        boolean declare = true;
        if (batch.has("declare")) {
            JsonElement value = batch.get("declare");
            if (!value.isJsonPrimitive() || !value.getAsJsonPrimitive().isBoolean()) {
                throw new JsonRequest.Invalid("payload.batch.declare must be true or false");
            }
            declare = value.getAsBoolean();
        }
        Follow then = null;
        if (batch.has("then")) {
            JsonElement value = batch.get("then");
            if (!value.isJsonObject()) {
                throw new JsonRequest.Invalid("payload.batch.then must be an object");
            }
            JsonObject follow = value.getAsJsonObject();
            JsonRequest.onlyFields(follow, FOLLOW_FIELDS, "payload.batch.then.");
            if (follow.size() != 1) {
                throw new JsonRequest.Invalid("payload.batch.then needs exactly one of object_id and seat");
            }
            if (follow.has("object_id")) {
                then = new Follow(JsonRequest.string(follow, "object_id", 64), null);
            } else {
                int seat = JsonRequest.integer(follow, "seat").intValueExact();
                if (seat < 0 || seat > 5) {
                    throw new JsonRequest.Invalid("payload.batch.then.seat must be a seat");
                }
                then = new Follow(null, seat);
            }
            if (!declare) {
                throw new JsonRequest.Invalid("payload.batch.then goes with a declaration, not a withdrawal");
            }
        }
        return new Batch(List.copyOf(objects), declare, then);
    }

    /**
     * A seat's batch at its open prompt: checked whole, then begun. Returns the first object's
     * option, which the seat's command answers the prompt with; the rest follow as the prompt
     * opens again ({@link #opened}).
     */
    synchronized String begin(int seat, int promptFor, Prompts.Prompt prompt, Batch batch) throws Refused {
        PromptView view = prompt.view();
        if (!DECLARATIONS.contains(view.kind())) {
            throw new Refused("Only attackers and blockers are declared in a batch");
        }
        String action = view.kind().equals("declare_attackers") ? "toggle_attacker" : "toggle_blocker";
        for (String object : batch.objects()) {
            PromptView.Option option = toggle(view, action, object);
            if (option == null) {
                throw new Refused("The prompt does not offer " + object + " to declare");
            }
            if (option.selected() == batch.declare()) {
                throw new Refused((option.label() == null ? object : option.label())
                    + (batch.declare() ? " is already declared" : " is not declared"));
            }
        }
        Pending pending = new Pending(view.kind(), promptFor, batch);
        String first = toggle(view, action, pending.left.poll()).id();
        pending.declared = 1;
        batches.put(seat, pending);
        return first;
    }

    /**
     * Game thread: a prompt has opened for the seat, with only the object on top of the stack
     * known ({@link #offer}; null with an empty stack).
     */
    synchronized Step opened(int seat, int promptFor, Prompts.Prompt prompt, int turn, Offer top) {
        return opened(seat, promptFor, prompt, turn, Table.of(top));
    }

    /**
     * Game thread: a prompt has opened for the seat. The engine's own answer to it, if the seat's
     * batch, one of its repeats or one of its yields gives one; else the seat is asked, and the
     * step says whether its answer may be repeated.
     *
     * @param turn  the game's turn
     * @param table what waits: the stack and the asked player's triggers ({@link #table})
     */
    synchronized Step opened(int seat, int promptFor, Prompts.Prompt prompt, int turn, Table table) {
        PromptView view = prompt.view();
        asked.remove(seat);
        Pending pending = batches.get(seat);
        if (pending != null) {
            return batchStep(seat, promptFor, view, pending);
        }
        Step repeated = repeatStep(seat, promptFor, prompt, turn, table);
        if (repeated != null && repeated.optionId() != null) {
            return repeated;
        }
        Step step = yieldStep(seat, promptFor, prompt, turn, table.top());
        if (step.optionId() != null) {
            return step;
        }
        String note = repeated != null ? repeated.note() : step.note();
        PromptView.Repeat offered = offered(seat, promptFor, prompt, table);
        return note == null && offered == null ? Step.ASK : new Step(null, note, null, offered);
    }

    private Step batchStep(int seat, int promptFor, PromptView view, Pending pending) {
        if (promptFor != pending.promptFor) {
            return ended(seat, pending, null);
        }
        boolean attackers = pending.kind.equals("declare_attackers");
        if (view.kind().equals(pending.kind)) {
            pending.asked = false;
            if (pending.left.isEmpty()) {
                batches.remove(seat);
                return Step.ASK;
            }
            String next = pending.left.peek();
            PromptView.Option option = toggle(view, attackers ? "toggle_attacker" : "toggle_blocker", next);
            if (option == null || option.selected() == pending.declare) {
                return ended(seat, pending, "one of them can no longer be " + (pending.declare ? "declared" : "withdrawn"));
            }
            pending.left.poll();
            pending.declared++;
            return new Step(option.id(), null, "batch", null);
        }
        // The question after a declaration: which defender an attacker attacks, which attacker a
        // blocker blocks.
        if (pending.declare && view.kind().equals(attackers ? "choose_defender" : "choose_target")) {
            if (pending.then == null) {
                // The seat's to answer, once: its answer goes to the rest.
                pending.asked = true;
                return Step.ASK;
            }
            for (PromptView.Option option : view.options()) {
                if (pending.then.is(option)) {
                    return new Step(option.id(), null, "batch", null);
                }
            }
            // The creature whose question it is stays undeclared: the seat answers for it.
            pending.declared--;
            return ended(seat, pending, "the " + (attackers ? "defender" : "attacker") + " named is not offered here");
        }
        pending.declared--;
        return ended(seat, pending, "the game asks something else first");
    }

    private Step ended(int seat, Pending pending, String why) {
        batches.remove(seat);
        if (why == null) {
            return Step.ASK;
        }
        String what = pending.kind.equals("declare_attackers") ? "attackers" : "blockers";
        return new Step(null, "The batch stopped after " + Math.max(0, pending.declared) + " of " + pending.total
            + " " + what + ": " + why + ".", null, null);
    }

    /**
     * Request thread: the seat has answered its open prompt itself. An answer to the question a
     * batch left to it goes to the rest of the batch; any other answer ends the batch. Anything
     * the seat does with priority but pass ends its repeats (v1.0.0).
     */
    synchronized void answered(int seat, PromptView view, String optionId) {
        PromptView.Option chosen = optionId == null ? null : view.options().stream()
            .filter(option -> option.id().equals(optionId)).findFirst().orElse(null);
        Question question = asked.remove(seat);
        if (question != null && question.promptId().equals(view.id())) {
            // The like question that follows may be repeated, though the engine sees no more waiting.
            Deque<Question> known = recent.computeIfAbsent(seat, key -> new ArrayDeque<>());
            known.removeIf(question::same);
            known.addFirst(question);
            while (known.size() > RECENT) {
                known.removeLast();
            }
        }
        if (view.kind().equals("priority") && chosen != null && acts(chosen.action())) {
            repeats.remove(seat);
            recent.remove(seat);
        }
        Pending pending = batches.get(seat);
        if (pending == null) {
            return;
        }
        if (pending.asked && chosen != null && (chosen.objectId() != null || chosen.seat() != null)) {
            pending.then = new Follow(chosen.objectId(), chosen.objectId() == null ? chosen.seat() : null);
            pending.asked = false;
            return;
        }
        batches.remove(seat);
    }

    /**
     * The yield a priority prompt may offer: for the object on top of the stack, if there is one.
     *
     * @param label what the yielding seat reads for it: its name as that seat sees it, never the
     *              name of an object hidden from the seat
     */
    static Offer offer(Game game, String label) {
        StackObject top = game.getStack().getFirstOrNull();
        return top == null ? null : new Offer(top.getControllerId(), sourceOf(top), ruleOf(top), label);
    }

    /** Request thread: the seat chose a priority prompt's yield, for this turn. */
    synchronized void yield(int seat, Prompts.Prompt prompt, Offer offer, int turn) {
        this.yield(seat, prompt, offer, turn, false);
    }

    /**
     * Request thread: the seat chose one of a priority prompt's yields.
     *
     * @param lasting until the seat stops it (v1.0.0), not for this turn only
     */
    synchronized void yield(int seat, Prompts.Prompt prompt, Offer offer, int turn, boolean lasting) {
        List<Yield> held = yields.computeIfAbsent(seat, key -> new ArrayList<>());
        held.removeIf(yield -> !yield.held(turn) || yield.covers(offer));
        while (held.size() >= MAX_STANDING) {
            held.remove(0);
        }
        held.add(new Yield(offer.controller(), offer.source(), offer.rule(), offer.label(), turn, decisions(prompt),
            lasting ? responses(prompt) : null));
    }

    /**
     * Request thread: the seat answers its open prompt with an option, for the rest of the like
     * questions too (v1.0.0). Checked against the prompt: only a target, a yes or no, or a trigger
     * put first is repeated, and a target or a yes or no only when asked for an object on the
     * stack. Returns the option, which the seat's command answers the prompt with.
     */
    synchronized String repeat(int seat, Prompts.Prompt prompt, String optionId, int turn) throws Refused {
        PromptView view = prompt.view();
        Question question = asked.get(seat);
        if (question == null || !question.promptId().equals(view.id())) {
            throw new Refused("This answer cannot be repeated: only a target, a yes or no, or the order of "
                + "triggers, asked for something on the stack");
        }
        PromptView.Option option = view.options().stream().filter(candidate -> candidate.id().equals(optionId))
            .findFirst().orElse(null);
        if (option == null) {
            throw new Refused("The prompt has no such option");
        }
        String says;
        if (view.kind().equals("order_triggers")) {
            if (!option.action().equals("put_first")) {
                throw new Refused("Only a trigger put first is repeated");
            }
            says = clip(option.label() == null ? "These triggers" : option.label()) + " first";
        } else {
            boolean target = view.kind().equals("choose_target");
            if (target ? !option.action().equals("choose") || option.selected()
                    || (option.objectId() == null && option.seat() == null)
                : !option.action().equals("yes") && !option.action().equals("no")) {
                throw new Refused(target ? "Only one target not yet chosen is repeated"
                    : "Only a yes or a no is repeated");
            }
            String answer = option.label() == null ? (target ? "The same target" : "The same answer") : option.label();
            String group = question.group().label();
            says = clip(answer) + " for " + (group == null || group.isEmpty() ? "these" : group);
        }
        List<Repeat> held = repeats.computeIfAbsent(seat, key -> new ArrayList<>());
        held.removeIf(repeat -> repeat.turn() != turn || (repeat.question().same(question)
            && (!repeat.order() || (Objects.equals(repeat.label(), option.label())
                && Objects.equals(repeat.optionSeat(), option.seat())))));
        while (held.size() >= MAX_STANDING) {
            held.remove(0);
        }
        Set<UUID> answered = new HashSet<>();
        if (question.topId() != null) {
            // The seat's own answer was this object's.
            answered.add(question.topId());
        }
        held.add(new Repeat(question, option.action(), prompt.code(optionId), option.label(), option.seat(), turn,
            says, answered));
        return optionId;
    }

    /**
     * The seat's repeats at a prompt that has opened: those that have run their course are
     * dropped, and one that answers this question answers it. Null when none has anything to say.
     */
    private Step repeatStep(int seat, int promptFor, Prompts.Prompt prompt, int turn, Table table) {
        List<Repeat> held = repeats.get(seat);
        if (held == null) {
            return null;
        }
        PromptView view = prompt.view();
        boolean own = promptFor == seat && view.forSeat() == null;
        boolean priority = own && view.kind().equals("priority");
        Offer top = table.top();
        // Run its course, without a word: another turn; none of its group left on the stack or
        // yet to be put there; and with the seat's priority, an order (everything is on the
        // stack) and a group with anything else on top of it, which is a response made since.
        held.removeIf(repeat -> repeat.turn() != turn
            || (repeat.order() ? priority : !table.holds(repeat.question().group())
                || (priority && !repeat.question().group().same(top))));
        if (held.isEmpty()) {
            repeats.remove(seat);
            return null;
        }
        if (!own || !REPEATABLE.contains(view.kind())) {
            return null;
        }
        Question now = question(view, promptFor, table);
        if (now == null) {
            return null;
        }
        for (Iterator<Repeat> each = held.iterator(); each.hasNext();) {
            Repeat repeat = each.next();
            if (!repeat.question().same(now)) {
                continue;
            }
            PromptView.Option option = repeat.option(prompt);
            if (option != null) {
                if (now.topId() != null && !repeat.answered().add(now.topId())) {
                    // The same object asks again: once an object, so this one is the seat's.
                    return null;
                }
                return new Step(option.id(), null, "repeat", null);
            }
            if (repeat.order()) {
                // No trigger of those words is left to order; another label's repeat may answer.
                each.remove();
                continue;
            }
            each.remove();
            return new Step(null, "No longer repeating \"" + repeat.says() + "\": that answer is not offered here.",
                null, null);
        }
        return null;
    }

    /**
     * Whether the seat, asked this prompt, may give its answer for the rest of the like
     * questions: where more of them wait, or where it has just answered the like.
     */
    private PromptView.Repeat offered(int seat, int promptFor, Prompts.Prompt prompt, Table table) {
        PromptView view = prompt.view();
        if (!REPEATABLE.contains(view.kind()) || promptFor != seat || view.forSeat() != null) {
            return null;
        }
        Question question = question(view, promptFor, table);
        if (question == null) {
            return null;
        }
        if (view.kind().equals("order_triggers")) {
            asked.put(seat, question);
            // Worth offering where two or more of the triggers say the same.
            Set<String> seen = new HashSet<>();
            for (PromptView.Option option : view.options()) {
                if (option.action().equals("put_first") && !seen.add(option.label() + "\n" + option.seat())) {
                    return new PromptView.Repeat(null);
                }
            }
            return null;
        }
        if (view.options().stream().anyMatch(PromptView.Option::selected)) {
            // A choice of several, part made: each is the seat's own.
            return null;
        }
        asked.put(seat, question);
        int more = table.more(question.group());
        if (more > 0) {
            return new PromptView.Repeat(more);
        }
        Deque<Question> known = recent.get(seat);
        return known != null && known.stream().anyMatch(question::same) ? new PromptView.Repeat(null) : null;
    }

    /** The question a prompt asks, as a repeat keeps it; null for one asked with an empty stack. */
    private static Question question(PromptView view, int promptFor, Table table) {
        if (view.kind().equals("order_triggers")) {
            return new Question(view.id(), promptFor, view.kind(), "", null, null, null);
        }
        Offer top = table.top();
        return top == null ? null
            : new Question(view.id(), promptFor, view.kind(), view.message(), view.detail(), top, table.topId());
    }

    /** Whether a priority prompt's choice does something: anything but a pass, a yield or mana. */
    private static boolean acts(String action) {
        return !action.startsWith("pass") && !action.startsWith("yield") && !action.equals("activate_mana");
    }

    private static String clip(String words) {
        return words.length() <= 60 ? words : words.substring(0, 57) + "...";
    }

    private Step yieldStep(int seat, int promptFor, Prompts.Prompt prompt, int turn, Offer top) {
        List<Yield> held = yields.get(seat);
        if (held == null) {
            return Step.ASK;
        }
        held.removeIf(yield -> !yield.held(turn));
        if (held.isEmpty()) {
            yields.remove(seat);
            return Step.ASK;
        }
        PromptView view = prompt.view();
        if (!view.kind().equals("priority") || promptFor != seat || view.forSeat() != null || top == null) {
            return Step.ASK;
        }
        Yield yield = held.stream().filter(candidate -> candidate.covers(top)).findFirst().orElse(null);
        if (yield == null) {
            return Step.ASK;
        }
        if (yield.lasting()) {
            // It outlasts the turn, so what the seat can do comes and goes: only a response it
            // did not have when it yielded ends it.
            if (!yield.responses().containsAll(responses(prompt))) {
                held.remove(yield);
                return new Step(null, "Your yield to " + yield.label()
                    + " has ended: you can do something you could not when you made it.", null, null);
            }
        } else if (!yield.decisions().equals(decisions(prompt))) {
            held.remove(yield);
            return new Step(null, "Your yield to " + yield.label() + " has ended: what you can do has changed.",
                null, null);
        }
        for (PromptView.Option option : view.options()) {
            if (option.action().equals("pass")) {
                return new Step(option.id(), null, "yield", null);
            }
        }
        return Step.ASK;
    }

    /**
     * Request thread: the seat cancels its passes, and with them its yields, the lasting ones too,
     * its repeats and its batch.
     */
    synchronized void cancel(int seat) {
        yields.remove(seat);
        batches.remove(seat);
        repeats.remove(seat);
        recent.remove(seat);
    }

    /** The seat is out of the game, or the game is over. */
    synchronized void forget(int seat) {
        cancel(seat);
        asked.remove(seat);
    }

    /** What the seat yields to now, for its view: each source's name. */
    synchronized List<String> yielding(int seat, int turn) {
        return standing(seat, turn).yields();
    }

    /**
     * The seat's standing instructions, for its view: what it yields to now, which of those
     * yields outlast the turn, and the answers it has given for the rest of a group.
     */
    synchronized Standing standing(int seat, int turn) {
        List<Yield> held = yields.getOrDefault(seat, List.of());
        List<Repeat> repeated = repeats.getOrDefault(seat, List.of());
        if (held.isEmpty() && repeated.isEmpty()) {
            return Standing.NONE;
        }
        return new Standing(held.stream().filter(yield -> yield.held(turn)).map(Yield::label).toList(),
            held.stream().filter(Yield::lasting).map(Yield::label).toList(),
            repeated.stream().filter(repeat -> repeat.turn() == turn).map(Repeat::says).toList());
    }

    /**
     * Game thread: what waits as a prompt opens for a player: the stack, the top first, and the
     * player's triggered abilities not yet on it.
     *
     * @param label what the asked seat reads for the object on top of the stack, as
     *              {@link #offer} takes it
     */
    static Table table(Game game, UUID asked, String label) {
        List<Offer> stack = new ArrayList<>();
        for (StackObject object : game.getStack()) {
            stack.add(new Offer(object.getControllerId(), sourceOf(object), ruleOf(object),
                stack.isEmpty() ? label : ""));
        }
        List<Offer> pending = new ArrayList<>();
        for (TriggeredAbility ability : game.getState().getTriggered(asked)) {
            String rule = ability.getRule();
            pending.add(new Offer(ability.getControllerId(), ability.getSourceId(), rule == null ? "" : rule, ""));
        }
        StackObject top = game.getStack().getFirstOrNull();
        return new Table(List.copyOf(stack), List.copyOf(pending), top == null ? null : top.getId());
    }

    /**
     * What the seat can do at a priority prompt, apart from passing: every choice but the passes
     * and the yields, as the journal would keep them. Two prompts with the same give the seat the
     * same things to do.
     */
    static String decisions(Prompts.Prompt prompt) {
        List<String> codes = new ArrayList<>();
        for (PromptView.Option option : prompt.view().options()) {
            if (!option.action().startsWith("pass") && !option.action().startsWith("yield")) {
                codes.add(option.action() + " " + prompt.code(option.id()));
            }
        }
        codes.sort(null);
        return String.join("\n", codes);
    }

    /**
     * The responses the seat has at a priority prompt (v1.0.0, for a lasting yield): every choice
     * that does something. Mana abilities are left out: mana alone is no response, and what it
     * pays for is a choice of its own.
     */
    static Set<String> responses(Prompts.Prompt prompt) {
        Set<String> codes = new HashSet<>();
        for (PromptView.Option option : prompt.view().options()) {
            if (acts(option.action())) {
                codes.add(option.action() + " " + prompt.code(option.id()));
            }
        }
        return Set.copyOf(codes);
    }

    private static PromptView.Option toggle(PromptView view, String action, String object) {
        for (PromptView.Option option : view.options()) {
            if (option.action().equals(action) && object.equals(option.objectId())) {
                return option;
            }
        }
        return null;
    }

    /** An ability's source; null for a spell, which is its own. */
    private static UUID sourceOf(StackObject object) {
        return object instanceof StackAbility ? object.getSourceId() : null;
    }

    /** What the object says: an ability's rule, or a spell's name (its copies are the same spell). */
    private static String ruleOf(StackObject object) {
        if (object instanceof StackAbility ability) {
            String rule = ability.getStackAbility() == null ? null : ability.getStackAbility().getRule();
            return rule == null ? "" : rule;
        }
        return "spell:" + (object instanceof Spell spell ? spell.getName() : object.getName());
    }
}
