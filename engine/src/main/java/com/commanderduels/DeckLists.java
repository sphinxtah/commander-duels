package com.commanderduels;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.locks.ReentrantLock;
import mage.cards.Card;
import mage.cards.c.CrypticSpires;
import mage.cards.decks.Deck;
import mage.cards.decks.DeckCardInfo;
import mage.cards.decks.DeckCardLists;
import mage.cards.repository.CardInfo;
import mage.cards.repository.CardRepository;
import mage.game.GameException;

/**
 * Deck lists named card by card, for service games: SysOp's test decks from any card the engine
 * implements ({@code cards.any}). Names are resolved in XMage's card database, exactly first and
 * then ignoring case, to XMage's preferred printing. No format rules are checked: a list may hold
 * any card in any number. Commander lists name one or two commanders, which XMage seats in the
 * command zone from the sideboard.
 *
 * <p>Since v0.5.0 a Legacy list may also name its {@code sideboard}: XMage keeps those cards outside
 * the game, where only effects that reach for a card from outside it (Burning Wish, FMT07) find
 * them. No view shows a sideboard; the API sends players' own decks with theirs.
 *
 * <p>Since v0.6.2 a list may describe {@code stand_ins}: cards the engine has no implementation of,
 * each by its name, printed mana cost, types, subtypes, supertypes, colours, power and toughness,
 * loyalty and defense. Any entry or commander naming one is made as a {@link StandInCard} from its
 * description, never looked up in XMage's database, so a card XMage implements but the site's checks
 * held back plays as a stand-in too. A list without {@code stand_ins} reads as before.
 *
 * <p>Since v0.8.0 a Commander list may name a {@code reserve}: one card and its threshold, the campaign
 * finale's incarnation, kept out of the deck and brought into the game by {@link CampaignReserve}. Since
 * v0.9.6 its {@code mode} may be {@code court} (ward 15, a King's Table game with Commander decks): the card
 * starts the game on the battlefield and comes back at its controller's upkeep, and takes no threshold.
 */
final class DeckLists {
    static final int MAX_ENTRIES = 250;
    static final int MAX_COUNT = 250;
    static final int MAX_CARDS = 1000;
    static final int MAX_NAME = 200;
    static final int MAX_COMMANDERS = 2;
    static final int MAX_SEARCH = 50;
    /** XMage refuses a deck entry above 99 copies; larger counts become several entries. */
    private static final int XMAGE_MAX_PER_ENTRY = 99;
    private static final Set<String> FIELDS = Set.of("cards", "commanders", "sideboard", "stand_ins", "reserve",
        "opening");
    /** At most an opening hand's worth of cards on top of a stacked library (v0.9.1). */
    static final int MAX_OPENING = 7;
    private static final Set<String> RESERVE_FIELDS = Set.of("name", "threshold", "mode");
    /** A reserve card's threshold: the life at or below which it first crosses (v0.8.0). */
    static final int MAX_THRESHOLD = 999;
    private static final Set<String> ENTRY_FIELDS = Set.of("name", "count", "choice");
    /** The colours a choice is two of, in the order a choice is written (v0.9.12). */
    private static final String COLORS = "WUBRG";
    private static final Set<String> STAND_IN_FIELDS = Set.of("name", "mana_cost", "types", "subtypes", "supertypes",
        "colors", "power", "toughness", "loyalty", "defense");
    static final int MAX_STAND_IN_TEXT = 64;
    static final int MAX_STAND_IN_WORDS = 16;
    /** What joins the halves of a card's name: XMage looks such a name up by its indexed name alone. */
    private static final String HALVES = " // ";
    /** Cryptic Spires's name in lower case: the one card that takes a choice as a deck is built. */
    private static final String SPIRES = "cryptic spires";
    /** The database's names, read once ({@link #warm}). */
    private static volatile Names names;
    private static final ReentrantLock NAMES_LOCK = new ReentrantLock();
    private static final AtomicLong ASKED = new AtomicLong();

    /**
     * Every name the database finds a card by (each face's, and a split card's halves), as XMage
     * spells it and by its lower case. Empty when the database could not list them: every name is
     * then asked of it, as before v1.1.1.
     */
    private record Names(Set<String> exact, Map<String, String> ignoringCase) {
        static final Names UNLISTED = new Names(Set.of(), Map.of());
    }

    /**
     * A deck list's entry. Since v0.9.12 it may carry a {@code choice} made as the deck was built:
     * Cryptic Spires's two circled colours, two different letters of WUBRG. Every copy of that
     * card names one (unless the list describes it as a stand-in), and no other card takes one.
     */
    record Entry(String name, int count, String choice) {
        Entry(String name, int count) {
            this(name, count, null);
        }
    }

    /**
     * A campaign finale's incarnation (v0.8.0): its card, and the life at which it first crosses; or since
     * v0.9.6 the court's ({@code court}): on the battlefield from the start, back at each upkeep it is not.
     */
    record Reserve(String name, int threshold, boolean court) {
        Reserve(String name, int threshold) {
            this(name, threshold, false);
        }
    }

    /**
     * A deck as named in a request, before resolution; the sideboard is Legacy's only. Since v0.6.2
     * the stand-ins it describes, by name.
     */
    record CustomDeck(List<Entry> cards, List<String> commanders, List<Entry> sideboard,
                      Map<String, StandInCard.Description> standIns, List<Reserve> reserve, List<String> opening) {
        CustomDeck {
            cards = List.copyOf(cards);
            commanders = List.copyOf(commanders);
            sideboard = List.copyOf(sideboard);
            standIns = Map.copyOf(standIns);
            reserve = List.copyOf(reserve);
            opening = List.copyOf(opening);
        }

        CustomDeck(List<Entry> cards, List<String> commanders, List<Entry> sideboard,
                   Map<String, StandInCard.Description> standIns, List<Reserve> reserve) {
            this(cards, commanders, sideboard, standIns, reserve, List.of());
        }

        CustomDeck(List<Entry> cards, List<String> commanders, List<Entry> sideboard,
                   Map<String, StandInCard.Description> standIns) {
            this(cards, commanders, sideboard, standIns, List.of());
        }

        CustomDeck(List<Entry> cards, List<String> commanders, List<Entry> sideboard) {
            this(cards, commanders, sideboard, Map.of());
        }

        CustomDeck(List<Entry> cards, List<String> commanders) {
            this(cards, commanders, List.of());
        }
    }

    /** Names the card database does not know. */
    static final class UnknownCards extends Exception {
        private static final long serialVersionUID = 1L;
        private final transient List<String> names;

        UnknownCards(List<String> names) {
            super("Unknown cards: " + String.join(", ", names));
            this.names = List.copyOf(names);
        }

        List<String> names() {
            return names;
        }
    }

    private DeckLists() {}

    /** Reads {@code {"cards": [{"name", "count"}], "commanders": [...]}}; commanders only in Commander. */
    static CustomDeck parse(JsonElement element, GameFormat format) throws JsonRequest.Invalid {
        if (element == null || !element.isJsonObject()) {
            throw new JsonRequest.Invalid("seats[].deck_list must be an object");
        }
        JsonObject json = element.getAsJsonObject();
        JsonRequest.onlyFields(json, FIELDS, "seats[].deck_list.");
        JsonElement cards = json.get("cards");
        if (cards == null || !cards.isJsonArray() || cards.getAsJsonArray().isEmpty()) {
            throw new JsonRequest.Invalid("seats[].deck_list.cards must list 1 to " + MAX_ENTRIES + " entries");
        }
        List<Entry> entries = entries(cards, "cards");
        List<Entry> sideboard = List.of();
        if (json.has("sideboard")) {
            // King's Table with Legacy decks (v0.8.7) keeps the deck's sideboard as Legacy does.
            if (format != GameFormat.LEGACY && format != GameFormat.KINGS_TABLE_LEGACY) {
                throw new JsonRequest.Invalid("only Legacy deck lists have a sideboard");
            }
            sideboard = entries(json.get("sideboard"), "sideboard");
        }
        int total = 0;
        for (Entry entry : entries) {
            total += entry.count();
        }
        for (Entry entry : sideboard) {
            total += entry.count();
        }
        if (total > MAX_CARDS) {
            throw new JsonRequest.Invalid("a deck_list holds at most " + MAX_CARDS + " cards");
        }
        List<String> commanders = new ArrayList<>();
        if (json.has("commanders")) {
            JsonElement list = json.get("commanders");
            if (!list.isJsonArray() || list.getAsJsonArray().size() > MAX_COMMANDERS) {
                throw new JsonRequest.Invalid("seats[].deck_list.commanders must list at most " + MAX_COMMANDERS);
            }
            for (JsonElement item : list.getAsJsonArray()) {
                JsonObject holder = new JsonObject();
                holder.add("commander", item);
                commanders.add(JsonRequest.string(holder, "commander", MAX_NAME).strip());
            }
        }
        if (format.commanderDecks() && commanders.isEmpty()) {
            throw new JsonRequest.Invalid("a Commander deck_list names one or two commanders");
        }
        if (!format.commanderDecks() && !commanders.isEmpty()) {
            throw new JsonRequest.Invalid("only Commander deck lists have commanders");
        }
        Map<String, StandInCard.Description> standIns = json.has("stand_ins") ? standIns(json.get("stand_ins"))
            : Map.of();
        List<Reserve> reserve = List.of();
        if (json.has("reserve")) {
            if (!format.commanderDecks()) {
                throw new JsonRequest.Invalid("only Commander deck lists have a reserve");
            }
            reserve = reserve(json.get("reserve"));
        }
        List<String> opening = json.has("opening") ? opening(json.get("opening"), entries) : List.of();
        // A card this engine plays as written with a choice is never a stand-in, whatever the list
        // describes: the catalog may still call it one until it has read this engine's cards.
        if (standIns.keySet().stream().anyMatch(DeckLists::takesChoice)) {
            standIns = new HashMap<>(standIns);
            standIns.keySet().removeIf(DeckLists::takesChoice);
        }
        for (List<Entry> list : List.of(entries, sideboard)) {
            for (Entry entry : list) {
                boolean spires = takesChoice(entry.name());
                if (entry.choice() != null && !spires) {
                    throw new JsonRequest.Invalid(entry.name() + " takes no choice: only Cryptic Spires's two"
                        + " colours are chosen as a deck is built");
                }
                if (entry.choice() == null && spires) {
                    throw new JsonRequest.Invalid(entry.name() + " needs its two circled colours: name them as"
                        + " the entry's choice, two different letters of " + COLORS);
                }
            }
        }
        return new CustomDeck(entries, commanders, sideboard, standIns, reserve, opening);
    }

    /**
     * The {@code opening} (v0.9.1): the cards a stacked library holds on top after the game's first
     * shuffle, in draw order, at most an opening hand's worth. Each must be in the deck's {@code cards}
     * as often as it is named. Learn Commander's training hand.
     */
    private static List<String> opening(JsonElement list, List<Entry> entries) throws JsonRequest.Invalid {
        if (list == null || !list.isJsonArray() || list.getAsJsonArray().size() > MAX_OPENING) {
            throw new JsonRequest.Invalid("seats[].deck_list.opening must list at most " + MAX_OPENING + " cards");
        }
        Map<String, Integer> left = new HashMap<>();
        for (Entry entry : entries) {
            left.merge(entry.name().toLowerCase(Locale.ROOT), entry.count(), Integer::sum);
        }
        List<String> names = new ArrayList<>();
        for (JsonElement item : list.getAsJsonArray()) {
            JsonObject holder = new JsonObject();
            holder.add("opening", item);
            String name = JsonRequest.string(holder, "opening", MAX_NAME).strip();
            String key = name.toLowerCase(Locale.ROOT);
            int count = left.getOrDefault(key, 0);
            if (count <= 0) {
                throw new JsonRequest.Invalid("seats[].deck_list.opening names " + name
                    + " more often than the deck's cards hold it");
            }
            left.put(key, count - 1);
            names.add(name);
        }
        return List.copyOf(names);
    }

    /** The {@code reserve}: at most one card, with its threshold (v0.8.0). */
    private static List<Reserve> reserve(JsonElement list) throws JsonRequest.Invalid {
        if (list == null || !list.isJsonArray() || list.getAsJsonArray().size() > 1) {
            throw new JsonRequest.Invalid("seats[].deck_list.reserve must list at most one card");
        }
        List<Reserve> found = new ArrayList<>();
        for (JsonElement item : list.getAsJsonArray()) {
            if (!item.isJsonObject()) {
                throw new JsonRequest.Invalid("a reserve card must be an object");
            }
            JsonObject card = item.getAsJsonObject();
            JsonRequest.onlyFields(card, RESERVE_FIELDS, "seats[].deck_list.reserve[].");
            String name = JsonRequest.string(card, "name", MAX_NAME).strip();
            String mode = card.has("mode") ? JsonRequest.string(card, "mode", 16) : "threshold";
            if (!mode.equals("threshold") && !mode.equals("court")) {
                throw new JsonRequest.Invalid("a reserve card's mode is threshold or court");
            }
            boolean court = mode.equals("court");
            if (court && card.has("threshold")) {
                throw new JsonRequest.Invalid("the court's reserve card takes no threshold");
            }
            BigDecimal threshold = card.has("threshold") ? JsonRequest.integer(card, "threshold")
                : BigDecimal.valueOf(15);
            if (name.isEmpty() || threshold.signum() <= 0
                || threshold.compareTo(BigDecimal.valueOf(MAX_THRESHOLD)) > 0) {
                throw new JsonRequest.Invalid("a reserve card needs a name and a threshold from 1 to " + MAX_THRESHOLD);
            }
            found.add(new Reserve(name, threshold.intValueExact(), court));
        }
        return found;
    }

    /** The {@code stand_ins} a list describes, by name. */
    private static Map<String, StandInCard.Description> standIns(JsonElement list) throws JsonRequest.Invalid {
        if (list == null || !list.isJsonArray() || list.getAsJsonArray().size() > MAX_ENTRIES) {
            throw new JsonRequest.Invalid("seats[].deck_list.stand_ins must list at most " + MAX_ENTRIES + " cards");
        }
        Map<String, StandInCard.Description> found = new HashMap<>();
        for (JsonElement item : list.getAsJsonArray()) {
            if (!item.isJsonObject()) {
                throw new JsonRequest.Invalid("each stand-in must be an object");
            }
            JsonObject card = item.getAsJsonObject();
            JsonRequest.onlyFields(card, STAND_IN_FIELDS, "seats[].deck_list.stand_ins[].");
            String name = JsonRequest.string(card, "name", MAX_NAME).strip();
            if (name.isEmpty() || found.containsKey(name)) {
                throw new JsonRequest.Invalid("each stand-in needs a name of its own");
            }
            found.put(name, new StandInCard.Description(
                name,
                optional(card, "mana_cost", MAX_NAME),
                words(card, "types"),
                words(card, "subtypes"),
                words(card, "supertypes"),
                words(card, "colors"),
                optional(card, "power", MAX_STAND_IN_TEXT),
                optional(card, "toughness", MAX_STAND_IN_TEXT),
                optional(card, "loyalty", MAX_STAND_IN_TEXT),
                optional(card, "defense", MAX_STAND_IN_TEXT)));
        }
        return found;
    }

    /** An optional string field: absent, null or empty is null. */
    private static String optional(JsonObject json, String field, int maxLength) throws JsonRequest.Invalid {
        JsonElement element = json.get(field);
        if (element == null || element.isJsonNull()) {
            return null;
        }
        if (!element.isJsonPrimitive() || !element.getAsJsonPrimitive().isString()
            || element.getAsString().length() > maxLength) {
            throw new JsonRequest.Invalid("stand_ins[]." + field + " must be a string of at most " + maxLength
                + " characters");
        }
        String value = element.getAsString().strip();
        return value.isEmpty() ? null : value;
    }

    /** An optional list of words, such as a stand-in's types. */
    private static List<String> words(JsonObject json, String field) throws JsonRequest.Invalid {
        JsonElement element = json.get(field);
        if (element == null || element.isJsonNull()) {
            return List.of();
        }
        if (!element.isJsonArray() || element.getAsJsonArray().size() > MAX_STAND_IN_WORDS) {
            throw new JsonRequest.Invalid("stand_ins[]." + field + " must list at most " + MAX_STAND_IN_WORDS
                + " words");
        }
        List<String> words = new ArrayList<>();
        for (JsonElement item : element.getAsJsonArray()) {
            if (!item.isJsonPrimitive() || !item.getAsJsonPrimitive().isString()
                || item.getAsString().length() > MAX_STAND_IN_TEXT) {
                throw new JsonRequest.Invalid("stand_ins[]." + field + " must list words of at most "
                    + MAX_STAND_IN_TEXT + " characters");
            }
            words.add(item.getAsString());
        }
        return words;
    }

    /** A list of {@code {"name", "count"}} entries: the main deck's ({@code cards}) or the sideboard's. */
    private static List<Entry> entries(JsonElement list, String field) throws JsonRequest.Invalid {
        if (list == null || !list.isJsonArray() || list.getAsJsonArray().size() > MAX_ENTRIES) {
            throw new JsonRequest.Invalid("seats[].deck_list." + field + " must list at most " + MAX_ENTRIES
                + " entries");
        }
        List<Entry> entries = new ArrayList<>();
        for (JsonElement item : list.getAsJsonArray()) {
            if (!item.isJsonObject()) {
                throw new JsonRequest.Invalid("each deck_list entry must be an object");
            }
            JsonObject entry = item.getAsJsonObject();
            JsonRequest.onlyFields(entry, ENTRY_FIELDS, "seats[].deck_list." + field + "[].");
            String name = JsonRequest.string(entry, "name", MAX_NAME).strip();
            BigDecimal count = entry.has("count") ? JsonRequest.integer(entry, "count") : BigDecimal.ONE;
            if (name.isEmpty() || count.signum() <= 0 || count.compareTo(BigDecimal.valueOf(MAX_COUNT)) > 0) {
                throw new JsonRequest.Invalid("each deck_list entry needs a name and a count from 1 to " + MAX_COUNT);
            }
            entries.add(new Entry(name, count.intValueExact(), entry.has("choice") ? choice(entry) : null));
        }
        return entries;
    }

    /** An entry's choice (v0.9.12): two different colours, kept in WUBRG order. */
    private static String choice(JsonObject entry) throws JsonRequest.Invalid {
        String letters = JsonRequest.string(entry, "choice", 2).strip().toUpperCase(Locale.ROOT);
        if (letters.length() != 2 || letters.charAt(0) == letters.charAt(1)
            || COLORS.indexOf(letters.charAt(0)) < 0 || COLORS.indexOf(letters.charAt(1)) < 0) {
            throw new JsonRequest.Invalid("a deck_list entry's choice is two different letters of " + COLORS);
        }
        return COLORS.indexOf(letters.charAt(0)) < COLORS.indexOf(letters.charAt(1)) ? letters
            : new StringBuilder(letters).reverse().toString();
    }

    /**
     * Whether the card with this name takes a choice as a deck is built: Cryptic Spires. It has one
     * face, so only its own name names it and no other name is looked up (v1.1.1): reading a deck
     * list asks the database nothing.
     */
    static boolean takesChoice(String name) {
        if (!SPIRES.equals(name.toLowerCase(Locale.ROOT))) {
            return false;
        }
        CardInfo card = find(name);
        return card != null && CrypticSpires.class.getName().equals(card.getClassName());
    }

    /** The names in {@code deck} that the card database does not know and no stand-in describes. */
    static List<String> unknown(CustomDeck deck) {
        Set<String> missing = new LinkedHashSet<>();
        for (String name : names(deck)) {
            if (!deck.standIns().containsKey(name) && find(name) == null) {
                missing.add(name);
            }
        }
        return List.copyOf(missing);
    }

    /**
     * The deck as XMage cards: the list as its main deck, and as its sideboard the commanders (in
     * Commander) or the sideboard's cards (in Legacy).
     */
    static Deck load(CustomDeck deck) throws GameException, UnknownCards {
        List<String> missing = unknown(deck);
        if (!missing.isEmpty()) {
            throw new UnknownCards(missing);
        }
        var lists = new DeckCardLists();
        lists.setName("custom");
        List<Card> mainStandIns = new ArrayList<>();
        List<Card> sideStandIns = new ArrayList<>();
        for (Entry entry : deck.cards()) {
            if (!standIn(deck, entry.name(), entry.count(), mainStandIns)) {
                add(lists.getCards(), find(entry.name()), entry.count());
            }
        }
        for (String commander : deck.commanders()) {
            if (!standIn(deck, commander, 1, sideStandIns)) {
                add(lists.getSideboard(), find(commander), 1);
            }
        }
        for (Entry entry : deck.sideboard()) {
            if (!standIn(deck, entry.name(), entry.count(), sideStandIns)) {
                add(lists.getSideboard(), find(entry.name()), entry.count());
            }
        }
        Deck loaded = Deck.load(lists, false, false);
        circle(loaded.getCards(), deck.cards());
        circle(loaded.getSideboard(), deck.sideboard());
        loaded.getCards().addAll(mainStandIns);
        loaded.getSideboard().addAll(sideStandIns);
        return loaded;
    }

    /**
     * Circles each copy of Cryptic Spires with the colours its entry chose (v0.9.12): the choice is
     * made as the deck is built, so the card has it before the game sees it. A copy no entry gave
     * a choice (a deck made in code, not read from a request) stays a land with no mana ability.
     */
    private static void circle(Iterable<Card> cards, List<Entry> entries) {
        var choices = new java.util.ArrayDeque<String>();
        for (Entry entry : entries) {
            for (int copy = 0; entry.choice() != null && copy < entry.count(); copy++) {
                choices.add(entry.choice());
            }
        }
        for (Card card : cards) {
            if (card instanceof CrypticSpires spires && spires.getCircled().isEmpty() && !choices.isEmpty()) {
                spires.circle(choices.poll());
            }
        }
    }

    /** Makes {@code count} stand-ins when {@code name} names one, into {@code into}. */
    private static boolean standIn(CustomDeck deck, String name, int count, List<Card> into) {
        StandInCard.Description description = deck.standIns().get(name);
        if (description == null) {
            return false;
        }
        for (int i = 0; i < count; i++) {
            into.add(StandInCard.of(description));
        }
        return true;
    }

    private static void add(List<DeckCardInfo> list, CardInfo card, int count) {
        for (int left = count; left > 0; left -= XMAGE_MAX_PER_ENTRY) {
            list.add(new DeckCardInfo(card.getName(), card.getCardNumber(), card.getSetCode(),
                Math.min(left, XMAGE_MAX_PER_ENTRY)));
        }
    }

    private static List<String> names(CustomDeck deck) {
        List<String> names = new ArrayList<>();
        deck.cards().forEach(entry -> names.add(entry.name()));
        names.addAll(deck.commanders());
        deck.sideboard().forEach(entry -> names.add(entry.name()));
        deck.reserve().forEach(reserve -> names.add(reserve.name()));
        return names;
    }

    /**
     * XMage's preferred printing of the card with this name (any face), or null.
     *
     * <p>Since v1.1.1 the database is asked only for a name it holds. For a name it does not find
     * XMage reads every printing for another face of that name (four columns without an index):
     * a tenth of a second to seconds each time, by how much of the database its cache holds. A deck
     * of stand-ins XMage has never heard of paid that for each of them, twice, in the front process
     * and again in the game's own, and its game was given up before it started. The names the
     * database holds are read once ({@link #warm}); the answer for each is the one XMage gives.
     */
    static CardInfo find(String name) {
        Names known = names();
        // Both halves named: XMage looks the name up whole and then by its first half, each by the
        // indexed name. No listing: the database is asked, as it always was.
        boolean held = name.contains(HALVES) || known.exact().isEmpty() || known.exact().contains(name);
        CardInfo card = held ? ask(name) : null;
        if (card == null) {
            String spelled = known.ignoringCase().get(name.toLowerCase(Locale.ROOT));
            if (spelled != null && !spelled.equals(name)) {
                card = ask(spelled);
            }
        }
        return card;
    }

    /** How often XMage's database has been asked for a name, for the tests. */
    static long asked() {
        return ASKED.get();
    }

    private static CardInfo ask(String name) {
        ASKED.incrementAndGet();
        return CardRepository.instance.findPreferredCoreExpansionCard(name);
    }

    /**
     * Up to {@code limit} card names containing {@code query}, ignoring case: names that start with
     * it first, then the rest, each alphabetically.
     */
    static List<String> search(String query, int limit) {
        String needle = query.strip().toLowerCase(Locale.ROOT);
        if (needle.isEmpty()) {
            return List.of();
        }
        return names().ignoringCase().entrySet().stream()
            .filter(entry -> entry.getKey().contains(needle))
            .sorted(Comparator.<Map.Entry<String, String>, Boolean>comparing(entry -> !entry.getKey().startsWith(needle))
                .thenComparing(Map.Entry::getKey))
            .limit(Math.max(1, Math.min(limit, MAX_SEARCH)))
            .map(Map.Entry::getValue)
            .toList();
    }

    /**
     * Reads the database's names, once for the process: the engine does it as it opens the database
     * (v1.1.1), so that no game's start waits for it.
     */
    static void warm() {
        names();
    }

    private static Names names() {
        Names found = names;
        if (found == null) {
            // A lock, not a monitor: a request's virtual thread may wait here.
            NAMES_LOCK.lock();
            try {
                found = names;
                if (found == null) {
                    Set<String> listed = CardRepository.instance.getNames();
                    if (listed.isEmpty()) {
                        // XMage could not list them (it has logged why): asked again the next time.
                        return Names.UNLISTED;
                    }
                    Map<String, String> ignoringCase = new HashMap<>();
                    for (String name : listed) {
                        ignoringCase.putIfAbsent(name.toLowerCase(Locale.ROOT), name);
                    }
                    found = new Names(Set.copyOf(listed), Map.copyOf(ignoringCase));
                    names = found;
                }
            } finally {
                NAMES_LOCK.unlock();
            }
        }
        return found;
    }
}
