"""The decks a sealed deck product holds (v1.0.6, the owner's request): every deck on Leng's Decks
tab may be kept together as a deck once it is opened, not only the price list's Starter Decks and
Tournament Packs (api/shop.py, DECK_KINDS).

The booster data job keeps each list a fixed product gives, with each card's zone, beside its
collation (catalog/boosters.py, `booster_collations.decks`)::

    [{"name": "Klingon Fury", "type": "Commander Deck", "cards": [[printing, count, zone], ...]}]

zone being "commander", "main" or "side", as MTGJSON's deck lists name them. The planes, schemes,
tokens and display commanders MTGJSON lists beside a deck are no part of it, and never kept.

- **Format.** A list with a command zone is a Commander deck, unless it is a Brawl deck; every
  other list is a Legacy deck. A Brawl deck's commander joins its main deck: sixty cards.
- **Locations.** Commander: the command zone, the main deck, and anything listed beside it (a
  sideboard) in the maybeboard, since Commander has no sideboard. Legacy: the command zone and
  the main deck in the main deck, the sideboard in the sideboard.
- **Size.** The cards that count towards the format's minimum: the main deck and the commander.
  A list short of it (a 40-card theme deck, a 30-card sample deck) is still saved, as a deck the
  validator marks short; it cannot start a game until it is finished (the owner's decision).
- **Several lists in one product** (a Clash Pack, a two-player starter set): each is saved as a
  deck of its own (the owner's decision). The opening's cards are given to the lists in the
  product's order; a card no list names (a bonus card) goes to the first list's maybeboard.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from api.validation import DeckEntry, Location

DeckFormat = Literal["legacy", "commander"]
Zone = Literal["commander", "main", "side"]
ZONES: frozenset[str] = frozenset({"commander", "main", "side"})
MINIMUM: dict[DeckFormat, int] = {"legacy": 60, "commander": 100}
# Where a zone's cards go, in each format.
LOCATIONS: dict[DeckFormat, dict[str, Location]] = {
    "commander": {"commander": "commander", "main": "main", "side": "maybeboard"},
    "legacy": {"commander": "main", "main": "main", "side": "sideboard"},
}
# A list name kept with a deck is at most this long (decks.opening_list).
LIST_NAME = 128


@dataclass(frozen=True)
class ListedCard:
    printing: UUID
    count: int
    zone: Zone


@dataclass(frozen=True)
class PackList:
    """One deck list a product gives."""

    name: str
    type: str
    cards: tuple[ListedCard, ...]

    @property
    def format(self) -> DeckFormat:
        commanded = any(card.zone == "commander" for card in self.cards)
        return "commander" if commanded and "brawl" not in self.type.lower() else "legacy"

    @property
    def size(self) -> int:
        """The cards that count towards the format's minimum: the main deck and the commander."""
        return sum(card.count for card in self.cards if card.zone != "side")

    @property
    def minimum(self) -> int:
        return MINIMUM[self.format]

    @property
    def short(self) -> bool:
        return self.size < self.minimum


def lists_of(value: object) -> list[PackList]:
    """The lists kept with a collation, read defensively: an entry that is not what the job
    writes is left out, and a list left with no card is no list."""
    if not isinstance(value, list):
        return []
    found: list[PackList] = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        cards: list[ListedCard] = []
        for row in item.get("cards") or []:
            if not isinstance(row, list | tuple) or len(row) != 3:
                continue
            printing, count, zone = row
            if not isinstance(count, int) or count < 1 or zone not in ZONES:
                continue
            try:
                cards.append(ListedCard(UUID(str(printing)), count, zone))
            except ValueError:
                continue
        if cards:
            found.append(PackList(item["name"], str(item.get("type") or ""), tuple(cards)))
    return found


def to_json(lists: list[PackList]) -> list[dict[str, object]]:
    return [
        {
            "name": item.name,
            "type": item.type,
            "cards": [[str(card.printing), card.count, card.zone] for card in item.cards],
        }
        for item in lists
    ]


def summary(lists: list[PackList]) -> list[dict[str, object]]:
    """What the shop shows of each list before a purchase (shop_products.deck_lists)."""
    return [
        {"name": item.name, "format": item.format, "cards": item.size, "minimum": item.minimum}
        for item in lists
    ]


def entries_by_list(lists: list[PackList], given: list[tuple[UUID, UUID]]) -> list[list[DeckEntry]]:
    """Each list's deck entries from the cards an opening gave, as (card, printing) pairs: a
    deck holds only cards the opening gave. The lists take their cards in order; whatever no list
    names goes to the first list's maybeboard."""
    left: Counter[tuple[UUID, UUID]] = Counter(given)
    cards_of: dict[UUID, list[UUID]] = defaultdict(list)
    for card_id, printing_id in left:
        cards_of[printing_id].append(card_id)
    tallies: list[dict[tuple[UUID, UUID, Location], int]] = []
    for item in lists:
        quantities: dict[tuple[UUID, UUID, Location], int] = defaultdict(int)
        where = LOCATIONS[item.format]
        for card in item.cards:
            wanted = card.count
            for card_id in cards_of.get(card.printing, []):
                taken = min(wanted, left[(card_id, card.printing)])
                if taken <= 0:
                    continue
                left[(card_id, card.printing)] -= taken
                quantities[(card_id, card.printing, where[card.zone])] += taken
                wanted -= taken
                if not wanted:
                    break
        tallies.append(quantities)
    if tallies:
        for (card_id, printing), count in left.items():
            if count > 0:
                tallies[0][(card_id, printing, "maybeboard")] += count
    return [
        [
            DeckEntry(card_id=card_id, printing_id=printing, quantity=count, location=place)
            for (card_id, printing, place), count in quantities.items()
        ]
        for quantities in tallies
    ]
