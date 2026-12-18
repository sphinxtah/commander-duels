import { describe, expect, it } from "vitest";
import {
  DEFAULT_KINGS_TABLE,
  HOUSE_RULE_DETAIL,
  PRACTICE_KINGS_TABLE,
  kingsAttackWords,
  settingsLine,
  settingsSentence,
  settingsTags,
} from "./kingsTable";
import { MAX_TURN_LIMIT, defaultTurnLimit } from "./tables";

// The house rule as the lobby, a table and the game's menu say it (v0.9.7; since v1.1.0 its guard
// is the rule's own), and the turn limit a table shows before the API names it.

describe("King's Table's house rule, guarding the Kings (v1.1.0)", () => {
  const on = { ...DEFAULT_KINGS_TABLE, king_attacks_anyone: true };

  it("says whom a King may attack: the opposing Generals, the other King only once guarded no longer", () => {
    expect(kingsAttackWords(DEFAULT_KINGS_TABLE)).toBe(
      "A King attacks only an opponent beside them and in range, as a General does",
    );
    const guarded =
      "A King's creatures may attack any opposing General, and the other King once one of that King's Generals is defeated";
    expect(kingsAttackWords(PRACTICE_KINGS_TABLE)).toBe(guarded);
    expect(kingsAttackWords(on)).toBe(guarded);
    // Settings from before v1.1.0 that asked the guard off play guarded all the same.
    expect(kingsAttackWords({ ...on, guarded_kings: false })).toBe(guarded);
    expect(HOUSE_RULE_DETAIL).toMatch(
      /either opposing General; the other King only once one of that King's Generals is defeated/,
    );
  });

  it("tags the house rule alone, in the lobby and in the game's menu", () => {
    expect(settingsTags(DEFAULT_KINGS_TABLE)).toEqual([
      "Commander decks",
      "Everyone 40",
      "King can attack anyone: off",
    ]);
    expect(settingsTags({ ...on, guarded_kings: true })).toEqual([
      "Commander decks",
      "Everyone 40",
      "King can attack anyone: on",
    ]);
    expect(settingsLine(on)).toBe(
      "Commander decks · Everyone 40 · King can attack anyone: on",
    );
    // The engine's echo of a game from before v0.9.7 reads as it always did.
    expect(
      settingsLine({
        deck_format: "legacy",
        life: "all_20",
        king_attacks_anyone: true,
      }),
    ).toBe("Legacy decks · Everyone 20 · King can attack anyone: on");
  });

  it("says the settings in sentences", () => {
    expect(settingsSentence(DEFAULT_KINGS_TABLE)).toBe(
      "Commander decks for all six players (100 cards with a commander, singleton; every player has a commander, Generals too). Every player starts at 40 life. House rule off: a King attacks only an opponent beside them and in range, as a General does.",
    );
    expect(settingsSentence(PRACTICE_KINGS_TABLE)).toMatch(
      /House rule on: a King's creatures may attack any opposing General, and the other King once one of that King's Generals is defeated; spells and abilities still keep to range\.$/,
    );
  });
});

describe("a game's turn limit (v0.9.7)", () => {
  it("is 40 turns for each player unless someone names one", () => {
    expect(defaultTurnLimit("legacy", 1)).toBe(80);
    expect(defaultTurnLimit("commander", 1)).toBe(80);
    expect(defaultTurnLimit("commander", 2)).toBe(120);
    expect(defaultTurnLimit("commander", 3)).toBe(160);
    expect(defaultTurnLimit("kings_table", 5)).toBe(240);
    // Two-Headed Giant's teams take their turns together: 80 turns are 40 for each player.
    expect(defaultTurnLimit("two_headed_giant", 3)).toBe(80);
    expect(MAX_TURN_LIMIT).toBeGreaterThanOrEqual(240);
  });
});
