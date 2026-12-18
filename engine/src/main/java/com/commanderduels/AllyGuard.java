package com.commanderduels;

import java.util.Locale;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import mage.abilities.Ability;
import mage.abilities.Mode;
import mage.abilities.SpellAbility;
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
 * at a teammate that leaves them with less: not at the player, nor at a permanent they control, a
 * spell or ability of theirs on the stack, or a card they own.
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
 *   <li>{@link FairBot}'s own choices of targets put back any ally's object XMage chose for an effect
 *       that hinders, and choose another target where there is one.
 *   <li>The game itself refuses the targets ({@code TARGETS_VALID}, which XMage asks after every
 *       choice of targets, its own automatic choice too) when a computer player's spell or ability
 *       would hinder an ally: the spell is not cast, the ability not activated, and a triggered
 *       ability whose only legal targets are an ally's does nothing.
 * </ul>
 *
 * <p><b>What hinders (v1.0.9, after a bot General made a 3/3 Elk of its King's Voltaic Key with Oko,
 * Thief of Crowns).</b> v1.0.8 read XMage's label of each effect, good or bad. That label is a hint
 * to XMage's AI about whose objects to prefer, and it calls Oko's +1 a benefit, as it does Turn to
 * Frog, a flicker and "tap or untap". An aim at an ally is now read three ways, and any one refuses
 * it ({@link #hindrance}):
 *
 * <ol>
 *   <li><b>The label</b>, as in v1.0.8: a harmful effect pointing at the ally's object.
 *   <li><b>The wording</b>: the rules text of what is aimed says it takes something away or binds
 *       ({@link #TAKES}: destroy, exile, sacrifice, loses, becomes, tap, exchange, new targets, "if
 *       able", a sacrifice at end of turn that no copy of the game would show yet…). For a permanent
 *       spell (an Aura) the whole card's text is read.
 *   <li><b>The trial</b> ({@link AllyTrial}): the effects are applied on a copy of the game, and
 *       everything the allies had before is compared with what they have after.
 * </ol>
 *
 * <p>So a bot still helps a teammate (Giant Growth on the King's creature, a regeneration, a
 * +1/+1 counter, life), and what is not plainly help it aims elsewhere or keeps.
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
     * Words of rules text that take something from what they are aimed at, or bind it. A blunt
     * reading on purpose: a text that matches is not aimed at a teammate, whatever else it does.
     * Help reads otherwise ("gets +3/+3", "gains flying", "regenerate", "untap", "put a +1/+1
     * counter on", "gains 4 life", "prevent the next 3 damage", "can't be blocked").
     */
    static final Pattern TAKES = Pattern.compile(String.join("|",
        "\\bdestroy",
        "\\bexile",
        "\\bsacrific",
        "\\bcounter (target|it|that|those|up to)\\b",
        "\\breturns? (?![^.]*\\bcard)(it|them|target|that|those|enchanted|equipped|each|all|up to)\\b[^.]*"
            + "\\b(hands?|library|libraries)\\b",
        "\\bputs? (it|them|target|that|those|enchanted|equipped|each|all|up to)\\b[^.]*"
            + "\\b(hands?|library|libraries|graveyards?)\\b",
        "\\bloses?\\b",
        "\\bcan't (attack|block|untap|be regenerated|cast|activate|gain|draw|play|crew|transform)",
        "\\b(doesn't|don't) untap",
        "\\bskips?\\b",
        "\\bdiscard",
        "\\bmills?\\b",
        "\\bdeals? [^.]*\\bdamage\\b",
        "\\btaps? (it|them|target|that|those|enchanted|equipped|each|all|up to|or untap)\\b",
        "\\bgets? [+-][0-9xy]+/-[0-9xy]+",
        "\\bgets? -[0-9xy]+/",
        "\\bbecomes?\\b",
        "\\bbase power\\b",
        "\\bswitch",
        "\\bexchange",
        "\\bgains? control\\b",
        "\\bphases? out\\b",
        "\\bfights?\\b",
        "\\bgoad",
        "\\bdetain",
        "\\bchanges? the target",
        "\\bnew targets?\\b",
        "\\bshuffle",
        "\\btransform",
        "\\bface down\\b",
        "\\bif able\\b",
        "\\bmust (attack|block|be blocked)\\b",
        "\\b(attacks|blocks) each\\b",
        "\\bremoves?\\b",
        "-[0-9xy]+/-[0-9xy]+ counter",
        "\\bstun counter",
        "\\bunless\\b",
        "\\bunder your control\\b"));

    /** Whether rules text says that it takes something from what it is aimed at ({@link #TAKES}). */
    static boolean takes(String text) {
        return text != null && TAKES.matcher(text.toLowerCase(Locale.ROOT)).find();
    }

    /**
     * Whether the spell or ability, with the targets chosen so far, would leave an ally of its
     * controller with less ({@link #hindrance}).
     */
    static boolean hindersAlly(Ability ability, Game game) {
        return hindrance(ability, game) != null;
    }

    /**
     * Why the spell or ability, with the targets chosen so far, hinders an ally of its controller,
     * in words for a log; null when it aims at no ally, or only helps. Each selected mode is read
     * with its own targets. Where an ally's object is among them: the label (a harmful effect of the
     * mode points at that target, by XMage's first, second, third or each target pointer, or the
     * mode has a harmful effect and no good one points at it either, an effect that finds its target
     * another way); then the wording; and last, once for the whole spell or ability, the trial.
     */
    static String hindrance(Ability ability, Game game) {
        if (ability == null || ability.getControllerId() == null) {
            return null;
        }
        Set<UUID> allies = game.getAllies(ability.getControllerId());
        if (allies.isEmpty()) {
            return null;
        }
        boolean aimed = false;
        for (UUID modeId : ability.getModes().getSelectedModes()) {
            Mode mode = ability.getModes().get(modeId);
            if (mode == null || !aimsAtAlly(mode, allies, game)) {
                continue;
            }
            aimed = true;
            if (labelHinders(mode, allies, game)) {
                return "label";
            }
            if (takes(wording(ability, mode, game))) {
                return "wording";
            }
        }
        if (!aimed) {
            return null;
        }
        String loss = AllyTrial.loss(game, ability, allies);
        return loss == null ? null : "trial: " + loss;
    }

    /** Whether any target the mode has chosen so far belongs to one of the allies. */
    private static boolean aimsAtAlly(Mode mode, Set<UUID> allies, Game game) {
        for (Target target : mode.getTargets()) {
            for (UUID targetId : target.getTargets()) {
                UUID holder = holder(game, targetId);
                if (holder != null && allies.contains(holder)) {
                    return true;
                }
            }
        }
        return false;
    }

    /**
     * The rules text an aim is read by: the mode's effects, and for a permanent spell (an Aura, whose
     * spell only says what it enchants) the card's whole text, since what it does to the enchanted
     * object is in its abilities.
     */
    private static String wording(Ability ability, Mode mode, Game game) {
        String text = mode.getEffects().getText(mode);
        if (ability instanceof SpellAbility) {
            Card card = game.getCard(ability.getSourceId());
            if (card != null && card.isPermanent(game)) {
                text = text + " " + String.join(" ", card.getRules(game));
            }
        }
        return text;
    }

    private static boolean labelHinders(Mode mode, Set<UUID> allies, Game game) {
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
