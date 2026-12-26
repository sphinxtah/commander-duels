package com.commanderduels;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.UUID;
import java.util.regex.Pattern;
import mage.MageObject;
import mage.abilities.Ability;
import mage.cards.Card;
import mage.cards.Cards;
import mage.constants.CommanderCardType;
import mage.constants.Zone;
import mage.counters.Counter;
import mage.counters.Counters;
import mage.filter.FilterMana;
import mage.game.ExileZone;
import mage.game.Game;
import mage.game.GameCommanderImpl;
import mage.game.GameState;
import mage.game.combat.CombatGroup;
import mage.game.command.CommandObject;
import mage.game.command.Commander;
import mage.game.permanent.Permanent;
import mage.game.stack.Spell;
import mage.game.stack.StackObject;
import mage.players.ManaPool;
import mage.players.Player;
import mage.target.Target;
import mage.watchers.common.CommanderInfoWatcher;
import mage.watchers.common.CommanderPlaysCountWatcher;

/**
 * Builds {@link SeatView}s for any seat at the table. Runs on the game thread only, where XMage's state is consistent (XMage's
 * own server builds its per-player views there for the same reason).
 */
final class SeatViews {
    private static final Pattern SHORT_IDS = Pattern.compile(" \\[[0-9a-f]{3}]");

    private final Game game;
    private final List<UUID> seatIds;
    private final ObjectRefs refs;
    /** Commander names and colour identities, kept for commanders that left the game with their owner. */
    private final Map<UUID, String> commanderNames = new HashMap<>();
    private final Map<UUID, String> identities = new HashMap<>();
    /**
     * A seat's standing instructions (v0.9.12 yields, v1.0.0 repeats): the game's {@link Automation},
     * or none where there is none.
     */
    java.util.function.IntFunction<Automation.Standing> standing = seat -> Automation.Standing.NONE;

    /**
     * The player about to receive priority, while a view is built for XMage's announcement of it
     * (v1.1.6, {@link HumanGame}); null otherwise, and the state's own player with priority is shown.
     */
    UUID receiving;

    SeatViews(Game game, List<UUID> seatIds, ObjectRefs refs) {
        this.game = game;
        this.seatIds = seatIds;
        this.refs = refs;
    }

    SeatView build(int seat, List<String> messages) {
        return build(seatIds.get(seat), messages);
    }

    /**
     * The name a viewer reads for an object on the stack, as their view's stack gives it: a spell's
     * own, an ability's source's; null for one hidden from them (a face-down spell, an ability of
     * a face-down permanent).
     */
    String stackName(StackObject stackObject, UUID viewer) {
        boolean visible = Visibility.stackObjectVisible(game, stackObject, viewer);
        if (stackObject instanceof Spell spell) {
            return visible ? spell.getName() : null;
        }
        MageObject source = game.getObject(stackObject.getSourceId());
        if (source instanceof Permanent permanent && permanent.isFaceDown(game)
                && !Visibility.seesFor(game, viewer).contains(permanent.getControllerId())) {
            visible = false;
        }
        return !visible ? null : source == null ? stackObject.getName() : source.getName();
    }

    /**
     * A spectator's view (NET14): public information only. There is no seat, no "you", no hand and no
     * looked-at cards, and {@code opponents} lists every player.
     */
    SeatView buildPublic() {
        return build(null, List.of());
    }

    private SeatView build(UUID viewer, List<String> messages) {
        GameState state = game.getState();
        Player you = viewer == null ? null : game.getPlayer(viewer);
        List<SeatView.PlayerState> opponents = new ArrayList<>();
        for (UUID playerId : seatIds) {
            if (!playerId.equals(viewer)) {
                opponents.add(player(game.getPlayer(playerId), viewer));
            }
        }

        List<SeatView.CardInfo> hand = new ArrayList<>();
        if (you != null) {
            for (Card card : you.getHand().getCards(game)) {
                hand.add(card(card, true));
            }
        }
        List<SeatView.PermanentInfo> battlefield = new ArrayList<>();
        for (Permanent permanent : state.getBattlefield().getAllPermanents()) {
            battlefield.add(permanent(permanent, viewer));
        }
        List<SeatView.StackItem> stack = new ArrayList<>();
        for (StackObject stackObject : state.getStack()) {
            stack.add(stackItem(stackObject, viewer));
        }
        List<SeatView.CombatInfo> combat = new ArrayList<>();
        for (CombatGroup group : state.getCombat().getGroups()) {
            combat.add(new SeatView.CombatInfo(
                group.getAttackers().stream().map(this::permanentRef).toList(),
                target(group.getDefenderId(), viewer),
                group.getBlockers().stream().map(this::permanentRef).toList(),
                group.getBlocked()));
        }
        List<SeatView.CardGroup> revealed = new ArrayList<>();
        state.getRevealed().forEach((name, cards) -> revealed.add(group(name, cards, viewer)));
        List<SeatView.CardGroup> lookedAt = new ArrayList<>();
        // The viewer's own, and (723.4, v0.5.1) those of each player whose turn the viewer controls.
        for (UUID player : Visibility.seesFor(game, viewer)) {
            state.getLookedAt(player).forEach((name, cards) -> lookedAt.add(group(name, cards, viewer)));
        }
        libraryTops(viewer, revealed, lookedAt);

        return new SeatView(
            viewer == null ? null : seatIds.indexOf(viewer),
            game.getTurnNum(),
            // The turn's holder: in Two-Headed Giant an ability may act for the holder's teammate (805.9)
            seatOrNull(state.getActivePlayerId()),
            seatOrNull(receiving != null ? receiving : state.getPriorityPlayerId()),
            game.getTurnPhaseType() == null ? null : game.getTurnPhaseType().name().toLowerCase(Locale.ROOT),
            game.getTurnStepType() == null ? null : game.getTurnStepType().name().toLowerCase(Locale.ROOT),
            you == null ? null : player(you, viewer),
            List.copyOf(opponents),
            hand,
            battlefield,
            stack,
            combat,
            revealed,
            lookedAt,
            List.copyOf(messages),
            you == null ? null : Priority.controls(you, standing.apply(seatIds.indexOf(viewer))));
    }

    private SeatView.PlayerState player(Player player, UUID viewer) {
        List<SeatView.CardInfo> graveyard = new ArrayList<>();
        for (Card card : player.getGraveyard().getCards(game)) {
            graveyard.add(card(card, true));
        }
        List<SeatView.CardInfo> exile = new ArrayList<>();
        for (ExileZone zone : game.getExile().getExileZones()) {
            for (Card card : zone.getCards(game)) {
                if (player.getId().equals(card.getOwnerId())) {
                    exile.add(card(card, Visibility.identityVisible(game, card.getId(), viewer)));
                }
            }
        }
        List<SeatView.CardInfo> commandZone = new ArrayList<>();
        for (CommandObject object : game.getState().getCommand()) {
            // King's Table's Deploy emblem is how the engine gives every creature its Deploy
            // ability, not something a player has: no view lists it (v1.1.3). The table drew it
            // behind the commander under the picture of a real card of that name.
            if (object.isControlledBy(player.getId()) && !(object instanceof KingsTable.DeployEmblem)) {
                commandZone.add(commandObject(object));
            }
        }
        boolean commanderGame = game instanceof GameCommanderImpl;
        ManaPool pool = player.getManaPool();
        // 810.5: teammates may look at each other's hands (FMT10's authorized teammate view); since
        // v0.5.1 so may the player controlling this player's turn, while the control lasts (723.4).
        List<SeatView.CardInfo> shownHand = null;
        if (!player.getId().equals(viewer) && Visibility.handVisible(game, player.getId(), viewer)) {
            shownHand = new ArrayList<>();
            for (Card card : player.getHand().getCards(game)) {
                shownHand.add(card(card, true));
            }
        }
        int seat = seatIds.indexOf(player.getId());
        KingsTable kingsTable = GameFormat.kingsTableOf(game);
        Integer team = game instanceof TwoHeadedGiant giant ? Integer.valueOf(giant.teamOf(player.getId()))
            : kingsTable != null ? Integer.valueOf(kingsTable.teamOf(player.getId())) : null;
        return new SeatView.PlayerState(
            seat,
            player.getName(),
            team,
            seatOrNull(Visibility.controllerOf(game, player.getId())),
            player.getLife(),
            counters(player.getCountersAsCopy()),
            player.getLibrary().size(),
            player.getHand().size(),
            shownHand,
            graveyard,
            exile,
            new SeatView.ManaPoolInfo(pool.getWhite(), pool.getBlue(), pool.getBlack(), pool.getRed(), pool.getGreen(),
                pool.getColorless()),
            player.hasLost(),
            player.hasWon(),
            commanderGame ? colorIdentity(player) : null,
            List.copyOf(commandZone),
            commanderGame ? commanders(player, viewer) : List.of(),
            kingsTable == null ? null : KingsTableRules.role(kingsTable.seatOf(player.getId())),
            kingsTable == null ? null : kingsTable.startingLife(player.getId(), game.getStartingLife()),
            kingsTable == null ? null : inRange(viewer, player.getId()),
            kingsTable == null ? null : attackable(kingsTable, viewer, player.getId()));
    }

    /** King's Table: whether the player is in the viewer's range this turn; null for a spectator. */
    private Boolean inRange(UUID viewer, UUID playerId) {
        Player seat = viewer == null ? null : game.getPlayer(viewer);
        if (seat == null) {
            return null;
        }
        try {
            return seat.hasPlayerInRange(playerId);
        } catch (IllegalStateException beforeTheStart) {
            // XMage sets ranges as the game starts.
            return null;
        }
    }

    /**
     * King's Table: whether the viewer's creatures may attack the player now, by the table's rules
     * (809.4b and the house rule), as the declare attackers step would let them: null for a
     * spectator, false for the viewer's own seat, a teammate and a player out of the game.
     */
    private Boolean attackable(KingsTable kingsTable, UUID viewer, UUID playerId) {
        Player seat = viewer == null ? null : game.getPlayer(viewer);
        if (seat == null) {
            return null;
        }
        Player player = game.getPlayer(playerId);
        if (player == null || !player.isInGame() || !seat.isInGame() || kingsTable.teamOf(playerId) == kingsTable.teamOf(viewer)) {
            return false;
        }
        try {
            List<UUID> inRange = new ArrayList<>(game.getOpponents(viewer, true));
            return kingsTable.attackable(game, viewer, inRange).contains(playerId);
        } catch (IllegalStateException beforeTheStart) {
            return null;
        }
    }

    /** A commander's card, or an emblem, plane or dungeon, which are not cards. */
    private SeatView.CardInfo commandObject(CommandObject object) {
        if (object instanceof Commander) {
            Card card = game.getCard(object.getId());
            if (card != null) {
                return card(card, true);
            }
        }
        return new SeatView.CardInfo(refs.ref(object.getId(), 0), false, object.getName(), null, typeLine(object),
            null, null, rules(object.getAbilities().getRules()));
    }

    /**
     * The combined colour identity of the player's commanders, in WUBRG order; null until XMage has
     * moved them to the command zone at the start of the game.
     */
    private String colorIdentity(Player player) {
        FilterMana identity = new FilterMana();
        var commanderIds = game.getCommandersIds(player, CommanderCardType.COMMANDER_OR_OATHBREAKER, false);
        if (commanderIds.isEmpty()) {
            return null;
        }
        for (UUID id : commanderIds) {
            Card card = game.getCard(id);
            if (card == null) {
                // The owner left the game, and XMage removed their cards.
                return identities.get(player.getId());
            }
            identity.addAll(card.getColorIdentity());
        }
        String colors = (identity.isWhite() ? "W" : "") + (identity.isBlue() ? "U" : "")
            + (identity.isBlack() ? "B" : "") + (identity.isRed() ? "R" : "") + (identity.isGreen() ? "G" : "");
        identities.put(player.getId(), colors);
        return colors;
    }

    /**
     * Each commander's zone, casts from the command zone, tax and combat damage dealt, read from
     * XMage's own watchers, so the view shows exactly what XMage applies.
     */
    private List<SeatView.CommanderState> commanders(Player owner, UUID viewer) {
        CommanderPlaysCountWatcher plays = game.getState().getWatcher(CommanderPlaysCountWatcher.class);
        List<UUID> ids = new ArrayList<>();
        for (UUID id : game.getCommandersIds(owner, CommanderCardType.COMMANDER_OR_OATHBREAKER, false)) {
            if (commanderName(id) != null) {
                ids.add(id);
            }
        }
        ids.sort(Comparator.comparing(this::commanderName));
        List<SeatView.CommanderState> commanders = new ArrayList<>();
        for (UUID id : ids) {
            String zone = commanderZone(id);
            // The player controlling the owner's turn knows what the owner knows (723.4).
            if ((zone.equals("hand") || zone.equals("library"))
                    && !Visibility.seesFor(game, viewer).contains(owner.getId())) {
                zone = "hidden";
            }
            String objectId = null;
            if (!zone.equals("hidden") && !zone.equals("outside") && Visibility.identityVisible(game, id, viewer)) {
                objectId = commanderObject(id, zone);
            }
            int casts = plays == null ? 0 : plays.getPlaysCount(id);
            List<SeatView.CommanderDamage> damage = new ArrayList<>();
            CommanderInfoWatcher watcher = game.getState().getWatcher(CommanderInfoWatcher.class, id);
            if (watcher != null) {
                watcher.getDamageToPlayer().forEach((playerId, amount) -> {
                    int seat = seatIds.indexOf(playerId);
                    if (seat >= 0 && amount > 0) {
                        damage.add(new SeatView.CommanderDamage(seat, amount));
                    }
                });
            }
            damage.sort(Comparator.comparingInt(SeatView.CommanderDamage::seat));
            commanders.add(new SeatView.CommanderState(commanderName(id), zone, objectId, casts, 2 * casts,
                List.copyOf(damage)));
        }
        return List.copyOf(commanders);
    }

    private String commanderName(UUID id) {
        Card card = game.getCard(id);
        if (card != null) {
            commanderNames.putIfAbsent(id, card.getName());
        }
        return commanderNames.get(id);
    }

    private String commanderZone(UUID id) {
        Zone zone = game.getCard(id) == null ? null : game.getState().getZone(id);
        if (zone == null) {
            return "outside";
        }
        return switch (zone) {
            case COMMAND -> "command";
            case BATTLEFIELD -> "battlefield";
            case STACK -> "stack";
            case GRAVEYARD -> "graveyard";
            case EXILED -> "exile";
            case HAND -> "hand";
            case LIBRARY -> "library";
            default -> "outside";
        };
    }

    /** The id the seat knows the commander by in its zone: the spell while it is on the stack, else the card. */
    private String commanderObject(UUID id, String zone) {
        if (zone.equals("stack")) {
            Spell spell = game.getStack().getSpell(id, false);
            return spell == null ? null : refs.ref(spell.getId(), spell.getZoneChangeCounter(game));
        }
        if (zone.equals("battlefield")) {
            Permanent permanent = game.getPermanent(id);
            return permanent == null ? null : ref(permanent);
        }
        return objectRef(id);
    }

    private SeatView.PermanentInfo permanent(Permanent permanent, UUID viewer) {
        boolean visible = !permanent.isFaceDown(game)
            || Visibility.seesFor(game, viewer).contains(permanent.getControllerId());
        UUID attachedTo = permanent.getAttachedTo();
        return new SeatView.PermanentInfo(
            ref(permanent),
            seatOf(permanent.getControllerId()),
            seatOf(permanent.getOwnerId()),
            card(permanent, visible),
            permanent.isTapped(),
            permanent.isCreature(game) && permanent.hasSummoningSickness(),
            permanent.getDamage(),
            counters(permanent.getCounters(game)),
            permanent.isAttacking(),
            permanent.getBlocking() > 0,
            attachedTo == null ? null : objectRef(attachedTo));
    }

    private SeatView.StackItem stackItem(StackObject stackObject, UUID viewer) {
        boolean visible = Visibility.stackObjectVisible(game, stackObject, viewer);
        String id = refs.ref(stackObject.getId(), stackObject.getZoneChangeCounter(game));
        String kind;
        String name;
        String text;
        if (stackObject instanceof Spell spell) {
            kind = "spell";
            name = spell.getName();
            text = String.join(" ", rules(spell.getRules(game)));
        } else {
            kind = "ability";
            MageObject source = game.getObject(stackObject.getSourceId());
            if (source instanceof Permanent permanent && permanent.isFaceDown(game)
                    && !Visibility.seesFor(game, viewer).contains(permanent.getControllerId())) {
                visible = false;
            }
            name = source == null ? stackObject.getName() : source.getName();
            text = plain(stackObject.getStackAbility().getRule());
        }
        List<SeatView.TargetRef> targets = new ArrayList<>();
        Ability ability = stackObject.getStackAbility();
        for (UUID modeId : ability.getModes().getSelectedModes()) {
            for (Target target : ability.getModes().get(modeId).getTargets()) {
                for (UUID targetId : target.getTargets()) {
                    targets.add(target(targetId, viewer));
                }
            }
        }
        return new SeatView.StackItem(id, kind, seatOf(stackObject.getControllerId()),
            visible ? name : null, visible ? text : null, !visible, targets);
    }

    SeatView.TargetRef target(UUID id, UUID viewer) {
        if (id == null) {
            return null;
        }
        Player player = game.getPlayer(id);
        if (player != null) {
            return new SeatView.TargetRef("player", seatIds.indexOf(id), null, player.getName());
        }
        MageObject object = game.getObject(id);
        boolean visible = Visibility.identityVisible(game, id, viewer);
        String ref = refs.ref(id, object == null ? 0 : object.getZoneChangeCounter(game));
        return new SeatView.TargetRef("object", null, ref, visible && object != null ? object.getName() : null);
    }

    SeatView.CardInfo card(Card card, boolean visible) {
        String id = ref(card);
        if (!visible) {
            return new SeatView.CardInfo(id, true, null, null, null, null, null, List.of());
        }
        boolean creature = card.isCreature(game);
        return new SeatView.CardInfo(
            id,
            false,
            card.getName(),
            card.getManaCost().getText(),
            typeLine(card),
            creature ? String.valueOf(card.getPower().getValue()) : null,
            creature ? String.valueOf(card.getToughness().getValue()) : null,
            rules(card.getRules(game)));
    }

    String ref(MageObject object) {
        return refs.ref(object.getId(), object.getZoneChangeCounter(game));
    }

    String objectRef(UUID id) {
        MageObject object = game.getObject(id);
        return refs.ref(id, object == null ? 0 : object.getZoneChangeCounter(game));
    }

    private String permanentRef(UUID id) {
        Permanent permanent = game.getPermanent(id);
        return permanent == null ? objectRef(id) : ref(permanent);
    }

    /**
     * The top of a library for as long as a card shows it (v0.9.14, the owner's request). XMage lists
     * such a card in its looked-at or revealed cards only for the moment it tells its client, and
     * clears the list as it asks for priority, so a seat's view at its own priority never had it
     * and the table showed it for an instant. Here it is read from what holds: a player whose top
     * card is played revealed (Future Sight) shows it to every seat; a player who may look at their
     * top card any time (Bolas's Citadel, Mystic Forge) shows it to their own seat, and to the seat
     * that controls their turn. Each is a group of its library, in place of XMage's passing one.
     */
    private void libraryTops(UUID viewer, List<SeatView.CardGroup> revealed, List<SeatView.CardGroup> lookedAt) {
        Set<UUID> own = viewer == null ? Set.of() : new HashSet<>(Visibility.seesFor(game, viewer));
        for (UUID id : seatIds) {
            Player player = game.getPlayer(id);
            Card top = player == null || !player.isInGame() ? null : player.getLibrary().getFromTop(game);
            if (top == null) {
                continue;
            }
            String ref = objectRef(top.getId());
            int seat = seatIds.indexOf(id);
            if (player.isTopCardRevealed()) {
                revealed.removeIf(group -> isOnly(group, ref));
                revealed.add(new SeatView.CardGroup("Top of " + plain(player.getName()) + "'s library",
                    List.of(card(top, true)), seat));
            } else if (own.contains(id) && Visibility.looksAtTop(game, id)) {
                lookedAt.removeIf(group -> isOnly(group, ref));
                lookedAt.add(new SeatView.CardGroup(id.equals(viewer) ? "Top of your library"
                    : "Top of " + plain(player.getName()) + "'s library", List.of(card(top, true)), seat));
            }
        }
    }

    private static boolean isOnly(SeatView.CardGroup group, String ref) {
        return group.cards().size() == 1 && ref.equals(group.cards().get(0).id());
    }

    /**
     * A revealed or looked-at group. XMage keeps a card listed after it moves, and its id here is the
     * card's current one, so since v0.8.3 a card that has since gone face down (exiled face down,
     * turned or cast face down) is shown hidden, unless the seat may see it face down: naming it
     * would tell the seat which face-down object it is.
     */
    private SeatView.CardGroup group(String name, Cards cards, UUID viewer) {
        List<SeatView.CardInfo> shown = new ArrayList<>();
        // The seat whose library holds them all (v0.9.14): none for an empty group, cards of two
        // libraries, or a group with a card that has since left its library.
        Integer librarySeat = null;
        boolean inOneLibrary = true;
        for (Card card : cards.getCards(game)) {
            shown.add(card(card, !Visibility.faceDown(game, card.getId())
                || Visibility.identityVisible(game, card.getId(), viewer)));
            Integer seat = game.getState().getZone(card.getId()) == Zone.LIBRARY
                ? seatOrNull(card.getOwnerId()) : null;
            inOneLibrary &= seat != null && (librarySeat == null || librarySeat.equals(seat));
            librarySeat = seat;
        }
        return new SeatView.CardGroup(plain(name), shown, inOneLibrary && !shown.isEmpty() ? librarySeat : null);
    }

    private String typeLine(MageObject object) {
        List<String> words = new ArrayList<>();
        object.getSuperType(game).forEach(type -> words.add(type.toString()));
        object.getCardType(game).forEach(type -> words.add(type.toString()));
        List<String> subtypes = object.getSubtype(game).stream().map(Object::toString).toList();
        String line = String.join(" ", words);
        return subtypes.isEmpty() ? line : line + " — " + String.join(" ", subtypes);
    }

    private static Map<String, Integer> counters(Counters counters) {
        Map<String, Integer> counts = new TreeMap<>();
        for (Counter counter : counters.values()) {
            if (counter.getCount() > 0) {
                counts.put(counter.getName(), counter.getCount());
            }
        }
        return counts;
    }

    private static List<String> rules(List<String> rules) {
        return rules.stream().map(SeatViews::plain).filter(line -> !line.isEmpty()).toList();
    }

    /** XMage's text without HTML and without its short object ids, which derive from internal UUIDs. */
    static String plain(String text) {
        return SHORT_IDS.matcher(MatchLog.plain(text)).replaceAll("");
    }

    private Integer seatOrNull(UUID playerId) {
        int seat = playerId == null ? -1 : seatIds.indexOf(playerId);
        return seat < 0 ? null : seat;
    }

    int seatOf(UUID playerId) {
        return seatIds.indexOf(playerId);
    }
}
