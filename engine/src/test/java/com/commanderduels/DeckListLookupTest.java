package com.commanderduels;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonParser;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import mage.cards.Card;
import mage.cards.decks.Deck;
import mage.cards.repository.CardInfo;
import mage.cards.repository.CardRepository;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;

/**
 * Looking a card up by its name (v1.1.1). XMage answers a name it does not find by reading every
 * printing for another face of that name, which takes from a tenth of a second to seconds each time,
 * by how much of the database its cache holds. Reading a deck list looked up every entry and every
 * stand-in, so a deck of stand-ins XMage has never heard of spent its game's start on that, in the
 * front process and again in the game's own: the owner's Star Trek deck We Are the Borg (fourteen
 * such cards, its commander among them) never started, and the site said the rules engine was not
 * answering. The deck's list here is the one the API sent. Needs ./db.
 */
class DeckListLookupTest {
    /** The deck list of the owner's game of 2026-12-18, as the API describes it to the engine. */
    static final String BORG = "decks/we-are-the-borg.json";

    @BeforeAll
    static void loadCards() {
        assertTrue(CardDatabase.load().printings() > 50_000);
        Tables.actAsClient();
    }

    static String borg() throws IOException {
        try (InputStream stream = DeckListLookupTest.class.getClassLoader().getResourceAsStream(BORG)) {
            assertNotNull(stream, BORG);
            return new String(stream.readAllBytes(), StandardCharsets.UTF_8);
        }
    }

    /** A Commander game of the deck against one bot, as the Play page asks for it. */
    static String game(String gameId) throws IOException {
        return "{\"format\":\"commander\",\"skill\":6,\"turn_cap\":80,"
            + (gameId == null ? "" : "\"game_id\":\"" + gameId + "\",")
            + "\"seats\":[{\"player\":\"human\",\"deck_list\":" + borg() + "},{\"player\":\"bot\"}]}";
    }

    @Test
    void aNameTheDatabaseLacksIsNotAskedOfIt() {
        for (String name : List.of("The Borg Queen", "Queen's Diamond", "V\u00f5x, Child of the Collective",
                "the borg queen", "No Card Of This Name At All")) {
            long before = DeckLists.asked();
            assertNull(DeckLists.find(name), name);
            assertEquals(before, DeckLists.asked(), name + " was looked up in XMage's database, which reads"
                + " every printing for a name it lacks");
        }
    }

    @Test
    void aNameTheDatabaseHoldsIsFoundAsXmageFindsIt() {
        // Its own name, a split card whole and by either half, an adventure's spell, a back face and
        // a flipped one: each is the card XMage's own lookup gives.
        for (String name : List.of("Sol Ring", "Island", "Fire // Ice", "Fire", "Ice", "Bonecrusher Giant", "Stomp",
                "Valki, God of Lies", "Tibalt, Cosmic Impostor", "Delver of Secrets", "Insectile Aberration",
                "Akki Lavarunner", "Tok-Tok, Volcano Born", "Cryptic Spires")) {
            CardInfo direct = CardRepository.instance.findPreferredCoreExpansionCard(name);
            assertNotNull(direct, "XMage has no " + name);
            CardInfo found = DeckLists.find(name);
            assertNotNull(found, name);
            assertEquals(direct.getName() + " " + direct.getClassName(), found.getName() + " " + found.getClassName(),
                name);
        }
        // Another case is the same card, as before.
        assertEquals("Sol Ring", DeckLists.find("sol ring").getName());
        assertEquals("Lightning Bolt", DeckLists.find("LIGHTNING BOLT").getName());
        assertEquals("Tibalt, Cosmic Impostor",
            CardRepository.instance.findPreferredCoreExpansionCard("Valki, God of Lies").getSecondSideName());
        assertEquals(DeckLists.find("Tibalt, Cosmic Impostor").getName(),
            DeckLists.find("tibalt, cosmic impostor").getName());
        assertTrue(DeckLists.takesChoice("Cryptic Spires") && DeckLists.takesChoice("cryptic spires"));
    }

    @Test
    void aDeckOfStandInsIsReadWithoutAskingTheDatabase() throws Exception {
        long before = DeckLists.asked();
        DeckLists.CustomDeck deck = DeckLists.parse(JsonParser.parseString(borg()), GameFormat.COMMANDER);
        assertEquals(before, DeckLists.asked(), "reading a deck list looked names up in XMage's database:"
            + " only Cryptic Spires's own name is, for its choice");
        assertEquals(14, deck.standIns().size());
        assertEquals(List.of("The Borg Queen"), deck.commanders());

        // Its other cards are XMage's own, each asked for once; a stand-in never is.
        List<String> unknown = DeckLists.unknown(deck);
        assertTrue(unknown.isEmpty(), unknown.toString());
        assertEquals(before + deck.cards().size() - 13, DeckLists.asked());
        Deck loaded = DeckLists.load(deck);
        assertEquals(99, loaded.getCards().size());
        assertEquals(13, loaded.getCards().stream().filter(card -> card instanceof StandInCard).count());
        Card commander = loaded.getSideboard().iterator().next();
        assertInstanceOf(StandInCard.class, commander);
        assertEquals("The Borg Queen", commander.getName());
        assertTrue(commander.isLegendary() && commander.isCreature() && commander.isArtifact());
    }

    @Test
    void theDecksGameStartsAndAsksItsPlayer() throws Exception {
        long before = DeckLists.asked();
        HumanGameRequest request = HumanGameRequest.parse(game(null), () -> 1118L, true);
        assertEquals(before, DeckLists.asked());
        assertEquals(List.of(), request.unknownCards());
        HumanGame game = Tables.start(request, HumanGame.Hooks.NONE);
        try {
            HumanGame.Snapshot first = Tables.nextPrompt(game, 0, -1);
            assertNotNull(first.prompt(), "the game ended before it asked: " + first.result());
            // The stand-in commander waits in the command zone, with the identity its colours give.
            SeatView.PlayerState you = first.view().you();
            assertEquals("WUB", you.colorIdentity());
            assertEquals(List.of("The Borg Queen"), you.commanders().stream().map(SeatView.CommanderState::name).toList());
            assertEquals("command", you.commanders().get(0).zone());
        } finally {
            game.close("test");
        }
    }
}
