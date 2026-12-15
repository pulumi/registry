from __future__ import annotations

import http.client
import json
import posixpath
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zlib
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Literal
from urllib.parse import quote, unquote, urlsplit

OS, ARCH = "linux", "amd64"
TIMEOUT_SECONDS = 60
DOWNLOAD_SECONDS = 300
MAX_ARCHIVE_BYTES = 1 << 30
MAX_UNPACKED_BYTES = 8 << 30
MAX_MEMBERS = 20_000
BUILD_MANIFESTS = frozenset({"PulumiPlugin.yaml", "PulumiPlugin.yml", "PulumiPlugin.json"})
UNREACHABLE = (OSError, http.client.HTTPException)
PUBLIC_GITHUB_API = "api.github.com"


Outcome = Literal["pass", "fail", "unverified"]


class ArchiveError(Exception):
    pass


def asset_name(name: str, version: str) -> str:
    return f"pulumi-resource-{name}-v{version}-{OS}-{ARCH}.tar.gz"


class _HttpsRedirectsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str,
                         headers: HTTPMessage, newurl: str) -> urllib.request.Request | None:
        if urlsplit(newurl).scheme != "https":
            raise urllib.error.HTTPError(newurl, code, "redirect leaves https", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_HttpsRedirectsOnly)


def open_url(url: str, accept: str) -> http.client.HTTPResponse:
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "community-package-check"})
    response: http.client.HTTPResponse = _opener.open(request, timeout=TIMEOUT_SECONDS)
    return response


def _github_release_download(host: str, owner: str, repo: str, version: str, asset: str) -> str:
    if host == PUBLIC_GITHUB_API:
        return f"https://github.com/{owner}/{repo}/releases/download/v{version}/{asset}"
    release_url = f"https://{host}/repos/{owner}/{repo}/releases/tags/v{version}"
    try:
        with open_url(release_url, "application/json") as response:
            release = json.loads(response.read(1 << 20))
    except (*UNREACHABLE, ValueError) as e:
        raise ArchiveError(f"{release_url}: {e!r}") from e
    assets = release.get("assets") if isinstance(release, dict) else None
    for listed in assets if isinstance(assets, list) else []:
        if (isinstance(listed, dict) and listed.get("name") == unquote(asset)
                and str(listed.get("url", "")).startswith("https://")):
            return str(listed["url"])
    raise ArchiveError(f"{release_url} lists no asset named {unquote(asset)}")


# These are the places `pulumi plugin install` looks, in the order it tries them.
def download_urls(name: str, version: str, download_url: str) -> list[str]:
    asset = quote(asset_name(name, version), safe="")
    if not download_url:
        return [_github_release_download(PUBLIC_GITHUB_API, "pulumi", f"pulumi-{name}", version, asset),
                f"https://get.pulumi.com/releases/plugins/{asset}"]
    parts = urlsplit(download_url)
    segments = [s for s in parts.path.split("/") if s]
    if parts.scheme == "https":
        server = download_url
        for placeholder, value in (("NAME", name), ("VERSION", version), ("OS", OS), ("ARCH", ARCH)):
            server = server.replace("${" + placeholder + "}", quote(value, safe=""))
        return [f"{server.rstrip('/')}/{asset}"]
    if parts.scheme == "github" and parts.hostname and len(segments) in (1, 2):
        repo = segments[1] if len(segments) == 2 else f"pulumi-{name}"
        return [_github_release_download(parts.hostname, segments[0], repo, version, asset)]
    if parts.scheme == "gitlab" and parts.hostname and len(segments) == 1:
        return [f"https://{parts.hostname}/api/v4/projects/{segments[0]}/releases/v{version}"
                f"/downloads/{asset}"]
    raise ArchiveError(f"`pluginDownloadURL` is `{download_url}`, which is not an https://, "
                       "github://<host>/<org>[/<repo>] or gitlab://<host>/<project> URL")


def _download(url: str, into: IO[bytes]) -> None:
    received = 0
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    try:
        with open_url(url, "application/octet-stream") as response:
            while chunk := response.read1(1 << 16):
                received += len(chunk)
                if received > MAX_ARCHIVE_BYTES:
                    raise ArchiveError(f"{url} is larger than {MAX_ARCHIVE_BYTES >> 20} MiB")
                if time.monotonic() > deadline:
                    raise ArchiveError(f"{url} did not download within {DOWNLOAD_SECONDS}s")
                into.write(chunk)
    except UNREACHABLE as e:
        raise ArchiveError(f"{url}: {e!r}") from e
    into.flush()


def _is_top_level_manifest(member: str) -> bool:
    return posixpath.normpath(member).lstrip("/") in BUILD_MANIFESTS


def inspect(archive: Path) -> tuple[Outcome, str]:
    unpacked = 0
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for count, member in enumerate(tar):
                unpacked += member.size
                if count >= MAX_MEMBERS or unpacked > MAX_UNPACKED_BYTES:
                    return "fail", "The archive is too large to inspect."
                if _is_top_level_manifest(member.name):
                    return "unverified", (
                        f"The archive has `{posixpath.basename(member.name)}` at its top level, so the "
                        "Pulumi CLI may install its dependencies when the plugin is installed. The check downloads "
                        "and lists a plugin archive but never installs one, so install this plugin by "
                        "hand before approving.")
    except (tarfile.TarError, zlib.error, EOFError, OSError, MemoryError) as e:
        return "fail", f"The archive is not a readable .tar.gz: {e}"
    return "pass", ""


# The archive is listed, never unpacked or installed: nothing a package ships is run here.
def probe(name: str, version: str, download_url: str) -> tuple[Outcome, str]:
    try:
        urls = download_urls(name, version, download_url)
    except ArchiveError as e:
        return "fail", str(e)
    misses = []
    for url in urls:
        with tempfile.NamedTemporaryFile(suffix=".tar.gz") as archive:
            try:
                _download(url, archive)
            except ArchiveError as e:
                misses.append(str(e))
                continue
            outcome, problem = inspect(Path(archive.name))
            return outcome, (f"{problem}\n\nDownloaded from {url}" if problem else "")
    return "fail", "\n".join(misses)
