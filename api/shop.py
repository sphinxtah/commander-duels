"""Leng's card shop (v0.4.0; PROG02, PROG03, SEC03): booster packs bought with tokens, opened
card by card, their cards the player's for good.

- **Products and prices** are api/products.py's; collations come from catalog/boosters.py.
  Players never see a price in dollars, only in tokens.
- **Buying** spends the pack's price from the account's balance (economy.spend, which locks the
  account and refuses a short balance) and puts an unopened pack in its inventory, in one
  transaction. The ledger entry's key is pack:<pack id>. The request carries a key of the client's
  making, so a retried request finds the pack it bought and buys nothing more.
- **Opening** a pack, in one transaction, draws its contents from the product's current collation
  with the operating system's secure randomness (nothing the client sends reaches it), records the
  opening (the collation revision, each card's printing, finish and sheet), grants the cards to the
  library for good (library_grants, source pack, key pack:<opening id>), since v0.5.0 each in the
  edition pulled and since v0.6.0 in its finish, and revalidates the account's decks. A card is
  new when its edition is. A pack opens once: asking again returns the same cards. The account's
  row is locked, so two requests at once open it once. Since v0.6.0 basic lands are granted
  like any card. Since v0.6.2 a pack gives the card it drew, whether the engine can play it or
  not (a stand-in, catalog/statuses.py); objects no deck holds still give way to another card
  from the sheet, silently (api/collation.py). From v0.4.5 to v0.6.1 a card the game could not
  play gave way to another, and the opening recorded the card it replaced; migration 0029 grants
  each of those cards to the account that drew it, keeping the one given, and the opening shows
  both: the card drawn, then the one given in its place, marked extra.
- **SysOp gives packs** to any account, its own included, with a reason, audited
  (shop.packs_granted). Administrators and SysOp change prices and sale (shop.manage), each
  change audited, and see the booster data job's runs.
- **Starter decks** (v0.4.2). The ten starter decks are sold too, each once to an account, from
  when it has chosen its two free ones at onboarding: until then the shop shows them as free and
  sells none. Buying one, in one transaction, spends its price (api/products.py, from the value of
  its cards), makes it a deck of the player's own and grants every copy of its cards for good, as
  choosing it would have (library_grants, source starter, key starter:<deck>). The ledger entry's
  key is deck:<account>:<deck>, so a retried request buys it once. After a reset (v0.4.5) both
  keys carry the reset's time (library.reset_key), so each deck sells once more.
- **A reset** (v0.4.5, api/resets.py) clears the account's packs: those from before it, opened or
  not, no longer count (library.since_reset), and they stay recorded, as packs are append-only.
- **Pack artwork** (v0.4.3). Every answer that names a product (the shelves, the packs held,
  purchases, openings and their history, Administration) carries its pack's picture when
  content/pack-art.json names one, and its set's symbol; with no picture the browser draws the
  pack from the set's name, symbol, era and booster type.
- **The weekly sale** (v0.4.3, api/sales.py). Each week five products on the shelf cost 20% less,
  from Sunday midnight to Sunday midnight, Arizona time: the shelf and Leng's counter show the sale
  price, and a purchase pays it while the week lasts.
- **Basic land packs** (v0.6.4, api/lands.py). The Basic Land Pack (40 of each basic, 200 tokens)
  and a pack of each basic (40, 50 tokens) are products of their own, on a shelf of their own,
  bought, held, opened and on the weekly sale like any pack; the newer the edition, the likelier
  its lands, and each color's 40 hold 1 to 5 foils.
- **Deck packs** (v0.9.8, the owner's request). A pack that is a deck asks, once its cards are
  revealed, whether to keep them together as a deck or as individual cards; they are in the
  library either way. A Starter Deck or a Tournament Pack (DECK_KINDS) may be saved as a Legacy
  deck, once per opening while that deck is among the account's decks (decks.opening_id), now or
  later from the opened packs. A starter deck bought with build false joins the library without
  becoming a deck, and the purchase answers with its cards as a pack reveals them, the commander
  last; the player then builds it into a Commander deck (POST /decks, from the starter) or leaves
  its cards loose.
"""

import hashlib
import json
import random
import secrets
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field
from sqlalchemy import func, not_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api import pack_supply as supply
from api.auth import INPUT_ERRORS
from api.cards import SyncQueued, image_of
from api.collation import draw, load
from api.decks import create_deck, refresh_decks, starters_of
from api.economy import balance_of, lock_account, spend, target
from api.identity import (
    Active,
    ApiError,
    Db,
    Principal,
    audit,
    not_found,
    refuse_deleted,
    require_permission,
    settings_of,
    utcnow,
)
from api.lands import ensure_land_packs, is_land_pack, land_layout
from api.library import (
    Starter,
    commander_printing,
    default_printings,
    grant_starter,
    library_of,
    one_of_a_kind,
    owned_starters,
    reset_key,
    since_reset,
    starter_entries,
)
from api.models import (
    BoosterCollation,
    BoosterSyncRun,
    CardConcept,
    CardPrinting,
    Deck,
    LibraryGrant,
    Pack,
    PackCard,
    PackOpening,
    ScheduledJob,
    ShopPriceChange,
    ShopProduct,
    SiteSetting,
    TokenEntry,
    User,
)
from api.pack_decks import LIST_NAME, MINIMUM, PackList, entries_by_list, lists_of
from api.print_runs import dealt, limited
from api.products import (
    ERAS,
    LAND_ERA,
    MAX_RATE,
    MIN_RATE,
    NESTING,
    RATE_SETTING,
    SHELF_NAMES,
    SHELVES,
    TOKENS_PER_USD,
    ArtImage,
    ArtIndex,
    ArtOrigin,
    BoosterKind,
    EraId,
    PriceBasis,
    Shelf,
    Stock,
    choices,
    contents_of,
    deck_prices,
    ensure_products,
    era_of_product,
    gives_cards,
    kind_of,
    named_packs,
    on_the_shelves,
    pack_art,
    pack_refs,
    price_list,
    price_of,
    priced,
    rate_price,
    ready,
    reference_usd,
    sealed_refs,
    selling,
    set_price,
    tokens_per_usd,
)
from api.roster import roster_of
from api.sales import Sale, SaleInfo, weekly_sale
from api.schemas import Contract, Error, StoredText
from api.validation import DeckEntry, GameFormatName
from catalog import boosters
from catalog.statuses import deck_cards, in_game, stands_in

router = APIRouter(prefix="/api/v1", responses=INPUT_ERRORS)
Builder = Annotated[Principal, Depends(require_permission("decks.edit"))]
ShopManager = Annotated[Principal, Depends(require_permission("shop.manage"))]
EconomyManager = Annotated[Principal, Depends(require_permission("economy.manage"))]
# Giving tokens and packs (v0.8.9): SysOp and administrators.
Granter = Annotated[Principal, Depends(require_permission("economy.grant"))]
MAX_PRICE = 10_000_000_000
MAX_GRANT = 100
HISTORY_SHOWN = 50
# The order a pack is revealed in: commons first, the rarest last, foils after the rest.
RARITY_ORDER = {"common": 0, "uncommon": 1, "rare": 2, "mythic": 3}
Finish = Literal["nonfoil", "foil", "etched"]
RequestKey = Annotated[str, Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]
Reason = Annotated[StoredText, Field(min_length=3, max_length=200)]
# The namespace of SysOp's pack grants' IDs made from the client's key (a retry finds its grant).
PACK_GRANTS = UUID("6f4c8e0a-3f8e-5b1d-9a57-0c2d7e6b4a91")
# The packs that are decks (v0.9.8), and the format of the deck one may be kept as: a Starter
# Deck holds 60 cards and a Tournament Pack 75, lands among them.
DECK_KINDS: dict[str, GameFormatName] = {"starter": "legacy", "tournament": "legacy"}


class EraInfo(Contract):
    id: EraId
    name: str
    since: date


class PackImage(Contract):
    src: str = Field(description="A WebP file on this site, under /packs/.")
    width: int
    height: int


class PackArt(Contract):
    """The picture of a sealed pack (v0.4.3), copied once and served from this site."""

    small: PackImage = Field(description="160 pixels tall.")
    large: PackImage = Field(
        description="480 pixels tall, or the picture's own height when it is smaller."
    )
    origin: ArtOrigin = Field(description="Where the picture came from (content/pack-art.json).")


class HeldProduct(Contract):
    """One of the products a box, a bundle or a set of decks puts in the buyer's inventory."""

    id: UUID
    name: str
    count: int


class ProductRef(Contract):
    id: UUID
    set_code: str
    set_name: str
    name: str
    kind: BoosterKind | None = Field(
        description="The kind of booster, for a product that is one pack; null for a deck, a "
        "box, a bundle or a drop (v1.0.2), whose `category` and `subtype` say what it is."
    )
    shelf: Shelf = Field(
        description="Which tab of the shop it sits on (v1.0.2): pack, deck, box, bundle or special."
    )
    category: str | None = Field(
        default=None, description="MTGJSON's own word for what the product is (v1.0.2)."
    )
    subtype: str | None = Field(
        default=None, description="MTGJSON's narrower word for it (v1.0.2)."
    )
    released: date | None
    booster: str | None = Field(
        description="MTGJSON's booster name; null for a product that is not one pack."
    )
    era: EraId
    art: PackArt | None = Field(
        description="The picture of its sealed pack; null: the browser draws one from its set "
        "(v0.4.3)."
    )
    symbol: str | None = Field(
        description="The set's symbol, an SVG file on this site under /sets/; null: none."
    )


class ProductDeck(Contract):
    """A deck a product on the Decks tab saves as once opened (v1.0.6), as the shop shows it
    before a purchase."""

    name: str
    format: GameFormatName
    cards: int = Field(description="Cards that count towards the format's minimum.")
    minimum: int = Field(description="60 for Legacy, 100 for Commander.")


class ProductInfo(ProductRef):
    price: int = Field(
        description="In tokens: the product's static price (v1.0.0), which every purchase pays "
        "and the server alone decides. 0 only for a product not priced yet, which is not sold."
    )
    price_basis: PriceBasis = Field(
        description="How the price came about (v1.0.0). rate: a US dollar value at the site's "
        "rate; manual: set by the site's staff; fixed: the product's own price (basic land "
        "packs, v0.6.4); legacy: what an unpriced product cost before v1.0.0, kept until "
        "reviewed; unpriced: not priced yet, and so not sold."
    )
    pack_size: int | None = Field(description="Cards in the usual pack.")
    sale_price: int | None = Field(
        default=None,
        description="In tokens, while the product is in this week's sale; null otherwise.",
    )
    sold_out: bool = Field(
        default=False,
        description="Its set's print run cannot fill one more (v0.8.9, api/pack_supply.py): "
        "neither sold nor given.",
    )
    card_count: int | None = Field(
        default=None, description="Cards in the product, where MTGJSON says (v1.0.2)."
    )
    unplayable_count: int = Field(
        default=0,
        description="How many of a fixed product's cards the engine cannot play yet (v1.0.2). "
        "The cards are still yours; a deck of them cannot start a game until it is 0.",
    )
    holds: list[HeldProduct] = Field(
        default_factory=list,
        description="What buying it puts in your inventory (v1.0.2): so many of each product "
        "inside a box, a bundle or a set of decks. Empty for anything you open yourself.",
    )
    decks: list[ProductDeck] = Field(
        default_factory=list,
        description="The decks it may be kept as once opened (v1.0.6): one per deck list, so "
        "the shop can say before a purchase which is short of its format's minimum. Empty for a "
        "product that is no deck, or whose lists the booster data job has not read yet.",
    )


class InventoryItem(Contract):
    product: ProductRef
    count: int
    next_pack: UUID = Field(description="The oldest unopened pack, the next to open.")
    openable: bool = Field(description="Whether its booster data has been read.")


class ShelfInfo(Contract):
    """One tab of Leng's shop (v1.0.2), and how many products are on it."""

    id: Shelf
    name: str
    count: int


class ShopData(Contract):
    mtgjson_version: str | None
    prices_as_of: date | None
    checked_at: datetime | None = Field(description="When the booster data was last read.")


class DeckOffer(Contract):
    """A starter deck in Leng's shop (v0.4.2)."""

    id: str
    title: str
    commander: str
    colors: str
    color_names: str
    guild: str
    description: str
    commander_card_id: UUID | None
    commander_printing_id: UUID | None = Field(description="The commander's picture.")
    price: int | None = Field(
        description="In tokens, from the value of its cards; null while the account's two free "
        "starter decks are still to choose, or when it is not priced."
    )
    owned: bool = Field(description="Chosen as a free starter deck, or bought: each sells once.")


class ShopView(Contract):
    balance: int
    products: list[ProductInfo] = Field(
        description="The products on sale on the shelf asked for, newest first."
    )
    shelf: Shelf = Field(default="pack", description="Which tab these products are on (v1.0.2).")
    shelves: list[ShelfInfo] = Field(
        default_factory=list,
        description="Every tab of the shop and how many products are on sale on each (v1.0.2).",
    )
    eras: list[EraInfo]
    inventory: list[InventoryItem]
    data: ShopData
    decks: list[DeckOffer] = Field(default_factory=list, description="The ten starter decks.")
    free_decks: bool = Field(
        default=False,
        description="The account's two free starter decks are still to choose; the shop sells "
        "none until they are.",
    )
    sale: SaleInfo | None = Field(
        default=None, description="This week's sale at Leng's counter (v0.4.3)."
    )
    sale_products: list[ProductInfo] = Field(
        default_factory=list,
        description="This week's sale's products still on sale, whatever shelf is asked for "
        "(v1.0.4): Leng's counter shows them on every tab, and the week's five may be on any "
        "shelf.",
    )


class DeckPurchaseRequest(Contract):
    deck: str = Field(min_length=1, max_length=64)
    build: bool = Field(
        default=True,
        description="Make it a deck of the player's own at once. False (v0.9.8): its cards join "
        "the library and no deck is made; the shop shows the cards, then asks whether to build "
        "it.",
    )


class PurchaseRequest(Contract):
    product: UUID
    key: RequestKey = Field(
        description="The client's own key for this purchase: a retry buys once."
    )


class Purchase(Contract):
    """What one purchase did. A box, a bundle or a set of decks is opened out as it is bought
    (v1.0.2): `holds` is what landed in the inventory, each product with how many."""

    pack: UUID
    product: ProductRef
    tokens: int = Field(description="The price paid.")
    balance: int
    repeated: bool = Field(description="The key had bought this pack already.")
    openable: bool = Field(
        default=True,
        description="Whether `pack` is yours to open (v1.0.2). False for a box, a bundle or a "
        "set of decks, which keeps no pack of its own: what it held is in `holds`.",
    )
    holds: list[HeldProduct] = Field(
        default_factory=list,
        description="What the purchase put in the inventory besides the pack itself (v1.0.2), "
        "a box and its case opened out. Empty for a pack, a deck or a drop.",
    )


class PulledCard(Contract):
    position: int = Field(
        description="Its place in the pack as revealed; since v0.6.2 in the order shown, a past "
        "pack's card drawn and the one given in its place each with its own."
    )
    card_id: UUID
    printing_id: UUID
    name: str
    mana_cost: str | None
    type_line: str
    rarity: str
    set_code: str
    set_name: str = Field(default="", description="Its edition's name (v0.9.0).")
    released_at: date | None = Field(
        default=None, description="When its edition was released (v0.9.0)."
    )
    collector_number: str
    finish: Finish
    sheet: str
    new: bool = Field(
        description="No copy of its edition was in the library for good before (by edition "
        "since v0.5.0)."
    )
    faces: int = Field(description="Faces with images of their own; 0 for one image.")
    stand_in: bool = Field(
        default=False,
        description="The game has no rules for this card yet (v0.6.2): casual games play it as a "
        "stand-in.",
    )
    extra: bool = Field(
        default=False,
        description="Given in a pack opened before v0.6.2 in place of the card listed before it, "
        "which the game could not play then; since v0.6.2 the account holds both.",
    )


class DeckCard(PulledCard):
    """A card of a deck shown as a pack's (v0.9.5 a warden's deck, v0.9.8 a starter deck)."""

    commander: bool = Field(default=False, description="The deck's commander: revealed last.")


class DeckPurchase(Contract):
    deck: UUID | None = Field(
        description="The new deck of the player's own; null when the purchase built none "
        "(v0.9.8), or on a retry once it has been deleted."
    )
    starter: str
    tokens: int = Field(description="The price paid.")
    balance: int
    repeated: bool = Field(description="A retry: the deck was bought already.")
    cards: list[DeckCard] = Field(
        default_factory=list,
        description="Its cards as a pack reveals them (v0.9.8): one per copy, the commonest "
        "first, the commander last. A retry marks none new.",
    )


class PackDeck(Contract):
    """A pack that is a deck (v0.9.8): a Starter Deck or a Tournament Pack, and since v1.0.6 any
    deck on Leng's Decks tab, one for each deck list it holds (api/pack_decks.py). Its cards are
    in the library; they may also be kept together as a deck."""

    list: str | None = Field(
        default=None,
        description="The deck list's name, for a product of several (v1.0.6): what the save "
        "asks for. Null for a product of one deck.",
    )
    name: str = Field(
        default="",
        description="What the deck is called where several are offered (v1.0.6): the list's "
        "own name, or the product's.",
    )
    format: GameFormatName = Field(description="The format of the deck it may be saved as.")
    cards: int | None = Field(
        default=None,
        description="Cards that count towards the format's minimum (v1.0.6): the main deck and "
        "the commander. Fewer than `minimum`: it is saved short, and cannot start a game until "
        "it is finished.",
    )
    minimum: int = Field(
        default=60, description="The format's least deck: 60 for Legacy, 100 for Commander."
    )
    deck: UUID | None = Field(
        description="The deck saved from it, while it is among the account's decks; null: none."
    )
    deck_title: str | None


class PackDeckSaved(Contract):
    deck: UUID
    title: str
    format: GameFormatName
    repeated: bool = Field(description="The pack's deck was saved before: this is that deck.")


class Opening(Contract):
    id: UUID
    pack: UUID
    product: ProductRef
    collation_revision: int
    mtgjson_version: str
    opened_at: datetime
    cards: list[PulledCard]
    deck: PackDeck | None = Field(
        default=None,
        description="The pack is a deck (v0.9.8), and whether it was saved as one; null for "
        "every other pack. Since v1.0.6 the first of `decks`, for a page opened before.",
    )
    decks: list[PackDeck] = Field(
        default_factory=list,
        description="Each deck the opening may be kept as (v1.0.6): one for a Starter Deck, a "
        "Tournament Pack or a deck from the Decks tab, one per list for a product of several "
        "(each saved apart); empty for every other pack.",
    )


class OpeningSummary(Contract):
    id: UUID
    product: ProductRef
    opened_at: datetime
    cards: int
    new_cards: int
    foils: int
    best: str = Field(description="The rarest card's rarity.")


class UnresolvedCard(Contract):
    sheet: str
    name: str | None
    scryfall_id: str | None
    mtgjson_uuid: str | None


class AdminProduct(ProductInfo):
    usd: float | None = Field(
        description="The current market value of one pack in US dollars, from the price list: "
        "for information, and what a recalculation works from. It changes no price by itself."
    )
    usd_method: str | None
    usd_source: str | None
    price_usd: float | None = Field(
        description="The pricing reference value: the US dollars the static price was worked "
        "out from. Null for a price given in tokens alone."
    )
    calculated_price: int | None = Field(
        description="What the product would cost if it were worked out again now: its market "
        "value, or else its reference value, at the site's rate. Null with neither."
    )
    needs_review: bool = Field(
        description="No US dollar value stands behind the price: not priced at all, or still "
        "at what an unpriced product cost before v1.0.0 (`legacy`)."
    )
    priced_at: datetime | None = Field(description="When the price was last changed.")
    priced_by: str | None = Field(
        description="The handle of who changed it last; null for the system (the upgrade to "
        "static prices, or a product priced as the price list first named it)."
    )
    price_reason: str | None
    on_sale: bool = Field(description="Staff's setting; selling needs the booster data too.")
    sale_reason: str | None
    selling: bool
    opens: bool = Field(
        description="Whether a purchase of it puts at least one pack in the inventory whatever "
        "it draws, and nothing there that cannot be opened (v1.1.3). A product that does not is "
        "not on the shelves, whatever its price, its sale setting and its own booster data: a "
        "box or a kit a pack of which has no booster data, or a product whose only content is "
        "a deck list drawn among several, which a purchase cannot hand over."
    )
    origin: Literal["price_list", "mtgjson", "lands", "sealed"]
    data_status: Literal["waiting", "ready", "unresolved", "missing"]
    unresolved_count: int
    unresolved: list[UnresolvedCard]
    collation_revision: int | None
    mtgjson_version: str | None
    checked_at: datetime | None
    changed_at: datetime | None


class BoosterRun(Contract):
    id: UUID
    trigger: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    error_code: str | None
    error_message: str | None
    next_attempt_at: datetime | None
    stats: dict[str, object]


class ShopAdminView(Contract):
    enabled: bool = Field(description="The booster data job runs (the catalog folder is set).")
    products: list[AdminProduct]
    last_run: BoosterRun | None
    next_run_at: datetime | None
    prices_as_of: date | None


class PriceChange(Contract):
    tokens: int | None = Field(
        ge=1,
        le=MAX_PRICE,
        description="The static price to set. Null: work it out at the site's rate, from "
        "reference_usd if given, else the product's market value, else its reference value.",
    )
    reference_usd: float | None = Field(
        default=None,
        gt=0,
        le=10_000_000,
        description="A US dollar value for the product, such as the maker's suggested price: "
        "what a price worked out now is worked out from, and kept as its reference. With "
        "tokens, it is only recorded beside them.",
    )
    reason: Reason


class PricingSettings(Contract):
    tokens_per_usd: int = Field(description="Tokens for a US dollar: the site's rate.")
    default: int = Field(description="The rate where none was ever set: 150.")
    updated_at: datetime | None
    updated_by: str | None


class PricingChange(Contract):
    tokens_per_usd: int = Field(ge=MIN_RATE, le=MAX_RATE)
    reason: Reason


class PriceLine(Contract):
    product: UUID
    set_code: str
    name: str
    reference_usd: float
    price: int = Field(description="What it costs now; 0: not priced.")
    calculated: int = Field(description="What it would cost.")


class PricingPreview(Contract):
    tokens_per_usd: int
    digest: str = Field(
        description="Names exactly these changes: sent back to apply them, so that what is "
        "applied is what was shown."
    )
    changes: list[PriceLine] = Field(description="The products whose price would change.")
    unchanged: int = Field(description="Products already at their calculated price.")
    no_reference: int = Field(
        description="Products with no US dollar value to work from: left as they are."
    )


class Recalculation(Contract):
    digest: str
    confirm: Literal[True] = Field(description="The administrator's confirmation.")
    reason: Reason


class Recalculated(Contract):
    changed: int
    tokens_per_usd: int


class PriceRecord(Contract):
    """One change of a product's static price, as the price record keeps it."""

    changed_at: datetime
    changed_by: str | None = Field(
        description="The handle of who changed it; null for the system (the upgrade to static "
        "prices, or a product priced as the price list first named it)."
    )
    old_price: int | None = Field(description="What it cost before; null: not priced.")
    new_price: int | None
    reference_usd: float | None = Field(
        description="The US dollars the new price was worked out from; null for a price given "
        "in tokens alone."
    )
    tokens_per_usd: int | None = Field(description="The rate used; null for a price given.")
    basis: Literal["rate", "manual", "legacy"]
    reason: str | None


class SaleChange(Contract):
    on_sale: bool
    reason: Reason


class PackGrant(Contract):
    product: UUID
    count: int = Field(ge=1, le=MAX_GRANT)
    reason: Reason
    key: RequestKey | None = Field(
        default=None,
        description="The client's own key for this grant: a retry with it grants once. Without "
        "one, each request grants.",
    )


class PacksGranted(Contract):
    granted: int
    inventory: list[InventoryItem]


def art_of(request: Request) -> ArtIndex:
    """The pictures of the packs and the set symbols (api/products.py)."""
    return pack_art(settings_of(request).content_dir)


def image_of_pack(image: ArtImage) -> PackImage:
    return PackImage(src=image.src, width=image.width, height=image.height)


def ref_of(product: ShopProduct, art: ArtIndex) -> ProductRef:
    picture = art.picture(product.set_code, product.booster or "")
    return ProductRef(
        id=product.id,
        set_code=product.set_code,
        set_name=product.set_name,
        name=product.name,
        kind=kind_of(product.booster),
        shelf=product.shelf,  # type: ignore[arg-type]
        category=product.category,
        subtype=product.subtype,
        released=product.released,
        booster=product.booster,
        era=era_of_product(product),
        art=PackArt(
            small=image_of_pack(picture.small),
            large=image_of_pack(picture.large),
            origin=picture.origin,
        )
        if picture
        else None,
        symbol=art.symbol(product.set_code),
    )


def info_of(
    product: ShopProduct,
    art: ArtIndex,
    sale: Sale | None = None,
    gone: set[str] | None = None,
    stock: Stock | None = None,
) -> ProductInfo:
    price, basis = price_of(product)
    return ProductInfo(
        **ref_of(product, art).model_dump(),
        price=price,
        price_basis=basis,
        pack_size=product.pack_size,
        sale_price=sale.price(product.id, price) if sale else None,
        sold_out=gone is not None and str(product.id) in gone,
        card_count=product.card_count,
        unplayable_count=product.unplayable_count,
        holds=held_products(product, stock) if stock is not None else [],
        decks=product_decks(product),
    )


def product_decks(product: ShopProduct) -> list[ProductDeck]:
    """The decks a product saves as (v1.0.6): a deck on the Decks tab as the job last read its
    lists, or a Starter Deck or a Tournament Pack of the price list as one Legacy deck of its
    pack's size."""
    fmt = DECK_KINDS.get(kind_of(product.booster) or "")
    if fmt is not None:
        return [
            ProductDeck(
                name=product.name, format=fmt, cards=product.pack_size or 0, minimum=MINIMUM[fmt]
            )
        ]
    if product.shelf != "deck" or not isinstance(product.deck_lists, list):
        return []
    found = []
    for row in product.deck_lists:
        if not isinstance(row, dict):
            continue
        fmt = "commander" if row.get("format") == "commander" else "legacy"
        cards, minimum = row.get("cards"), row.get("minimum")
        found.append(
            ProductDeck(
                name=str(row.get("name") or product.name),
                format=fmt,
                cards=cards if isinstance(cards, int) else 0,
                minimum=minimum if isinstance(minimum, int) else MINIMUM[fmt],
            )
        )
    return found


def held_products(product: ShopProduct, stock: Stock) -> list[HeldProduct]:
    """What a box, a bundle or a set of decks puts in the inventory, as the shop shows it: the
    products it holds and, since v1.1.3, the boosters it names (a prerelease kit's promo pack,
    a fat pack's), by name, each with how many. A product the shop does not have is left out,
    as the purchase leaves it out."""
    counts: dict[UUID, int] = {}
    names: dict[UUID, str] = {}
    for child, count in stock.inside(product):
        counts[child.id] = counts.get(child.id, 0) + count
        names[child.id] = child.name
    return [HeldProduct(id=held, name=names[held], count=count) for held, count in counts.items()]


# A purchase never puts more than this many packs in the inventory, however deep a case nests.
# How far a box inside a case inside a master case is opened out is NESTING (api/products.py).
MOST_GRANTED = 1_000


def pick(options: list[dict[str, Any]], rng: random.Random) -> dict[str, Any]:
    """One of a product's weighted choices: a prerelease kit's seeded pack is one of its set's
    five, drawn as the kit is bought."""
    total = sum(max(1, int(option.get("weight") or 1)) for option in options)
    roll = rng.randrange(total)
    for option in options:
        roll -= max(1, int(option.get("weight") or 1))
        if roll < 0:
            return option
    return options[-1]


def wanted_children(
    product: ShopProduct, rng: random.Random
) -> tuple[list[tuple[str, int]], list[tuple[str, str]]]:
    """What a product hands over, by MTGJSON uuid and by set and booster name. A product that
    is itself one booster pack hands over nothing: its own collation draws it."""
    rows = sealed_refs(contents_of(product).get("sealed"))
    packs = named_packs(product)
    for options in choices(product):
        chosen = pick(options, rng)
        rows.extend(sealed_refs(chosen.get("sealed")))
        packs.extend(pack_refs(chosen.get("packs")))
    return rows, packs


def granted_by(db: Session, product: ShopProduct, rng: random.Random) -> list[ShopProduct]:
    """Every pack a purchase puts in the inventory, boxes and cases opened out (v1.0.2): a case
    of six boxes of thirty-six packs is two hundred and sixteen packs, each opened on its own.
    A product that gives cards of its own is one of them; one that only holds others is not."""
    given: list[ShopProduct] = []
    seen: set[UUID] = set()
    level = [(product, 1)]
    for _ in range(NESTING):
        if not level or len(given) >= MOST_GRANTED:
            break
        uuids: set[str] = set()
        keys: set[tuple[str, str]] = set()
        wants: list[tuple[ShopProduct, int, list[tuple[str, int]], list[tuple[str, str]]]] = []
        for row, copies in level:
            rows, packs = wanted_children(row, rng)
            if row is not product and gives_cards(row):
                given.extend([row] * copies)
            if row.id in seen:  # A product that holds itself is opened out once.
                continue
            seen.add(row.id)
            uuids.update(uuid for uuid, _ in rows)
            keys.update(packs)
            wants.append((row, copies, rows, packs))
        if not uuids and not keys:
            break
        found: dict[str, ShopProduct] = {}
        by_key: dict[tuple[str, str], ShopProduct] = {}
        if uuids:
            for child in db.scalars(
                select(ShopProduct).where(ShopProduct.product_uuid.in_(sorted(uuids)))
            ):
                found[str(child.product_uuid)] = child
        if keys:
            for child in db.scalars(
                select(ShopProduct).where(ShopProduct.set_code.in_({code for code, _ in keys}))
            ):
                if child.booster is not None:
                    by_key[child.set_code, child.booster] = child
        below: list[tuple[ShopProduct, int]] = []
        for _row, copies, rows, packs in wants:
            for uuid, count in rows:
                inner = found.get(uuid)
                if inner is not None:
                    below.append((inner, copies * max(1, count)))
            for key in packs:
                listed = by_key.get(key)
                if listed is not None:
                    below.append((listed, copies))
        level = below
    return given[:MOST_GRANTED]


def refuse_sold_out(
    db: Session, request: Request, user: User, product: ShopProduct, count: int
) -> None:
    """A product whose set's print run cannot fill this many more is refused (v0.8.9), except to
    SysOp, whose packs are not counted."""
    if user.kind == "sysop":
        return
    if not supply.take(db, settings_of(request).content_dir, product, count):
        raise ApiError(
            409,
            "sold_out",
            f"{product.name} is sold out: its print run has no more to fill "
            f"{'it' if count == 1 else f'{count} of them'}.",
        )


def newest_first(product: ShopProduct) -> tuple[date, str, str]:
    return (product.released or date.max, product.set_code, product.booster or product.name)


def ensured(request: Request) -> None:
    """The products brought up to the price list (api/products.py), once per list, and the
    basic land packs to the catalog (api/lands.py), once per catalog revision."""
    ensure_products(request.app.state.database, settings_of(request).content_dir)
    ensure_land_packs(request.app.state.database)


def products_of(request: Request, db: Session) -> list[ShopProduct]:
    ensured(request)
    return list(db.scalars(select(ShopProduct)))


def inventory_of(db: Session, user: User, art: ArtIndex) -> list[InventoryItem]:
    unopened = db.execute(
        select(Pack.id, Pack.product_id)
        .outerjoin(PackOpening, PackOpening.pack_id == Pack.id)
        .where(
            Pack.user_id == user.id,
            PackOpening.id.is_(None),
            since_reset(user, Pack.created_at),
        )
        .order_by(Pack.created_at, Pack.id)
    ).all()
    counts: dict[UUID, int] = defaultdict(int)
    first: dict[UUID, UUID] = {}
    for pack_id, product_id in unopened:
        counts[product_id] += 1
        first.setdefault(product_id, pack_id)
    products = {
        product.id: product
        for product in db.scalars(select(ShopProduct).where(ShopProduct.id.in_(counts)))
    }
    items = [
        InventoryItem(
            product=ref_of(products[product_id], art),
            count=count,
            next_pack=first[product_id],
            openable=products[product_id].collation_id is not None,
        )
        for product_id, count in counts.items()
        # A box or a case was opened out as it was bought (v1.0.2): its own row is the receipt
        # of the purchase, and what it held is in the inventory in its place.
        if gives_cards(products[product_id])
    ]
    items.sort(key=lambda item: item.product.name)
    return items


def latest_version(db: Session) -> tuple[str | None, datetime | None]:
    row = db.execute(
        select(BoosterSyncRun.stats, BoosterSyncRun.finished_at)
        .where(BoosterSyncRun.status.in_(("succeeded", "unchanged")))
        .order_by(BoosterSyncRun.started_at.desc())
        .limit(1)
    ).first()
    if row is None:
        version = db.scalar(
            select(BoosterCollation.mtgjson_version)
            .join(ShopProduct, ShopProduct.id == BoosterCollation.product_id)
            # Not a basic land pack's (v0.6.4): built from the catalog, not MTGJSON.
            .where(ShopProduct.origin != "lands")
            .order_by(BoosterCollation.created_at.desc())
            .limit(1)
        )
        return version, None
    stats, finished = row
    found = stats.get("mtgjson_version") if isinstance(stats, dict) else None
    return (str(found) if found else None), finished


# Players.


@router.get("/shop", response_model=ShopView)
def shop(
    request: Request,
    principal: Active,
    db: Db,
    shelf: Shelf = Query(
        default="pack",
        description="Which tab of the shop to list (v1.0.2). Leng sells thousands of products; "
        "`shelves` always counts them all, and `products` holds this one's.",
    ),
) -> ShopView:
    """What Leng sells, the account's tokens and unopened packs, and where the data comes from."""
    products = products_of(request, db)
    now = utcnow()
    today = now.date()
    # Nothing is on a shelf whose purchase could leave a pack that cannot be opened (v1.1.3):
    # the whole shop is read once for it, for the week's sale too.
    stock = Stock(products)
    sale = weekly_sale(db, products, now, stock)
    selling_now = on_the_shelves(products, today, stock)
    on_sale = sorted(
        (product for product in selling_now if product.shelf == shelf),
        key=newest_first,
        reverse=True,
    )
    listing = price_list(settings_of(request).content_dir)
    version, checked = latest_version(db)
    free = free_decks(principal.user)
    art = art_of(request)
    # The week's sale is at Leng's counter on every tab (v1.0.4): its products come whatever shelf
    # is asked for, since the week's five may be on any of them.
    discounted = sorted(
        (product for product in selling_now if product.id in sale.products),
        key=newest_first,
        reverse=True,
    )
    shown = {product.id: product for product in (*on_sale, *discounted)}
    gone = supply.sold_out(db, settings_of(request).content_dir, list(shown.values()))
    counted = Counter(product.shelf for product in selling_now)
    return ShopView(
        balance=balance_of(db, principal.user.id),
        products=[info_of(product, art, sale, gone, stock) for product in on_sale],
        shelf=shelf,
        shelves=[
            ShelfInfo(id=name, name=SHELF_NAMES[name], count=counted.get(name, 0))
            for name in SHELVES
        ],
        eras=[EraInfo(id=era.id, name=era.name, since=era.since) for era in (LAND_ERA, *ERAS)],
        inventory=inventory_of(db, principal.user, art),
        data=ShopData(
            mtgjson_version=version,
            prices_as_of=listing.as_of if listing else None,
            checked_at=checked,
        ),
        decks=deck_offers(request, db, principal.user),
        free_decks=free,
        sale=sale.info(),
        sale_products=[info_of(product, art, sale, gone, stock) for product in discounted],
    )


# Starter decks (v0.4.2).


def free_decks(user: User) -> bool:
    """Whether the account's two free starter decks are still to choose (onboarding)."""
    return user.onboarding != "complete"


def deck_offers(request: Request, db: Session, user: User) -> list[DeckOffer]:
    prices = deck_prices(settings_of(request).content_dir)
    owned = owned_starters(db, user)
    free = free_decks(user)
    offers = []
    for starter in starters_of(request).values():
        entries, _ = starter_entries(db, starter)
        card, printing = commander_printing(db, entries)
        offers.append(
            DeckOffer(
                id=starter.id,
                title=starter.title,
                commander=starter.commander,
                colors=starter.colors,
                color_names=starter.color_names,
                guild=starter.guild,
                description=starter.description,
                commander_card_id=card,
                commander_printing_id=printing,
                price=None if free else prices.get(starter.id),
                owned=starter.id in owned,
            )
        )
    return offers


def pulled_fields(printing: CardPrinting, concept: CardConcept) -> dict[str, Any]:
    """What a pulled card says of its card and edition."""
    image = image_of(printing)
    return {
        "card_id": concept.id,
        "printing_id": printing.id,
        "name": concept.name,
        "mana_cost": concept.mana_cost,
        "type_line": concept.type_line,
        "rarity": printing.rarity,
        "set_code": printing.set_code,
        "set_name": printing.set_name,
        "released_at": printing.released_at,
        "collector_number": printing.collector_number,
        "faces": image.faces if image else 0,
        "stand_in": stands_in(
            concept.status,
            concept.status_reason,
            concept.deck_card,
            concept.removed_revision is not None,
        ),
    }


def revealed_deck(db: Session, entries: list[DeckEntry], buyer: User | None) -> list[DeckCard]:
    """A deck's cards as a pack reveals them (v0.9.8): one per copy, each in the edition the grant
    gives (library.grant_deck), the commonest first and by name, the commander last. buyer: the
    account about to be granted the deck, whose library says which editions are new to it; None
    marks no card new (a purchase repeated)."""
    fallback = default_printings(
        db, {entry.card_id for entry in entries if entry.printing_id is None}
    )
    chosen = [(entry, entry.printing_id or fallback.get(entry.card_id)) for entry in entries]
    rows = {
        printing.id: (printing, concept)
        for printing, concept in db.execute(
            select(CardPrinting, CardConcept)
            .join(CardConcept, CardConcept.id == CardPrinting.concept_id)
            .where(CardPrinting.id.in_({printing_id for _, printing_id in chosen} - {None}))
        ).all()
    }
    main: list[tuple[CardPrinting, CardConcept, bool]] = []
    last: list[tuple[CardPrinting, CardConcept, bool]] = []
    for entry, printing_id in chosen:
        found = rows.get(printing_id) if printing_id else None
        if found is None:
            continue
        commander = entry.location == "commander"
        (last if commander else main).extend([(*found, commander)] * entry.quantity)
    main.sort(key=lambda card: (RARITY_ORDER.get(card[0].rarity, 4), card[1].name))
    held = None if buyer is None else granted_editions(db, buyer, set(rows))
    cards: list[DeckCard] = []
    for printing, concept, commander in main + last:
        new = held is not None and printing.id not in held
        if held is not None:
            held.add(printing.id)
        cards.append(
            DeckCard(
                position=len(cards),
                finish="nonfoil",
                sheet="",
                new=new,
                commander=commander,
                **pulled_fields(printing, concept),
            )
        )
    return cards


def deck_bought(
    db: Session,
    user: User,
    starter: Starter,
    entry: TokenEntry,
    cards: list[DeckCard],
    deck: UUID | None = None,
    repeated: bool = False,
) -> DeckPurchase:
    if repeated:
        # A retry: the newest deck of the account's made from it is the one the purchase made,
        # if it made one.
        deck = db.scalar(
            select(Deck.id)
            .where(Deck.owner_id == user.id, Deck.source == "starter", Deck.title == starter.title)
            .order_by(Deck.created_at.desc())
            .limit(1)
        )
    return DeckPurchase(
        deck=deck,
        starter=starter.id,
        tokens=-entry.amount,
        balance=balance_of(db, user.id),
        repeated=repeated,
        cards=cards,
    )


@router.post("/shop/decks", response_model=DeckPurchase, status_code=201)
def buy_deck(
    body: DeckPurchaseRequest, request: Request, principal: Builder, db: Db
) -> DeckPurchase:
    """Buys a starter deck, once: its price leaves the balance, it becomes a deck of the player's
    own, and every copy of its cards joins the library for good, together. With build false
    (v0.9.8) it becomes no deck: the cards join the library, and the answer's cards are what the
    shop reveals before asking whether to build it."""
    user = principal.user
    starter = starters_of(request).get(body.deck)
    if starter is None:
        raise not_found()
    # The account's row is locked first, so a retry waits for the request it repeats.
    lock_account(db, user.id)
    db.refresh(user)
    key = reset_key(user, f"deck:{user.id}:{starter.id}")

    def again(earlier: TokenEntry) -> DeckPurchase:
        held, _ = starter_entries(db, starter)
        return deck_bought(db, user, starter, earlier, revealed_deck(db, held, None), repeated=True)

    earlier = db.scalar(select(TokenEntry).where(TokenEntry.key == key))
    if earlier is not None:
        return again(earlier)
    if free_decks(user):
        raise ApiError(
            409, "starters_first", "Choose your two free starter decks first: they cost nothing."
        )
    if starter.id in owned_starters(db, user):
        raise ApiError(409, "deck_owned", f"{starter.title} is yours already.")
    price = deck_prices(settings_of(request).content_dir).get(starter.id)
    if price is None:
        raise ApiError(409, "not_on_sale", f"{starter.title} is not on sale.")
    entries, missing = starter_entries(db, starter)
    if missing:
        raise ApiError(
            503,
            "starters_unavailable",
            "The card catalog is not ready for the starter decks yet. Try again later.",
        )
    entry = spend(db, user.id, price, key, f"Starter deck: {starter.title}")
    # The cards as the shop reveals them, new where the library held no copy of the edition.
    cards = revealed_deck(db, entries, user)
    grant_starter(db, user, starter, entries)
    db.flush()
    roster = roster_of(request)
    built: UUID | None = None
    if body.build:
        deck, _ = create_deck(
            db,
            principal,
            starter.title,
            "commander",
            entries,
            library_of(db, user, principal.permissions, roster),
            source="starter",
        )
        built = deck.id
    refresh_decks(db, user.id, library_of(db, user, principal.permissions, roster))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        earlier = db.scalar(select(TokenEntry).where(TokenEntry.key == key))
        if earlier is None:
            raise
        return again(earlier)
    return deck_bought(db, user, starter, entry, cards, built)


def purchase_of(db: Session, pack: Pack, repeated: bool, art: ArtIndex) -> Purchase:
    product = db.get_one(ShopProduct, pack.product_id)
    inside = db.execute(
        select(Pack.product_id, func.count())
        .where(Pack.user_id == pack.user_id, Pack.grant_id == pack.id)
        .group_by(Pack.product_id)
    ).all()
    names = {
        row.id: row
        for row in db.scalars(
            select(ShopProduct).where(ShopProduct.id.in_({product_id for product_id, _ in inside}))
        )
    }
    return Purchase(
        pack=pack.id,
        product=ref_of(product, art),
        tokens=pack.tokens,
        balance=balance_of(db, pack.user_id),
        repeated=repeated,
        openable=gives_cards(product),
        holds=sorted(
            (
                HeldProduct(id=product_id, name=names[product_id].name, count=count)
                for product_id, count in inside
                if product_id in names
            ),
            key=lambda item: item.name,
        ),
    )


def bought(db: Session, user_id: UUID, key: str) -> Pack | None:
    return db.scalar(select(Pack).where(Pack.user_id == user_id, Pack.request_key == key))


@router.post("/shop/purchases", response_model=Purchase, status_code=201)
def buy(body: PurchaseRequest, request: Request, principal: Active, db: Db) -> Purchase:
    """Buys one pack: its price leaves the balance and the pack joins the inventory, together."""
    user_id = principal.user.id
    art = art_of(request)
    # Drawn (and committed) before the purchase's own transaction, if no request has yet.
    products = products_of(request, db)
    stock = Stock(products)
    sale = weekly_sale(db, products, utcnow(), stock)
    # The account's row is locked first, so a retry waits for the request it repeats.
    lock_account(db, user_id)
    earlier = bought(db, user_id, body.key)
    if earlier is not None:
        if earlier.product_id != body.product:
            raise ApiError(409, "key_reused", "That purchase key bought another product.")
        return purchase_of(db, earlier, True, art)
    product = db.get(ShopProduct, body.product)
    if product is None:
        raise not_found()
    if not selling(product, utcnow().date()):
        raise ApiError(409, "not_on_sale", f"{product.name} is not on sale.")
    refuse_sold_out(db, request, principal.user, product, 1)
    # A box, a bundle or a case is opened out as it is bought: what it holds goes into the
    # inventory, pack by pack, and the box itself keeps no pack of its own (v1.0.2).
    inside = granted_by(db, product, random.SystemRandom())
    if not gives_cards(product) and not inside:
        raise ApiError(409, "nothing_inside", f"{product.name} holds nothing Leng can hand over.")
    # Everything a box hands over must open (v1.0.3). A box, a case or a bundle that only holds
    # other products is ready as soon as it is known (catalog/boosters.py), so a pack inside it
    # whose data is missing or unresolved would wait in the inventory for good: refused, and
    # nothing is paid.
    unready = sorted({child.name for child in inside if not ready(child)})
    if unready:
        raise ApiError(
            409,
            "contents_not_ready",
            f"Leng cannot sell {product.name} yet: {', '.join(unready[:3])}"
            f"{' and more' if len(unready) > 3 else ''} cannot be opened yet.",
        )
    # What is not on the shelves is not sold (v1.1.3): a product one of whose draws would hand
    # over a pack that cannot be opened is refused whatever this purchase drew.
    if not stock.opens(product):
        raise ApiError(
            409,
            "not_on_sale",
            f"{product.name} is not on sale: not everything in it can be opened yet.",
        )
    price, _ = price_of(product)
    discounted = sale.price(product.id, price)
    if discounted is not None:
        price = discounted
    pack = Pack(
        id=uuid4(),
        user_id=user_id,
        product_id=product.id,
        source="purchase",
        tokens=price,
        request_key=body.key,
        sale=discounted is not None,
        created_at=utcnow(),
    )
    db.add(pack)
    db.flush()
    now = utcnow()
    for child in inside:
        db.add(
            Pack(
                id=uuid4(),
                user_id=user_id,
                product_id=child.id,
                source="purchase",
                tokens=0,
                request_key=None,
                grant_id=pack.id,
                created_at=now,
            )
        )
    reason = (
        product.name if discounted is None else f"{product.name} (weekly sale, {sale.percent}% off)"
    )
    spend(db, user_id, price, f"pack:{pack.id}", reason)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        earlier = bought(db, user_id, body.key)
        if earlier is None:
            raise
        return purchase_of(db, earlier, True, art)
    return purchase_of(db, pack, False, art)


def reveal_order(rarity: str, finish: str) -> tuple[int, int]:
    return (finish != "nonfoil", RARITY_ORDER.get(rarity, 4))


def opening_of(db: Session, opening: PackOpening, art: ArtIndex) -> Opening:
    """An opened pack's cards, every one since v0.6.2. A pack opened from v0.4.5 to v0.6.1 whose
    card gave way to another shows the card it drew, then the one given in its place, marked
    extra: the account holds both (migration 0029)."""
    product = db.get_one(ShopProduct, opening.product_id)
    collation = db.get_one(BoosterCollation, opening.collation_id)
    rows = db.execute(
        select(PackCard, CardPrinting, CardConcept)
        .join(CardPrinting, CardPrinting.id == PackCard.printing_id)
        .join(CardConcept, CardConcept.id == PackCard.concept_id)
        .where(PackCard.opening_id == opening.id)
        .order_by(PackCard.position)
    ).all()
    drawn = {
        printing.id: (printing, concept)
        for printing, concept in db.execute(
            select(CardPrinting, CardConcept)
            .join(CardConcept, CardConcept.id == CardPrinting.concept_id)
            .where(
                CardPrinting.id.in_({card.replaced_printing_id for card, _, _ in rows} - {None}),
                deck_cards(),
            )
        ).all()
    }

    def pulled(
        card: PackCard, printing: CardPrinting, concept: CardConcept, new: bool, extra: bool
    ) -> PulledCard:
        return PulledCard(
            # In the order shown: a past pack's card drawn and the one given for it are two.
            position=len(cards),
            finish=card.finish,  # type: ignore[arg-type]
            sheet=card.sheet,
            new=new,
            extra=extra,
            **pulled_fields(printing, concept),
        )

    cards: list[PulledCard] = []
    for card, printing, concept in rows:
        original = drawn.get(card.replaced_printing_id) if card.replaced_printing_id else None
        if original is not None:
            cards.append(pulled(card, *original, new=False, extra=False))
        cards.append(pulled(card, printing, concept, new=card.new, extra=original is not None))
    decks = pack_decks(db, opening, product)
    return Opening(
        id=opening.id,
        pack=opening.pack_id,
        product=ref_of(product, art),
        collation_revision=collation.revision,
        mtgjson_version=collation.mtgjson_version,
        opened_at=opening.created_at,
        cards=cards,
        deck=decks[0] if decks else None,
        decks=decks,
    )


# Deck packs (v0.9.8; every deck on the Decks tab since v1.0.6, api/pack_decks.py).


def saved_deck(db: Session, opening: PackOpening, list_name: str | None = None) -> Deck | None:
    """The deck saved from the opening (from one of its lists, for a product of several), while
    it is among its account's decks: the trash's are not."""
    return db.scalar(
        select(Deck)
        .where(
            Deck.owner_id == opening.user_id,
            Deck.opening_id == opening.id,
            Deck.opening_list.is_(None) if list_name is None else Deck.opening_list == list_name,
            Deck.deleted_at.is_(None),
        )
        .order_by(Deck.created_at.desc())
        .limit(1)
    )


def opening_lists(db: Session, opening: PackOpening, product: ShopProduct) -> list[PackList]:
    """The deck lists an opened product on the Decks tab gives (v1.0.6): those kept with the
    collation it was drawn from, or, for one drawn before the job kept lists, with the product's
    current collation (the same cards: a fixed product's collation changes only when its list
    does). None while the job has not read them."""
    if product.shelf != "deck" or DECK_KINDS.get(kind_of(product.booster) or ""):
        return []
    drawn = db.get(BoosterCollation, opening.collation_id)
    lists = lists_of(drawn.decks) if drawn is not None else []
    if not lists and product.collation_id and product.collation_id != opening.collation_id:
        current = db.get(BoosterCollation, product.collation_id)
        lists = lists_of(current.decks) if current is not None else []
    return lists


def list_key(lists: list[PackList], item: PackList) -> str | None:
    """How a list is named on its deck (decks.opening_list): not at all for a product of one."""
    return item.name[:LIST_NAME] if len(lists) > 1 else None


def pack_decks(db: Session, opening: PackOpening, product: ShopProduct) -> list[PackDeck]:
    fmt = DECK_KINDS.get(kind_of(product.booster) or "")
    if fmt is not None:
        saved = saved_deck(db, opening)
        cards = db.scalar(
            select(func.count()).select_from(PackCard).where(PackCard.opening_id == opening.id)
        )
        return [
            PackDeck(
                name=product.name,
                format=fmt,
                cards=cards,
                minimum=MINIMUM[fmt],
                deck=saved.id if saved else None,
                deck_title=saved.title if saved else None,
            )
        ]
    lists = opening_lists(db, opening, product)
    found = []
    for item in lists:
        key = list_key(lists, item)
        saved = saved_deck(db, opening, key)
        found.append(
            PackDeck(
                list=key,
                name=item.name if key is not None else product.name,
                format=item.format,
                cards=item.size,
                minimum=item.minimum,
                deck=saved.id if saved else None,
                deck_title=saved.title if saved else None,
            )
        )
    return found


def free_title(db: Session, user_id: UUID, wanted: str) -> str:
    """The title, or the title and the first number from 2 that no deck of the account's has."""
    base = wanted[:72]
    taken = set(
        db.scalars(select(Deck.title).where(Deck.owner_id == user_id, Deck.deleted_at.is_(None)))
    )
    if base not in taken:
        return base
    number = 2
    while f"{base} {number}" in taken:
        number += 1
    return f"{base} {number}"


@router.post("/shop/openings/{opening_id}/deck", response_model=PackDeckSaved, status_code=201)
def save_pack_deck(
    opening_id: UUID,
    request: Request,
    principal: Builder,
    db: Db,
    list_name: Annotated[
        str | None,
        Query(
            alias="list",
            max_length=LIST_NAME,
            description="Which deck list to save, for a product of several (v1.0.6): its "
            "`PackDeck.list`. Without it, the first.",
        ),
    ] = None,
) -> PackDeckSaved:
    """Keeps an opened deck's cards together as a deck (v0.9.8, the owner's request): a Starter
    Deck's or a Tournament Pack's as a Legacy deck, and since v1.0.6 any deck's from the Decks
    tab, a Commander deck as a Commander deck (api/pack_decks.py). Named for the product, or for
    the product and the list. The cards joined the library when the pack opened; this grants
    nothing. Once per opening (per list) while that deck is among the account's decks: asking
    again answers with it."""
    user = principal.user
    # The account's row is locked first, so two requests at once save one deck.
    lock_account(db, user.id)
    db.refresh(user)
    found = db.scalar(
        select(PackOpening).where(
            PackOpening.id == opening_id,
            PackOpening.user_id == user.id,
            since_reset(user, PackOpening.created_at),
        )
    )
    if found is None:
        raise not_found()
    product = db.get_one(ShopProduct, found.product_id)
    fmt = DECK_KINDS.get(kind_of(product.booster) or "")
    lists = [] if fmt is not None else opening_lists(db, found, product)
    if fmt is None and not lists:
        raise ApiError(
            409, "not_a_deck", f"A {product.name} is not a deck: its cards are in your library."
        )
    chosen = None
    if lists:
        chosen = next((item for item in lists if list_key(lists, item) == list_name), lists[0])
        if list_name is not None and list_key(lists, chosen) != list_name:
            raise ApiError(
                404, "list_not_found", f"A {product.name} holds no deck called {list_name}."
            )
        fmt = chosen.format
    assert fmt is not None
    key = list_key(lists, chosen) if chosen is not None else None
    saved = saved_deck(db, found, key)
    if saved is not None:
        return PackDeckSaved(deck=saved.id, title=saved.title, format=fmt, repeated=True)
    deck = opening_deck(db, request, principal, found, product, key)
    db.commit()
    return PackDeckSaved(deck=deck.id, title=deck.title, format=fmt, repeated=False)


def opening_deck(
    db: Session,
    request: Request,
    principal: Principal,
    opening: PackOpening,
    product: ShopProduct,
    list_name: str | None = None,
) -> Deck:
    """An opened deck's cards as a deck of the account's, named for the product and remembering
    its opening: in the caller's transaction. A starter deck bought at a table (v1.0.0,
    api/starter_tables.py) is made the same way. Since v1.0.6 a deck from the Decks tab takes its
    list's format and each card's place in it (api/pack_decks.py); a list short of its format's
    minimum is saved all the same, and the validator marks it short."""
    user = principal.user
    # Every card the opening shows is the account's (opening_of): one entry per card and edition.
    given = [
        (card.card_id, card.printing_id) for card in opening_of(db, opening, art_of(request)).cards
    ]
    lists = opening_lists(db, opening, product)
    fmt = DECK_KINDS.get(kind_of(product.booster) or "")
    title = product.name
    if fmt is not None or not lists:
        quantities: dict[tuple[UUID, UUID], int] = defaultdict(int)
        for pair in given:
            quantities[pair] += 1
        entries = [
            DeckEntry(card_id=card_id, printing_id=printing_id, quantity=quantity)
            for (card_id, printing_id), quantity in quantities.items()
        ]
        fmt = fmt or "legacy"
    else:
        index = next((i for i, item in enumerate(lists) if list_key(lists, item) == list_name), 0)
        entries = entries_by_list(lists, given)[index]
        fmt = lists[index].format
        if len(lists) > 1:
            title = f"{product.name}: {lists[index].name}"
    deck, _ = create_deck(
        db,
        principal,
        free_title(db, user.id, title),
        fmt,
        entries,
        library_of(db, user, principal.permissions, roster_of(request)),
        source="pack",
    )
    deck.opening_id = opening.id
    deck.opening_list = list_name
    return deck


def granted_editions(db: Session, user: User, printings: set[UUID]) -> set[UUID]:
    """The editions (printings) among these that the account holds copies of for good (v0.5.0:
    a card is new to the library when its edition is)."""
    if not printings:
        return set()
    return set(
        db.scalars(
            select(LibraryGrant.printing_id)
            .where(
                LibraryGrant.user_id == user.id,
                LibraryGrant.printing_id.in_(printings),
                since_reset(user, LibraryGrant.created_at),
            )
            .distinct()
        )
    )


def open_pack(request: Request, db: Session, principal: Principal, pack: Pack) -> PackOpening:
    """Draws the pack, records it, and grants its cards: in the caller's transaction, with the
    account's row locked."""
    product = db.get_one(ShopProduct, pack.product_id)
    if product.collation_id is None:
        raise ApiError(
            409, "pack_unavailable", f"{product.name} cannot be opened until its data is read."
        )
    collation = load(db, product.collation_id)
    rng = secrets.SystemRandom()
    if is_land_pack(product):
        # 1 to 5 of each color's 40 lands are foils, drawn now (v0.6.4).
        collation = land_layout(collation, rng)
    # Since v0.6.2 a pack gives the card it drew, whether the engine can play it or not. A card
    # out of the game (a token or another object no deck holds, a card Scryfall no longer lists,
    # one the staff suspended) gives way to another from its sheet, silently.
    out = set(
        db.scalars(
            select(CardPrinting.id)
            .join(CardConcept, CardConcept.id == CardPrinting.concept_id)
            .where(CardPrinting.id.in_(collation.printings()), not_(in_game()))
        )
    )
    # So does a printing out of reach (v0.5.1): one of a kind, its only copy one account's; or one
    # whose print run is all dealt (api/print_runs.py).
    runs = limited(db, settings_of(request).content_dir, collation.printings())
    used = dealt(db, set(runs))
    withheld = (
        out
        | (one_of_a_kind(db) & collation.printings())
        | {printing for printing, copies in runs.items() if used[printing] >= copies}
    )
    layout, pulled = draw(collation, rng, frozenset(withheld))
    # A limited printing the pack drew is counted again under its row's lock, with the copies of
    # it this pack deals; one the pack would take past its run is drawn again without it.
    while drawn := {card.printing_id for card in pulled} & set(runs) - withheld:
        used = dealt(db, drawn, lock=True)
        over = {
            printing
            for printing in drawn
            if used[printing] + sum(card.printing_id == printing for card in pulled)
            > runs[printing]
        }
        if not over:
            break
        withheld |= over
        layout, pulled = draw(collation, rng, frozenset(withheld))
    printings = {
        printing.id: printing
        for printing in db.scalars(
            select(CardPrinting).where(CardPrinting.id.in_({card.printing_id for card in pulled}))
        )
    }
    concepts = {
        concept.id: concept
        for concept in db.scalars(
            select(CardConcept).where(
                CardConcept.id.in_({printing.concept_id for printing in printings.values()})
            )
        )
    }
    ordered = sorted(
        pulled,
        key=lambda card: reveal_order(printings[card.printing_id].rarity, card.finish),
    )
    user_id = principal.user.id
    owned = granted_editions(db, principal.user, set(printings))
    opening = PackOpening(
        id=uuid4(),
        pack_id=pack.id,
        user_id=user_id,
        product_id=product.id,
        collation_id=product.collation_id,
        layout=layout,
        created_at=utcnow(),
    )
    db.add(opening)
    db.flush()
    # By edition (v0.5.0) and finish (v0.6.0): each pulled printing is granted as it is.
    quantities: dict[tuple[UUID, UUID, str], int] = defaultdict(int)
    for position, card in enumerate(ordered):
        concept = concepts[printings[card.printing_id].concept_id]
        # Since v0.6.0 basic lands are granted like any card (the owner's decision).
        new = card.printing_id not in owned
        quantities[(concept.id, card.printing_id, card.finish)] += 1
        owned.add(card.printing_id)
        db.add(
            PackCard(
                opening_id=opening.id,
                position=position,
                printing_id=card.printing_id,
                concept_id=concept.id,
                finish=card.finish,
                sheet=card.sheet[:64],
                new=new,
            )
        )
    for (concept_id, printing_id, finish), quantity in quantities.items():
        db.add(
            LibraryGrant(
                user_id=user_id,
                concept_id=concept_id,
                printing_id=printing_id,
                finish=finish,
                quantity=quantity,
                source="pack",
                grant_key=f"pack:{opening.id}",
                created_at=opening.created_at,
            )
        )
    db.flush()
    library = library_of(db, principal.user, principal.permissions, roster_of(request))
    refresh_decks(db, user_id, library)
    return opening


@router.post("/shop/packs/{pack_id}/open", response_model=Opening)
def open_one(pack_id: UUID, request: Request, principal: Active, db: Db) -> Opening:
    """Opens one of the account's packs. A pack opens once: asking again returns its cards."""
    lock_account(db, principal.user.id)
    # Read again under the lock, so a reset that got there first leaves its packs behind.
    db.refresh(principal.user)
    pack = db.scalar(
        select(Pack).where(
            Pack.id == pack_id,
            Pack.user_id == principal.user.id,
            since_reset(principal.user, Pack.created_at),
        )
    )
    if pack is None:
        raise not_found()
    opened = db.scalar(select(PackOpening).where(PackOpening.pack_id == pack.id))
    if opened is None:
        opened = open_pack(request, db, principal, pack)
        # Packs opened earn achievements (v0.5.0). Imported here: api.achievements reaches
        # api.social, which imports far.
        from api.achievements import catch_up

        catch_up(db, principal.user, opened.created_at)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            opened = db.scalar(select(PackOpening).where(PackOpening.pack_id == pack.id))
            if opened is None:
                raise
    return opening_of(db, opened, art_of(request))


@router.get("/shop/openings", response_model=list[OpeningSummary])
def openings(
    request: Request,
    principal: Active,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = HISTORY_SHOWN,
    before: datetime | None = None,
) -> list[OpeningSummary]:
    """The account's opened packs, newest first: since its latest reset, if any."""
    query = select(PackOpening).where(
        PackOpening.user_id == principal.user.id,
        since_reset(principal.user, PackOpening.created_at),
    )
    if before is not None:
        query = query.where(PackOpening.created_at < before)
    found = list(db.scalars(query.order_by(PackOpening.created_at.desc()).limit(limit)))
    if not found:
        return []
    products = {
        product.id: product
        for product in db.scalars(
            select(ShopProduct).where(ShopProduct.id.in_({row.product_id for row in found}))
        )
    }
    cards: dict[UUID, list[tuple[str, str, bool]]] = defaultdict(list)
    opened = [row.id for row in found]
    for opening_id, rarity, finish, new in db.execute(
        select(PackCard.opening_id, CardPrinting.rarity, PackCard.finish, PackCard.new)
        .join(CardPrinting, CardPrinting.id == PackCard.printing_id)
        .where(PackCard.opening_id.in_(opened))
    ):
        cards[opening_id].append((rarity, finish, new))
    # The cards drawn before v0.6.2 in place of which another was given count too (opening_of).
    for opening_id, rarity, finish in db.execute(
        select(PackCard.opening_id, CardPrinting.rarity, PackCard.finish)
        .join(CardPrinting, CardPrinting.id == PackCard.replaced_printing_id)
        .join(CardConcept, CardConcept.id == CardPrinting.concept_id)
        .where(PackCard.opening_id.in_(opened), deck_cards())
    ):
        cards[opening_id].append((rarity, finish, False))
    art = art_of(request)
    return [
        OpeningSummary(
            id=row.id,
            product=ref_of(products[row.product_id], art),
            opened_at=row.created_at,
            cards=len(cards[row.id]),
            new_cards=sum(1 for _, _, new in cards[row.id] if new),
            foils=sum(1 for _, finish, _ in cards[row.id] if finish != "nonfoil"),
            best=max(
                (rarity for rarity, _, _ in cards[row.id]),
                key=lambda rarity: RARITY_ORDER.get(rarity, -1),
                default="common",
            ),
        )
        for row in found
    ]


@router.get("/shop/openings/{opening_id}", response_model=Opening)
def opening(opening_id: UUID, request: Request, principal: Active, db: Db) -> Opening:
    found = db.scalar(
        select(PackOpening).where(
            PackOpening.id == opening_id,
            PackOpening.user_id == principal.user.id,
            since_reset(principal.user, PackOpening.created_at),
        )
    )
    if found is None:
        raise not_found()
    return opening_of(db, found, art_of(request))


# SysOp's grants.


@router.post("/admin/users/{user_id}/packs", response_model=PacksGranted, status_code=201)
def give_packs(
    user_id: UUID, body: PackGrant, request: Request, principal: Granter, db: Db
) -> PacksGranted:
    """SysOp, and since v0.8.9 an administrator, gives unopened packs to any account, its own
    included: with a reason, audited. A retry with the same key grants once: the key names the
    grant (its grant_id), looked for under the account's row lock, so a retry sent at once waits
    for the request it repeats."""
    ensured(request)
    user = target(db, user_id, principal)
    refuse_deleted(user)
    product = db.get(ShopProduct, body.product)
    if product is None:
        raise not_found()
    if product.collation_id is None:
        raise ApiError(
            409, "pack_unavailable", f"{product.name} has no booster data yet; it cannot be opened."
        )
    grant = uuid5(PACK_GRANTS, f"{user.id}:{body.key}") if body.key else uuid4()
    if body.key is not None:
        lock_account(db, user.id)
        earlier = list(
            db.scalars(select(Pack).where(Pack.user_id == user.id, Pack.grant_id == grant))
        )
        if earlier:
            if (earlier[0].product_id, len(earlier), earlier[0].reason) != (
                product.id,
                body.count,
                body.reason,
            ):
                raise ApiError(409, "key_reused", "That grant key gave a different grant.")
            db.commit()
            return PacksGranted(
                granted=len(earlier), inventory=inventory_of(db, user, art_of(request))
            )
    refuse_sold_out(db, request, user, product, body.count)
    now = utcnow()
    for _ in range(body.count):
        db.add(
            Pack(
                user_id=user.id,
                product_id=product.id,
                source="grant",
                tokens=0,
                grant_id=grant,
                actor_id=principal.user.id,
                reason=body.reason,
                created_at=now,
            )
        )
    audit(
        db,
        request,
        "shop.packs_granted",
        actor_id=principal.user.id,
        target_user_id=user.id,
        details={
            "product": str(product.id),
            "set": product.set_code,
            "booster": product.booster,
            "count": body.count,
            "reason": body.reason,
            "grant": str(grant),
        },
    )
    db.commit()
    return PacksGranted(granted=body.count, inventory=inventory_of(db, user, art_of(request)))


@router.get("/admin/users/{user_id}/packs", response_model=list[InventoryItem])
def account_packs(
    user_id: UUID, request: Request, principal: Granter, db: Db
) -> list[InventoryItem]:
    return inventory_of(db, target(db, user_id, principal), art_of(request))


# Administration (shop.manage: administrators and SysOp).


def admin_products(
    db: Session,
    products: list[ShopProduct],
    art: ArtIndex,
    folder: str,
    stock: Stock | None = None,
) -> list[AdminProduct]:
    """The products as Administration lists them. `stock` is the whole shop, for a list that is
    not: whether a product's contents open is read from the products it holds."""
    today = utcnow().date()
    stock = stock or Stock(products)
    revisions = {
        row.id: (row.revision, row.mtgjson_version)
        for row in db.execute(
            select(
                BoosterCollation.id, BoosterCollation.revision, BoosterCollation.mtgjson_version
            ).where(
                BoosterCollation.id.in_(
                    {product.collation_id for product in products if product.collation_id}
                )
            )
        )
    }
    gone = supply.sold_out(db, folder, products)
    rate = tokens_per_usd(db)
    pricers = dict(
        db.execute(
            select(User.id, User.handle).where(
                User.id.in_({product.priced_by for product in products if product.priced_by})
            )
        ).all()
    )
    found = []
    for product in sorted(products, key=newest_first, reverse=True):
        revision, version = revisions.get(product.collation_id or uuid4(), (None, None))
        reference = reference_usd(product)
        opens = stock.opens(product)
        found.append(
            AdminProduct(
                **info_of(product, art, gone=gone).model_dump(),
                usd=product.usd,
                usd_method=product.usd_method,
                usd_source=product.usd_source,
                price_usd=product.price_usd,
                calculated_price=rate_price(reference, rate) if reference else None,
                needs_review=not is_land_pack(product)
                and (not priced(product) or product.price_basis == "legacy"),
                priced_at=product.priced_at,
                priced_by=pricers.get(product.priced_by) if product.priced_by else None,
                price_reason=product.price_reason,
                on_sale=product.on_sale,
                sale_reason=product.sale_reason,
                selling=selling(product, today) and opens,
                opens=opens,
                origin=product.origin,  # type: ignore[arg-type]
                data_status=product.data_status,  # type: ignore[arg-type]
                unresolved_count=product.unresolved_count,
                unresolved=[
                    UnresolvedCard.model_validate(item) for item in product.unresolved or []
                ],
                collation_revision=revision,
                mtgjson_version=version,
                checked_at=product.checked_at,
                changed_at=product.changed_at,
            )
        )
    return found


def run_of(run: BoosterSyncRun) -> BoosterRun:
    return BoosterRun(
        id=run.id,
        trigger=run.trigger,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        error_code=run.error_code,
        error_message=run.error_message,
        next_attempt_at=run.next_attempt_at,
        stats=dict(run.stats or {}),
    )


@router.get("/admin/shop", response_model=ShopAdminView)
def shop_admin(request: Request, principal: ShopManager, db: Db) -> ShopAdminView:
    """Every product with its price, sale and booster data, and the job's state."""
    products = products_of(request, db)
    last = db.scalar(select(BoosterSyncRun).order_by(BoosterSyncRun.started_at.desc()).limit(1))
    upcoming = db.scalar(
        select(func.min(ScheduledJob.due_at)).where(
            ScheduledJob.kind == boosters.KIND, ScheduledJob.status == "pending"
        )
    )
    listing = price_list(settings_of(request).content_dir)
    return ShopAdminView(
        enabled=bool(settings_of(request).catalog_dir),
        products=admin_products(db, products, art_of(request), settings_of(request).content_dir),
        last_run=run_of(last) if last else None,
        next_run_at=upcoming,
        prices_as_of=listing.as_of if listing else None,
    )


@router.get("/admin/shop/runs", response_model=list[BoosterRun])
def shop_runs(
    principal: ShopManager, db: Db, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[BoosterRun]:
    runs = db.scalars(
        select(BoosterSyncRun).order_by(BoosterSyncRun.started_at.desc()).limit(limit)
    )
    return [run_of(run) for run in runs]


@router.post("/admin/shop/sync", response_model=SyncQueued, status_code=202)
def request_booster_sync(request: Request, principal: ShopManager, db: Db) -> SyncQueued:
    """Queues a booster data run now; the worker starts it within seconds."""
    if not settings_of(request).catalog_dir:
        raise ApiError(409, "boosters_off", "The booster data job is turned off (CD_CATALOG_DIR).")
    now = utcnow()
    job = boosters.request_now(db, principal.user.id, now)
    if job is None:
        raise ApiError(409, "sync_busy", "A booster data run is already queued or running.")
    db.flush()
    audit(
        db, request, "shop.sync_requested", actor_id=principal.user.id, details={"job": str(job.id)}
    )
    db.commit()
    return SyncQueued(job_id=job.id, due_at=now)


def managed(db: Session, product_id: UUID) -> ShopProduct:
    product = db.scalar(select(ShopProduct).where(ShopProduct.id == product_id).with_for_update())
    if product is None:
        raise not_found()
    return product


def changed(product: ShopProduct, actor: User) -> None:
    product.changed_by = actor.id
    product.changed_at = utcnow()
    product.updated_at = utcnow()


@router.put(
    "/admin/shop/products/{product_id}/price",
    response_model=AdminProduct,
    responses={422: {"model": Error}},
)
def change_price(
    product_id: UUID, body: PriceChange, request: Request, principal: ShopManager, db: Db
) -> AdminProduct:
    """Sets a product's static price (v1.0.0): the tokens given, or, with none, its US dollar
    value at the site's rate. The value is the one given here (an administrator's, such as the
    maker's suggested price), else the product's market value, else the value its price was last
    worked out from; with none of them there is nothing to work out (`422 no_reference`).
    Audited, and added to the price record."""
    product = managed(db, product_id)
    before, _ = price_of(product)
    rate = tokens_per_usd(db)
    if body.tokens is not None:
        tokens, basis, usd, used = body.tokens, "manual", body.reference_usd, None
    else:
        usd = body.reference_usd or reference_usd(product)
        if usd is None:
            raise ApiError(
                422,
                "no_reference",
                f"{product.name} has no market value: give a US dollar value, or a price.",
            )
        tokens, basis, used = rate_price(usd, rate), "rate", rate
    now = utcnow()
    set_price(
        db,
        product,
        tokens,
        basis=basis,  # type: ignore[arg-type]
        usd=usd,
        rate=used,
        reason=body.reason,
        actor=principal.user.id,
        now=now,
    )
    product.price_reason = body.reason
    changed(product, principal.user)
    audit(
        db,
        request,
        "shop.price_changed",
        actor_id=principal.user.id,
        details={
            "product": str(product.id),
            "set": product.set_code,
            "booster": product.booster,
            "from": before,
            "to": tokens,
            "basis": basis,
            "reference_usd": usd,
            "tokens_per_usd": used,
            "reason": body.reason,
        },
    )
    db.commit()
    return admin_products(
        db,
        [product],
        art_of(request),
        settings_of(request).content_dir,
        Stock(products_of(request, db)),
    )[0]


@router.get("/admin/shop/products/{product_id}/prices", response_model=list[PriceRecord])
def price_record(
    product_id: UUID,
    principal: ShopManager,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[PriceRecord]:
    """A product's price record, newest first: every change of its static price, with the US
    dollar value and the rate behind it, when, by whom and why."""
    if db.get(ShopProduct, product_id) is None:
        raise not_found()
    rows = db.execute(
        select(ShopPriceChange, User.handle)
        .outerjoin(User, User.id == ShopPriceChange.changed_by)
        .where(ShopPriceChange.product_id == product_id)
        .order_by(ShopPriceChange.changed_at.desc(), ShopPriceChange.id)
        .limit(limit)
    ).all()
    return [
        PriceRecord(
            changed_at=row.changed_at,
            changed_by=handle,
            old_price=row.old_price,
            new_price=row.new_price,
            reference_usd=row.price_usd,
            tokens_per_usd=row.tokens_per_usd,
            basis=row.basis,  # type: ignore[arg-type]
            reason=row.reason,
        )
        for row, handle in rows
    ]


def pricing_of(db: Session) -> PricingSettings:
    setting = db.get(SiteSetting, RATE_SETTING)
    who = db.get(User, setting.updated_by) if setting and setting.updated_by else None
    return PricingSettings(
        tokens_per_usd=tokens_per_usd(db),
        default=TOKENS_PER_USD,
        updated_at=setting.updated_at if setting else None,
        updated_by=who.handle if who else None,
    )


@router.get("/admin/shop/pricing", response_model=PricingSettings)
def read_pricing(principal: ShopManager, db: Db) -> PricingSettings:
    """The site's rate: tokens for a US dollar of a product's value."""
    return pricing_of(db)


@router.put("/admin/shop/pricing", response_model=PricingSettings)
def change_pricing(
    body: PricingChange, request: Request, principal: ShopManager, db: Db
) -> PricingSettings:
    """Sets the site's rate; audited. It changes no price: a price is static, and is worked out
    at the new rate only when an administrator asks (one product, or all of them after a
    preview)."""
    before = tokens_per_usd(db)
    if body.tokens_per_usd != before:
        setting = db.get(SiteSetting, RATE_SETTING) or SiteSetting(key=RATE_SETTING)
        setting.value = body.tokens_per_usd
        setting.updated_by = principal.user.id
        setting.updated_at = utcnow()
        db.add(setting)
        audit(
            db,
            request,
            "shop.rate_changed",
            actor_id=principal.user.id,
            details={"from": before, "to": body.tokens_per_usd, "reason": body.reason},
        )
        db.commit()
    return pricing_of(db)


def recalculation(db: Session, *, lock: bool = False) -> tuple[PricingPreview, list[ShopProduct]]:
    """Every product's price worked out again at the site's rate, from its market value or else
    its reference value: the changes that would make, and the products they are of. A land pack
    keeps its own price, and a product with no US dollar value is left as it is."""
    rate = tokens_per_usd(db)
    query = select(ShopProduct).order_by(ShopProduct.set_code, ShopProduct.booster)
    products = list(db.scalars(query.with_for_update() if lock else query))
    lines: list[PriceLine] = []
    moved: list[ShopProduct] = []
    unchanged = no_reference = 0
    for product in products:
        if is_land_pack(product):
            continue
        usd = reference_usd(product)
        if usd is None:
            no_reference += 1
            continue
        calculated = rate_price(usd, rate)
        if calculated == product.price and product.price_basis == "rate":
            unchanged += 1
            continue
        moved.append(product)
        lines.append(
            PriceLine(
                product=product.id,
                set_code=product.set_code,
                name=product.name,
                reference_usd=usd,
                price=product.price or 0,
                calculated=calculated,
            )
        )
    digest = hashlib.sha256(
        json.dumps(
            [rate, [[str(line.product), line.price, line.calculated] for line in lines]]
        ).encode()
    ).hexdigest()
    preview = PricingPreview(
        tokens_per_usd=rate,
        digest=digest,
        changes=lines,
        unchanged=unchanged,
        no_reference=no_reference,
    )
    return preview, moved


@router.get("/admin/shop/pricing/preview", response_model=PricingPreview)
def preview_recalculation(principal: ShopManager, db: Db) -> PricingPreview:
    """What recalculating every product at the site's rate would change. It changes nothing."""
    return recalculation(db)[0]


@router.post(
    "/admin/shop/pricing/recalculate",
    response_model=Recalculated,
    responses={409: {"model": Error}},
)
def recalculate_prices(
    body: Recalculation, request: Request, principal: ShopManager, db: Db
) -> Recalculated:
    """Applies a previewed recalculation, in one transaction: exactly the changes the preview
    named, or none (`409 preview_stale` when a price, a market value or the rate changed since,
    so the administrator looks again). Confirmed by the administrator, audited, and each change
    added to the price record."""
    preview, moved = recalculation(db, lock=True)
    if preview.digest != body.digest:
        raise ApiError(
            409,
            "preview_stale",
            "The prices or the rate changed since that preview: look at it again.",
        )
    now = utcnow()
    for product, line in zip(moved, preview.changes, strict=True):
        set_price(
            db,
            product,
            line.calculated,
            basis="rate",
            usd=line.reference_usd,
            rate=preview.tokens_per_usd,
            reason=body.reason,
            actor=principal.user.id,
            now=now,
        )
        product.price_reason = body.reason
    audit(
        db,
        request,
        "shop.prices_recalculated",
        actor_id=principal.user.id,
        details={
            "changed": len(moved),
            "tokens_per_usd": preview.tokens_per_usd,
            "digest": preview.digest,
            "reason": body.reason,
        },
    )
    db.commit()
    return Recalculated(changed=len(moved), tokens_per_usd=preview.tokens_per_usd)


@router.put("/admin/shop/products/{product_id}/sale", response_model=AdminProduct)
def change_sale(
    product_id: UUID, body: SaleChange, request: Request, principal: ShopManager, db: Db
) -> AdminProduct:
    """Takes a product off sale, or puts it back; audited. Packs already held still open."""
    product = managed(db, product_id)
    before = product.on_sale
    product.on_sale = body.on_sale
    product.sale_reason = body.reason
    changed(product, principal.user)
    audit(
        db,
        request,
        "shop.sale_changed",
        actor_id=principal.user.id,
        details={
            "product": str(product.id),
            "set": product.set_code,
            "booster": product.booster,
            "from": before,
            "to": body.on_sale,
            "reason": body.reason,
        },
    )
    db.commit()
    return admin_products(
        db,
        [product],
        art_of(request),
        settings_of(request).content_dir,
        Stock(products_of(request, db)),
    )[0]
