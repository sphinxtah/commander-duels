"""The owner's own price estimates for products the catalogue cannot value (v1.0.5).

    python -I scripts/price_estimates.py --add list.txt      # a batch of "Name (SET) = tokens"
    python -I scripts/price_estimates.py --check             # the committed file against itself

content/sealed-products.json values a product from a TCGplayer market price, from what is inside
it, or from its cards. A product with none of them has no price and is not sold. The owner works
those out himself, a batch at a time ("little by little I'm figuring out the prices", 2026-12-03),
and hands over a list of them as Administration names them: the product's name, its set code in
brackets, and its price in tokens at the estimate's rate (150 tokens a US dollar).

This script turns such a list into rows of content/price-estimates.json. Each row keeps the
tokens as they were given, and beside them the US dollar value they stand for, where a whole
number of cents gives exactly those tokens at the rate. The shop prices a product from its row
once, while it has no price (api/products.py, apply_estimates); it never changes a price that is
there, and it puts nothing on sale: a product is sold only while staff keep it on sale, it has
been released, and its booster data is ready, as before.

A name the catalogue does not have is kept with no uuid and matched by set and name: the live
shop still holds products the catalogue has since left out (a Minimal Packaging twin, v1.0.4).
"""

import argparse
import json
import re
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ESTIMATES = ROOT / "content" / "price-estimates.json"
CATALOGUE = ROOT / "content" / "sealed-products.json"
RATE = 150
REASON = "Catalog-based pricing estimate"
# "Tarkir: Dragonstorm Prerelease Booster Temur (TDM) = 1002", as Administration's Card shop
# names a product; thousands separators are allowed in the tokens.
LINE = re.compile(r"^(?P<name>.+) \((?P<set>[A-Za-z0-9]{2,8})\) = (?P<tokens>[0-9][0-9,]*)$")
JOINED = re.compile(r"\) = [0-9]")
NOTE = (
    "The owner's own estimates for sealed products with no market value, no priced contents "
    "and no priced cards. tokens is the price as he gave it, at tokens_per_usd; usd is the US "
    "dollar value it stands for (null where no whole number of cents gives those tokens). The "
    "shop prices a product from its row once, while it has no price, and records reason in the "
    "price record. It changes no other product and puts nothing on sale. Not trading advice."
)


def tokens_at(cents: int, rate: int) -> int:
    """Tokens for a value in cents at a rate, as api/products.py rate_price works it out."""
    return int((Decimal(cents) / 100 * rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def usd_of(tokens: int, rate: int) -> float | None:
    """The US dollar value, in whole cents, that gives exactly these tokens at the rate; None
    where there is none (at 150 a dollar a cent is a token and a half, so one count in three)."""
    near = round(tokens * 100 / rate)
    for cents in (near, near - 1, near + 1):
        if cents > 0 and tokens_at(cents, rate) == tokens:
            return cents / 100
    return None


def parsed(text: str) -> list[tuple[str, str, int]]:
    """The products of a list: name, set code and tokens. A line that is not one stops it."""
    found = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = LINE.match(line)
        if match is None:
            sys.exit(f"Line {number} is not 'Name (SET) = tokens': {line}")
        tokens = int(match["tokens"].replace(",", ""))
        if tokens < 1:
            sys.exit(f"Line {number} prices a product at nothing: {line}")
        # Two products run together on one line (a list pasted without its line breaks) would
        # otherwise read as one long name.
        if JOINED.search(match["name"]):
            sys.exit(f"Line {number} holds more than one product: {line}")
        found.append((match["name"].strip(), match["set"].upper(), tokens))
    return found


def catalogue_uuids(path: Path = CATALOGUE) -> dict[tuple[str, str], str | None]:
    """Each catalogue product's uuid by its set and name; None for a booster recipe with no
    sealed product of its own, and for a name two products share."""
    found: dict[tuple[str, str], str | None] = {}
    for item in json.loads(path.read_bytes())["products"]:
        key = (str(item["set"]), str(item["name"]))
        found[key] = None if key in found else item.get("uuid")
    return found


def row_of(
    name: str, set_code: str, tokens: int, rate: int, uuids: dict[tuple[str, str], str | None]
) -> dict[str, Any]:
    row: dict[str, Any] = {"set": set_code, "name": name}
    uuid = uuids.get((set_code, name))
    if uuid:
        row["uuid"] = uuid
    row["usd"] = usd_of(tokens, rate)
    row["tokens"] = tokens
    return row


def added(
    content: dict[str, Any], batch: list[tuple[str, str, int]], today: date
) -> tuple[dict[str, Any], list[str]]:
    """The file with a batch added: a product already there keeps its row unless its tokens
    differ, and then takes the new ones. The second answer says what was not found in the
    catalogue, for the person to look at."""
    rate = int(content.get("tokens_per_usd") or RATE)
    uuids = catalogue_uuids()
    rows = {(row["set"], row["name"]): row for row in content.get("products", [])}
    unknown = []
    for name, set_code, tokens in batch:
        if (set_code, name) not in uuids:
            unknown.append(f"{name} ({set_code})")
        rows[set_code, name] = row_of(name, set_code, tokens, rate, uuids)
    return (
        {
            "as_of": today.isoformat(),
            "currency": "USD",
            "tokens_per_usd": rate,
            "reason": content.get("reason") or REASON,
            "note": NOTE,
            "products": list(rows.values()),
        },
        unknown,
    )


def problems(content: dict[str, Any]) -> list[str]:
    """What is wrong with the file as it stands; nothing for a good one."""
    rate = content.get("tokens_per_usd")
    if not isinstance(rate, int) or rate < 1:
        return ["tokens_per_usd is not a positive whole number"]
    if not str(content.get("reason") or "").strip():
        return ["reason is empty"]
    found = []
    seen: set[tuple[str, str]] = set()
    for row in content.get("products", []):
        label = f"{row.get('name')} ({row.get('set')})"
        key = (str(row.get("set")), str(row.get("name")))
        if key in seen:
            found.append(f"{label} is listed twice")
        seen.add(key)
        tokens = row.get("tokens")
        if not isinstance(tokens, int) or isinstance(tokens, bool) or tokens < 1:
            found.append(f"{label} has no tokens")
            continue
        usd = row.get("usd")
        if usd is not None and tokens_at(round(float(usd) * 100), rate) != tokens:
            found.append(f"{label}: {usd} US dollars at {rate} is not {tokens} tokens")
    return found


def written(content: dict[str, Any]) -> str:
    return json.dumps(content, indent=1, ensure_ascii=False) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--add", type=Path, help="a list of 'Name (SET) = tokens' lines to add")
    parser.add_argument("--check", action="store_true", help="check the committed file")
    parser.add_argument("--file", type=Path, default=ESTIMATES)
    args = parser.parse_args()
    content: dict[str, Any] = (
        json.loads(args.file.read_bytes()) if args.file.is_file() else {"products": []}
    )
    if args.add:
        batch = parsed(args.add.read_text(encoding="utf-8"))
        content, unknown = added(content, batch, date.today())
        wrong = problems(content)
        if wrong:
            sys.exit("\n".join(wrong))
        args.file.write_text(written(content), encoding="utf-8")
        whole = sum(1 for row in content["products"] if row["usd"] is not None)
        print(f"{len(batch)} in the list; {len(content['products'])} estimates in the file")
        print(f"{whole} stand for a whole number of cents at {content['tokens_per_usd']}")
        for name in unknown:
            print(f"Not in the sealed catalogue (matched by set and name in the shop): {name}")
        return
    wrong = problems(content)
    if wrong:
        sys.exit("\n".join(wrong))
    print(f"{len(content.get('products', []))} estimates; nothing wrong")


if __name__ == "__main__":
    main()
