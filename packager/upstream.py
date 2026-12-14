"""Resolve and authenticate LLVM source releases and the Android NDK bootstrap."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "packager/config.json").read_text("utf-8"))
VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
USER_AGENT = "AIDE-Plus-LLVM packager/0.1"
LLVM_KEYS_URL = "https://releases.llvm.org/release-keys.asc"


class UpstreamError(RuntimeError):
    pass


def _request(url: str, timeout: int = 120):
    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = "Bearer " + token
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=timeout)


def api(path: str):
    url = "https://api.github.com/" + path.lstrip("/")
    with _request(url) as response:
        return json.load(response)


def llvm_release(version: str):
    if not VERSION_RE.fullmatch(version):
        raise UpstreamError(f"invalid LLVM version: {version}")
    tag = "llvmorg-" + version
    try:
        release = api(f"repos/{CONFIG['upstream']}/releases/tags/{tag}")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise UpstreamError(f"official LLVM release does not exist: {tag}") from error
        raise
    if release.get("draft") or release.get("prerelease") or release.get("tag_name") != tag:
        raise UpstreamError(f"{tag} is not a stable official release")
    asset_name = f"llvm-project-{version}.src.tar.xz"
    assets = {item["name"]: item for item in release.get("assets", [])}
    source = assets.get(asset_name)
    if not source:
        raise UpstreamError(f"{tag} has no official source archive {asset_name}")
    signature = assets.get(asset_name + ".sig")
    digest = source.get("digest") or ""
    digest = digest.removeprefix("sha256:") if digest.startswith("sha256:") else ""
    if not digest and not signature:
        raise UpstreamError(f"{asset_name} has neither a published SHA-256 nor a signature")
    return {
        "version": version,
        "tag": tag,
        "published_at": release["published_at"],
        "release_url": release["html_url"],
        "source_url": source["browser_download_url"],
        "source_size": int(source["size"]),
        "source_sha256": digest,
        "signature_url": signature["browser_download_url"] if signature else "",
    }


def stable_releases():
    """Fetch the first page, which is newest-first; the planner filters by date."""
    items = api(f"repos/{CONFIG['upstream']}/releases?per_page=100&page=1")
    result = []
    for item in items:
        match = re.fullmatch(r"llvmorg-(\d+\.\d+\.\d+)", item.get("tag_name", ""))
        if item.get("draft") or item.get("prerelease") or not match:
            continue
        result.append(llvm_release(match.group(1)))
    return result


def _download(url: str, destination: Path, expected_size: int = 0, expected_sha256: str = ""):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_file():
        cached_size = destination.stat().st_size
        digest, sha1 = hashlib.sha256(), hashlib.sha1()
        with destination.open("rb") as stream:
            while block := stream.read(1 << 20):
                digest.update(block)
                sha1.update(block)
        cached_sha256 = digest.hexdigest()
        if (not expected_size or cached_size == expected_size) and \
                (not expected_sha256 or cached_sha256 == expected_sha256):
            return {"size": cached_size, "sha1": sha1.hexdigest(), "sha256": cached_sha256}
        destination.unlink()
    digest = hashlib.sha256()
    sha1 = hashlib.sha1()
    received = 0
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response, destination.open("wb") as output:
        while True:
            block = response.read(1 << 20)
            if not block:
                break
            output.write(block)
            digest.update(block)
            sha1.update(block)
            received += len(block)
    actual = digest.hexdigest()
    if expected_size and received != expected_size:
        destination.unlink(missing_ok=True)
        raise UpstreamError(f"{destination.name}: size {received}, expected {expected_size}")
    if expected_sha256 and actual != expected_sha256:
        destination.unlink(missing_ok=True)
        raise UpstreamError(f"{destination.name}: SHA-256 {actual}, expected {expected_sha256}")
    return {"size": received, "sha1": sha1.hexdigest(), "sha256": actual}


def _verify_signature(source: Path, signature: Path, work: Path):
    gpg = shutil.which("gpg")
    if not gpg:
        raise UpstreamError("gpg is required to verify the official LLVM source signature")
    key_file = work / "llvm-release-keys.asc"
    _download(LLVM_KEYS_URL, key_file)
    home = work / "gnupg"
    home.mkdir(mode=0o700, exist_ok=True)
    imported = subprocess.run([gpg, "--batch", "--homedir", str(home), "--import", str(key_file)],
                              text=True, capture_output=True)
    if imported.returncode:
        raise UpstreamError("cannot import LLVM release keys: " + imported.stderr.strip())
    verified = subprocess.run([gpg, "--batch", "--homedir", str(home), "--status-fd", "1",
                               "--verify", str(signature), str(source)], text=True, capture_output=True)
    if verified.returncode:
        raise UpstreamError("LLVM source signature failed: " + verified.stderr.strip())
    fingerprints = []
    for line in verified.stdout.splitlines():
        if line.startswith("[GNUPG:] VALIDSIG "):
            fields = line.split()
            fingerprints.extend((fields[2], fields[-1]))
    approved = set(CONFIG["llvm_signing_keys"])
    signer = next((value for value in fingerprints if value in approved), None)
    if not signer:
        raise UpstreamError("LLVM source is signed, but signer fingerprint is not allowlisted: "
                            + (", ".join(fingerprints) or "no VALIDSIG"))
    return signer


def fetch_llvm_source(release: dict, work: Path):
    name = f"llvm-project-{release['version']}.src.tar.xz"
    source = work / "downloads" / name
    result = _download(release["source_url"], source, release["source_size"], release["source_sha256"])
    signer = ""
    if release.get("signature_url"):
        signature = source.with_suffix(source.suffix + ".sig")
        _download(release["signature_url"], signature)
        signer = _verify_signature(source, signature, work)
        signature.unlink()
    elif not release.get("source_sha256"):
        raise UpstreamError(f"{name} has no SHA-256 verification value")
    return source, {**result, "signer": signer}


def fetch_ndk(work: Path):
    ndk = CONFIG["ndk"]
    archive = work / "downloads" / Path(urllib.parse.urlparse(ndk["url"]).path).name
    result = _download(ndk["url"], archive, int(ndk["size"]))
    actual = result["sha1"]
    if actual != ndk["sha1"]:
        archive.unlink(missing_ok=True)
        raise UpstreamError(f"official NDK SHA-1 is {actual}, expected {ndk['sha1']}")
    return archive, {"size": archive.stat().st_size, "sha1": actual, "sha256": result["sha256"]}


def check_ndk_revision(ndk_root: Path):
    props = ndk_root / "source.properties"
    if not props.is_file():
        raise UpstreamError(f"NDK archive has no source.properties: {props}")
    revision = re.search(r"(?m)^Pkg\.Revision\s*=\s*(\S+)", props.read_text("utf-8", errors="replace"))
    if not revision or revision.group(1) != CONFIG["ndk"]["revision"]:
        raise UpstreamError(f"NDK Pkg.Revision is {revision.group(1) if revision else 'missing'}, "
                            f"expected {CONFIG['ndk']['revision']}")

