"""The shop's products and their prices (v0.4.0).

- **Products** are MTGJSON's booster products: content/pack-prices.json lists 396 of them, from
  Alpha to the current set, each with the market price of one sealed pack in US dollars, its
  method and its source (docs/pack-prices.md). The booster data job adds the expansions, core sets,
  Masters and draft sets MTGJSON lists after that file (catalog/boosters.py). Alpha and Beta, kept
  for tournaments since v0.4.0, are sold like any other set since v0.6.1 (the owner's decision); a
  tournament may still give them as prizes. Their cards follow the real print runs
  (api/print_runs.py).
- **Prices are static** since v1.0.0 (the owner's scope of 2026-11-30, docs/shop.md): each
  product keeps its own price in tokens (`shop_products.price`), the one every purchase pays,
  apart from its market price. It is worked out once, from a US dollar value at the site's rate,
  **150 tokens a dollar** (`TOKENS_PER_USD`, a setting SysOp and administrators change:
  `shop.tokens_per_usd`), rounded to the nearest token, and afterwards changes only when an
  administrator sets it or works it out again. A market price read again changes no price. Until
  v1.0.0 prices followed the market price on a curve, with a quarter of it for the first four
  sets; nothing of that is left.
- **Three tenths since v1.0.1** (the owner's request of 2026-12-01): v1.0.0's rate was 500 tokens
  a dollar, and v1.0.1 cut every price in the shop to three tenths of what it was, a pack of
  1,000 tokens to 300: the rate to 150, each stored price, the starter decks' and the basic land
  packs' (migration 0059_prices_three_tenths).
- A product with **no price** is not sold: a set the booster data job adds after the list waits
  for an administrator to give it a value or a price. One named by the price list is priced from
  its market price as it is added.
- **The owner's estimates** (v1.0.5, content/price-estimates.json): a product the catalogue
  cannot value, priced by the owner himself in tokens at 150 a dollar, a batch at a time. Each is
  given its price once, while it has none, with the estimate's reason in the price record
  (apply_estimates). An estimate changes no price that is there, and puts nothing on sale.
- A product is **sold** while it has a price, staff keep it on sale, its booster data is ready
  (every card found in the catalog) and it has been released; and, since v1.1.3 (the owner's
  request of 2026-12-19: "The packs that can't be opened should be removed from Leng's shop"),
  while everything a purchase of it would put in the inventory can be opened, whatever it draws,
  and it puts something there (`Stock.opens`, `on_the_shelves`).
- **Starter decks** (v0.4.2) are priced from the market value of the cards they grant, basic lands
  aside, at the same rate since v1.0.0; content/starter-deck-prices.json keeps each deck's price
  in tokens beside that value, so it too is static.
- **Basic land packs** (v0.6.4, api/lands.py) cost their own price: 60 tokens for the Basic Land
  Pack, 15 for a pack of one color (200 and 50 before v1.0.1), unless staff set another.
- **Pack artwork** (v0.4.3): content/pack-art.json, made by scripts/pack_art.py, names the
  picture of each product's sealed pack (two WebP sizes under web/public/packs/) and each set's
  symbol (web/public/sets/). A product it does not picture, and every set the booster data job
  adds later, is drawn in the browser from its set instead.
"""

import hashlib
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from uuid import UUID
from weakref import WeakKeyDictionary

from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.identity import utcnow
from api.lands import is_land_pack, land_price
from api.models import ShopPriceChange, ShopProduct, SiteSetting

PRICE_LIST = "pack-prices.json"
SEALED_LIST = "sealed-products.json"
ESTIMATES = "price-estimates.json"
DECK_PRICES = "starter-deck-prices.json"
PACK_ART = "pack-art.json"
# Only files the site serves itself: a manifest naming anything else is ignored there.
ART_FILE = re.compile(r"^/packs/[a-z0-9][a-z0-9_-]*\.webp$")
SYMBOL_FILE = re.compile(r"^/sets/[a-z0-9][a-z0-9_-]*\.svg$")
ArtOrigin = Literal["tcgplayer", "wizards"]
ART_ORIGINS: frozenset[str] = frozenset({"tcgplayer", "wizards"})
# Tokens for a US dollar of market value: the rate a static price is worked out at (v1.0.0, the
# owner's scope of 2026-11-30, at 500; three tenths of it since v1.0.1, his request of
# 2026-12-01). The one place it is written; the site's setting, where SysOp or an administrator
# has changed it, stands in its place (tokens_per_usd).
TOKENS_PER_USD = 150
RATE_SETTING = "shop.tokens_per_usd"
MIN_RATE = 1
MAX_RATE = 100_000
# No product costs less than a token, and none is ever priced at nothing.
LOWEST = 1

BoosterKind = Literal[
    "booster",
    "draft",
    "set",
    "collector",
    "play",
    "jumpstart",
    "theme",
    "six",
    "starter",
    "tournament",
    "special",
    "lands",
]
EraId = Literal["lands", "play", "collector", "frame15", "mythic", "modern", "oldborder", "first"]
# How a product's price came about: its US dollar value at the site's rate; an administrator's
# own number; a land pack's own price; what an unpriced product cost before v1.0.0 (500 tokens
# then, 150 since v1.0.1's cut), kept until it is reviewed; or none yet, and so not sold.
PriceBasis = Literal["rate", "manual", "fixed", "legacy", "unpriced"]
StoredBasis = Literal["rate", "manual", "legacy"]
PLAIN_KINDS = frozenset({"draft", "set", "play", "six", "starter", "tournament"})
# The tabs of Leng's shop (v1.0.2), in the order they are shown.
Shelf = Literal["pack", "deck", "box", "bundle", "special"]
SHELVES: tuple[Shelf, ...] = ("pack", "deck", "box", "bundle", "special")
SHELF_NAMES: dict[str, str] = {
    "pack": "Packs",
    "deck": "Decks",
    "box": "Boxes",
    "bundle": "Bundles",
    "special": "Specials",
}


@dataclass(frozen=True)
class Era:
    id: EraId
    name: str
    since: date


# Newest first; each runs until the next one starts.
ERAS = (
    Era("play", "Play Boosters", date(2024, 2, 9)),
    Era("collector", "Set and Collector Boosters", date(2020, 9, 25)),
    Era("frame15", "The M15 frame", date(2014, 7, 18)),
    Era("mythic", "Mythic rares", date(2008, 10, 3)),
    Era("modern", "The modern frame", date(2003, 7, 28)),
    Era("oldborder", "The old border", date(1997, 1, 1)),
    Era("first", "The first years", date(1993, 1, 1)),
)


# The basic land packs' shelf (v0.6.4), apart from the eras: basic lands since Alpha.
LAND_ERA = Era("lands", "Basic land packs", date(1993, 8, 5))


def era_of(released: date | None) -> EraId:
    if released is None:
        return ERAS[0].id
    return next((era.id for era in ERAS if released >= era.since), ERAS[-1].id)


def kind_of(booster: str | None) -> BoosterKind | None:
    """The kind of booster an MTGJSON booster name stands for; None for a product that is not a
    single booster pack (v1.0.2): a deck, a box, a bundle, a drop."""
    if booster is None:
        return None
    if booster == "default":
        return "booster"
    if booster.startswith("basic-lands"):
        return "lands"
    if booster in PLAIN_KINDS:
        return booster  # type: ignore[return-value]
    for prefix in ("collector", "jumpstart", "theme"):
        if booster.startswith(prefix):
            return prefix
    return "special"


def rate_price(usd: float, rate: int = TOKENS_PER_USD) -> int:
    """Tokens for a US dollar value at a rate: ``ROUND(usd x rate)``, a half rounded up, and
    never less than one token. Worked out in decimals, so $6.99 at 150 is 1,049 (1,048.5, the
    half upwards) and not what binary floating point makes of it."""
    tokens = (Decimal(str(usd)) * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return max(LOWEST, int(tokens))


def valid_rate(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and MIN_RATE <= value <= MAX_RATE


def tokens_per_usd(db: Session) -> int:
    """The site's rate now: the setting where one is kept, 150 otherwise."""
    setting = db.get(SiteSetting, RATE_SETTING)
    value = setting.value if setting is not None else None
    return value if valid_rate(value) else TOKENS_PER_USD  # type: ignore[return-value]


def deck_tokens(item: dict[str, object]) -> int | None:
    """A starter deck's price from its line of the price file: the tokens the file keeps for it,
    or, for a line written before v1.0.0, its cards' value at the rate (150 tokens a dollar)."""
    tokens = item.get("tokens")
    if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0:
        return tokens
    usd = item.get("usd")
    if isinstance(usd, int | float) and not isinstance(usd, bool) and usd > 0:
        return rate_price(float(usd))
    return None


@lru_cache(maxsize=4)
def deck_prices_at(path: str, modified: float) -> dict[str, int]:
    content = json.loads(Path(path).read_bytes())
    prices = {str(item["id"]): deck_tokens(item) for item in content["decks"]}
    return {deck: tokens for deck, tokens in prices.items() if tokens is not None}


def deck_prices(content_dir: str) -> dict[str, int]:
    """Each starter deck's price in tokens, by its ID, from content/starter-deck-prices.json
    (scripts/starter_deck_prices.py), which keeps it beside the value it was worked out from: a
    static price, as a pack's is (v1.0.0). A deck it does not price is not sold."""
    path = Path(content_dir) / DECK_PRICES
    if not path.is_file():
        return {}
    return deck_prices_at(str(path), path.stat().st_mtime)


def price_of(product: ShopProduct) -> tuple[int, PriceBasis]:
    """The product's price in tokens and how it came about: its static price, or a land pack's
    own. A product with neither answers 0 and ``unpriced``: it is not sold (selling), and
    nothing may charge that."""
    if product.price is not None:
        return product.price, (product.price_basis or "manual")  # type: ignore[return-value]
    fixed = land_price(product)
    if fixed is not None:
        return fixed, "fixed"
    return 0, "unpriced"


def priced(product: ShopProduct) -> bool:
    return price_of(product)[0] >= LOWEST


def reference_usd(product: ShopProduct) -> float | None:
    """The US dollar value a product's price is worked out from now: its market price where it
    has one, else the value its price was last worked out from (an administrator's, such as the
    maker's suggested price)."""
    for value in (product.usd, product.price_usd):
        if value is not None and value > 0:
            return value
    return None


def set_price(
    session: Session,
    product: ShopProduct,
    tokens: int,
    *,
    basis: StoredBasis,
    usd: float | None,
    rate: int | None,
    reason: str | None,
    actor: UUID | None,
    now: datetime,
) -> None:
    """Gives a product its static price, and adds the change to the price record. The only
    place a price is written."""
    session.add(
        ShopPriceChange(
            product_id=product.id,
            old_price=product.price,
            new_price=tokens,
            price_usd=usd,
            tokens_per_usd=rate,
            basis=basis,
            reason=reason,
            changed_by=actor,
            changed_at=now,
        )
    )
    product.price = tokens
    product.price_usd = usd
    product.price_basis = basis
    product.priced_at = now
    product.priced_by = actor
    product.updated_at = now


def era_of_product(product: ShopProduct) -> EraId:
    return LAND_ERA.id if is_land_pack(product) else era_of(product.released)


def contents_of(product: ShopProduct) -> dict[str, Any]:
    """What is inside the product, as content/sealed-products.json normalises it (v1.0.2)."""
    inside = product.contents
    return inside if isinstance(inside, dict) else {}


def held(product: ShopProduct) -> list[dict[str, Any]]:
    """The other products a purchase puts in the buyer's inventory: so many of each, by
    MTGJSON's sealed product uuid. Empty for anything that is not a box, bundle or set."""
    inside = contents_of(product)
    rows = inside.get("sealed")
    return [row for row in rows if isinstance(row, dict) and row.get("uuid")] if rows else []


def choices(product: ShopProduct) -> list[list[dict[str, Any]]]:
    """A weighted choice among what the product may hold (a prerelease kit's seeded pack is one
    of its set's five), drawn as the product is bought."""
    inside = contents_of(product)
    rows = inside.get("variable")
    return [row for row in rows if isinstance(row, list) and row] if rows else []


def sealed_refs(rows: object) -> list[tuple[str, int]]:
    """The products a list of `sealed` rows names: MTGJSON's sealed product uuid, and how many."""
    if not isinstance(rows, list):
        return []
    return [
        (str(row["uuid"]), int(row.get("count") or 1))
        for row in rows
        if isinstance(row, dict) and row.get("uuid")
    ]


def pack_refs(rows: object) -> list[tuple[str, str]]:
    """The boosters a list of `packs` rows names: by set and booster name."""
    if not isinstance(rows, list):
        return []
    return [
        (str(ref["set"]), str(ref["code"]))
        for ref in rows
        if isinstance(ref, dict) and ref.get("set") and ref.get("code")
    ]


def named_packs(product: ShopProduct) -> list[tuple[str, str]]:
    """The boosters a product names without being one: a prerelease kit's promo pack, a fat
    pack's. Each is a product of its own, handed over with whatever else the product holds. A
    product that is itself a booster pack names only its own recipe, and hands over nothing."""
    if product.booster is not None:
        return []
    return pack_refs(contents_of(product).get("packs"))


def gives_cards(product: ShopProduct) -> bool:
    """Whether the product hands over cards of its own, and so needs a collation and is a pack
    to open: a booster to draw, a fixed deck, or named printings. A box that only holds other
    products gives none. Neither, since v1.1.3, does a prerelease kit or a fat pack whose `packs`
    name other boosters and which has no deck or card of its own: no collation is ever built for
    one (catalog/boosters.py `fixed`), so until then its receipt sat in the buyer's inventory
    as a pack that could never be opened, beside the packs it had handed over."""
    if product.booster is not None or is_land_pack(product):
        return True
    inside = contents_of(product)
    return any(inside.get(key) for key in ("decks", "cards"))


def ready(product: ShopProduct) -> bool:
    """Whether Leng can hand the product over: its own cards are collated, and it holds
    something. The booster data job decides the status of both (catalog/boosters.py)."""
    if product.data_status != "ready":
        return False
    return product.collation_id is not None or bool(held(product)) or bool(choices(product))


def selling(product: ShopProduct, today: date) -> bool:
    """What the product says of itself. Whether what it holds can be opened is the whole shop's
    to say (`Stock.opens`): `on_the_shelves` asks both."""
    return (
        product.on_sale
        and priced(product)
        and ready(product)
        and (product.released is None or product.released <= today)
    )


# What a purchase hands over (v1.1.3).

# How far a box inside a case inside a master case is opened out.
NESTING = 6


class Stock:
    """Every product of the shop, found as a purchase finds what a product holds: by MTGJSON's
    sealed product uuid, and by set and booster name. It answers what no product can say of
    itself: whether everything a purchase of it puts in the inventory can be opened."""

    def __init__(self, products: Iterable[ShopProduct]) -> None:
        self.by_uuid: dict[str, ShopProduct] = {}
        self.by_key: dict[tuple[str, str], ShopProduct] = {}
        # What `handed` found for a product, where that rests on the product alone.
        self.kept: dict[UUID, tuple[bool, bool, int]] = {}
        for product in products:
            if product.product_uuid:
                self.by_uuid[str(product.product_uuid)] = product
            if product.booster is not None:
                self.by_key[product.set_code, product.booster] = product

    def found(
        self, sealed: list[tuple[str, int]], packs: list[tuple[str, str]]
    ) -> list[tuple[ShopProduct, int]]:
        """The products the references name, each with how many. One the shop does not have is
        left out, as a purchase leaves it out."""
        rows = [(self.by_uuid.get(uuid), count) for uuid, count in sealed]
        rows.extend((self.by_key.get(key), 1) for key in packs)
        return [(child, max(1, count)) for child, count in rows if child is not None]

    def inside(self, product: ShopProduct) -> list[tuple[ShopProduct, int]]:
        """What every purchase of the product hands over beside its own cards: the products it
        holds and the boosters it names."""
        return self.found(sealed_refs(contents_of(product).get("sealed")), named_packs(product))

    def drawn(self, product: ShopProduct) -> list[list[list[tuple[ShopProduct, int]]]]:
        """What each of the product's weighted choices may hand over: for every choice, what
        each of its options would."""
        return [
            [
                self.found(sealed_refs(option.get("sealed")), pack_refs(option.get("packs")))
                for option in options
            ]
            for options in choices(product)
        ]

    def opens(self, product: ShopProduct) -> bool:
        """Whether a purchase of the product puts at least one pack in the inventory whatever it
        draws, and nothing there that cannot be opened. A prerelease kit one of whose seeded
        packs has no booster data does not, though most purchases of it would be whole; nor
        does a sample deck whose only content is a deck list drawn among several, which the
        purchase cannot hand over at all."""
        whole, gives, _ = self.handed(product, 0, frozenset())
        return whole and gives

    def handed(
        self, row: ShopProduct, depth: int, above: frozenset[UUID]
    ) -> tuple[bool, bool, int | None]:
        """For a product a purchase reaches at this depth: whether everything it puts in the
        inventory opens, whether it is sure to put a pack there, and how many levels of
        products it was read through (None where the answer rests on where it was reached from:
        the depth a purchase stops at, or a product inside itself). Read as the purchase opens
        boxes out (api/shop.py `granted_by`): to the same depth, a product inside itself once.
        An answer that rests on the product alone is kept, since thousands of boxes, bundles
        and kits hold the same few packs."""
        if depth >= NESTING or row.id in above:
            return True, False, None
        kept = self.kept.get(row.id)
        if kept is not None and depth + kept[2] <= NESTING:
            return kept
        own = gives_cards(row)
        whole = not own or (ready(row) and row.collation_id is not None)
        gives = own
        levels: int | None = 1
        below = above | {row.id}

        def read(child: ShopProduct) -> tuple[bool, bool]:
            nonlocal levels
            child_whole, child_gives, under = self.handed(child, depth + 1, below)
            levels = None if levels is None or under is None else max(levels, under + 1)
            return child_whole, child_gives

        for child, _ in self.inside(row):
            child_whole, child_gives = read(child)
            whole, gives = whole and child_whole, gives or child_gives
        for options in self.drawn(row):
            every = bool(options)
            for option in options:
                any_given = False
                for child, _ in option:
                    child_whole, child_gives = read(child)
                    whole, any_given = whole and child_whole, any_given or child_gives
                every = every and any_given
            gives = gives or every
        if levels is not None:
            self.kept[row.id] = (whole, gives, levels)
        return whole, gives, levels


def on_the_shelves(
    products: Sequence[ShopProduct], today: date, stock: Stock | None = None
) -> list[ShopProduct]:
    """What Leng sells today: every product that is on sale, priced, ready and released, and
    whose purchase hands over only packs that open (v1.1.3). `products` is the whole shop,
    or `stock` is."""
    stock = stock or Stock(products)
    return [product for product in products if selling(product, today) and stock.opens(product)]


# The price list.


@dataclass(frozen=True)
class PriceRow:
    set_code: str
    set_name: str
    released: date | None
    booster: str
    name: str
    usd: float | None
    method: str | None
    source: str | None


@dataclass(frozen=True)
class PriceList:
    as_of: date | None
    digest: str
    rows: tuple[PriceRow, ...]

    def sets(self) -> frozenset[str]:
        return frozenset(row.set_code for row in self.rows)


def parsed_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


@lru_cache(maxsize=4)
def price_list_at(path: str, modified: float) -> PriceList:
    raw = Path(path).read_bytes()
    content = json.loads(raw)
    rows = []
    for item in content["products"]:
        usd = item.get("usd")
        rows.append(
            PriceRow(
                set_code=str(item["set"]),
                set_name=str(item["set_name"]),
                released=parsed_date(item.get("released")),
                booster=str(item["booster"]),
                name=str(item["name"]),
                usd=float(usd) if isinstance(usd, int | float) and usd > 0 else None,
                method=str(item["method"]) if item.get("method") else None,
                source=str(item["source"]) if item.get("source") else None,
            )
        )
    return PriceList(
        as_of=parsed_date(content.get("as_of")),
        digest=hashlib.sha256(raw).hexdigest(),
        rows=tuple(rows),
    )


def price_list(content_dir: str) -> PriceList | None:
    path = Path(content_dir) / PRICE_LIST
    if not path.is_file():
        return None
    return price_list_at(str(path), path.stat().st_mtime)


# The sealed products (v1.0.2): every physical English product MTGJSON lists as released, with
# what is inside it and what it is worth (scripts/sealed_products.py, docs/shop.md).


@dataclass(frozen=True)
class SealedRow:
    # MTGJSON's sealed product uuid; None for a booster it describes but sells as no product of
    # its own, which the shop keys by its set and booster name as it always has.
    uuid: str | None
    set_code: str
    set_name: str
    name: str
    category: str
    subtype: str | None
    shelf: str
    released: date | None
    card_count: int | None
    usd: float | None
    method: str | None
    booster: str | None
    contents: dict[str, Any]
    # Whether Leng shelves it. False for a component: the bonus card of a Secret Lair drop, the
    # seeded pack of a prerelease kit. It is handed over with what holds it, never sold alone.
    on_sale: bool


@dataclass(frozen=True)
class SealedList:
    as_of: date | None
    digest: str
    rows: tuple[SealedRow, ...]


@lru_cache(maxsize=4)
def sealed_list_at(path: str, modified: float) -> SealedList:
    raw = Path(path).read_bytes()
    content = json.loads(raw)
    rows = []
    for item in content["products"]:
        # The catalogue names a product's shelf its kind (scripts/sealed_products.py writes
        # "kind"). Until v1.0.3 this read "shelf", found none, and passed over every product.
        shelf = str(item.get("kind") or "")
        usd = item.get("usd")
        if shelf not in SHELVES:
            continue
        if not item.get("uuid") and not item.get("booster"):
            continue
        rows.append(
            SealedRow(
                uuid=str(item["uuid"]) if item.get("uuid") else None,
                set_code=str(item["set"]),
                set_name=str(item["set_name"]),
                name=str(item["name"]),
                category=str(item["category"]),
                subtype=str(item["subtype"]) if item.get("subtype") else None,
                shelf=shelf,
                released=parsed_date(item.get("released")),
                card_count=int(item["card_count"]) if item.get("card_count") else None,
                usd=float(usd) if isinstance(usd, int | float) and usd > 0 else None,
                method=str(item["method"]) if item.get("method") else None,
                booster=str(item["booster"]) if item.get("booster") else None,
                contents=item.get("contents") or {},
                on_sale=bool(item.get("on_sale", True)),
            )
        )
    return SealedList(
        as_of=parsed_date(content.get("as_of")),
        digest=hashlib.sha256(raw).hexdigest(),
        rows=tuple(rows),
    )


def sealed_list(content_dir: str) -> SealedList | None:
    path = Path(content_dir) / SEALED_LIST
    if not path.is_file():
        return None
    return sealed_list_at(str(path), path.stat().st_mtime)


# The owner's estimates (v1.0.5): prices for the products the catalogue cannot value
# (scripts/price_estimates.py, docs/shop.md).


@dataclass(frozen=True)
class EstimateRow:
    # MTGJSON's sealed product uuid where the catalogue has one; a product without is found by
    # its set and its name, as Administration shows them.
    uuid: str | None
    set_code: str
    name: str
    tokens: int
    # The US dollar value the tokens stand for at the estimate's rate; None for a price given
    # in tokens that no whole number of cents makes.
    usd: float | None
    reason: str


@dataclass(frozen=True)
class EstimateList:
    as_of: date | None
    digest: str
    # The rate the estimates were made at, which is not the site's once that has been changed.
    rate: int
    rows: tuple[EstimateRow, ...]


@lru_cache(maxsize=4)
def estimates_at(path: str, modified: float) -> EstimateList:
    raw = Path(path).read_bytes()
    content = json.loads(raw)
    rate = content.get("tokens_per_usd")
    said = str(content.get("reason") or "").strip() or "Priced from the owner's estimate."
    rows = []
    for item in content.get("products") or []:
        tokens, usd = item.get("tokens"), item.get("usd")
        if not isinstance(tokens, int) or isinstance(tokens, bool) or tokens < LOWEST:
            continue
        if not item.get("set") or not item.get("name"):
            continue
        rows.append(
            EstimateRow(
                uuid=str(item["uuid"]) if item.get("uuid") else None,
                set_code=str(item["set"]),
                name=str(item["name"]),
                tokens=tokens,
                usd=float(usd) if isinstance(usd, int | float) and usd > 0 else None,
                reason=str(item.get("reason") or "").strip() or said,
            )
        )
    return EstimateList(
        as_of=parsed_date(content.get("as_of")),
        digest=hashlib.sha256(raw).hexdigest(),
        rate=rate if valid_rate(rate) else TOKENS_PER_USD,
        rows=tuple(rows),
    )


def estimates(content_dir: str) -> EstimateList | None:
    path = Path(content_dir) / ESTIMATES
    if not path.is_file():
        return None
    return estimates_at(str(path), path.stat().st_mtime)


# Pack artwork (v0.4.3).


@dataclass(frozen=True)
class ArtImage:
    src: str
    width: int
    height: int


@dataclass(frozen=True)
class ArtEntry:
    small: ArtImage
    large: ArtImage
    origin: ArtOrigin


@dataclass(frozen=True)
class ArtIndex:
    """Each product's picture by (set code, booster), and each set's symbol by set code."""

    pictures: dict[tuple[str, str], ArtEntry] = field(default_factory=dict)
    symbols: dict[str, str] = field(default_factory=dict)

    def picture(self, set_code: str, booster: str) -> ArtEntry | None:
        return self.pictures.get((set_code, booster))

    def symbol(self, set_code: str) -> str | None:
        return self.symbols.get(set_code)


def art_image(value: object) -> ArtImage | None:
    if not isinstance(value, dict):
        return None
    src, width, height = value.get("src"), value.get("width"), value.get("height")
    if not (isinstance(src, str) and ART_FILE.match(src)):
        return None
    if not (isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0):
        return None
    return ArtImage(src=src, width=width, height=height)


@lru_cache(maxsize=4)
def pack_art_at(path: str, modified: float) -> ArtIndex:
    try:
        content = json.loads(Path(path).read_bytes())
    except (OSError, ValueError):
        return ArtIndex()
    if not isinstance(content, dict):
        return ArtIndex()
    pictures = {}
    for item in content.get("products") or []:
        if not isinstance(item, dict):
            continue
        small, large = art_image(item.get("small")), art_image(item.get("large"))
        origin = item.get("origin")
        if small is None or large is None or origin not in ART_ORIGINS:
            continue
        key = (str(item.get("set")), str(item.get("booster")))
        pictures[key] = ArtEntry(small=small, large=large, origin=origin)
    symbols = {
        str(code): path
        for code, path in (content.get("symbols") or {}).items()
        if isinstance(path, str) and SYMBOL_FILE.match(path)
    }
    return ArtIndex(pictures=pictures, symbols=symbols)


def pack_art(content_dir: str) -> ArtIndex:
    """The pictures of the packs and the set symbols, from content/pack-art.json; none when the
    file is missing or unreadable, so every product is drawn in the browser."""
    path = Path(content_dir) / PACK_ART
    if not path.is_file():
        return ArtIndex()
    return pack_art_at(str(path), path.stat().st_mtime)


# The content files each database was last brought up to, so most requests skip the comparison.
_applied: WeakKeyDictionary[Engine, str] = WeakKeyDictionary()


def apply_price_list(session: Session, listing: PriceList, rate: int, now: datetime) -> None:
    """The booster products of content/pack-prices.json: new rows added, market prices and names
    refreshed. A market price read again changes no price in tokens (v1.0.0)."""
    existing = {
        (product.set_code, product.booster): product
        for product in session.scalars(select(ShopProduct))
    }
    for row in listing.rows:
        values = {
            "set_name": row.set_name,
            "name": row.name,
            "released": row.released,
            "usd": row.usd,
            "usd_method": row.method,
            "usd_source": row.source,
            "origin": "price_list",
        }
        found = existing.get((row.set_code, row.booster))
        if found is None:
            found = ShopProduct(
                set_code=row.set_code,
                booster=row.booster,
                shelf="pack",
                contents={},
                on_sale=True,
                data_status="waiting",
                unresolved=[],
                unresolved_count=0,
                created_at=now,
                updated_at=now,
                **values,
            )
            session.add(found)
            session.flush()
        elif any(getattr(found, field) != value for field, value in values.items()):
            for field, value in values.items():
                setattr(found, field, value)
            found.updated_at = now
        # A price kept from before v1.0.0 for want of a market price (`legacy`) was never
        # worked out or reviewed: the list naming the product prices it as a new one.
        unset = found.price is None or found.price_basis == "legacy"
        if unset and row.usd is not None and row.usd > 0:
            set_price(
                session,
                found,
                rate_price(row.usd, rate),
                basis="rate",
                usd=row.usd,
                rate=rate,
                reason="Priced from the price list as it was first named there.",
                actor=None,
                now=now,
            )


def apply_sealed_list(session: Session, catalogue: SealedList, rate: int, now: datetime) -> None:
    """Every other sealed product (v1.0.2): the decks, boxes, bundles and drops of
    content/sealed-products.json, and the identity of the packs already here.

    A product Leng has sold since v0.4.0 is found by its set and booster name and keeps
    everything it has — its name, its market price and the price in tokens the owner set — and
    gains only what v1.0.2 adds: its MTGJSON uuid, its shelf, and what is inside it. Everything
    else is added, priced once from the value the catalogue gives, and left alone afterwards, as
    the price list's products are."""
    products = list(session.scalars(select(ShopProduct)))
    by_uuid = {
        product.product_uuid: product for product in products if product.product_uuid is not None
    }
    by_booster = {
        (product.set_code, product.booster): product
        for product in products
        if product.booster is not None
    }
    listed: set[UUID] = set()
    for row in catalogue.rows:
        found = by_uuid.get(row.uuid) if row.uuid else None
        if found is None and row.booster is not None:
            found = by_booster.get((row.set_code, row.booster))
        if found is None:
            found = ShopProduct(
                set_code=row.set_code,
                booster=row.booster,
                set_name=row.set_name,
                name=row.name,
                released=row.released,
                origin="sealed",
                usd=row.usd,
                usd_method=row.method,
                on_sale=row.on_sale,
                data_status="waiting",
                unresolved=[],
                unresolved_count=0,
                created_at=now,
                updated_at=now,
            )
            session.add(found)
            session.flush()
            if row.booster is not None:
                by_booster[row.set_code, row.booster] = found
            if row.uuid:
                by_uuid[row.uuid] = found
        elif found.origin == "sealed":
            # The catalogue's own row: its words and its date are the catalogue's to change.
            for word, said in (
                ("set_name", row.set_name),
                ("name", row.name),
                ("released", row.released),
            ):
                if getattr(found, word) != said:
                    setattr(found, word, said)
                    found.updated_at = now
        listed.add(found.id)
        what: dict[str, object] = {
            "product_uuid": row.uuid or found.product_uuid,
            "shelf": row.shelf,
            "category": row.category,
            "subtype": row.subtype,
            "contents": row.contents,
            "card_count": row.card_count,
        }
        if any(getattr(found, field) != value for field, value in what.items()):
            for field, value in what.items():
                setattr(found, field, value)
            found.updated_at = now
        # A product that has never had a market value takes the catalogue's.
        if found.usd is None and row.usd is not None:
            found.usd, found.usd_method = row.usd, row.method
            found.updated_at = now
        unset = found.price is None or found.price_basis == "legacy"
        if unset and row.usd is not None and row.usd > 0:
            set_price(
                session,
                found,
                rate_price(row.usd, rate),
                basis="rate",
                usd=row.usd,
                rate=rate,
                reason="Priced from the sealed catalogue as it was first named there.",
                actor=None,
                now=now,
            )
    # A product of the catalogue's that it no longer names leaves the shelf (v1.0.4): the
    # Minimal Packaging and Sleeved twins, left out by the owner's decision. It stays in the table
    # for the packs already bought of it. One that staff have put on or off sale themselves
    # (changed_by) is theirs, and left as they set it.
    for product in products:
        unlisted = product.origin == "sealed" and product.id not in listed
        if unlisted and product.on_sale and product.changed_by is None:
            product.on_sale = False
            product.sale_reason = "No longer in the sealed catalogue"
            product.updated_at = now


def apply_estimates(session: Session, listed: EstimateList, now: datetime) -> int:
    """The owner's estimates (v1.0.5): each product of content/price-estimates.json that has no
    price is given the tokens its row says, once, with the row's reason in the price record and
    on the product. How many were priced.

    Only the price: whether the product is sold is still decided by `selling`, so one staff keep
    off sale, one not yet released and one whose booster data is not ready stay off the shelf
    with a price. A product that has a price keeps it, whoever set it, and so does every product
    the file does not name. A row is matched by MTGJSON's uuid, or else by set and name where
    exactly one product has them; a row that matches nothing waits for its product."""
    products = list(session.scalars(select(ShopProduct)))
    by_uuid = {
        product.product_uuid: product for product in products if product.product_uuid is not None
    }
    by_name: dict[tuple[str, str], list[ShopProduct]] = {}
    for product in products:
        by_name.setdefault((product.set_code, product.name), []).append(product)
    count = 0
    for row in listed.rows:
        found = by_uuid.get(row.uuid) if row.uuid else None
        if found is None:
            named = by_name.get((row.set_code, row.name), [])
            found = named[0] if len(named) == 1 else None
        if found is None or is_land_pack(found):
            continue
        # As the lists price a product: one never priced, or kept at the unreviewed price of
        # before v1.0.0 (`legacy`), and never one that has been given a price.
        if found.price is not None and found.price_basis != "legacy":
            continue
        set_price(
            session,
            found,
            row.tokens,
            basis="rate" if row.usd is not None else "manual",
            usd=row.usd,
            rate=listed.rate if row.usd is not None else None,
            reason=row.reason,
            actor=None,
            now=now,
        )
        found.price_reason = row.reason
        count += 1
    return count


def ensure_products(bind: Engine, content_dir: str) -> None:
    """Brings the products up to the content files: content/pack-prices.json for the booster
    packs, since v1.0.2 content/sealed-products.json for everything else Leng sells, and since
    v1.0.5 content/price-estimates.json for the prices of those the catalogue cannot value. Its
    own transaction, so a request's is never committed early; another process adding the same
    rows at once leaves them to it."""
    listing = price_list(content_dir)
    catalogue = sealed_list(content_dir)
    estimated = estimates(content_dir)
    if listing is None and catalogue is None and estimated is None:
        return
    digest = "/".join(found.digest if found else "-" for found in (listing, catalogue, estimated))
    if _applied.get(bind) == digest:
        return
    now = utcnow()
    try:
        with Session(bind) as session, session.begin():
            rate = tokens_per_usd(session)
            if listing is not None:
                apply_price_list(session, listing, rate, now)
                session.flush()
            if catalogue is not None:
                apply_sealed_list(session, catalogue, rate, now)
                session.flush()
            # Last, so a product the lists have just added is there to be priced.
            if estimated is not None:
                apply_estimates(session, estimated, now)
    except IntegrityError:
        return
    _applied[bind] = digest
