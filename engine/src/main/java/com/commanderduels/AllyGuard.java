package com.commanderduels;

import java.util.Set;
import java.util.UUID;
import mage.abilities.Ability;
import mage.abilities.Mode;
import mage.abilities.effects.Effect;
import mage.cards.Card;
import mage.constants.Outcome;
import mage.game.Game;
import mage.game.permanent.Permanent;
import mage.game.stack.StackObject;
import mage.players.Player;
import mage.target.Target;
import mage.target.Targets;
import mage.target.targetpointer.EachTargetPointer;
import mage.target.targetpointer.FirstTargetPointer;
import mage.target.targetpointer.SecondTargetPointer;
import mage.target.targetpointer.TargetPointer;
import mage.target.targetpointer.ThirdTargetPointer;

/**
 * King's Table (v1.0.8, the owner's rule after a bot General destroyed its King's creature and,
 * in another game, countered its King's spell): a bot only assists its team. It never aims anything
 * harmful at a teammate: not at the player, nor at a permanent they control, a spell or ability of
 * theirs on the stack, or a card they own.
 *
 * <p>XMage's AI knows its allies when it scores a position (patch 0011), and its search leaves them
 * out of a harmful spell with one target that is a player or a permanent. It did not leave out a
 * spell on the stack, so Counterspell could be aimed at the King's spell whenever the bot's own
 * reckoning was better for it (the King's Pyroclasm would have killed its Bears); nor a target chosen
 * outside the search, where XMage falls back on its own side's objects, allies' included, least
 * valuable first, and picks the one legal target by itself without asking (an amateur's Doom Blade
 * with only the King's creature in range). Three guards close it, in this order:
 *
 * <ul>
 *   <li>{@link FairBot}'s search drops every option that hinders an ally before it simulates it.
 *   <li>{@link FairBot}'s own choices of targets put back any ally's object XMage chose for a harmful
 *       effect, and choose another target where there is one.
 *   <li>The game itself refuses the targets ({@code TARGETS_VALID}, which XMage asks after every
 *       choice of targets, its own automatic choice too) when a computer player's spell or ability
 *       would hinder an ally: the spell is not cast, the ability not activated, and a triggered
 *       ability whose only legal targets are an ally's does nothing.
 * </ul>
 *
 * <p>Human players decide for themselves: nothing here limits them. Effects without targets (a
 * board wipe, "each player") are weighed by the search as before, which counts allies' permanents
 * on the bot's own side.
 */
final class AllyGuard {
    private AllyGuard() {}

    /** Whether the game has allies to guard: King's Table. */
    static boolean guards(Game game) {
        return game != null && GameFormat.kingsTableOf(game) != null;
    }

    /** Whether an effect of this outcome hinders whatever it is aimed at. */
    static boolean harmful(Outcome outcome) {
        return outcome != null && !outcome.isGood() && !outcome.anyTargetHasSameValue();
    }

    /**
     * The player an object belongs to: a player is their own, a permanent or a spell or ability on
     * the stack its controller's, any other card its owner's. Null for anything else.
     */
    static UUID holder(Game game, UUID objectId) {
        if (objectId == null) {
            return null;
        }
        if (game.getPlayer(objectId) != null) {
            return objectId;
        }
        Permanent permanent = game.getPermanent(objectId);
        if (permanent != null) {
            return permanent.getControllerId();
        }
        StackObject object = game.getStack().getStackObject(objectId);
        if (object != null) {
            return object.getControllerId();
        }
        Card card = game.getCard(objectId);
        return card == null ? null : card.getOwnerId();
    }

    /** Whether the object belongs to an ally of the player. */
    static boolean isAllys(Game game, UUID playerId, UUID objectId) {
        UUID holder = holder(game, objectId);
        return holder != null && game.getAllies(playerId).contains(holder);
    }

    /**
     * Whether the spell or ability, with the targets chosen so far, aims something harmful at an
     * ally of its controller. Each selected mode is read with its own targets: an ally's object
     * among them is hindered when a harmful effect of that mode points at its target (by XMage's
     * first, second, third or each target pointer), or when the mode has a harmful effect and no
     * good effect points at that target either (an effect that finds its target another way).
     */
    static boolean hindersAlly(Ability ability, Game game) {
        if (ability == null || ability.getControllerId() == null) {
            return false;
        }
        Set<UUID> allies = game.getAllies(ability.getControllerId());
        if (allies.isEmpty()) {
            return false;
        }
        for (UUID modeId : ability.getModes().getSelectedModes()) {
            Mode mode = ability.getModes().get(modeId);
            if (mode != null && hindersAlly(mode, allies, game)) {
                return true;
            }
        }
        return false;
    }

    private static boolean hindersAlly(Mode mode, Set<UUID> allies, Game game) {
        boolean anyHarm = mode.getEffects().stream().anyMatch(effect -> harmful(effect.getOutcome()));
        if (!anyHarm) {
            return false;
        }
        Targets targets = mode.getTargets();
        for (int index = 0; index < targets.size(); index++) {
            Target target = targets.get(index);
            for (UUID targetId : target.getTargets()) {
                UUID holder = holder(game, targetId);
                if (holder == null || !allies.contains(holder)) {
                    continue;
                }
                boolean harmed = false;
                boolean helped = false;
                for (Effect effect : mode.getEffects()) {
                    if (pointsAt(effect, index)) {
                        if (harmful(effect.getOutcome())) {
                            harmed = true;
                        } else {
                            helped = true;
                        }
                    }
                }
                if (harmed || !helped) {
                    return true;
                }
            }
        }
        return false;
    }

    /** Whether the effect's target pointer names the mode's target at this index. */
    private static boolean pointsAt(Effect effect, int index) {
        TargetPointer pointer = effect.getTargetPointer();
        if (pointer instanceof EachTargetPointer) {
            return true;
        }
        if (pointer instanceof FirstTargetPointer) {
            return index == 0;
        }
        if (pointer instanceof SecondTargetPointer) {
            return index == 1;
        }
        if (pointer instanceof ThirdTargetPointer) {
            return index == 2;
        }
        return false;
    }

    /**
     * Whether the game refuses the targets of this spell or ability: King's Table, a computer
     * player deciding for themselves (not while another player controls their turn, 723.5), and an
     * ally hindered.
     */
    static boolean vetoes(Game game, Ability ability) {
        if (!guards(game) || ability == null) {
            return false;
        }
        Player controller = game.getPlayer(ability.getControllerId());
        if (controller == null || !controller.isComputer() || !controller.isGameUnderControl()) {
            return false;
        }
        return hindersAlly(ability, game);
    }
}
