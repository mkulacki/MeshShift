"""Update check against the GitHub releases of the public repo.

A release is tagged ``v<version>`` and carries ``MeshShift-<version>-setup.exe``
plus ``MeshShift-<version>-setup.exe.sha256`` (written by ``packaging/build.py
--installer``). The check is one unauthenticated API call; the download is
verified against the checksum before the installer may run.
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .. import __version__

REPO = "mkulacki/MeshShift"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
DOWNLOAD_PREFIX = f"{RELEASES_PAGE}/download/"
USER_AGENT = f"MeshShift/{__version__}"
CHUNK = 256 * 1024


class UpdateError(Exception):
    pass


class DownloadCancelled(Exception):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    page: str  # the release's web page
    notes: str
    installer_url: str | None  # None: the release has no installer (e.g. a zip only)
    installer_name: str | None
    checksum_url: str | None


def parse_version(text: str) -> tuple[int, ...]:
    """``"v0.4.0"`` → ``(0, 4, 0)``; a pre-release suffix (``0.4.0rc1``) is dropped."""
    match = re.match(r"v?(\d+(?:\.\d+)*)", text.strip())
    if not match:
        raise UpdateError(f"not a version: {text!r}")
    parts = [int(p) for p in match.group(1).split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


def release_from_json(data: dict) -> Release:
    tag = data.get("tag_name") or ""
    version = tag[1:] if tag.startswith("v") else tag
    parse_version(version)  # raises on a tag that isn't a version
    # Only GitHub's own download links: the checksum comes from the same place.
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets", [])
              if str(a.get("browser_download_url")).startswith(DOWNLOAD_PREFIX)}
    name = f"MeshShift-{version}-setup.exe"
    return Release(
        version=version,
        page=data.get("html_url") or RELEASES_PAGE,
        notes=data.get("body") or "",
        installer_url=assets.get(name),
        installer_name=name if name in assets else None,
        checksum_url=assets.get(f"{name}.sha256"),
    )


def _get(url: str, timeout: float, accept: str = "application/octet-stream"):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    return urllib.request.urlopen(request, timeout=timeout)


def latest_release(timeout: float = 10.0) -> Release | None:
    """The latest published release, or None if the repo has none yet.
    Raises UpdateError on network or API errors."""
    try:
        with _get(LATEST_URL, timeout, "application/vnd.github+json") as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # no release yet
            return None
        raise UpdateError(f"GitHub answered {exc.code} {exc.reason}") from exc
    except (OSError, ValueError) as exc:
        raise UpdateError(f"could not reach GitHub: {exc}") from exc
    return release_from_json(data)


def check_for_update(current: str = __version__, timeout: float = 10.0) -> Release | None:
    """The latest release if it is newer than ``current``, else None."""
    release = latest_release(timeout)
    return release if release is not None and is_newer(release.version, current) else None


def expected_sha256(text: str) -> str:
    """The hash from a ``sha256sum``-style line (``<hex>  <name>``) or a bare hex digest."""
    match = re.match(r"\s*([0-9a-fA-F]{64})\b", text)
    if not match:
        raise UpdateError("the checksum file has no SHA-256 hash")
    return match.group(1).lower()


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_installer(release: Release, folder: Path,
                       progress: Callable[[int, int], None] | None = None,
                       cancelled: Callable[[], bool] = lambda: False,
                       timeout: float = 30.0) -> Path:
    """Download the release's installer into ``folder`` and verify its checksum.
    ``progress(done, total)`` gets bytes (total 0 if unknown). Returns the path."""
    if not release.installer_url or not release.checksum_url:
        raise UpdateError("this release has no installer to download")
    target = folder / release.installer_name
    partial = target.with_suffix(".part")
    try:
        with _get(release.checksum_url, timeout) as response:
            expected = expected_sha256(response.read(4096).decode("ascii", "replace"))
        folder.mkdir(parents=True, exist_ok=True)
        with _get(release.installer_url, timeout) as response, open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length") or 0)
            done = 0
            digest = hashlib.sha256()
            while chunk := response.read(CHUNK):
                if cancelled():
                    raise DownloadCancelled()
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    except DownloadCancelled:
        partial.unlink(missing_ok=True)
        raise
    except OSError as exc:
        partial.unlink(missing_ok=True)
        raise UpdateError(f"download failed: {exc}") from exc
    if digest.hexdigest() != expected:
        partial.unlink(missing_ok=True)
        raise UpdateError("the download doesn't match its checksum; nothing was installed")
    partial.replace(target)
    return target
