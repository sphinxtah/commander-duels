package com.commanderduels;

import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicLong;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import mage.abilities.Ability;
import mage.abilities.ActivatedAbility;
import mage.abilities.Mode;
import mage.abilities.SpellAbility;
import mage.abilities.TriggeredAbility;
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
import org.apache.log4j.Logger;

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
 * <p><b>What sweeps (v1.1.2, after a bot General's Balance took three of its King's lands, his
 * commander, another creature and three cards from his hand).</b> The guards above read what is aimed at a teammate;
 * Balance is aimed at nobody, and the search only weighed it. Now a bot's spell or activated
 * ability is judged whatever it is aimed at ({@link #sweeps}):
 *
 * <ul>
 *   <li><b>What resolves and is done</b> (an instant, a sorcery, an activated ability, a
 *       planeswalker's): the trial again. Wrath of God with a teammate's creature on the table,
 *       Armageddon, Earthquake, Wheel of Fortune, Nevinyrral's Disk are kept; the same Wrath with no
 *       creature of a teammate's is cast, and so are Prosperity and Overrun, which take nothing
 *       from anyone on the bot's side.
 *   <li><b>A permanent</b>, whose spell does nothing by itself: the card's wording
 *       ({@link #sweepsByWording}). One that says it takes from everyone, "each player sacrifices",
 *       "all creatures get -1/-1", "players can't", is not cast. Blunt, as the wording of an aim is:
 *       it cannot know whether a teammate has anything to lose to it.
 * </ul>
 *
 * <p>The game refuses the casting ({@code CAST_SPELL_LATE}, which XMage asks once modes, X and
 * targets are chosen and before anything is paid), in the real game and in every copy a search
 * plays, so such a line is never planned; an activated ability is left out of the search's options
 * and stopped as the bot activates it. A triggered ability is never stopped for this: what a
 * permanent already on the battlefield must do, it does.
 *
 * <p>Human players decide for themselves: nothing here limits them.
 */
final class AllyGuard {
    private static final Logger LOG = Logger.getLogger(AllyGuard.class);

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
        return binds(game, ability) && hindersAlly(ability, game);
    }

    /** Whether the guards bind whoever plays this: King's Table, and a computer player deciding for itself. */
    private static boolean binds(Game game, Ability ability) {
        if (!guards(game) || ability == null) {
            return false;
        }
        Player controller = game.getPlayer(ability.getControllerId());
        return controller != null && controller.isComputer() && controller.isGameUnderControl();
    }

    /* ---------- what sweeps (v1.1.2) ---------- */

    /**
     * Words of rules text that reach further than a target: everyone's, all of a kind, the rest, a
     * plural with no owner. In a search's copies only a text with one of them is tried on a copy
     * (a trial is a copy of the game, and a search lists thousands of options); a bot's own cast in
     * the real game is tried whatever it says.
     */
    static final Pattern REACHES = Pattern.compile(String.join("|",
        "\\b(each|all|every|both|rest|others|everything|everyone|random)\\b",
        "\\bdon't control\\b",
        "\\b(players|creatures|lands|artifacts|enchantments|permanents|planeswalkers|spells|tokens"
            + "|graveyards|hands|libraries)\\b"));

    /** Whether rules text reaches further than what it is aimed at ({@link #REACHES}). */
    static boolean reaches(String text) {
        return text != null && REACHES.matcher(text.toLowerCase(Locale.ROOT)).find();
    }

    /**
     * In a sentence of a permanent's rules text, a subject that is everyone's: "each player",
     * "all creatures", "each other creature", "all Islands", a bare plural at the head of a clause
     * ("Players can't…", "Nonbasic lands are…", "Creatures with power 3 or greater don't…",
     * "Activated abilities of artifacts can't…"), or any player punished for what they do ("Whenever
     * a player taps a land for mana, … to that player"). Not a count ("for each"), not each of a
     * time ("each upkeep", "each combat"), not cards, and not the opponents alone, who are no
     * teammates.
     */
    private static final Pattern EVERYONES = Pattern.compile(String.join("|",
        "(?<!\\bfor )\\b(?:each|all|every)\\b(?! (?:of )?(?:your |other |the )?(?:opponents?\\b|upkeep|turn\\b|turns\\b"
            + "|end step|combat\\b|combats\\b|step\\b|time\\b|mode\\b|draw step|untap step|colou?rs?\\b"
            + "|(?:postcombat |precombat )?(?:main )?phases?\\b"
            + "|(?:creature |card |land |basic land )?types?\\b|one\\b|damage\\b|combat damage\\b"
            + "|mana\\b|abilities\\b|its\\b|cards?\\b|equal\\b|blocking\\b|[+-]?[0-9x]|counters?\\b"
            + "|(?:get|gain|have|mill|draw|deal|lose|put|create|sacrifice|discard|become|search|reveal|exile"
            + "|untap|tap|pay|choose|return|shuffle|add|cast|may|can|must)s?\\b"
            + "|of (?:them|those|these|its|it|up to)\\b))",
        "(?:^|[.;:]\\s*|, |\\bthen )(?:activated abilities of )?(?:(?:non[a-z-]+|tapped|untapped|attacking"
            + "|legendary|basic|snow|other|white|blue|black|red|green|colorless|multicolored|artifact"
            + "|creature|token) )*(?:players|creatures|lands|artifacts|enchantments|permanents"
            + "|planeswalkers|spells)\\b(?=[^,.;:]*?\\b(?:can't|don't|skip|costs?|enters?|are|lose|gets?|have"
            + "|attack|block|untap)\\b)",
        "\\bwhen(?:ever)? a player\\b(?=[^.]*\\b(?:that player|they|them|their)\\b)"));

    /**
     * What follows such a subject and makes it one side's after all: the caster's own ("creatures
     * you control", "spells you cast"), cards and not permanents ("each creature card in your
     * graveyard"), or the opponents' ("creatures your opponents control", "that player controls",
     * "each creature blocking it": a player a bot's permanent names by what was done to them is one
     * it attacked or aimed at, never a teammate). "You don't control" is everyone else's, the
     * teammates' too, and stays a sweep.
     */
    private static final Pattern ONE_SIDES = Pattern.compile(String.join("|",
        "^[^,.;:]*?\\b(?:you|your team) (?:control|controls|own|cast)\\b",
        "^(?: [a-z'-]+){0,3}? (?:your |an |each |target |that |defending )?opponents?\\b",
        "^[^,.;:]*?\\b(?:target|that|defending) player (?:control|controls|cast|casts|own|owns)\\b",
        "^[^,.;:]*?\\b(?:they|that player) (?:control|controls)\\b",
        "^(?: [a-z'-]+){0,4}? cards?\\b",
        "^[^,.;:]*?\\b(?:attacking|blocking) (?:you|it|them|\\{this\\}|this creature)\\b",
        "^[^,.;:]*?\\battached to\\b",
        "^[^,.;:]*?\\bthat (?:crewed|saddled|convoked|blocked|was dealt damage)\\b",
        "^[^,.;:]*?\\bcan't attack you\\b"));

    /**
     * Words that say such a sentence takes from those it names, or binds them. Verbs, not what was
     * done ("cards exiled with it" is no exile), and not what "can't" spares ("can't be blocked").
     */
    private static final Pattern SWEEPS = Pattern.compile(String.join("|",
        "\\bdestroys?\\b",
        "\\bexiles?\\b",
        "\\bsacrifices?\\b",
        "\\bdiscards?\\b",
        "\\bloses?\\b",
        "\\bdeals? [^.]*\\bdamage\\b",
        "\\bgets? [+-][0-9xy]+/-[0-9xy]+",
        "\\bgets? -[0-9xy]+/",
        "-[0-9xy]+/-[0-9xy]+ counter",
        "\\bcan't (?!be blocked|be countered|be the targets?|be targeted|be destroyed|be sacrificed|be prevented"
            + "|be enchanted|be regenerated|lose\\b|have counters|block (?:it|\\{this\\}|this creature)\\b)",
        "\\b(doesn't|don't) untap",
        "\\bskips?\\b",
        "\\breturns? (?![^.]*\\bcards?\\b)[^.]*\\b(hands?|library|libraries)\\b",
        "\\bputs? (?![^.]*\\bcards?\\b)[^.]*\\b(hands?|library|libraries|graveyards?)\\b",
        "\\bshuffles? [^.]*\\b(hands?|graveyards?|permanents)\\b",
        "\\btaps? (it|them|all|each|that|those|an untapped|x\\b)",
        "\\bmills?\\b",
        "\\bcosts? [^.]*\\bmore\\b",
        "\\benters? (the battlefield )?tapped\\b",
        "\\blands are\\b",
        "\\bbase power\\b",
        "\\bphases? out\\b",
        "\\bgoad",
        "\\bpays? [^.]*\\blife\\b",
        "\\bstun counter"));

    /** What the caster does to itself is no sweep: "you lose 1 life", "you may sacrifice a creature". */
    private static final Pattern OWN_COST = Pattern.compile(
        "\\byou (?:may )?(?:lose|sacrifice|discard|skip|pay|mill|exile|tap)\\b[^,.;]*");

    /** By card name: whether its wording sweeps. A card's printed rules do not change. */
    private static final Map<String, Boolean> SWEEPERS = new ConcurrentHashMap<>();
    /** By the id an ability keeps through every copy: whether its wording reaches. */
    private static final Map<UUID, Boolean> REACHING = new ConcurrentHashMap<>();
    private static final int REMEMBERED = 20_000;

    private static final AtomicLong KEPT = new AtomicLong();

    /** How many spells and abilities this process has kept a bot from sweeping its team with, in real games. */
    static long kept() {
        return KEPT.get();
    }

    /**
     * Whether a permanent's rules text says that it takes from everyone, the bot's teammates among
     * them: a sentence with a subject that is everyone's ({@link #EVERYONES}, not made one side's by
     * what follows it) and a word that takes or binds ({@link #SWEEPS}). Reminder text is not read.
     */
    static boolean sweepsByWording(String rules) {
        if (rules == null || rules.isEmpty()) {
            return false;
        }
        // Reminder text and the abilities a permanent grants in quotes are not its own doing.
        String text = rules.toLowerCase(Locale.ROOT)
            .replaceAll("<br\\s*/?>", ". ")
            .replaceAll("<i>\\s*\\([^)]*\\)\\s*</i>", " ")
            .replaceAll("<[^>]+>", " ")
            .replaceAll("\\([^)]*\\)", " ")
            .replaceAll("\"[^\"]*\"", " ")
            .replace("&bull", ".")
            .replace("&mdash;", ".")
            .replace('\u2022', '.')
            .replace('\u2014', '.');
        for (String sentence : text.split("[.\\n]")) {
            String trimmed = OWN_COST.matcher(sentence.trim()).replaceAll("you");
            if (trimmed.isEmpty() || !SWEEPS.matcher(trimmed).find()) {
                continue;
            }
            Matcher subject = EVERYONES.matcher(trimmed);
            while (subject.find()) {
                if (!ONE_SIDES.matcher(trimmed.substring(subject.end())).find()) {
                    return true;
                }
            }
        }
        return false;
    }

    /**
     * Why a bot does not cast this spell or activate this ability, whatever it is aimed at, in words
     * for a log; null when it may. The player is {@code ability}'s controller, and the question is
     * what its teammates would be left with:
     *
     * <ul>
     *   <li>a permanent spell is read by its card's wording ({@link #sweepsByWording});
     *   <li>anything with effects of its own that is aimed at no teammate (an aim at one has been
     *       judged already, {@link #hindrance}) is tried on a copy of the game ({@link AllyTrial}),
     *       in a search's copy only when its words reach beyond a target ({@link #REACHES}).
     * </ul>
     *
     * Never a triggered ability, a mana ability or a land played.
     */
    static String sweeps(Ability ability, Game game) {
        if (ability == null || ability.getControllerId() == null || ability instanceof TriggeredAbility) {
            return null;
        }
        boolean spell = ability instanceof SpellAbility;
        if (!spell && !ability.isNonManaActivatedAbility()) {
            return null;
        }
        Set<UUID> allies = game.getAllies(ability.getControllerId());
        if (allies.isEmpty()) {
            return null;
        }
        if (spell) {
            Card card = game.getCard(ability.getSourceId());
            if (card != null && card.isPermanent(game)
                    && SWEEPERS.computeIfAbsent(card.getName(), name -> sweepsByWording(standing(card)))) {
                return "wording";
            }
        }
        boolean effects = false;
        for (UUID modeId : ability.getModes().getSelectedModes()) {
            Mode mode = ability.getModes().get(modeId);
            if (mode == null) {
                continue;
            }
            if (aimsAtAlly(mode, allies, game)) {
                return null;
            }
            effects |= !mode.getEffects().isEmpty();
        }
        if (!effects || (game.isSimulation() && !reaching(ability))) {
            return null;
        }
        String loss = AllyTrial.loss(game, ability, allies, false);
        return loss == null ? null : "trial: " + loss;
    }

    /**
     * What a permanent does by being there: the wording of its static and triggered abilities, a
     * sentence each. Not what it is cast as, and not its activated abilities, a planeswalker's
     * included: those are tried on a copy when the bot would activate them.
     */
    static String standing(Card card) {
        StringBuilder text = new StringBuilder();
        for (Ability ability : card.getAbilities()) {
            if (ability instanceof ActivatedAbility) {
                continue;
            }
            String rule = ability.getRule();
            if (rule != null && !rule.isEmpty()) {
                text.append(rule).append(". ");
            }
        }
        return text.toString();
    }

    /** Whether the wording of any mode the ability may take reaches beyond a target; kept by the ability's own id. */
    private static boolean reaching(Ability ability) {
        UUID key = ability.getOriginalId();
        Boolean known = key == null ? null : REACHING.get(key);
        if (known != null) {
            return known;
        }
        boolean reaches = false;
        for (Mode mode : ability.getModes().values()) {
            reaches |= reaches(mode.getEffects().getText(mode));
        }
        if (key != null) {
            if (REACHING.size() > REMEMBERED) {
                REACHING.clear();
            }
            REACHING.put(key, reaches);
        }
        return reaches;
    }

    /**
     * Whether a bot is kept from this spell or ability because it would sweep its own team
     * ({@link #sweeps}): King's Table, and a computer player deciding for itself. In the real game
     * the refusal is counted, for the bot too, and written to the engine's log.
     */
    static boolean keeps(Game game, Ability ability) {
        if (!binds(game, ability)) {
            return false;
        }
        String why = sweeps(ability, game);
        if (why == null) {
            return false;
        }
        if (!game.isSimulation()) {
            KEPT.incrementAndGet();
            Player controller = game.getPlayer(ability.getControllerId());
            if (controller instanceof FairBot bot) {
                bot.sparedAnAlly();
            }
            Card card = game.getCard(ability.getSourceId());
            LOG.info("King's Table: " + (controller == null ? "a bot" : controller.getName()) + " keeps "
                + (card == null ? "an ability" : card.getName()) + " (" + why + ")");
        }
        return true;
    }
}
