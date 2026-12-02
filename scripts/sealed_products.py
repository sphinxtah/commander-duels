"""Leng's whole shelf: every sealed product MTGJSON describes (v1.0.2).

    python scripts/sealed_products.py                 # fetch everything, write the catalogue
    python scripts/sealed_products.py --from <dir>    # reuse files already downloaded there
    python scripts/sealed_products.py --reshelve      # apply the shelves to the committed file

Until v1.0.2 Leng sold one kind of product: a booster pack, from the 398 rows of
content/pack-prices.json. This script writes content/sealed-products.json, which holds every
physical English product MTGJSON lists as released: packs, the fixed decks (Commander, theme,
intro, welcome, planeswalker, challenger, duel and the rest), booster boxes and cases, bundles
and prerelease kits, Secret Lair drops and the other box sets.

For each product it records what the product is, what is inside it, and what it is worth in US
dollars. The shop turns that value into tokens at its own rate (150 tokens a dollar since
v1.0.1, api/products.py `rate_price`); no price in tokens is written here, and no price in
dollars is ever shown to a player.

**What is inside** is MTGJSON's `contents`, normalised to four lists: `packs` (a booster to
draw), `decks` (a fixed list named in a set file), `cards` (one printing) and `sealed` (so many
of another product). A pack or a card the product gives itself becomes its collation, built by
the booster data job from the same set files; `sealed` entries become the products a purchase
puts in the buyer's inventory (api/shop.py). `variable` (a prerelease kit whose seeded pack is
one of five) keeps its weighted choices, drawn when the kit is bought.

**What it is worth**, in this order:
- `market`: TCGplayer's market price for the sealed product, through tcgcsv.com's mirror of the
  price feed, joined on the TCGplayer product id MTGJSON carries. 2,600 of the products.
- `contents`: the sum of what is inside, each at its own value (a case of six boxes is six
  times a box). Used for the displays, cases and multi-deck sets that never sell on their own.
- `cards`: the market value of the cards the product grants, each at its printing's TCGplayer
  retail price for the finish it comes in (MTGJSON's AllPricesToday). Used for the decks and
  drops with no sealed price of their own; it is how the ten starter decks have been priced
  since v0.4.2 (scripts/starter_deck_prices.py).
- `comparable`: the price of its set's own Play, Draft, Set or Collector Booster, for a pack
  that never sold on its own and has no value anywhere (a Standard Showdown booster).
- none: nothing to work from. The product is written with no value, and Leng does not sell it
  until an administrator prices it (v1.0.0).

**Components.** MTGJSON also describes boosters that are not products: the bonus card inside a
Secret Lair drop, the seeded pack of a prerelease kit. They are written here too, so that
buying what holds them hands them over, but `on_sale` is false: they were never sold on their
own, and Leng does not shelve them until an administrator says otherwise.

**Shelves** (v1.0.4, the owner's request of 2026-12-01: "All decks in the decks tab, even the
classic ones. The goal is organization."). Every deck is on Decks: MTGJSON's decks, the classic
randomized Starter and Tournament Decks, the Guild Kits and the Premium Deck Series, and a set,
display or case that holds nothing but decks ("Commander Decks Set of 5", "Duel Decks Display").
A box set that also holds deck lists among other things stays a box set. **Packaging twins** are
left out ("You can leave out the minimal packaging or sleeved versions as long as they have the
same content"): a Minimal Packaging, Sleeved or Hanger product whose plain counterpart in the
same set holds the same, holds just that counterpart, or lists nothing of its own. What held a
twin holds its plain counterpart instead (a case of 120 hanger packs: 120 Collector Boosters).
`--reshelve` applies both to the committed file without downloading anything; the full run
applies them too.

The prices are a snapshot of a moving market, read once and committed, as
content/pack-prices.json is. Running this again refreshes them, which changes what the shop
charges for a product it has not priced yet, and is the owner's to ask for. Standard library
only.
"""

import argparse
import json
import lzma
import re
import sys
import tarfile
import urllib.request
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "content" / "sealed-products.json"
PACK_PRICES = ROOT / "content" / "pack-prices.json"
MTGJSON = "https://mtgjson.com/api/v5"
TCGCSV = "https://tcgcsv.com/tcgplayer"
MAGIC_CATEGORY = 1
AGENT = {"User-Agent": "CommanderDuels/sealed-products (one-off research)"}

# What shelf a product belongs on: the tabs of Leng's shop (v1.0.2). Its MTGJSON category, and
# for a booster pack its subtype, decide.
KINDS: dict[str, str] = {
    "booster_pack": "pack",
    "deck": "deck",
    "multiple_decks": "deck",
    "booster_box": "box",
    "booster_case": "box",
    "bundle_case": "box",
    "limited_aid_case": "box",
    "deck_box": "box",
    "subset": "box",
    "case": "box",
    "bundle": "bundle",
    "limited_aid_tool": "bundle",
    "kit": "bundle",
    "box_set": "special",
}
PROMO_SUBTYPES = frozenset({"promotional"})
# A booster that MTGJSON describes but sells as no product of its own. The ones that look like
# an insert or a handout go on the Specials shelf; the rest are packs.
INSERT_PREFIXES = (
    "bonus",
    "prerelease",
    "promo",
    "box-topper",
    "showdown",
    "fat-pack",
    "collector-sample",
    "duelspromo",
    "buyabox",
    "treasure-chest",
)
# The booster a set sells by itself, for pricing a pack that has no value of its own.
COMPARABLE = ("play", "draft", "default", "set", "collector")


def fetch(url: str, into: Path) -> Path:
    if into.is_file():
        return into
    into.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=600) as response, into.open("wb") as out:
        while chunk := response.read(1 << 20):
            out.write(chunk)
    return into


def ask(url: str) -> Any:
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read())


def market_prices(folder: Path) -> dict[str, float]:
    """TCGplayer's market price for each sealed product, by TCGplayer product id."""
    kept = folder / "tcg-prices.json"
    if kept.is_file():
        return json.loads(kept.read_text(encoding="utf-8"))
    found: dict[str, float] = {}
    for group in ask(f"{TCGCSV}/{MAGIC_CATEGORY}/groups")["results"]:
        for row in ask(f"{TCGCSV}/{MAGIC_CATEGORY}/{group['groupId']}/prices")["results"]:
            if row.get("subTypeName") == "Normal" and row.get("marketPrice"):
                found[str(row["productId"])] = float(row["marketPrice"])
    kept.write_text(json.dumps(found), encoding="utf-8")
    return found


def card_prices(folder: Path) -> dict[str, dict[str, float]]:
    """Each printing's TCGplayer retail price by finish, from MTGJSON's AllPricesToday."""
    path = fetch(f"{MTGJSON}/AllPricesToday.json.xz", folder / "AllPricesToday.json.xz")
    data = json.loads(lzma.open(path, "rb").read())["data"]
    found: dict[str, dict[str, float]] = {}
    for uuid, feeds in data.items():
        retail = (((feeds or {}).get("paper") or {}).get("tcgplayer") or {}).get("retail") or {}
        by_finish = {}
        for finish, days in retail.items():
            if isinstance(days, dict) and days:
                by_finish[finish] = float(days[max(days)])
        if by_finish:
            found[uuid] = by_finish
    return found


def set_files(folder: Path):
    """Every set file, read from the one archive without unpacking it."""
    path = fetch(f"{MTGJSON}/AllSetFiles.tar.xz", folder / "AllSetFiles.tar.xz")
    with tarfile.open(path, "r|xz") as tar:
        for member in tar:
            if not member.isfile() or not member.name.endswith(".json"):
                continue
            handle = tar.extractfile(member)
            if handle is None:
                continue
            try:
                data = json.loads(handle.read())["data"]
            except (ValueError, KeyError):
                continue
            if isinstance(data, dict) and data.get("code"):
                yield data


# Since v1.0.4 every deck is on Decks (`shelve`). Decks MTGJSON files under other categories: the
# classic randomized Starter and Tournament Decks, and the Guild Kits (a preconstructed deck).
CLASSIC_DECKS = frozenset(
    {
        ("limited_aid_tool", "starter_deck"),
        ("limited_aid_tool", "tournament_deck"),
        ("kit", "guild_kit"),
    }
)
# The categories of a set, a display or a case: a deck product when what it holds is decks.
DECK_HOLDERS = frozenset({"subset", "deck_box", "limited_aid_case", "case"})
# A product in other packaging than its plain counterpart: Minimal Packaging, Sleeved, and the
# Collector and Set Boosters sold one to a hanger.
PACKAGING = re.compile(r"\s*\b(?:minimal packaging|sleeved|hanger)\b\s*", re.IGNORECASE)


def single_deck(row: dict[str, Any]) -> bool:
    """One deck: MTGJSON's decks, the classic ones and the Guild Kits, and the Premium Deck
    Series, a box set that is nothing but a deck list (a premium box set of cards and sealed
    goods, Throne of Eldraine's Deluxe Collection, is not a deck)."""
    category, subtype = row.get("category"), row.get("subtype")
    if category in ("deck", "multiple_decks") or (category, subtype) in CLASSIC_DECKS:
        return True
    inside = row.get("contents") or {}
    return (category, subtype) == ("box_set", "premium") and set(inside) == {"decks"}


def holds_decks(row: dict[str, Any], by_uuid: dict[str, dict[str, Any]], depth: int = 0) -> bool:
    """A deck product: one deck, or a set, display or case that holds decks and nothing else,
    in every configuration it may come in."""
    if single_deck(row):
        return True
    if row.get("category") not in DECK_HOLDERS or depth > 6:
        return False
    inside = row.get("contents") or {}
    if inside.get("packs") or inside.get("cards") or inside.get("decks"):
        return False
    refs = list(inside.get("sealed") or [])
    for options in inside.get("variable") or []:
        for option in options:
            if option.get("packs") or option.get("cards") or option.get("decks"):
                return False
            refs.extend(option.get("sealed") or [])
    held = [by_uuid.get(str(ref.get("uuid"))) for ref in refs]
    return bool(held) and all(
        child is not None and holds_decks(child, by_uuid, depth + 1) for child in held
    )


def plain_of(row: dict[str, Any], by_set: dict[str, list[dict[str, Any]]]) -> dict[str, Any] | None:
    """The plain product a Minimal Packaging, Sleeved or Hanger one repackages, when it holds
    the same: the same contents, just that product, or nothing listed of its own. None
    otherwise."""
    name = str(row.get("name") or "")
    if not PACKAGING.search(name):
        return None
    plain = " ".join(PACKAGING.sub(" ", name).split())
    inside = row.get("contents") or {}
    for other in by_set.get(str(row.get("set")), []):
        other_name = str(other.get("name") or "")
        if other is row or PACKAGING.search(other_name):
            continue
        same_recipe = row.get("booster") is not None and other.get("booster") == row.get("booster")
        if " ".join(other_name.split()) != plain and not same_recipe:
            continue
        just_it = inside == {"sealed": [{"uuid": other.get("uuid"), "count": 1}]}
        if not inside or just_it or inside == (other.get("contents") or {}):
            return other
    return None


def shelve(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The shelves of v1.0.4 (the owner's decisions of 2026-12-01): packaging twins left out, a
    reference to one moved to the product it repackages, and every deck product on Decks. The
    rows keep their order; it changes nothing on rows already shelved this way."""
    by_set: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        by_set[str(row.get("set"))].append(row)
    twins = {id(row): plain for row in rows if (plain := plain_of(row, by_set)) is not None}
    moved = {
        str(row["uuid"]): twins[id(row)].get("uuid")
        for row in rows
        if id(row) in twins and row.get("uuid")
    }
    kept = [row for row in rows if id(row) not in twins]
    for row in kept:
        inside = row.get("contents") or {}
        options = [option for choice in inside.get("variable") or [] for option in choice]
        lists = [inside.get("sealed") or []] + [option.get("sealed") or [] for option in options]
        for refs in lists:
            for ref in refs:
                if moved.get(str(ref.get("uuid"))):
                    ref["uuid"] = moved[str(ref["uuid"])]
    by_uuid = {str(row["uuid"]): row for row in kept if row.get("uuid")}
    for row in kept:
        if row.get("kind") != "deck" and holds_decks(row, by_uuid):
            row["kind"] = "deck"
    return kept


def kind_of(category: str | None, subtype: str | None) -> str | None:
    if category == "booster_pack" and subtype in PROMO_SUBTYPES:
        return "special"
    return KINDS.get(category or "")


def normalized(contents: dict[str, Any]) -> dict[str, Any]:
    """MTGJSON's contents as four lists the game reads. `other` (a spindown, a storage box) is
    dropped: it is not a card and the game grants nothing for it."""
    out: dict[str, Any] = {}
    packs = [
        {"set": str(item["set"]).upper(), "code": str(item["code"])}
        for item in contents.get("pack") or []
        if isinstance(item, dict) and item.get("set") and item.get("code")
    ]
    decks = [
        {"set": str(item["set"]).upper(), "name": str(item["name"])}
        for item in contents.get("deck") or []
        if isinstance(item, dict) and item.get("set") and item.get("name")
    ]
    cards = [
        {
            "uuid": str(item["uuid"]),
            "finish": "etched"
            if item.get("etched")
            else ("foil" if item.get("foil") else "nonfoil"),
        }
        for item in contents.get("card") or []
        if isinstance(item, dict) and item.get("uuid")
    ]
    sealed = [
        {"uuid": str(item["uuid"]), "count": int(item.get("count") or 1)}
        for item in contents.get("sealed") or []
        if isinstance(item, dict) and item.get("uuid")
    ]
    choices = []
    for group in contents.get("variable") or []:
        if not isinstance(group, dict):
            continue
        options = []
        for config in group.get("configs") or []:
            if not isinstance(config, dict):
                continue
            inner = normalized(config)
            weights = config.get("variable_config") or [{}]
            weight = sum(int(w.get("weight") or 1) for w in weights if isinstance(w, dict))
            if inner:
                options.append({"weight": max(1, weight), **inner})
        if options:
            choices.append(options)
    for key, value in (
        ("packs", packs),
        ("decks", decks),
        ("cards", cards),
        ("sealed", sealed),
        ("variable", choices),
    ):
        if value:
            out[key] = value
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from", dest="folder", default=None, help="Folder of downloaded files.")
    parser.add_argument(
        "--reshelve",
        action="store_true",
        help="Apply the shelves to the committed catalogue, downloading nothing (v1.0.4).",
    )
    args = parser.parse_args()
    if args.reshelve:
        content = json.loads(OUT.read_text(encoding="utf-8"))
        before = content["products"]
        kinds_before: dict[str, int] = defaultdict(int)
        for row in before:
            kinds_before[row["kind"]] += 1
        content["products"] = shelve(before)
        kinds_after: dict[str, int] = defaultdict(int)
        for row in content["products"]:
            kinds_after[row["kind"]] += 1
        OUT.write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"{len(before) - len(content['products'])} packaging twins left out")
        print("by kind:", dict(sorted(kinds_before.items())))
        print("     now:", dict(sorted(kinds_after.items())))
        return 0
    folder = Path(args.folder) if args.folder else ROOT / ".local" / "mtgjson"
    folder.mkdir(parents=True, exist_ok=True)

    today = date.today().isoformat()
    sealed_prices = market_prices(folder)
    printing_prices = card_prices(folder)
    print(f"{len(sealed_prices):,} sealed prices, {len(printing_prices):,} card prices")

    products: dict[str, dict[str, Any]] = {}
    decklists: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
    card_finishes: dict[str, list[str]] = {}
    for data in set_files(folder):
        code = str(data["code"]).upper()
        online = bool(data.get("isOnlineOnly")) or bool(data.get("isForeignOnly"))
        set_release = data.get("releaseDate")
        for card in data.get("cards") or []:
            card_finishes[str(card.get("uuid"))] = list(card.get("finishes") or ["nonfoil"])
        for deck in data.get("decks") or []:
            entries = []
            for zone in ("commander", "mainBoard", "sideBoard"):
                for row in deck.get(zone) or []:
                    if isinstance(row, dict) and row.get("uuid"):
                        finish = (
                            "etched"
                            if row.get("isEtched")
                            else ("foil" if row.get("isFoil") else "nonfoil")
                        )
                        entries.append((str(row["uuid"]), int(row.get("count") or 1), finish))
            decklists[code, str(deck.get("name"))] = entries
        for product in data.get("sealedProduct") or []:
            if not isinstance(product, dict) or not product.get("uuid"):
                continue
            released = product.get("releaseDate") or set_release
            if online or (product.get("language") or "English") != "English":
                continue
            if not released or released > today:
                continue
            kind = kind_of(product.get("category"), product.get("subtype"))
            if kind is None:
                continue
            tcg = (product.get("identifiers") or {}).get("tcgplayerProductId")
            products[str(product["uuid"])] = {
                "uuid": str(product["uuid"]),
                "set": code,
                "set_name": str(data.get("name") or code),
                "name": str(product.get("name") or code),
                "category": str(product.get("category")),
                "subtype": str(product["subtype"]) if product.get("subtype") else None,
                "kind": kind,
                "released": released,
                "card_count": product.get("cardCount"),
                "tcgplayer": str(tcg) if tcg else None,
                "contents": normalized(product.get("contents") or {}),
            }
    print(f"{len(products):,} products, {len(decklists):,} decklists")

    def cards_value(contents: dict[str, Any]) -> float | None:
        total, found = 0.0, False
        for ref in contents.get("cards") or []:
            prices = printing_prices.get(ref["uuid"]) or {}
            value = prices.get(ref["finish"]) or prices.get("normal") or prices.get("foil")
            if value:
                total, found = total + value, True
        for ref in contents.get("decks") or []:
            for uuid, count, finish in decklists.get((ref["set"], ref["name"]), ()):
                prices = printing_prices.get(uuid) or {}
                wanted = "normal" if finish == "nonfoil" else finish
                value = prices.get(wanted) or prices.get("normal") or prices.get("foil")
                if value:
                    total, found = total + value * count, True
        return round(total, 2) if found and total > 0 else None

    # The value of a pack the shop already prices, for a box or a bundle that holds it.
    listed = json.loads(PACK_PRICES.read_bytes())
    pack_value = {
        (str(row["set"]).upper(), str(row["booster"])): float(row["usd"])
        for row in listed["products"]
        if row.get("usd")
    }
    for product in products.values():
        inside = product["contents"]
        if len(inside) == 1 and len(inside.get("packs") or []) == 1 and product.get("tcgplayer"):
            value = sealed_prices.get(product["tcgplayer"])
            if value:
                pack_value[inside["packs"][0]["set"], inside["packs"][0]["code"]] = value

    working: set[str] = set()

    def value_of(uuid: str) -> tuple[float | None, str | None]:
        product = products[uuid]
        if "usd" in product:
            return product["usd"], product["method"]
        if uuid in working:  # A product that holds itself: nothing to work out.
            return None, None
        working.add(uuid)
        try:
            market = sealed_prices.get(product["tcgplayer"] or "")
            if market:
                product["usd"], product["method"] = round(market, 2), "market"
                return product["usd"], product["method"]
            inside = product["contents"]
            total, found = 0.0, False
            for ref in inside.get("packs") or []:
                value = pack_value.get((ref["set"], ref["code"]))
                if value:
                    total, found = total + value, True
            for ref in inside.get("sealed") or []:
                if ref["uuid"] in products:
                    value, _ = value_of(ref["uuid"])
                    if value:
                        total, found = total + value * ref["count"], True
            by_cards = cards_value(inside)
            if by_cards:
                total, found = total + by_cards, True
                method = "contents" if (inside.get("packs") or inside.get("sealed")) else "cards"
            else:
                method = "contents"
            if found and total > 0:
                product["usd"], product["method"] = round(total, 2), method
            else:
                product["usd"], product["method"] = None, None
            return product["usd"], product["method"]
        finally:
            working.discard(uuid)

    for uuid in products:
        value_of(uuid)

    # A product that is exactly one booster pack keeps the shop's own key for it, so the row
    # Leng has sold since v0.4.0 gains its identity instead of being listed twice. Where the
    # contents do not say (MTGJSON describes nothing inside Mystery Booster Commander Edition's
    # pack), the shop's row of the same set and name is the same product.
    by_name = {
        (str(row["set"]).upper(), str(row["name"])): str(row["booster"])
        for row in listed["products"]
    }
    for product in products.values():
        inside = product["contents"]
        if len(inside) == 1 and len(inside.get("packs") or []) == 1:
            ref = inside["packs"][0]
            if ref["set"] == product["set"]:
                product["booster"] = ref["code"]
        elif (product["set"], product["name"]) in by_name:
            product["booster"] = by_name[product["set"], product["name"]]
    # Every booster MTGJSON describes that no product above already is: a Standard Showdown
    # booster, a fat pack's promos, the bonus card of a Secret Lair drop. One that something
    # else holds is a component and stays off the shelf; the rest are packs Leng sells.
    taken = {(row["set"], row["booster"]) for row in products.values() if row.get("booster")}
    inside_something = {
        (ref["set"], ref["code"])
        for row in products.values()
        for ref in row["contents"].get("packs") or []
    }
    for data in set_files(folder):
        code = str(data["code"]).upper()
        if bool(data.get("isOnlineOnly")) or bool(data.get("isForeignOnly")):
            continue
        released = data.get("releaseDate")
        if not released or released > today:
            continue
        for name, entry in (data.get("booster") or {}).items():
            if (code, name) in taken or not isinstance(entry, dict):
                continue
            if name.startswith(("arena", "mtgo")):
                continue
            languages = entry.get("languages")
            if isinstance(languages, list) and languages and "en" not in languages:
                continue
            component = (code, name) in inside_something
            value = next(
                (pack_value[code, main] for main in COMPARABLE if (code, main) in pack_value), None
            )
            products[f"{code}/{name}"] = {
                "uuid": None,
                "set": code,
                "set_name": str(data.get("name") or code),
                "name": str(entry.get("name") or f"{data.get('name', code)} {name}"),
                "category": "booster_pack",
                "subtype": "component" if component else "other",
                "kind": "special" if name.startswith(INSERT_PREFIXES) else "pack",
                "released": released,
                "card_count": None,
                "contents": {"packs": [{"set": code, "code": name}]},
                "booster": name,
                "usd": round(value, 2) if value else None,
                "method": "comparable" if value else None,
                "on_sale": not component,
            }

    # A product that hands nothing over — its contents name products MTGJSON does not describe
    # — is no use on a shelf, so it is a component like the rest.
    by_uuid = {row["uuid"]: row for row in products.values() if row.get("uuid")}
    by_pack = {(row["set"], row["booster"]): row for row in products.values() if row.get("booster")}

    def given(row: dict[str, Any], depth: int = 0, seen: tuple[str, ...] = ()) -> int:
        if depth > 6 or (row.get("uuid") and row["uuid"] in seen):
            return 0
        inside = row["contents"]
        if row.get("booster"):
            return 1
        total = 1 if (inside.get("decks") or inside.get("cards")) else 0
        trail = (*seen, str(row.get("uuid")))
        for ref in inside.get("sealed") or []:
            child = by_uuid.get(ref["uuid"])
            if child is not None:
                total += given(child, depth + 1, trail) * int(ref.get("count") or 1)
        for ref in inside.get("packs") or []:
            child = by_pack.get((ref["set"], ref["code"]))
            if child is not None:
                total += given(child, depth + 1, trail)
        for options in inside.get("variable") or []:
            total += max(
                (
                    given({"contents": option, "set": row["set"]}, depth + 1, trail)
                    for option in options
                ),
                default=0,
            )
        return total

    for row in products.values():
        if row.get("on_sale", True) and not given(row):
            row["on_sale"] = False

    rows = shelve(sorted(products.values(), key=lambda p: (p["released"], p["set"], p["name"])))
    methods: dict[str, int] = defaultdict(int)
    kinds: dict[str, int] = defaultdict(int)
    shelved = 0
    for row in rows:
        methods[row["method"] or "none"] += 1
        kinds[row["kind"]] += 1
        shelved += row.get("on_sale", True)
        row.pop("tcgplayer", None)
        if row["uuid"] is None:
            row.pop("uuid")
    content = {
        "as_of": today,
        "currency": "USD",
        "source": "MTGJSON 5.3.0 set files; TCGplayer market prices through tcgcsv.com",
        "note": (
            "Every physical English sealed product MTGJSON lists as released, with what is "
            "inside it and what it is worth in US dollars. The shop works its price in tokens "
            "out from this value at the site's rate (api/products.py). method says where the "
            "value came from: market, a TCGplayer market price for the sealed product; "
            "contents, the sum of what is inside; cards, the market value of the cards it "
            "grants; absent, nothing to work from and not sold until priced. Not trading advice."
        ),
        "products": rows,
    }
    OUT.write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("by kind:", dict(sorted(kinds.items())), f"| {len(rows) - shelved} components")

    print("by method:", dict(sorted(methods.items())))
    print(f"Wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
