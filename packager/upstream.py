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


def llvm_release(version: str, *, require_source: bool = True):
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
    assets = {item["name"]: item for item in release.get("assets", [])}
    project_name = f"llvm-project-{version}.src.tar.xz"
    legacy = f"llvm-project-{version}.tar.xz"
    asset_name = legacy if project_name not in assets and legacy in assets else project_name
    source = assets.get(asset_name)
    if version == "8.0.1":
        asset_name = "llvm-8.0.1.src.tar.xz"
        for name in (asset_name, "cfe-8.0.1.src.tar.xz", "clang-tools-extra-8.0.1.src.tar.xz",
                     "lld-8.0.1.src.tar.xz", "polly-8.0.1.src.tar.xz"):
            if not assets.get(name) or not assets.get(name + ".sig"):
                raise UpstreamError(f"{tag} is missing its signed official source component {name}")
        if require_source:
            raise UpstreamError(f"{tag} publishes signed component archives, not {project_name}")
        return {"version": version, "tag": tag, "published_at": release["published_at"],
                "release_url": release["html_url"], "source_url": "", "source_name": "",
                "source_size": 0, "source_sha256": "", "signature_url": "", "parts": [
                    (assets[name], assets[name + ".sig"]) for name in
                    (asset_name, "cfe-8.0.1.src.tar.xz", "clang-tools-extra-8.0.1.src.tar.xz",
                     "lld-8.0.1.src.tar.xz", "polly-8.0.1.src.tar.xz")]}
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
        "source_name": asset_name,
        "source_size": int(source["size"]),
        "source_sha256": digest,
        "signature_url": signature["browser_download_url"] if signature else "",
        "parts": [],
    }


def public_releases(repository):
    page = 1
    while True:
        items = api(f"repos/{repository}/releases?per_page=100&page={page}")
        yield from (item for item in items if not item.get('draft'))
        if len(items) < 100:
            return
        page += 1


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


def _check_renewal(gpg, home, timestamp):
    # releases.llvm.org still carries the old 2025 expiry. Only merge verified
    # self-signatures into the already trusted primary, never import new keys.
    fingerprint = CONFIG['historical_llvm_signing_key']
    if not 1746566195 <= timestamp < 1778102195:
        return False
    renewal = home / 'renewal.asc'
    _download('https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x' + fingerprint, renewal)
    command = [gpg, '--batch', '--homedir', str(home)]
    subprocess.run(command + ['--import-options', 'merge-only,import-clean', '--import', str(renewal)],
                   check=True, capture_output=True)
    keys = subprocess.run(command + ['--with-colons', '--list-keys', fingerprint],
                          text=True, check=True, capture_output=True).stdout
    primary = next(line.split(':') for line in keys.splitlines() if line.startswith('pub:'))
    return primary[1] != 'r' and primary[6].isdigit() and timestamp < int(primary[6])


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
    if any(marker in verified.stdout for marker in ('[GNUPG:] REVKEYSIG ', '[GNUPG:] EXPSIG ')):
        raise UpstreamError('revoked key or expired signature')
    for line in verified.stdout.splitlines():
        if line.startswith("[GNUPG:] VALIDSIG "):
            fields = line.split()
            if len(fields) < 11 or not fields[4].isdigit():
                continue
            timestamp = int(fields[4])
            for value in dict.fromkeys((fields[2], fields[-1])):
                fingerprints.append(value)
                if value in CONFIG['llvm_signing_keys']:
                    return value
                if value == CONFIG['historical_llvm_signing_key'] and (
                    1525317949 <= timestamp < CONFIG['historical_llvm_signing_key_not_after']
                    or _check_renewal(gpg, home, timestamp)
                ):
                    return value
    raise UpstreamError("LLVM source is signed, but signer fingerprint is not allowlisted: "
                        + (", ".join(fingerprints) or "no VALIDSIG"))


def fetch_llvm_source(release: dict, work: Path):
    if release.get("parts"):
        verified_parts = []
        for asset, signature_asset in release["parts"]:
            name = asset["name"]
            source = work / "downloads" / name
            digest = _download(asset["browser_download_url"], source, int(asset["size"]))
            signature = source.with_suffix(source.suffix + ".sig")
            _download(signature_asset["browser_download_url"], signature, int(signature_asset["size"]))
            signer = _verify_signature(source, signature, work)
            verified_parts.append({"name": name, "path": source, **digest, "signer": signer})
        from .archive import extract_source
        combined = work / "sources/llvm-project-8.0.1.src"
        mapping = {"llvm-8.0.1.src.tar.xz": "llvm", "cfe-8.0.1.src.tar.xz": "clang",
                   "clang-tools-extra-8.0.1.src.tar.xz": "clang-tools-extra",
                   "lld-8.0.1.src.tar.xz": "lld", "polly-8.0.1.src.tar.xz": "polly"}
        for item in verified_parts:
            root = item["name"][:-7]
            extracted = extract_source(item["path"], work / "sources/llvm8-parts" / mapping[item["name"]], root)
            destination = combined / mapping[item["name"]]
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(extracted, destination, dirs_exist_ok=True, symlinks=True)
        component_manifest = [{k: v for k, v in item.items() if k != "path"} for item in verified_parts]
        import hashlib
        canonical = json.dumps(component_manifest, sort_keys=True, separators=(",", ":")).encode()
        return combined, {"size": sum(item["size"] for item in verified_parts),
                          "sha1": "", "sha256": hashlib.sha256(canonical).hexdigest(),
                          "signer": CONFIG["historical_llvm_signing_key"], "components": component_manifest}
    name = release.get("source_name") or f"llvm-project-{release['version']}.src.tar.xz"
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
    if not name.endswith('.src.tar.xz'):
        from .archive import extract_source
        source = extract_source(work / "downloads" / name, work / "sources",
                                f"llvm-project-{release['version']}")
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

