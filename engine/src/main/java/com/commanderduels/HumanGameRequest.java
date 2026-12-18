package com.commanderduels;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import java.math.BigDecimal;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.function.LongSupplier;

/**
 * Inputs to a development game: a format and its seats in turn order, each a human or a bot with a
 * fixture deck. Legacy takes exactly two seats (by default a human then a bot), Commander two to
 * four (by default a human and three bots); at least one seat must be human. A seat without a deck
 * gets the format's first fixture deck that no other seat uses. On the service route a seat may
 * instead carry a {@code deck_list} naming any cards ({@link DeckLists}); the API allows that only
 * for SysOp. Spectators see the game {@code spectatorDelaySeconds} late (default 0). Numbers outside
 * the safe range are clamped. The seed exists for reproducible tests and is never shown to a seat:
 * it determines every shuffle.
 *
 * <p>Since v0.5.0 a request may name {@code starting_seat}, the seat that takes the first turn: the
 * API's best-of-three matches let the loser of a game choose to play or draw the next one (FMT06).
 * Without it a seat drawn at random chooses, in the game, who starts, as before.
 *
 * <p>Since v0.8.3 a service request may carry {@code game_id}, a lower-case UUID the API chooses, so
 * that a create it retries, or cancels before the engine answered, names the same game (see
 * {@link HumanGames}). The development route refuses the field as unknown.
 *
 * <p>Since v0.8.7 the format may be {@code kings_table}, with exactly six seats in the table's order
 * ({@link KingsTableRules}) and its settings in {@code kings_table}: {@code deck_format},
 * {@code life} and {@code king_attacks_anyone}, each defaulting as the owner suggested;
 * {@code guarded_kings} (v0.9.7) is still accepted and, since v1.1.0, ignored: the guard is the
 * house rule's own. A starting seat must then be a King's; without one a King
 * drawn at random starts.
 */
public record HumanGameRequest(long seed, GameFormat format, List<Seat> seats, int skill, int turnCap,
                               int idleTimeoutSeconds, int spectatorDelaySeconds, Integer startingSeat,
                               String gameId, KingsTableRules kingsTable) {
    public static final int DEFAULT_SKILL = 4;
    public static final int MAX_SKILL = 6;
    /**
     * The turn limit a request without one takes (v0.9.7): 40 turns for each player. A limit counts
     * the game's turns, each player's own in turn, so a duel stops after 80, a table of four after
     * 160 and King's Table after 240; in Two-Headed Giant a team takes its turns together, so 80
     * turns are 40 for each player. Before v0.9.7 every game stopped after 60.
     */
    public static final int TURNS_PER_PLAYER = 40;
    public static final int MAX_TURN_CAP = 400;
    public static final int DEFAULT_IDLE_TIMEOUT_SECONDS = 900;
    public static final int MIN_IDLE_TIMEOUT_SECONDS = 5;
    public static final int MAX_IDLE_TIMEOUT_SECONDS = 3600;
    public static final int MAX_SPECTATOR_DELAY_SECONDS = 300;
    public static final String HUMAN = "human";
    public static final String BOT = "bot";
    private static final Set<String> FIELDS = Set.of("seed", "format", "seats", "skill", "turn_cap",
        "idle_timeout_seconds", "spectator_delay_seconds", "starting_seat", "kings_table");
    /** The service route's fields: the development route's and the API's own game id (v0.8.3). */
    private static final Set<String> SERVICE_FIELDS = Set.of("seed", "format", "seats", "skill", "turn_cap",
        "idle_timeout_seconds", "spectator_delay_seconds", "starting_seat", "game_id", "kings_table");
    private static final Set<String> SEAT_FIELDS = Set.of("player", "deck");
    private static final Set<String> SERVICE_SEAT_FIELDS = Set.of("player", "deck", "deck_list");
    /** What a seat's settings call a deck from a deck list. */
    public static final String CUSTOM_DECK = "custom";

    /**
     * @param player human or bot
     * @param deck   a fixture deck's name, or {@link #CUSTOM_DECK} when {@code custom} holds the list
     */
    public record Seat(String player, String deck, DeckLists.CustomDeck custom) {
        public Seat(String player, String deck) {
            this(player, deck, null);
        }

        boolean human() {
            return player.equals(HUMAN);
        }
    }

    public HumanGameRequest {
        seats = List.copyOf(seats);
        if (format.kingsTable() && kingsTable == null) {
            kingsTable = new KingsTableRules(format == GameFormat.KINGS_TABLE_COMMANDER, KingsTableRules.ALL_40, false);
        }
    }

    /** A request in any format but King's Table, or one with its default settings. */
    public HumanGameRequest(long seed, GameFormat format, List<Seat> seats, int skill, int turnCap,
                            int idleTimeoutSeconds, int spectatorDelaySeconds, Integer startingSeat, String gameId) {
        this(seed, format, seats, skill, turnCap, idleTimeoutSeconds, spectatorDelaySeconds, startingSeat, gameId,
            null);
    }

    /** A request whose game the engine names. */
    public HumanGameRequest(long seed, GameFormat format, List<Seat> seats, int skill, int turnCap,
                            int idleTimeoutSeconds, int spectatorDelaySeconds, Integer startingSeat) {
        this(seed, format, seats, skill, turnCap, idleTimeoutSeconds, spectatorDelaySeconds, startingSeat, null);
    }

    /** A request where the game chooses who starts. */
    public HumanGameRequest(long seed, GameFormat format, List<Seat> seats, int skill, int turnCap,
                            int idleTimeoutSeconds, int spectatorDelaySeconds) {
        this(seed, format, seats, skill, turnCap, idleTimeoutSeconds, spectatorDelaySeconds, (Integer) null);
    }

    /** A request with no spectator delay. */
    public HumanGameRequest(long seed, GameFormat format, List<Seat> seats, int skill, int turnCap,
                            int idleTimeoutSeconds) {
        this(seed, format, seats, skill, turnCap, idleTimeoutSeconds, 0);
    }

    /** A request with every seat's deck already chosen, as tests build them. */
    static HumanGameRequest of(long seed, GameFormat format, int skill, int turnCap, int idleTimeoutSeconds,
                               Seat... seats) {
        return new HumanGameRequest(seed, format, List.of(seats), skill, turnCap, idleTimeoutSeconds);
    }

    int humanSeats() {
        return (int) seats.stream().filter(Seat::human).count();
    }

    /** The turn limit of a game of the format with so many seats, when its request names none. */
    static int defaultTurnCap(GameFormat format, int seats) {
        return TURNS_PER_PLAYER * format.turnTakers(seats);
    }

    /** Every deck list's names the card database does not know, in seat and list order. */
    List<String> unknownCards() {
        Set<String> unknown = new java.util.LinkedHashSet<>();
        for (Seat seat : seats) {
            if (seat.custom() != null) {
                unknown.addAll(DeckLists.unknown(seat.custom()));
            }
        }
        return List.copyOf(unknown);
    }

    /** The development route's request: fixture decks only. */
    public static HumanGameRequest parse(String body, LongSupplier seedSource) throws JsonRequest.Invalid {
        return parse(body, seedSource, false);
    }

    /**
     * @param deckLists whether seats may carry a {@code deck_list} and the request a {@code game_id}
     *                  (the service route)
     */
    public static HumanGameRequest parse(String body, LongSupplier seedSource, boolean deckLists)
            throws JsonRequest.Invalid {
        JsonObject json = JsonRequest.object(body, deckLists ? SERVICE_FIELDS : FIELDS);
        String gameId = json.has("game_id") ? JsonRequest.uuid(json, "game_id") : null;
        long seed = json.has("seed") ? JsonRequest.integer(json, "seed").longValueExact() : seedSource.getAsLong();
        GameFormat format = GameFormat.LEGACY;
        KingsTableRules kingsTable = null;
        if (json.has("format")) {
            String id = JsonRequest.string(json, "format", 32);
            if (id.equals(GameFormat.KINGS_TABLE)) {
                kingsTable = KingsTableRules.parse(json.get("kings_table"));
                format = GameFormat.kingsTable(kingsTable.commander());
            } else {
                format = GameFormat.of(id);
            }
            if (format == null) {
                throw new JsonRequest.Invalid("format must be one of " + GameFormat.ids());
            }
        }
        if (kingsTable == null && json.has("kings_table")) {
            throw new JsonRequest.Invalid("kings_table is for the kings_table format only");
        }
        List<String> players = new ArrayList<>();
        List<String> decks = new ArrayList<>();
        List<DeckLists.CustomDeck> customs = new ArrayList<>();
        if (json.has("seats")) {
            JsonElement element = json.get("seats");
            if (!element.isJsonArray() || element.getAsJsonArray().size() < format.minSeats()
                    || element.getAsJsonArray().size() > format.maxSeats()) {
                throw new JsonRequest.Invalid("seats must be a list of " + format.minSeats()
                    + (format.minSeats() == format.maxSeats() ? "" : " to " + format.maxSeats()) + " seats for "
                    + format.id());
            }
            for (JsonElement item : element.getAsJsonArray()) {
                if (!item.isJsonObject()) {
                    throw new JsonRequest.Invalid("each seat must be an object");
                }
                JsonObject seat = item.getAsJsonObject();
                JsonRequest.onlyFields(seat, deckLists ? SERVICE_SEAT_FIELDS : SEAT_FIELDS, "seats[].");
                String player = JsonRequest.string(seat, "player", 8);
                if (!player.equals(HUMAN) && !player.equals(BOT)) {
                    throw new JsonRequest.Invalid("seats[].player must be human or bot");
                }
                if (seat.has("deck") && seat.has("deck_list")) {
                    throw new JsonRequest.Invalid("a seat has a deck or a deck_list, not both");
                }
                players.add(player);
                DeckLists.CustomDeck custom = seat.has("deck_list") ? DeckLists.parse(seat.get("deck_list"), format)
                    : null;
                if (custom != null && !custom.opening().isEmpty() && !player.equals(HUMAN)) {
                    throw new JsonRequest.Invalid("only a human seat's deck_list has an opening");
                }
                decks.add(seat.has("deck") ? deck(seat, format) : custom != null ? CUSTOM_DECK : null);
                customs.add(custom);
            }
        } else {
            players.add(HUMAN);
            for (int seat = 1; seat < (format == GameFormat.LEGACY ? 2 : format.maxSeats()); seat++) {
                players.add(BOT);
            }
            players.forEach(player -> {
                decks.add(null);
                customs.add(null);
            });
        }
        if (!players.contains(HUMAN)) {
            throw new JsonRequest.Invalid("at least one seat must be human");
        }
        Set<String> taken = new HashSet<>(decks);
        List<Seat> seats = new ArrayList<>();
        for (int i = 0; i < players.size(); i++) {
            String deck = decks.get(i);
            if (deck == null) {
                deck = format.decks().stream().filter(name -> !taken.contains(name)).findFirst()
                    .orElse(format.decks().get(i % format.decks().size()));
                taken.add(deck);
            }
            seats.add(new Seat(players.get(i), deck, customs.get(i)));
        }
        Integer startingSeat = null;
        if (json.has("starting_seat")) {
            BigDecimal value = JsonRequest.integer(json, "starting_seat");
            if (value.signum() < 0 || value.compareTo(BigDecimal.valueOf(seats.size() - 1L)) > 0) {
                throw new JsonRequest.Invalid("starting_seat must be a seat of the game, 0 to " + (seats.size() - 1));
            }
            startingSeat = value.intValueExact();
            if (kingsTable != null && !KingsTableRules.king(startingSeat)) {
                throw new JsonRequest.Invalid("starting_seat must be a King's seat, 1 or 4, at King's Table");
            }
        }
        return new HumanGameRequest(
            seed,
            format,
            seats,
            JsonRequest.clamped(json, "skill", DEFAULT_SKILL, 1, MAX_SKILL),
            JsonRequest.clamped(json, "turn_cap", defaultTurnCap(format, seats.size()), 1, MAX_TURN_CAP),
            JsonRequest.clamped(json, "idle_timeout_seconds", DEFAULT_IDLE_TIMEOUT_SECONDS, MIN_IDLE_TIMEOUT_SECONDS,
                MAX_IDLE_TIMEOUT_SECONDS),
            JsonRequest.clamped(json, "spectator_delay_seconds", 0, 0, MAX_SPECTATOR_DELAY_SECONDS),
            startingSeat,
            gameId,
            kingsTable);
    }

    private static String deck(JsonObject seat, GameFormat format) throws JsonRequest.Invalid {
        String deck = JsonRequest.string(seat, "deck", 64);
        if (!format.decks().contains(deck)) {
            throw new JsonRequest.Invalid("seats[].deck must be one of " + format.decks());
        }
        return deck;
    }
}
