import { describe, expect, it } from "vitest";
import { card, eras, product, products } from "./fixtures";
import {
  boughtLine,
  byEra,
  describeCard,
  filtered,
  glowOf,
  kindLabels,
  kindsOf,
  landsLine,
  matches,
  noFilters,
  purchaseKey,
  tokens,
  yearsOf,
} from "./shop";

describe("the shop's helpers", () => {
  it("says prices in tokens", () => {
    expect(tokens(150_000)).toBe("150,000 tokens");
    expect(tokens(1)).toBe("1 token");
  });

  it("names the basic land packs (v0.6.4)", () => {
    expect(kindLabels.lands).toBe("Basic Land Pack");
    expect(landsLine({ booster: "basic-lands" })).toBe(
      "40 of each basic land, from every edition since Alpha",
    );
    expect(landsLine({ booster: "basic-lands-g" })).toBe(
      "40 lands, from every edition since Alpha",
    );
  });

  it("searches by set name, set code or product name", () => {
    expect(matches(product(), "zen")).toBe(true);
    expect(matches(product(), "ZNR")).toBe(true);
    expect(matches(product(), "rising draft")).toBe(true);
    expect(matches(product(), "revised")).toBe(false);
    expect(matches(product(), "  ")).toBe(true);
  });

  it("filters by year and type, and sorts by date or price", () => {
    const names = (sort: typeof noFilters.sort, extra = {}) =>
      filtered(products, { ...noFilters, sort, ...extra }).map(
        (item) => item.set_code,
      );
    expect(names("newest")).toEqual(["FRA", "ZNR", "3ED"]);
    expect(names("oldest")).toEqual(["3ED", "ZNR", "FRA"]);
    expect(names("cheapest")).toEqual(["ZNR", "FRA", "3ED"]);
    expect(names("dearest")).toEqual(["3ED", "FRA", "ZNR"]);
    expect(names("newest", { year: "2020" })).toEqual(["ZNR"]);
    expect(names("newest", { kind: "booster" })).toEqual(["3ED"]);
    expect(yearsOf(products)).toEqual([2026, 2020, 1994]);
    expect(kindsOf(products)).toEqual(["booster", "draft", "play"]);
  });

  it("groups by era in the eras' order, or not at all when sorted by price", () => {
    const groups = byEra(products, eras, "newest");
    expect(groups.map((group) => group.era?.id)).toEqual([
      "play",
      "collector",
      "first",
    ]);
    expect(
      byEra(products, eras, "oldest").map((group) => group.era?.id),
    ).toEqual(["first", "collector", "play"]);
    const flat = byEra(products, eras, "cheapest");
    expect(flat).toHaveLength(1);
    expect(flat[0].era).toBeNull();
    expect(byEra([], eras, "dearest")).toEqual([]);
  });

  it("announces cards and picks their glow", () => {
    expect(
      describeCard(card(1, { name: "Gisela", rarity: "mythic", new: true })),
    ).toBe("Mythic rare, Gisela, new to your library");
    expect(describeCard(card(2, { finish: "etched" }))).toBe(
      "Common, Common Card 2, etched foil",
    );
    expect(glowOf(card(1, { rarity: "rare" }))).toBe("rare");
    expect(glowOf(card(1, { rarity: "mythic" }))).toBe("mythic");
    expect(glowOf(card(1))).toBeNull();
  });

  it("says after a purchase what went into the packs (v1.1.3)", () => {
    const bought = {
      pack: "pack-9",
      product: product(),
      tokens: 4_070,
      balance: 930,
      repeated: false,
      openable: true,
      holds: [],
    };
    const play = {
      id: "p1",
      name: "Reality Fracture Play Booster",
      count: 6,
    };
    const promo = {
      id: "p2",
      name: "Reality Fracture Prerelease Promo Pack",
      count: 1,
    };
    // A pack is a pack.
    expect(boughtLine("Zendikar Rising Draft Booster", bought)).toBe(
      "You bought a Zendikar Rising Draft Booster for 4,070 tokens. It waits in your packs below.",
    );
    // A kit keeps no pack of its own: the line names what it handed over, so nobody looks
    // for the kit among the packs (the owner's report of 2026-12-19).
    expect(
      boughtLine("Reality Fracture Prerelease Pack", {
        ...bought,
        openable: false,
        holds: [play, promo],
      }),
    ).toBe(
      "You bought a Reality Fracture Prerelease Pack for 4,070 tokens. Leng opened it for you: " +
        "6 × Reality Fracture Play Booster and 1 × Reality Fracture Prerelease Promo Pack are in your packs below.",
    );
    expect(
      boughtLine("A wrapper", { ...bought, openable: false, holds: [promo] }),
    ).toMatch(
      /Leng opened it for you: 1 × Reality Fracture Prerelease Promo Pack is in your packs below\.$/,
    );
    // A bundle with cards of its own is a pack too, beside the ones it held.
    expect(boughtLine("A bundle", { ...bought, holds: [play] })).toMatch(
      /It waits in your packs below, with 6 × Reality Fracture Play Booster\.$/,
    );
    expect(boughtLine("A box", { ...bought, openable: false })).toMatch(
      /What it held is in your packs below\.$/,
    );
  });

  it("makes a fresh purchase key each time", () => {
    const first = purchaseKey();
    expect(first).toMatch(/^[0-9a-f]{32}$/);
    expect(purchaseKey()).not.toBe(first);
  });
});
