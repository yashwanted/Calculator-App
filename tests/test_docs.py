"""Tests that the README and release notes stay in step with the code."""

import os
import re
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from calculator import __version__, units  # noqa: E402
from calculator.keys import KEYBOARD_SHORTCUTS  # noqa: E402

README = (ROOT / "README.md").read_text(encoding="utf-8")
RELEASE_NOTES = (ROOT / "packaging" / "release_notes.md").read_text(encoding="utf-8")


def readme_shortcuts():
    section = README.split("## Keyboard shortcuts", 1)[1].split("\n\n", 2)[1]
    rows = [line for line in section.splitlines() if line.startswith("|")][2:]
    table = []
    for row in rows:
        action, keys = (cell.strip() for cell in row.strip("|").split("|"))
        table.append((action, keys.replace("`", "")))
    return table


def test_readme_shortcut_table_matches_the_help_window():
    assert readme_shortcuts() == list(KEYBOARD_SHORTCUTS)


def test_readme_lists_every_module():
    for module in sorted((ROOT / "calculator").glob("*.py")):
        if module.name != "__init__.py":
            assert f"calculator/{module.name}" in README, module.name


def test_readme_images_exist():
    images = re.findall(r'src="(docs/[^"]+)"', README)
    assert len(images) == 5
    for image in images:
        assert (ROOT / image).is_file(), image


def test_release_notes_are_for_this_version():
    major_minor = ".".join(__version__.split(".")[:2])
    assert f"## What's new in {major_minor}" in RELEASE_NOTES
    assert RELEASE_NOTES.index("## What's new") < RELEASE_NOTES.index("## Download")


def test_documented_counts_are_true():
    assert len(units.CATEGORIES) == 13
    assert "13 kinds of unit" in README and "13 kinds of unit" in RELEASE_NOTES
    assert "3248!" in README
    from calculator import mathfuncs
    from calculator.history import MAX_ENTRIES

    assert mathfuncs.MAX_FACTORIAL == 3248 and MAX_ENTRIES == 500
