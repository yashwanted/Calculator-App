"""Checking GitHub for a newer release. No UI here: see ``ui`` for the notice."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

from . import net

LATEST_RELEASE_API = (
    "https://api.github.com/repos/yashwanted/Calculator-App/releases/latest"
)
RELEASES_PAGE = "https://github.com/yashwanted/Calculator-App/releases/latest"
CHECK_INTERVAL_SECONDS = 24 * 60 * 60  # Checked at most once a day.

# A suffix, as in v1.2.0-hotfix, is allowed and ignored, except one marking a
# test version, such as v1.2.0-beta: those are never offered.
_VERSION_RE = re.compile(
    r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+](?!(?:alpha|beta|rc|pre|dev))[0-9A-Za-z.-]+)?$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Release:
    version: str  # Without the "v": "1.2.0".
    url: str  # Its page on GitHub.


def parse_version(text: object) -> Optional[tuple[int, int, int]]:
    """``"v1.2"`` as ``(1, 2, 0)``; None for anything that isn't a version."""
    match = _VERSION_RE.match(str(text).strip())
    if match is None:
        return None
    return tuple(int(part or 0) for part in match.groups())  # type: ignore[return-value]


def is_newer(candidate: str, current: str) -> bool:
    """True if ``candidate`` is a later version than ``current``."""
    theirs, ours = parse_version(candidate), parse_version(current)
    return theirs is not None and ours is not None and theirs > ours


def parse_release(data: object) -> Optional[Release]:
    """The release described by GitHub's reply, or None if it isn't usable."""
    if not isinstance(data, dict):
        return None
    if data.get("draft") is True or data.get("prerelease") is True:
        return None
    version = parse_version(data.get("tag_name"))
    if version is None:
        return None
    url = data.get("html_url")
    if not isinstance(url, str) or not url.startswith("https://github.com/"):
        url = RELEASES_PAGE  # Never open an address we don't recognise.
    return Release(".".join(str(part) for part in version), url)


def latest_release(fetch: Callable[[str], object] = net.fetch_json) -> Optional[Release]:
    """The latest published release. Raises ``net.NetworkError`` if offline."""
    return parse_release(fetch(LATEST_RELEASE_API))
