"""Vendored browser libraries match the versions pinned in vendor/package.json.

The minified files under web/static/js/vendor are served as-is, so Dependabot
cannot see them. vendor/package.json and its lockfile are the record that the
dependency graph scans for advisories; these tests keep the served files and
that record in step (run scripts/sync-vendor.sh after bumping a version).
"""

import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
VENDOR_DIR = ROOT / "web" / "static" / "js" / "vendor"
MANIFEST = ROOT / "vendor" / "package.json"
LOCKFILE = ROOT / "vendor" / "package-lock.json"

# How each served file states its own version: (file, package, pattern).
EMBEDDED_VERSIONS = [
    ("htmx.min.js", "htmx.org", r'version:"([0-9]+\.[0-9]+\.[0-9]+)"'),
    ("alpine.min.js", "alpinejs", r'version:"([0-9]+\.[0-9]+\.[0-9]+)"'),
    ("marked.min.js", "marked", r"marked v([0-9]+\.[0-9]+\.[0-9]+) "),
    ("purify.min.js", "dompurify", r"@license DOMPurify ([0-9]+\.[0-9]+\.[0-9]+) "),
    ("dicebear.min.js", "@dicebear/core", r"@dicebear/core@([0-9]+\.[0-9]+\.[0-9]+)"),
    (
        "dicebear.min.js",
        "@dicebear/notionists",
        r"@dicebear/notionists@([0-9]+\.[0-9]+\.[0-9]+)",
    ),
]


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _pinned(package: str) -> str:
    return _manifest()["dependencies"][package]


@pytest.mark.parametrize(("file", "package", "pattern"), EMBEDDED_VERSIONS)
def test_served_file_is_the_pinned_version(
    file: str, package: str, pattern: str
) -> None:
    text = (VENDOR_DIR / file).read_text(encoding="utf-8")
    match = re.search(pattern, text)
    assert match, f"{file} から版を読み取れません"
    assert match.group(1) == _pinned(package)


def test_every_served_file_is_recorded() -> None:
    served = {p.name for p in VENDOR_DIR.glob("*.js")}
    recorded = {file for file, _, _ in EMBEDDED_VERSIONS}
    assert served == recorded


def test_versions_are_exact() -> None:
    for package, version in _manifest()["dependencies"].items():
        assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), package


def test_lockfile_resolves_the_pinned_versions() -> None:
    packages = json.loads(LOCKFILE.read_text(encoding="utf-8"))["packages"]
    for package, version in _manifest()["dependencies"].items():
        assert packages[f"node_modules/{package}"]["version"] == version, package


def test_sync_script_covers_every_copied_file() -> None:
    copied = _manifest()["vendorFiles"]
    # dicebear is a custom bundle rebuilt by hand (see dicebear.README.md)
    expected = {file for file, _, _ in EMBEDDED_VERSIONS} - {"dicebear.min.js"}
    assert set(copied) == expected
