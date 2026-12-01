package com.commanderduels;

import java.util.List;

/**
 * A typed choice for one seat. Every XMage request becomes a new prompt with a fresh id, and the
 * seat answers with one option id, for assign_amounts and choose_amount optionally with amounts, and
 * for choose_name optionally with a typed name.
 * Kinds: priority, mulligan, yes_no, choose_target, choose_defender (which player, planeswalker or
 * battle an attacker attacks), choose_ability (which of an object's abilities to use, or how to cast
 * a card), choose_choice (one of a list of at most 1,000, such as a colour, a creature type or the
 * order of replacement effects), choose_name (a name from a longer list, such as naming a card: the
 * options are the visible cards' names, and any other name in the list is typed), choose_mode (a
 * modal spell's modes), choose_amount (a number, such as X), order_triggers
 * (which of several simultaneous triggers goes on the stack first), choose_pile, pay_mana,
 * declare_attackers, declare_blockers, assign_amounts, and unsupported (an XMage request this version
 * does not type; the game waits until the seat concedes or the game is closed).
 *
 * @param amounts    the split or number to choose, for assign_amounts and choose_amount only
 * @param piles      the two piles' objects, for choose_pile only; objects the seat may not see are left out
 * @param xmageQuery the XMage query type, for unsupported prompts only
 * @param forSeat    since v0.5.1: the seat whose decision this is when the seat answering controls
 *                   that player's turn (723.5); null for the seat's own decisions. The prompt is
 *                   built from that player's point of view: their cards, their choices
 * @param team       since v0.6.1: in a team game (Two-Headed Giant), the asked player's part in a
 *                   decision their team makes together (805.5 to 805.7, 805.10b, 805.10d); null in
 *                   other games
 * @param repeat     since v1.0.0: set when the same question waits again (see {@link Automation}):
 *                   the seat may give its answer for the rest of them too; null otherwise
 */
public record PromptView(String id, String kind, String message, String detail, List<Option> options,
                         Amounts amounts, List<List<String>> piles, String xmageQuery, Integer forSeat,
                         Team team, Repeat repeat) {

    /** A prompt no answer of which can be repeated: every prompt as it is first built. */
    public PromptView(String id, String kind, String message, String detail, List<Option> options,
                      Amounts amounts, List<List<String>> piles, String xmageQuery, Integer forSeat, Team team) {
        this(id, kind, message, detail, options, amounts, piles, xmageQuery, forSeat, team, null);
    }

    /**
     * The same prompt as the decision of another seat, or (with null) as the seat's own. An answer
     * to a prompt handed on is not repeated.
     */
    PromptView madeFor(Integer seat) {
        return new PromptView(id, kind, message, detail, options, amounts, piles, xmageQuery, seat, team, null);
    }

    /** The same prompt, saying that its answer may be given for the rest of the like questions. */
    PromptView repeatable(Repeat offered) {
        return new PromptView(id, kind, message, detail, options, amounts, piles, xmageQuery, forSeat, team,
            offered);
    }

    /**
     * The same question waits again (v1.0.0): identical triggers or copies ask it one after another,
     * and the seat may answer once for all of them.
     *
     * @param more how many more of them wait, where the engine can count them (the stack's like
     *             objects and the like triggers yet to be put there); null where it cannot. For
     *             order_triggers it is null: the options of one label are the group
     */
    public record Repeat(Integer more) {}

    /**
     * The asked player's place in their team's decision. Every prompt of a player with a teammate
     * has one: teams have priority (805.5), attack and block together (805.10b, 805.10d) and put
     * their triggered abilities on the stack in one order (805.7).
     *
     * @param teammatePassed for priority prompts: whether every teammate still in the game has
     *                       passed since the team last acted, so that passing now passes for the
     *                       team and priority goes to the other team; null for other prompts
     */
    public record Team(Boolean teammatePassed) {}

    /**
     * @param action   what choosing the option does, for example cast, play_land, pass, choose,
     *                 use_ability, choose_mode, put_first, choose_pile or done
     * @param objectId an opaque object id from the seat's view, when the option is an object
     * @param seat     the player's seat, when the option is a player; since v0.6.1, for put_first
     *                 in a team game, the seat of the ability's controller (805.7: the team's
     *                 triggered abilities, in one order)
     * @param selected whether the object is already chosen (choosing it again removes it)
     */
    public record Option(String id, String action, String label, String objectId, Integer seat,
                         boolean selected) {}

    /** One amount per entry, each within its limits, adding up to between totalMin and totalMax. */
    public record Amounts(int totalMin, int totalMax, List<AmountEntry> entries) {
        boolean accepts(List<Integer> values) {
            if (values.size() != entries.size()) {
                return false;
            }
            long sum = 0;
            for (int i = 0; i < values.size(); i++) {
                int value = values.get(i);
                if (value < entries.get(i).min() || value > entries.get(i).max()) {
                    return false;
                }
                sum += value;
            }
            return sum >= totalMin && sum <= totalMax;
        }
    }

    /** {@code suggested} is XMage's default, which the "suggested" option submits. */
    public record AmountEntry(String label, int min, int max, int suggested) {}
}
