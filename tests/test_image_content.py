"""The API image holds every content file the API, the worker and the migrations read (v1.0.3).

v1.0.2's image left content/sealed-products.json out of api/Dockerfile's list, so the live shop
sold only the price list's 398 packs and the booster data job found nothing else to resolve,
while every test, run from the source tree, passed. These tests read the Dockerfile as the image
is built from it; CI also looks inside the built image (.github/workflows/ci.yml)."""

import importlib.util
import shutil
from pathlib import Path

from api.products import price_list, sealed_list

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "api" / "Dockerfile"


def content_files():
    spec = importlib.util.spec_from_file_location(
        "content_files", ROOT / "scripts" / "content_files.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def copied_content(dockerfile: Path = DOCKERFILE) -> set[str] | None:
    """The files of content/ the Dockerfile copies into the image; None for the whole folder."""
    copied: set[str] = set()
    for line in dockerfile.read_text().splitlines():
        words = line.split()
        if not words or words[0] != "COPY":
            continue
        for source in (word for word in words[1:-1] if not word.startswith("--")):
            if source.rstrip("/") == "content":
                return None
            if source.startswith("content/"):
                copied.add(source.removeprefix("content/"))
    return copied


def test_every_content_file_the_code_reads_is_in_the_image() -> None:
    read = content_files().read_at_runtime(ROOT)
    # The scan finds the loaders' own files: if it finds none of these, it is the scan that broke.
    assert {"pack-prices.json", "sealed-products.json", "planeswalkers.json"} <= set(read)
    copied = copied_content()
    if copied is None:
        return
    assert sorted(set(read) - copied) == [], "api/Dockerfile must COPY these content files"
    # And nothing it names is missing from the repository, or the build itself fails.
    assert [name for name in sorted(copied) if not (ROOT / "content" / name).is_file()] == []


def test_the_image_content_gives_the_shop_its_whole_catalogue(tmp_path: Path) -> None:
    """What the shop reads from a folder holding exactly what the image holds: the price list,
    and the sealed catalogue with every product the repository's has."""
    copied = copied_content()
    names = (
        copied
        if copied is not None
        else {path.name for path in (ROOT / "content").iterdir() if path.is_file()}
    )
    for name in names:
        shutil.copy(ROOT / "content" / name, tmp_path / name)
    whole = sealed_list(str(ROOT / "content"))
    image = sealed_list(str(tmp_path))
    assert whole is not None and len(whole.rows) > 4000
    assert image is not None, "the image has no sealed catalogue: the shop sells only packs"
    assert len(image.rows) == len(whole.rows)
    assert price_list(str(tmp_path)) is not None
