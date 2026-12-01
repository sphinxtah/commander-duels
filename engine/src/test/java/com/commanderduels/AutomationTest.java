package com.commanderduels;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.junit.jupiter.api.Test;

/**
 * Batch declarations and yields (v0.9.12, {@link Automation}), and since v1.0.0 repeats and the
 * yields that outlast a turn, on prompts made by hand: what the engine answers for a seat, and
 * everything that makes it stop and ask the seat instead. The real games are in
 * {@link LargeBoardsTest}.
 */
class AutomationTest {
    private static final UUID ME = UUID.randomUUID();
    private static final UUID TREMORS = UUID.randomUUID();
    private static final Automation.Offer TRIGGER =
        new Automation.Offer(ME, TREMORS, "Whenever a creature enters, this deals 1 damage.", "Impact Tremors");

    /** A prompt of options: each "action", "action:object" or "action:object:selected". */
    private static Prompts.Prompt prompt(String kind, Integer forSeat, String... options) {
        List<PromptView.Option> shown = new ArrayList<>();
        Map<String, Prompts.Answer> answers = new LinkedHashMap<>();
        for (String option : options) {
            String[] parts = option.split(":");
            String id = String.valueOf(shown.size() + 1);
            String object = parts.length > 1 && !parts[1].isEmpty() ? parts[1] : null;
            shown.add(new PromptView.Option(id, parts[0], object, object, null,
                parts.length > 2 && parts[2].equals("selected")));
            // The same object is the same answer in every prompt, as a game's own ids are.
            answers.put(id, object == null ? new Prompts.BooleanAnswer(true)
                : new Prompts.UuidAnswer(UUID.nameUUIDFromBytes(object.getBytes())));
        }
        return new Prompts.Prompt(new PromptView(UUID.randomUUID().toString(), kind, "", null, shown, null, null,
            null, forSeat, null), answers, null);
    }

    private static Prompts.Prompt priority(String... playable) {
        List<String> options = new ArrayList<>(List.of("pass", "pass_until_stack_resolved", "yield:top"));
        options.addAll(List.of(playable));
        return prompt("priority", null, options.toArray(String[]::new));
    }

    private static String actionOf(Prompts.Prompt prompt, Automation.Step step) {
        return prompt.view().options().stream().filter(option -> option.id().equals(step.optionId()))
            .map(PromptView.Option::action).findFirst().orElse(null);
    }

    @Test
    void aYieldPassesWhileTheSameSourceIsOnTopAndTheSeatCanDoWhatItCould() {
        var automation = new Automation();
        Prompts.Prompt asked = priority("cast:bolt", "activate_mana:mountain");
        automation.yield(0, asked, TRIGGER, 3);
        assertEquals(List.of("Impact Tremors"), automation.yielding(0, 3));

        // The same ability of the same source on top again, and nothing new to do: the engine passes.
        Prompts.Prompt again = priority("activate_mana:mountain", "cast:bolt");
        Automation.Step step = automation.opened(0, 0, again, 3, TRIGGER);
        assertEquals("pass", actionOf(again, step));
        assertTrue(step.yielded());
        assertNull(step.note());

        // Something else on top is the seat's to answer, and leaves the yield as it is.
        var other = new Automation.Offer(UUID.randomUUID(), null, "spell:Lightning Bolt", "Lightning Bolt");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, again, 3, other));
        var sameWordsOtherSource = new Automation.Offer(ME, UUID.randomUUID(), TRIGGER.rule(), "Impact Tremors");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, again, 3, sameWordsOtherSource));
        var otherController = new Automation.Offer(UUID.randomUUID(), TREMORS, TRIGGER.rule(), "Impact Tremors");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, again, 3, otherController));
        assertEquals("pass", actionOf(again, automation.opened(0, 0, again, 3, TRIGGER)));

        // Never with an empty stack, for another kind of question, or for a player whose turn the
        // seat controls.
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, again, 3, (Automation.Offer) null));
        assertEquals(Automation.Step.ASK,
            automation.opened(0, 0, prompt("yes_no", null, "yes", "no"), 3, TRIGGER));
        assertEquals(Automation.Step.ASK, automation.opened(0, 1, again, 3, TRIGGER));
        assertEquals(Automation.Step.ASK,
            automation.opened(0, 0, prompt("priority", 1, "pass", "cast:bolt", "activate_mana:mountain"), 3, TRIGGER));
        // Another seat has no yield.
        assertEquals(Automation.Step.ASK, automation.opened(1, 1, again, 3, TRIGGER));
        assertEquals(List.of(), automation.yielding(1, 3));
    }

    @Test
    void aYieldEndsWhenWhatTheSeatCanDoChanges() {
        var automation = new Automation();
        automation.yield(0, priority("cast:bolt"), TRIGGER, 3);

        // A card drawn: a second spell to cast. The seat is asked, and told why.
        Prompts.Prompt more = priority("cast:bolt", "cast:shock");
        Automation.Step stopped = automation.opened(0, 0, more, 3, TRIGGER);
        assertNull(stopped.optionId());
        assertEquals("Your yield to Impact Tremors has ended: what you can do has changed.", stopped.note());
        // It is gone: the prompt it was made at would no longer be passed.
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, priority("cast:bolt"), 3, TRIGGER));
        assertEquals(List.of(), automation.yielding(0, 3));

        // Less to do is a change too: the spell is no longer castable.
        automation.yield(0, priority("cast:bolt"), TRIGGER, 3);
        assertNotNull(automation.opened(0, 0, priority(), 3, TRIGGER).note());
        // The passes a prompt offers are not what the seat can do: the stack's own pass comes and goes.
        automation.yield(0, priority("cast:bolt"), TRIGGER, 3);
        Prompts.Prompt fewerPasses = prompt("priority", null, "pass", "cast:bolt");
        assertEquals("pass", actionOf(fewerPasses, automation.opened(0, 0, fewerPasses, 3, TRIGGER)));
    }

    @Test
    void aYieldEndsWithItsTurnAndWhenPassesAreCancelled() {
        var automation = new Automation();
        Prompts.Prompt asked = priority("cast:bolt");
        automation.yield(0, asked, TRIGGER, 3);
        assertEquals(List.of(), automation.yielding(0, 4));
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, asked, 4, TRIGGER));
        // Not brought back by the turn's number coming round in the same call order.
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, asked, 3, TRIGGER));

        automation.yield(0, asked, TRIGGER, 5);
        automation.cancel(0);
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, asked, 5, TRIGGER));

        // Yielding to the same thing twice keeps one yield, with what the seat can do now.
        automation.yield(0, asked, TRIGGER, 6);
        automation.yield(0, priority("cast:bolt", "cast:shock"), TRIGGER, 6);
        assertEquals(List.of("Impact Tremors"), automation.yielding(0, 6));
        Prompts.Prompt now = priority("cast:bolt", "cast:shock");
        assertEquals("pass", actionOf(now, automation.opened(0, 0, now, 6, TRIGGER)));
    }

    private static Prompts.Prompt attackers(String... options) {
        List<String> all = new ArrayList<>(List.of(options));
        all.add("all_attack");
        all.add("done");
        return prompt("declare_attackers", null, all.toArray(String[]::new));
    }

    @Test
    void aBatchIsCheckedWholeBeforeAnyOfItIsDeclared() {
        var automation = new Automation();
        Prompts.Prompt open = attackers("toggle_attacker:a", "toggle_attacker:b", "toggle_attacker:c:selected");
        var refused = assertThrows(Automation.Refused.class, () -> automation.begin(0, 0, open,
            new Automation.Batch(List.of("a", "x"), true, null)));
        assertEquals("The prompt does not offer x to declare", refused.getMessage());
        assertEquals("c is already declared", assertThrows(Automation.Refused.class, () -> automation.begin(0, 0, open,
            new Automation.Batch(List.of("a", "c"), true, null))).getMessage());
        assertEquals("a is not declared", assertThrows(Automation.Refused.class, () -> automation.begin(0, 0, open,
            new Automation.Batch(List.of("c", "a"), false, null))).getMessage());
        // Done and All attack are not creatures to declare, and a batch is for declarations only.
        assertThrows(Automation.Refused.class, () -> automation.begin(0, 0, open,
            new Automation.Batch(List.of("done"), true, null)));
        assertEquals("Only attackers and blockers are declared in a batch", assertThrows(Automation.Refused.class,
            () -> automation.begin(0, 0, priority("cast:a"), new Automation.Batch(List.of("a"), true, null)))
            .getMessage());
        // Nothing was begun: the next prompt is the seat's.
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, open, 3, (Automation.Offer) null));
    }

    @Test
    void aBatchDeclaresEachInTurnAndLeavesDoneToTheSeat() throws Exception {
        var automation = new Automation();
        Prompts.Prompt first = attackers("toggle_attacker:a", "toggle_attacker:b", "toggle_attacker:c");
        String begun = automation.begin(0, 0, first, new Automation.Batch(List.of("b", "c", "a"), true, null));
        assertEquals("b", first.view().options().get(Integer.parseInt(begun) - 1).objectId());

        Prompts.Prompt second = attackers("toggle_attacker:a", "toggle_attacker:b:selected", "toggle_attacker:c");
        Automation.Step step = automation.opened(0, 0, second, 3, (Automation.Offer) null);
        assertEquals("c", second.view().options().get(Integer.parseInt(step.optionId()) - 1).objectId());
        assertFalse(step.yielded());

        Prompts.Prompt third =
            attackers("toggle_attacker:a", "toggle_attacker:b:selected", "toggle_attacker:c:selected");
        step = automation.opened(0, 0, third, 3, (Automation.Offer) null);
        assertEquals("a", third.view().options().get(Integer.parseInt(step.optionId()) - 1).objectId());

        // All three are declared: the prompt, with Done, is the seat's.
        Prompts.Prompt last = attackers("toggle_attacker:a:selected", "toggle_attacker:b:selected",
            "toggle_attacker:c:selected");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, last, 3, (Automation.Offer) null));
        // And the batch is over: the prompt opening again is answered by nobody.
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, first, 3, (Automation.Offer) null));

        // A withdrawal takes declared attackers back the same way.
        String withdrawn = automation.begin(0, 0, last, new Automation.Batch(List.of("a", "b"), false, null));
        assertEquals("a", last.view().options().get(Integer.parseInt(withdrawn) - 1).objectId());
        Prompts.Prompt after = attackers("toggle_attacker:a", "toggle_attacker:b:selected", "toggle_attacker:c:selected");
        step = automation.opened(0, 0, after, 3, (Automation.Offer) null);
        assertEquals("b", after.view().options().get(Integer.parseInt(step.optionId()) - 1).objectId());
    }

    @Test
    void aBatchAnswersTheQuestionAfterADeclarationOrAsksTheSeatOnce() throws Exception {
        Prompts.Prompt open = attackers("toggle_attacker:a", "toggle_attacker:b", "toggle_attacker:c");
        Prompts.Prompt whom = new Prompts.Prompt(new PromptView(UUID.randomUUID().toString(), "choose_defender", "",
            null, List.of(new PromptView.Option("1", "choose", "Human 2", null, 1, false),
                new PromptView.Option("2", "choose", "Human 3", null, 2, false),
                new PromptView.Option("3", "choose", "Jace", "jace", null, false)), null, null, null, null, null),
            Map.of("1", new Prompts.UuidAnswer(UUID.randomUUID()), "2", new Prompts.UuidAnswer(UUID.randomUUID()),
                "3", new Prompts.UuidAnswer(UUID.randomUUID())), null);
        Prompts.Prompt one = attackers("toggle_attacker:a:selected", "toggle_attacker:b", "toggle_attacker:c");

        // With the answer in the batch: a player by seat, or an object.
        var automation = new Automation();
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b"), true, new Automation.Follow(null, 2)));
        assertEquals("2", automation.opened(0, 0, whom, 3, (Automation.Offer) null).optionId());
        assertEquals("b", one.view().options().get(
            Integer.parseInt(automation.opened(0, 0, one, 3, (Automation.Offer) null).optionId()) - 1).objectId());
        assertEquals("2", automation.opened(0, 0, whom, 3, (Automation.Offer) null).optionId());
        automation.cancel(0);
        automation.begin(0, 0, open, new Automation.Batch(List.of("a"), true, new Automation.Follow("jace", null)));
        assertEquals("3", automation.opened(0, 0, whom, 3, (Automation.Offer) null).optionId());
        automation.cancel(0);

        // An answer the question does not offer ends the batch there, and says so.
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b"), true, new Automation.Follow(null, 5)));
        Automation.Step stopped = automation.opened(0, 0, whom, 3, (Automation.Offer) null);
        assertNull(stopped.optionId());
        assertEquals("The batch stopped after 0 of 2 attackers: the defender named is not offered here.",
            stopped.note());
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, one, 3, (Automation.Offer) null));

        // With no answer: the seat is asked once, and its answer goes to the rest.
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b", "c"), true, null));
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, whom, 3, (Automation.Offer) null));
        automation.answered(0, whom.view(), "1");
        assertEquals("b", one.view().options().get(
            Integer.parseInt(automation.opened(0, 0, one, 3, (Automation.Offer) null).optionId()) - 1).objectId());
        assertEquals("1", automation.opened(0, 0, whom, 3, (Automation.Offer) null).optionId());
    }

    @Test
    void aBatchEndsWhenTheGameAsksSomethingElseOrTheSeatAnswersItself() throws Exception {
        Prompts.Prompt open = attackers("toggle_attacker:a", "toggle_attacker:b", "toggle_attacker:c");
        var automation = new Automation();

        // A cost to pay, say: the question is the seat's, and the batch is over.
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b", "c"), true, null));
        Automation.Step stopped = automation.opened(0, 0, prompt("yes_no", null, "yes", "no"), 3, (Automation.Offer) null);
        assertNull(stopped.optionId());
        assertEquals("The batch stopped after 0 of 3 attackers: the game asks something else first.", stopped.note());
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, open, 3, (Automation.Offer) null));

        // One of them is no longer offered (it left the battlefield, or cannot attack after all).
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b", "c"), true, null));
        Prompts.Prompt without = attackers("toggle_attacker:a:selected", "toggle_attacker:c");
        stopped = automation.opened(0, 0, without, 3, (Automation.Offer) null);
        assertEquals("The batch stopped after 1 of 3 attackers: one of them can no longer be declared.",
            stopped.note());

        // The seat's own answer to the declaration (a toggle by hand, Done) ends it.
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b", "c"), true, null));
        Prompts.Prompt one = attackers("toggle_attacker:a:selected", "toggle_attacker:b", "toggle_attacker:c");
        automation.answered(0, one.view(), "5");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, one, 3, (Automation.Offer) null));

        // A prompt for another player (a turn the seat controls) is not the batch's.
        automation.begin(0, 0, open, new Automation.Batch(List.of("a", "b"), true, null));
        assertEquals(Automation.Step.ASK, automation.opened(0, 1, one, 3, (Automation.Offer) null));
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, one, 3, (Automation.Offer) null));
    }

    @Test
    void aBatchsPayloadIsParsedStrictly() throws Exception {
        String head = "{\"v\":1,\"game_id\":\"" + ME + "\",\"action_id\":\"" + UUID.randomUUID()
            + "\",\"expected_revision\":4,\"prompt_id\":\"" + UUID.randomUUID()
            + "\",\"type\":\"submit_choice\",\"payload\":";
        SeatCommand parsed = SeatCommand.parse(head + "{\"batch\":{\"objects\":[\"a\",\"b\"],\"then\":{\"seat\":2}}}}",
            ME.toString());
        assertEquals(new Automation.Batch(List.of("a", "b"), true, new Automation.Follow(null, 2)), parsed.batch());
        assertNull(parsed.optionId());
        SeatCommand withdrawal = SeatCommand.parse(head + "{\"batch\":{\"objects\":[\"a\"],\"declare\":false}}}",
            ME.toString());
        assertFalse(withdrawal.batch().declare());
        // The batch is part of what a retried command must repeat.
        assertFalse(parsed.fingerprint().equals(withdrawal.fingerprint()));

        for (String bad : List.of(
                "{\"batch\":{\"objects\":[]}}",
                "{\"batch\":{\"objects\":[\"a\",\"a\"]}}",
                "{\"batch\":{\"objects\":[1]}}",
                "{\"batch\":{\"objects\":\"a\"}}",
                "{\"batch\":{}}",
                "{\"batch\":[\"a\"]}",
                "{\"batch\":{\"objects\":[\"a\"],\"confirm\":true}}",
                "{\"batch\":{\"objects\":[\"a\"],\"declare\":\"yes\"}}",
                "{\"batch\":{\"objects\":[\"a\"],\"then\":{}}}",
                "{\"batch\":{\"objects\":[\"a\"],\"then\":{\"seat\":9}}}",
                "{\"batch\":{\"objects\":[\"a\"],\"then\":{\"seat\":1,\"object_id\":\"b\"}}}",
                "{\"batch\":{\"objects\":[\"a\"],\"declare\":false,\"then\":{\"seat\":1}}}",
                "{\"batch\":{\"objects\":[\"a\"]},\"option_id\":\"1\"}")) {
            assertThrows(JsonRequest.Invalid.class, () -> SeatCommand.parse(head + bad + "}", ME.toString()), bad);
        }
        StringBuilder many = new StringBuilder("{\"batch\":{\"objects\":[");
        for (int index = 0; index <= Automation.MAX_BATCH; index++) {
            many.append(index == 0 ? "" : ",").append("\"o").append(index).append('"');
        }
        assertThrows(JsonRequest.Invalid.class,
            () -> SeatCommand.parse(head + many + "]}}}", ME.toString()));
    }

    private static final UUID SURGE = UUID.randomUUID();
    private static final Automation.Offer SURGE_TRIGGER = new Automation.Offer(ME, SURGE,
        "Whenever a creature you control enters, it deals damage equal to its power to any target.", "Warstorm Surge");

    /** The stack, the top first, and the asked player's triggers yet to be put on it. */
    private static Automation.Table table(List<Automation.Offer> stack, Automation.Offer... pending) {
        return new Automation.Table(stack, List.of(pending));
    }

    private static String idOf(Prompts.Prompt prompt, String action, String object) {
        return prompt.view().options().stream()
            .filter(option -> option.action().equals(action) && java.util.Objects.equals(object, option.objectId()))
            .findFirst().orElseThrow().id();
    }

    private static Prompts.Prompt target(String... objects) {
        return prompt("choose_target", null, java.util.Arrays.stream(objects).map(object -> "choose:" + object)
            .toArray(String[]::new));
    }

    @Test
    void aRepeatGivesTheSameAnswerToTheRestOfAGroup() throws Exception {
        var automation = new Automation();
        // Three Warstorm Surge triggers: one on the stack choosing its target, two yet to be put there.
        Prompts.Prompt first = target("bob", "bear");
        Automation.Step asked = automation.opened(0, 0, first, 3,
            table(List.of(SURGE_TRIGGER), SURGE_TRIGGER, SURGE_TRIGGER));
        assertNull(asked.optionId());
        assertEquals(new PromptView.Repeat(2), asked.repeat(), "two more of them wait");

        String bob = idOf(first, "choose", "bob");
        assertEquals(bob, automation.repeat(0, first, bob, 3));
        automation.answered(0, first.view(), bob);
        assertEquals(List.of("bob for Warstorm Surge"), automation.standing(0, 3).repeats());

        // The second asks the same of the same source: answered, whatever order its options come in.
        Prompts.Prompt second = target("bear", "bob");
        Automation.Step step = automation.opened(0, 0, second, 3,
            table(List.of(SURGE_TRIGGER, SURGE_TRIGGER), SURGE_TRIGGER));
        assertEquals(idOf(second, "choose", "bob"), step.optionId());
        assertEquals("repeat", step.automatic());
        assertFalse(step.yielded());

        // Only that question. Another kind of question for the same object, the same question for
        // another source, and another player's question are the seat's, and leave the repeat.
        var waiting = table(List.of(SURGE_TRIGGER, SURGE_TRIGGER), SURGE_TRIGGER);
        assertNull(automation.opened(0, 0, prompt("yes_no", null, "yes", "no"), 3, waiting).optionId());
        var other = new Automation.Offer(ME, UUID.randomUUID(), SURGE_TRIGGER.rule(), "Warstorm Surge");
        assertNull(automation.opened(0, 0, target("bob", "bear"), 3,
            table(List.of(other, SURGE_TRIGGER, SURGE_TRIGGER))).optionId());
        assertNull(automation.opened(0, 1, target("bob", "bear"), 3, waiting).optionId());
        assertNull(automation.opened(0, 0, prompt("choose_target", 1, "choose:bob", "choose:bear"), 3, waiting)
            .optionId(), "never for a player whose turn the seat controls");
        assertNull(automation.opened(1, 1, target("bob", "bear"), 3, waiting).optionId(), "another seat has none");
        assertEquals(List.of("bob for Warstorm Surge"), automation.standing(0, 3).repeats());

        // The third cannot give that answer (the target left): the seat is asked, and told why,
        // and the repeat is over.
        Prompts.Prompt third = target("bear", "wolf");
        Automation.Step stopped = automation.opened(0, 0, third, 3, table(List.of(SURGE_TRIGGER, SURGE_TRIGGER)));
        assertNull(stopped.optionId());
        assertEquals("No longer repeating \"bob for Warstorm Surge\": that answer is not offered here.",
            stopped.note());
        assertEquals(new PromptView.Repeat(1), stopped.repeat(), "the seat may repeat its new answer");
        assertEquals(List.of(), automation.standing(0, 3).repeats());
    }

    @Test
    void aRepeatIsForItsGroupAndItsTurnOnly() throws Exception {
        var automation = new Automation();
        Prompts.Prompt first = target("bob", "bear");
        var two = table(List.of(SURGE_TRIGGER), SURGE_TRIGGER);
        Runnable repeatBob = () -> {
            try {
                automation.opened(0, 0, first, 3, two);
                automation.repeat(0, first, idOf(first, "choose", "bob"), 3);
                automation.answered(0, first.view(), idOf(first, "choose", "bob"));
            } catch (Automation.Refused refused) {
                throw new IllegalStateException(refused);
            }
        };

        // None of the group is left on the stack or waiting: it has run its course, without a word.
        repeatBob.run();
        var bolt = new Automation.Offer(UUID.randomUUID(), null, "spell:Lightning Bolt", "Lightning Bolt");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, prompt("yes_no", null, "yes", "no"), 3,
            table(List.of(bolt))));
        assertEquals(List.of(), automation.standing(0, 3).repeats());
        // So a like trigger later in the turn is the seat's to answer again.
        assertNull(automation.opened(0, 0, target("bob", "bear"), 3, table(List.of(SURGE_TRIGGER))).optionId());

        // Priority with one of the group on top of the stack leaves it; passing does too.
        repeatBob.run();
        Prompts.Prompt mine = priority("cast:bolt");
        var resolving = table(List.of(SURGE_TRIGGER, SURGE_TRIGGER));
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, mine, 3, resolving));
        automation.answered(0, mine.view(), idOf(mine, "pass", null));
        assertEquals(1, automation.standing(0, 3).repeats().size());
        // Doing anything there but pass ends it: the seat acts for itself.
        automation.opened(0, 0, mine, 3, resolving);
        automation.answered(0, mine.view(), idOf(mine, "cast", "bolt"));
        assertEquals(List.of(), automation.standing(0, 3).repeats());

        // Priority with anything else on top, a response made since, ends it.
        repeatBob.run();
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, mine, 3, table(List.of(bolt, SURGE_TRIGGER))));
        assertEquals(List.of(), automation.standing(0, 3).repeats());
        assertNull(automation.opened(0, 0, target("bob", "bear"), 3, resolving).optionId());

        // The end of the turn ends it, and so does cancelling the seat's passes.
        repeatBob.run();
        assertEquals(List.of(), automation.standing(0, 4).repeats());
        assertNull(automation.opened(0, 0, target("bob", "bear"), 4, resolving).optionId());
        repeatBob.run();
        automation.cancel(0);
        assertNull(automation.opened(0, 0, target("bob", "bear"), 3, resolving).optionId());
    }

    @Test
    void aRepeatAnswersOnceForEachObjectOfTheStack() throws Exception {
        var automation = new Automation();
        UUID first = UUID.randomUUID();
        UUID second = UUID.randomUUID();
        var resolving = new Automation.Table(List.of(SURGE_TRIGGER, SURGE_TRIGGER), List.of(), first);
        Prompts.Prompt may = prompt("yes_no", null, "yes", "no");
        automation.opened(0, 0, may, 3, resolving);
        automation.repeat(0, may, idOf(may, "yes", null), 3);
        automation.answered(0, may.view(), idOf(may, "yes", null));
        // The same object asks the same again (an effect that offers to repeat itself): that is
        // the seat's to answer, or a repeated yes would run for ever.
        assertNull(automation.opened(0, 0, prompt("yes_no", null, "yes", "no"), 3, resolving).optionId());
        // The next object of the group is answered, and it too once.
        var next = new Automation.Table(List.of(SURGE_TRIGGER), List.of(), second);
        Prompts.Prompt third = prompt("yes_no", null, "yes", "no");
        assertEquals("yes", actionOf(third, automation.opened(0, 0, third, 3, next)));
        assertNull(automation.opened(0, 0, prompt("yes_no", null, "yes", "no"), 3, next).optionId());
        assertEquals(1, automation.standing(0, 3).repeats().size());
    }

    @Test
    void aRepeatIsOfferedWhereMoreWaitOrTheLikeWasJustAnswered() throws Exception {
        var automation = new Automation();
        // One trigger, nothing like it waiting: the answer is the seat's alone, and no repeat is offered.
        Prompts.Prompt alone = target("bob", "bear");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, alone, 3, table(List.of(SURGE_TRIGGER))));
        automation.answered(0, alone.view(), idOf(alone, "choose", "bob"));
        // The like question again, though the engine counted none: a copy made since. It may be repeated.
        Prompts.Prompt again = target("bob", "bear");
        Automation.Step asked = automation.opened(0, 0, again, 3, table(List.of(SURGE_TRIGGER)));
        assertEquals(new PromptView.Repeat(null), asked.repeat());
        // A yes or no is repeated as a target is.
        Prompts.Prompt may = prompt("yes_no", null, "yes", "no");
        Automation.Step offered = automation.opened(0, 0, may, 3, table(List.of(SURGE_TRIGGER, SURGE_TRIGGER)));
        assertEquals(new PromptView.Repeat(1), offered.repeat());
        automation.repeat(0, may, idOf(may, "no", null), 3);
        automation.answered(0, may.view(), idOf(may, "no", null));
        Prompts.Prompt next = prompt("yes_no", null, "yes", "no");
        Automation.Step step = automation.opened(0, 0, next, 3, table(List.of(SURGE_TRIGGER)));
        assertEquals("no", actionOf(next, step));

        // Not with an empty stack, not for a controlled player, not for a choice of several part made.
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, target("bob"), 3, table(List.of())));
        assertEquals(Automation.Step.ASK, automation.opened(0, 0,
            prompt("choose_target", 1, "choose:bob", "choose:bear"), 3,
            table(List.of(SURGE_TRIGGER), SURGE_TRIGGER)));
        assertEquals(Automation.Step.ASK, automation.opened(0, 0,
            prompt("choose_target", null, "choose:bob:selected", "choose:bear", "done"), 3,
            table(List.of(SURGE_TRIGGER), SURGE_TRIGGER)));
    }

    @Test
    void onlyAnAnswerThatCanBeGivenAgainIsRepeated() {
        var automation = new Automation();
        var two = table(List.of(SURGE_TRIGGER), SURGE_TRIGGER);
        // A priority prompt has nothing to repeat, nor has a target chosen with an empty stack.
        Prompts.Prompt mine = priority("cast:bolt");
        automation.opened(0, 0, mine, 3, two);
        assertThrows(Automation.Refused.class, () -> automation.repeat(0, mine, idOf(mine, "pass", null), 3));
        Prompts.Prompt empty = target("bob", "bear");
        automation.opened(0, 0, empty, 3, table(List.of()));
        assertThrows(Automation.Refused.class, () -> automation.repeat(0, empty, idOf(empty, "choose", "bob"), 3));
        // Of a target prompt, only a target; of a yes or no, only a yes or a no; and only an option it has.
        Prompts.Prompt optional = prompt("choose_target", null, "choose:bob", "done");
        automation.opened(0, 0, optional, 3, two);
        assertEquals("Only one target not yet chosen is repeated", assertThrows(Automation.Refused.class,
            () -> automation.repeat(0, optional, idOf(optional, "done", null), 3)).getMessage());
        assertEquals("The prompt has no such option", assertThrows(Automation.Refused.class,
            () -> automation.repeat(0, optional, "99", 3)).getMessage());
        // A prompt that is not the one open for the seat.
        assertThrows(Automation.Refused.class, () -> automation.repeat(0, target("bob"), "1", 3));
        assertEquals(List.of(), automation.standing(0, 3).repeats());
    }

    @Test
    void aRepeatedOrderPutsTheTriggersOfOneLabelFirst() throws Exception {
        var automation = new Automation();
        // Two kinds of trigger wait, two of each: XMage orders like triggers itself only when all are alike.
        Prompts.Prompt order = prompt("order_triggers", null, "put_first:surge", "put_first:tremors",
            "put_first:surge", "put_first:tremors");
        Automation.Step asked = automation.opened(0, 0, order, 3, table(List.of()));
        assertEquals(new PromptView.Repeat(null), asked.repeat());
        String surge = idOf(order, "put_first", "surge");
        automation.repeat(0, order, surge, 3);
        automation.answered(0, order.view(), surge);
        assertEquals(List.of("surge first"), automation.standing(0, 3).repeats());

        // The trigger put first asks its own question in between, which is the seat's.
        assertNull(automation.opened(0, 0, target("bob", "bear"), 3, table(List.of(SURGE_TRIGGER))).optionId());
        // The next order: the other of those words goes first.
        Prompts.Prompt next = prompt("order_triggers", null, "put_first:tremors", "put_first:surge",
            "put_first:tremors");
        Automation.Step step = automation.opened(0, 0, next, 3, table(List.of(SURGE_TRIGGER)));
        assertEquals(idOf(next, "put_first", "surge"), step.optionId());
        assertEquals("repeat", step.automatic());
        // None of those words is left: the seat orders the rest, and the repeat is over.
        Prompts.Prompt rest = prompt("order_triggers", null, "put_first:tremors", "put_first:tremors");
        assertNull(automation.opened(0, 0, rest, 3, table(List.of(SURGE_TRIGGER, SURGE_TRIGGER))).optionId());
        assertEquals(List.of(), automation.standing(0, 3).repeats());

        // Once the seat has priority everything is on the stack: an order left over is dropped.
        automation.opened(0, 0, order, 3, table(List.of()));
        automation.repeat(0, order, surge, 3);
        automation.answered(0, order.view(), surge);
        automation.opened(0, 0, priority("cast:bolt"), 3, table(List.of(SURGE_TRIGGER)));
        assertEquals(List.of(), automation.standing(0, 3).repeats());
        // Only a trigger put first is repeated; a single trigger of each label is offered no repeat.
        Prompts.Prompt single = prompt("order_triggers", null, "put_first:surge", "put_first:tremors");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, single, 3, table(List.of())));
    }

    @Test
    void aLastingYieldOutlastsTheTurnUntilTheSeatGainsAResponse() {
        var automation = new Automation();
        Prompts.Prompt asked = priority("cast:bolt", "activate:prodigal");
        automation.yield(0, asked, TRIGGER, 3, true);
        assertEquals(List.of("Impact Tremors"), automation.standing(0, 3).lasting());

        // Turns later, with less to do and with mana it did not have: the engine still passes.
        Prompts.Prompt later = priority("cast:bolt", "activate_mana:mountain", "activate_mana:island");
        Automation.Step step = automation.opened(0, 0, later, 7, TRIGGER);
        assertEquals("pass", actionOf(later, step));
        assertTrue(step.yielded());
        assertEquals(List.of("Impact Tremors"), automation.standing(0, 7).yields());
        assertEquals(List.of("Impact Tremors"), automation.standing(0, 7).lasting());
        Prompts.Prompt nothing = priority();
        assertEquals("pass", actionOf(nothing, automation.opened(0, 0, nothing, 8, TRIGGER)));
        // Anything else on top of the stack is still the seat's to answer.
        var other = new Automation.Offer(UUID.randomUUID(), null, "spell:Lightning Bolt", "Lightning Bolt");
        assertEquals(Automation.Step.ASK, automation.opened(0, 0, later, 8, other));

        // A response it did not have when it yielded: a spell it can now cast. The seat is asked.
        Prompts.Prompt more = priority("cast:bolt", "cast:shock");
        Automation.Step stopped = automation.opened(0, 0, more, 9, TRIGGER);
        assertNull(stopped.optionId());
        assertEquals("Your yield to Impact Tremors has ended: you can do something you could not when you made it.",
            stopped.note());
        assertEquals(List.of(), automation.standing(0, 9).yields());

        // A yield of one turn beside a lasting one: the turn's end ends only the first.
        var tremors = new Automation.Offer(ME, UUID.randomUUID(), "Whenever a creature dies.", "Blood Artist");
        automation.yield(0, asked, TRIGGER, 3, true);
        automation.yield(0, asked, tremors, 3);
        assertEquals(List.of("Impact Tremors", "Blood Artist"), automation.standing(0, 3).yields());
        assertEquals(List.of("Impact Tremors"), automation.standing(0, 4).yields());
        // Yielding to it again for the turn only replaces the lasting yield.
        automation.yield(0, asked, TRIGGER, 4);
        assertEquals(List.of(), automation.standing(0, 4).lasting());
        assertEquals(List.of(), automation.standing(0, 5).yields());
        // Cancelling the seat's passes ends a lasting yield too.
        automation.yield(0, asked, TRIGGER, 5, true);
        automation.cancel(0);
        assertEquals(Automation.Standing.NONE, automation.standing(0, 5));
    }

    @Test
    void aRepeatIsParsedFromItsCommand() throws Exception {
        String head = "{\"v\":1,\"game_id\":\"" + ME + "\",\"action_id\":\"" + UUID.randomUUID()
            + "\",\"expected_revision\":4,\"prompt_id\":\"" + UUID.randomUUID()
            + "\",\"type\":\"submit_choice\",\"payload\":";
        SeatCommand parsed = SeatCommand.parse(head + "{\"repeat\":{\"option_id\":\"3\"}}}", ME.toString());
        assertEquals("3", parsed.repeat());
        assertNull(parsed.optionId());
        assertNull(parsed.batch());
        // It is part of what a retried command must repeat: the same option alone is another command.
        SeatCommand plain = SeatCommand.parse(head + "{\"option_id\":\"3\"}}", ME.toString());
        assertNull(plain.repeat());
        assertFalse(parsed.fingerprint().equals(plain.fingerprint()));
        for (String bad : List.of(
                "{\"repeat\":\"3\"}",
                "{\"repeat\":{}}",
                "{\"repeat\":{\"option_id\":3}}",
                "{\"repeat\":{\"option_id\":\"3\",\"for\":\"all\"}}",
                "{\"repeat\":{\"option_id\":\"3\"},\"option_id\":\"3\"}")) {
            assertThrows(JsonRequest.Invalid.class, () -> SeatCommand.parse(head + bad + "}", ME.toString()), bad);
        }
    }
}
