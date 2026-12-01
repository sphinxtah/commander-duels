# Pack prices for Leng's card shop

Research for v0.4.0, recorded on 2026-10-21. The data is in [`content/pack-prices.json`](../content/pack-prices.json). For each set and booster type in the shop, it holds the approximate US market price of one sealed English pack, with its source. Until v1.0.0 the shop mapped these USD prices onto its token curve (a current pack cost 500 tokens, a Revised pack 150,000). Since v1.0.0 each product's price is static: its value here at the shop's rate (500 tokens a US dollar in v1.0.0, 150 since v1.0.1), worked out once as the list first names the product, and not changed when the list changes ([prices](shop.md#prices)). The values are a snapshot of a moving market, not appraisals.

**Alpha and Beta** were added in v0.6.1, read on 2026-10-24 ([below](#alpha-and-beta-v061)). Until then they were kept for tournaments; the owner put them on sale on 2026-10-24. The list's `as_of` stays the date of the first research.

**Star Trek** was added in v1.0.0, on 2026-11-30, at the owner's request ([below](#star-trek-v100)).

**Since v1.0.2 this list is no longer the whole shop.** It stays the price of a sealed pack for the 398 booster products the shop started from, and the shop still joins on `(set, booster)`; everything else Magic sells sealed — decks, boxes, bundles, specials — is in `content/sealed-products.json`, which `scripts/sealed_products.py` writes from the same MTGJSON data and from TCGplayer market prices ([the whole catalogue](shop.md#the-whole-catalogue-v102)). Every product of this list is in that catalogue too, matched, and keeps the price it has here.

## What is in the list

- **398 products in 185 sets**, from Alpha, Beta, Unlimited, Arabian Nights and Antiquities (1993–94) to Star Trek (TRK, released 2026-11-13), the current set since v1.0.0. The first research ended at Mystery Booster Commander Edition (2026-10-19), with Reality Fracture (FRA, 2026-10-02) the current set and Star Trek not out yet; its 396 products in 184 sets are what the counts below describe, but for Star Trek's two rows.
- The product list comes from MTGJSON 5.3.0+20261021 (MIT licence). It covers every set's `data.booster` entry that is a physical English pack. `set` is MTGJSON's set code and `booster` is MTGJSON's booster name, exactly as given, so the shop can join on them.
- **By booster type:** draft 136, theme 87 (35-card theme boosters, 2018–22), collector 52, default 23, six-card 19, play 20, set 18, tournament 13, Jumpstart 11 (`jumpstart` and `jumpstart-v2`), starter 9. One each: `premium`, `mirran`, `phyrexian`, `convention`, `convention-2021`, `vip`, `compleat`, `collector-special`, `value`, `chocobo-bundle`.

## How the prices were found

| Method | Count | Meaning |
|---|---|---|
| `pack` | 350 | A market price for one pack. 347 are TCGplayer market prices; 3 are from PriceCharting (Unlimited, Arabian Nights and Beta, which have no TCGplayer market price). |
| `box` | 9 | A TCGplayer booster box (display) market price divided by the number of packs in it. All 9 are theme boosters with no sales of the pack itself. The displays hold mixed colours, so each pack gets the display average. |
| `estimate` | 37 | No usable market price. The `basis` gives the reasoning; `source` is null. |
| `msrp` | 2 | The maker's suggested retail price, for a set that came out after the market prices were read: Star Trek's two boosters (v1.0.0). `source` is null. |

**Sources**
- **TCGplayer** (356 rows): the "market price", which TCGplayer works out from recent completed sales. MTGJSON's sealed-product data gives each pack's TCGplayer product id. The 20 starter and tournament decks and Mystery Booster Commander Edition have no id in MTGJSON, so their ids were found with TCGplayer's own search. The price was read from the product data that the product pages load (`mp-search-api.tcgplayer.com/v2/product/<id>/details`). `source` links the product page, `https://www.tcgplayer.com/product/<id>`, which shows the same figure. `basis` records the TCGplayer product name and how many listings it had.
- **PriceCharting** (3 rows): its ungraded price, taken from completed sales; for Beta, the ungraded sales it lists ([below](#alpha-and-beta-v061)).

**The 37 estimates**
- 19 six-card boosters (2009–13). They have no sales. Each is priced at 6/15 of its set's draft booster.
- 10 theme boosters with no sales of the pack or of its display. Each takes the average of its set's other theme boosters. The five Dominaria theme boosters have no sales at all, so they take the average of the theme boosters from the next three sets.
- Five one-offs:
  - **Summer Magic: $10,000.** A guess. There is no sale or listing anywhere; most of the print run was destroyed.
  - **Unlimited Starter Deck: $9,200.** Revised's starter-deck-to-pack ratio applied to the Unlimited pack.
  - **Ravnica Allegiance Collector Booster: $1,800.** A test-market product. The figure is the lowest of three TCGplayer asking prices; there are no sales.
  - **Compleat Edition booster: $257.** Sold only inside the Compleat Bundle, so it is the bundle's market price minus its 12 Set Boosters and extras.
  - **Bloomburrow Value Booster: $4.25.** Half a Bloomburrow Play Booster.
- Three for Alpha and Beta (v0.6.1): the Alpha booster and both starter decks ([below](#alpha-and-beta-v061)).

**Anchors check out.** Revised is $343.28 (earlier research said about $300). Current Play Boosters are $4–7; Reality Fracture's is $6.07.

**Cheapest and dearest.** The cheapest product is the Dragon's Maze six-card pack ($2.13, estimate). The cheapest priced from sales is the Aetherdrift Play Booster ($4.12). The dearest are the Alpha Starter Deck ($96,733.52, estimate), the Beta Starter Deck ($36,275.05, estimate), the Alpha booster ($24,183.37, estimate), Summer Magic ($10,000, estimate), the Unlimited Starter Deck ($9,200, estimate) and the Beta booster ($8,464.17).

## Alpha and Beta (v0.6.1)

Read on 2026-10-24, for ungraded sealed product: a graded pack (PSA and the like) is a different market, used here only as a check. MTGJSON describes a `default` booster and a `starter` deck for both sets, as for Unlimited. None of the four has a TCGplayer market price, and PriceCharting has a page only for the Beta booster. Card Kingdom lists all four, each out of stock, at prices of its own setting: Alpha booster $19,999.99, Alpha starter deck $79,999.99, Beta booster $6,999.99, Beta starter deck $29,999.99. For the Unlimited and Beta boosters those prices are 11% and 17% under the market price, so their ratios to one another are used, not the prices themselves.

| Product | USD | Method | How |
|---|---|---|---|
| Beta booster | 8,464.17 | `pack` | The mean of the two ungraded sealed packs PriceCharting lists as sold in the past year: $10,495.00 (2026-04-23) and $6,433.33 (2026-02-04), both on eBay. PriceCharting's own ungraded figure, $9,063, is the price of a PSA 6 pack sold at Heritage on 2026-08-20, so it is not used; graded packs (PSA 6–9) sold for $7,438–9,688 in 2026, which agrees. |
| Alpha booster | 24,183.37 | `estimate` | No sale found in 2025–26. The Beta booster times Card Kingdom's Alpha-to-Beta ratio (2.86). Asking prices, for comparison: Ancestral MTG $19,500–32,000 ungraded and $45,000 for a PSA 7 pack; TCGplayer $45,000 (PSA 7) and Cardmarket €59,999, one listing each. |
| Alpha starter deck | 96,733.52 | `estimate` | No sale found. The Alpha booster times Card Kingdom's deck-to-booster ratio for Alpha (4.0). TCGplayer's three listings ask from $99,999.99. |
| Beta starter deck | 36,275.05 | `estimate` | No sale found. The Beta booster times Card Kingdom's deck-to-booster ratio for Beta (4.29). TCGplayer's two listings show no price. |

On the curve these came to 14,000,000 tokens for a Beta booster, 61,000,000 for an Alpha booster, 110,000,000 for a Beta starter deck and 440,000,000 for an Alpha starter deck. In v1.0.0, at 500 tokens a dollar, they cost 4,232,085, 12,091,685, 18,137,525 and 48,366,760; since v1.0.1, at 150, three tenths of that: 1,269,626, 3,627,506, 5,441,258 and 14,510,028. Each `basis` in the file gives the figures and links again.

## Star Trek (v1.0.0)

Star Trek (TRK) came out on 2026-11-13, after this list was read. The booster data job added its Play and Collector Boosters to the shop by itself, with no market value, at the 500 tokens an unpriced product then cost, and the browser drew their packs. On 2026-11-30 the owner named their prices in his pricing scope, from the maker's suggested retail prices, and asked for their pictures:

| Product | USD | Method | Tokens |
|---|---:|---|---:|
| Star Trek Play Booster | 6.99 | `msrp` | 1,049 |
| Star Trek Collector Booster | 37.99 | `msrp` | 5,699 |

The tokens are today's, at 150 a dollar; in v1.0.0, at 500, they were 3,495 and 18,995 (v1.0.1 cut every price in the shop to three tenths).

No market price was read for them. Each row's `basis` names the pack's TCGplayer product (706136 and 706141, as MTGJSON 5.3.0+20261130 gives them), which is where `scripts/pack_art.py --only TRK` copied the two pictures from; the set's symbol is Scryfall's. Its prerelease pack is not a product of the shop.

## The first sets at a quarter (v0.6.2)

**Retired in v1.0.0**, with the curve: the owner's pricing scope of 2026-11-30 removes every earlier multiplier, and these products cost their value at the shop's rate like any other (500 tokens a dollar in v1.0.0: Alpha's booster 12,091,685 tokens, Unlimited's 1,691,500; 150 since v1.0.1: 3,627,506 and 507,450). What follows is how it stood from v0.6.2 to v0.9.14.

At the owner's request (2026-10-24, "reduce the prices of alpha through arabian nights in 1/4 in the shop", asked: a quarter of the price), Alpha, Beta, Unlimited and Arabian Nights cost a quarter of their curve price, rounded to two figures as every price is (`api/products.py` `MARKDOWNS`). Their market prices in this list are unchanged, and a price staff set by hand still wins.

| Product | Curve | Sold at |
|---|---:|---:|
| Alpha booster | 61,000,000 | 15,000,000 |
| Alpha starter deck | 440,000,000 | 110,000,000 |
| Beta booster | 14,000,000 | 3,500,000 |
| Beta starter deck | 110,000,000 | 28,000,000 |
| Unlimited booster | 3,800,000 | 950,000 |
| Unlimited starter deck | 16,000,000 | 4,000,000 |
| Arabian Nights booster | 2,600,000 | 650,000 |

The weekly sale took its 20% off the price sold at, and Administration's Card shop showed each product's curve price beside the price sold at.

## Judgement calls: included

MTGJSON describes each of these as a booster, and each was sold, or can be bought, as a single sealed item. Drop any of them by booster name if the shop should not sell it.

- **Starter decks** (`starter`: 2ED, 3ED, 4ED, ICE, MIR, 5ED, TMP) and **tournament packs** (`tournament`: 13 sets, 1998–2008). They are random 60- and 75-card sealed products, sold one at a time. MTGJSON calls Tempest's a "Starter Deck"; TCGplayer sells the same product as the "Tempest Tournament Pack".
- **Six-card boosters** (`six`, 19 sets). They are real packs, but they have no market today, so every one is an estimate.
- **Theme boosters** (`theme-*`, 87 products in 16 sets).
- **Boosters sold only inside a bigger product:**
  - Compleat Edition booster (`ONE/compleat`, from the Compleat Bundle)
  - Final Fantasy Chocobo Booster (`FIN/chocobo-bundle`, from the Chocobo bundle, $188.05 on TCGplayer)
  - Ravnica: Clue Edition booster (`CLU/default`, from the Clue Edition box)
- **Special packs:**
  - Mystery Booster convention editions (`MB1/convention`, `MB1/convention-2021`)
  - Double Masters VIP Edition (`2XM/vip`)
  - The Lord of the Rings Special Edition Collector Booster (`LTR/collector-special`)
  - 30th Anniversary Edition (`30A/draft`)
  - Bloomburrow Value Booster (`BLB/value`)
- **Sets outside the core set types whose physical English packs MTGJSON describes:**
  - Doctor Who and Fallout collector boosters (`WHO`, `PIP`, set type commander)
  - Avatar Eternal Jumpstart (`TLE`, eternal)
  - 30th Anniversary Edition (`30A`, memorabilia)
  - Secret Lair x MSCHF: The Zeta Set (`SLZ`, box): a 7-card booster pack

## Excluded, and why

| Excluded | Booster names or sets | Why |
|---|---|---|
| Non-English sets | REN (French, German), RIN (Italian); FBB, FWB, 4BB, BCHR have no booster data either | No English printings. |
| Digital boosters (45) | `arena`, `play-arena`, `treasure-chest` | MTG Arena and MTGO only. |
| Japanese boosters (6) | `jp`, `set-jp`, `collector-jp`, `box-topper-jp` | Japanese-language packs. |
| Prerelease packs (135) | `prerelease`, `prerelease-*` | Prerelease promo packs and seeded prerelease kits; not sold as retail packs. |
| Promotional packs (71) | `promo`, `promo-foil`, `buyabox`, `duelspromo`, `showdown`, `preview` | Store and event giveaways. |
| Bundle and fat-pack inserts (30) | `fat-pack`, `bundle-*`, `gift-bundle-*`, `nightmare`, `codex-bundle`, `commander-bundle`, `pizza-bundle`, `secret-lair-bundle-promo`, `chocobo-bundle-scene` | 1–5 promo cards packed into a bundle, not a booster. |
| Collector samples (21) | `collector-sample` | 2-card sample inserts. |
| Box toppers (13) | `box-topper`, `box-topper-foil` | Only come inside booster boxes. |
| Beginner Box booster | `FDN/beginner` | Part of the Foundations Beginner Box; not sold on its own. |
| Signature Spellbooks | SS1, SS2, SS3 | A fixed 9-card box set (8 set cards and 1 foil), not a booster. |
| Secret Lair Drop | SLD | Its MTGJSON "boosters" are bonus-card inserts for each drop. |
| Not downloaded | promo, token and alchemy set types; online-only sets; sets released after 2026-10-21 | None of them sells physical English packs on sale by 2026-10-21. |

## Gaps in MTGJSON's booster data

**In-scope sets with no booster data.** These 35 sets have no booster entry in MTGJSON:

- **Foreign-only, excluded anyway:** FBB, FWB, 4BB, BCHR.
- **Sold as packs, with no booster data:** Starter 2000 (S00). MTGJSON lists its sealed "Advanced", demo and sampler packs, but no booster.
- **No packs of their own:**
  - Subsets drawn from other sets' boosters: TSB, BIG, H1R, H2R, SLX, PLST, ULST, CMB1, CMB2.
  - Decks and box sets: ITP, CP1–CP3, W16, W17, UND.
  - Promotional or unusual products: HHO, H17, PTG, UNK, PUNK, SUNF, PHTR, PH17–PH23.

**Packs that MTGJSON lists as sealed products but gives no booster for.** None of these is in the shop:

- Marvel Super Heroes "Jumpstart 2" booster (TCGplayer 707093)
- "Jumpstart 2022 2" booster (704142)
- Seventh, Eighth and Ninth Edition "Advanced" boosters
- Portal and Portal Second Age demo-game packs

Hanger, sleeved, retail and minimal-packaging versions are the same boosters in other packaging. Their prices were not used.

**One link added by hand.** MTGJSON does not link the Mystery Booster Commander Edition pack to its `draft` booster, so the link was made by hand.

## Prices to treat with care

These have thin or odd data. The flags come from TCGplayer's listing counts and lowest asking prices, read on the same day.

- **Very uncertain:**
  - Summer Magic and the Unlimited Starter Deck (guesses; see above)
  - Ravnica Allegiance Collector Booster (asking prices only)
  - Unlimited booster: PriceCharting $3,383, but ungraded sales in 2026 ranged from $3,383 to $5,700, and TCGplayer asks $13,888.88
  - Arabian Nights: PriceCharting $2,551; TCGplayer asks $2,600–4,500
  - Alpha and Beta: every one but the Beta booster is an estimate, and the Beta booster rests on two sales ([above](#alpha-and-beta-v061))
- **Market price probably stale** (asking prices are now over twice the market price):
  - Portal ($35.29 against $89.97 asked)
  - Portal Three Kingdoms ($538.73 against $1,299.90 asked)
  - Throne of Eldraine black, blue and white theme boosters (about $12 against $35)
  - Adventures in the Forgotten Realms white theme booster ($10.80 against $22)
- **No more than one listing:**
  - Decks: Classic Sixth Edition, Mercadian Masques and Shadowmoor tournament decks
  - Packs: Shards of Alara Premium Foil, 30th Anniversary Edition ($371.90)
  - Theme boosters: many 2018–22 ones (Guilds of Ravnica, Ravnica Allegiance, War of the Spark, Core Set 2020, Ikoria, Zendikar Rising Party, Kaldheim, Midnight Hunt Werewolves) and the Guilds of Ravnica theme display behind three `box` rows
- **Low concern:** a few current products have a stray cheap listing far below the market price. They are Marvel Super Heroes Play ($0.50 listed) and Jumpstart, Innistrad Remastered Play, and March of the Machine Jumpstart. The market price looks right.
- **Mapped to TCGplayer by name:** the 20 starter and tournament decks and Mystery Booster Commander Edition. Check them if the names matter.

Prices move. TCGplayer market prices of old sealed product can swing 20–50% in a few months, so refresh the list before each pricing review.
