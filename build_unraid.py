"""Create an Unraid bundle without library records or unrelated workspace files."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import json

ROOT = Path(__file__).resolve().parent
APP_FILES = (
    "app.py",
    "sources.py",
    "test_app.py",
    "catalogue.json",
    "artwork.json",
    "requirements.txt",
    "web/index.html",
    "web/app.js",
    "web/style.css",
    "web/mark.svg",
    "web/icons.svg",
    "web/geist.woff2",
    "web/Geist-LICENSE.txt",
    "web/Lucide-LICENSE.txt",
)


def build():
    vendor = ROOT / "vendor"
    if not (vendor / "bs4" / "__init__.py").is_file():
        raise SystemExit("Install the dependencies into vendor first. See README.md.")
    target = ROOT / "ShelfCheck-Unraid.zip"
    temp = target.with_suffix(".tmp.zip")
    with ZipFile(temp, "w", compression=ZIP_DEFLATED) as archive:
        for name in ("compose.yaml", "README.md"):
            archive.write(ROOT / name, name)
        for name in APP_FILES:
            archive.write(ROOT / name, "app/" + name)
        for path in sorted(vendor.rglob("*")):
            if (
                path.is_file()
                and "__pycache__" not in path.parts
                and not path.name.startswith(".")
            ):
                archive.write(path, "app/" + path.relative_to(ROOT).as_posix())
        for name in json.loads((ROOT / "artwork.json").read_text()):
            image = ROOT / "web" / "images" / name
            if image.is_file() and image.name == name:
                archive.write(image, "app/web/images/" + name)
    temp.replace(target)
    print(target)


if __name__ == "__main__":
    build()
