"""The content files the API, the worker and the migrations read at run time (v1.0.3).

    python scripts/content_files.py      # one file name a line

The API image copies content/ file by file (api/Dockerfile), and v1.0.2 left the sealed catalogue
out of that list: the live shop sold only the price list's packs, while every test, run from the
source tree, found the file where it was. Any name of a file in content/ that the sources of api/
or catalog/ spell out is one the image must hold. tests/test_image_content.py checks the
Dockerfile's list against these names, and CI checks the built image itself.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# A quoted file name, as the loaders spell their files ("sealed-products.json").
NAMED = re.compile(r"""["']([A-Za-z0-9_.-]+\.json)["']""")


def read_at_runtime(root: Path = ROOT) -> list[str]:
    """The files of content/ that the API's, the worker's or the migrations' sources name."""
    content = root / "content"
    named: set[str] = set()
    for package in ("api", "catalog"):
        for source in sorted((root / package).rglob("*.py")):
            named.update(NAMED.findall(source.read_text(encoding="utf-8")))
    return sorted(name for name in named if (content / name).is_file())


if __name__ == "__main__":
    names = read_at_runtime()
    if not names:
        sys.exit("No content file is named in api/ or catalog/: the scan is broken.")
    print("\n".join(names))
