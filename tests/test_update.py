import hashlib
import io
import json
import urllib.error

import pytest

from meshshift.core import update
from meshshift.core.update import (
    DownloadCancelled,
    Release,
    UpdateError,
    download_installer,
    expected_sha256,
    is_newer,
    parse_version,
    release_from_json,
)

BASE = "https://github.com/mkulacki/MeshShift/releases/download/v0.4.0/"
INSTALLER = b"MZ fake installer " * 50_000  # ~0.9 MB: several chunks


class FakeResponse(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


def release_json(**extra):
    data = {
        "tag_name": "v0.4.0",
        "html_url": "https://github.com/mkulacki/MeshShift/releases/tag/v0.4.0",
        "body": "Installer and update check.",
        "assets": [
            {"name": "MeshShift-0.4.0-setup.exe",
             "browser_download_url": BASE + "MeshShift-0.4.0-setup.exe"},
            {"name": "MeshShift-0.4.0-setup.exe.sha256",
             "browser_download_url": BASE + "MeshShift-0.4.0-setup.exe.sha256"},
        ],
    }
    data.update(extra)
    return data


def serve(monkeypatch, files: dict[str, bytes]):
    def fake_get(url, timeout, accept="application/octet-stream"):
        if url not in files:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return FakeResponse(files[url])
    monkeypatch.setattr(update, "_get", fake_get)


def test_versions():
    assert parse_version("v0.4.0") == parse_version("0.4") == (0, 4)
    assert parse_version("1.10.2rc1") == (1, 10, 2)
    assert is_newer("0.10.0", "0.9.9")
    assert not is_newer("v0.3.1", "0.3.1")
    assert not is_newer("0.3.0", "0.3.1")
    with pytest.raises(UpdateError):
        parse_version("latest")


def test_release_from_json():
    r = release_from_json(release_json())
    assert r.version == "0.4.0" and r.installer_name == "MeshShift-0.4.0-setup.exe"
    assert r.installer_url.endswith("setup.exe") and r.checksum_url.endswith(".sha256")
    # Links outside the repo's release downloads are ignored.
    foreign = release_json(assets=[{"name": "MeshShift-0.4.0-setup.exe",
                                    "browser_download_url": "https://evil.example/x.exe"}])
    assert release_from_json(foreign).installer_url is None
    with pytest.raises(UpdateError):
        release_from_json(release_json(tag_name="nightly"))


def test_check_for_update(monkeypatch):
    serve(monkeypatch, {update.LATEST_URL: json.dumps(release_json()).encode()})
    assert update.check_for_update("0.3.1").version == "0.4.0"
    assert update.check_for_update("0.4.0") is None
    serve(monkeypatch, {})  # 404: the repo has no release yet
    assert update.latest_release() is None


def test_checksum_line():
    digest = "ab" * 32
    assert expected_sha256(f"{digest.upper()}  MeshShift-0.4.0-setup.exe\n") == digest
    with pytest.raises(UpdateError):
        expected_sha256("not a hash")


def test_download_verifies_checksum(monkeypatch, tmp_path):
    release = release_from_json(release_json())
    good = hashlib.sha256(INSTALLER).hexdigest().encode() + b"  MeshShift-0.4.0-setup.exe\n"
    serve(monkeypatch, {release.installer_url: INSTALLER, release.checksum_url: good})
    seen = []
    path = download_installer(release, tmp_path, lambda done, total: seen.append((done, total)))
    assert path.read_bytes() == INSTALLER and path.name == release.installer_name
    assert seen[-1] == (len(INSTALLER), len(INSTALLER))

    serve(monkeypatch, {release.installer_url: INSTALLER + b"!", release.checksum_url: good})
    path.unlink()
    with pytest.raises(UpdateError, match="checksum"):
        download_installer(release, tmp_path)
    assert list(tmp_path.iterdir()) == []  # nothing left to run


def test_download_cancel_and_missing_installer(monkeypatch, tmp_path):
    release = release_from_json(release_json())
    good = hashlib.sha256(INSTALLER).hexdigest().encode()
    serve(monkeypatch, {release.installer_url: INSTALLER, release.checksum_url: good})
    with pytest.raises(DownloadCancelled):
        download_installer(release, tmp_path, cancelled=lambda: True)
    assert list(tmp_path.iterdir()) == []
    with pytest.raises(UpdateError):
        download_installer(Release("0.4.0", "", "", None, None, None), tmp_path)
