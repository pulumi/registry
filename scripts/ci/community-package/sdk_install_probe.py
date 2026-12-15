from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
from typing import Any, Callable
from urllib.parse import quote

import plugin_archive
from models import InstallResult
from plugin_archive import Outcome

SAFE_NAME = re.compile(r"^[A-Za-z0-9._@/-]+$")
NPM_NAME = re.compile(r"(?!-)(?=.{1,214}\Z)(?:@[A-Za-z0-9-][A-Za-z0-9._-]*/)?[A-Za-z0-9-][A-Za-z0-9._-]*")
PYPI_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
SAFE_VERSION = re.compile(r"^[A-Za-z0-9._+-]+$")
SAFE_URL = re.compile(r"^(https|github|gitlab)://[A-Za-z0-9._~:/?#@!$&()*+,;={}-]+$")
MAX_METADATA_BYTES = 1 << 20
LOOKUP_SECONDS = 60
NOT_FOUND = 404
NO_VERSION = "The release tag has no version in it to look up."


def _run(cmd: list[str], cwd: str | None = None, env: dict[str, str] | None = None) -> tuple[bool, str]:
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=300, cwd=cwd, env=env)
        return True, ""
    except subprocess.CalledProcessError as e:
        return False, ((e.stderr or "") + (e.stdout or "")).strip()
    except subprocess.TimeoutExpired:
        return False, f"timed out after 300s: {' '.join(cmd)}"
    except FileNotFoundError:
        return False, f"command not found: {cmd[0]}"


def _fetch(url: str) -> bytes:
    answers: queue.SimpleQueue[bytes | Exception] = queue.SimpleQueue()

    def read() -> None:
        try:
            with plugin_archive.open_url(url, "application/json") as response:
                answers.put(response.read(MAX_METADATA_BYTES + 1))
        except Exception as e:
            answers.put(e)

    # The socket timeout restarts for every address and every read, so it does not bound the lookup.
    threading.Thread(target=read, daemon=True).start()
    try:
        answer = answers.get(timeout=LOOKUP_SECONDS)
    except queue.Empty:
        raise TimeoutError(f"no answer within {LOOKUP_SECONDS}s") from None
    if isinstance(answer, Exception):
        raise answer
    return answer


def _unverified(release: str, reason: str) -> tuple[Outcome, str]:
    return "unverified", (f"The check could not confirm that `{release}` is published: {reason}. "
                          "Comment `/check` to try again.")


def _look_up(registry: str, release: str, url: str) -> tuple[Outcome, str, dict[str, Any]]:
    try:
        body = _fetch(url)
    except urllib.error.HTTPError as e:
        if e.code == NOT_FOUND:
            return "fail", f"{release} is not published on {registry}: {url} answered 404.", {}
        return *_unverified(release, f"{registry} answered HTTP {e.code}"), {}
    except plugin_archive.UNREACHABLE as e:
        reason = getattr(e, "reason", None)
        cause = reason if isinstance(reason, Exception) else e
        return *_unverified(release, f"{registry} could not be reached ({type(cause).__name__})"), {}
    if len(body) > MAX_METADATA_BYTES:
        return *_unverified(release, f"{registry} sent more than {MAX_METADATA_BYTES >> 20} MiB"), {}
    try:
        document = json.loads(body)
    except (ValueError, RecursionError):
        document = None
    if not isinstance(document, dict):
        return *_unverified(release, f"{registry} sent a response the check could not read"), {}
    return "pass", "", document


def _names_no_release(version: str) -> bool:
    return not version.strip(".")


def _npm_lookup(package: str, version: str) -> tuple[Outcome, str]:
    version = version.partition("+")[0]
    if _names_no_release(version):
        return "fail", NO_VERSION
    release = f"{package}@{version}"
    outcome, error, document = _look_up(
        "npm", release, f"https://registry.npmjs.org/{quote(package, safe='@')}/{quote(version, safe='')}")
    if outcome != "pass":
        return outcome, error
    answered = document.get("version")
    if not isinstance(answered, str):
        return _unverified(release, "npm sent a response without a version")
    if answered != version:
        return "fail", f"npm has no version {version} of {package}; it answered with another one."
    return "pass", ""


def _pypi_lookup(package: str, version: str) -> tuple[Outcome, str]:
    if _names_no_release(version):
        return "fail", NO_VERSION
    release = f"{package}=={version}"
    outcome, error, document = _look_up(
        "PyPI", release, f"https://pypi.org/pypi/{quote(package, safe='')}/{quote(version, safe='')}/json")
    if outcome != "pass":
        return outcome, error
    info, files = document.get("info"), document.get("urls")
    if not isinstance(info, dict) or not isinstance(info.get("version"), str) or not isinstance(files, list):
        return _unverified(release, "PyPI sent a response without a version and a file list")
    if not files:
        return "fail", f"PyPI lists {release}, but the release has no files."
    return "pass", ""


MODULE_PROXY_ONLY = {"GOPROXY": "https://proxy.golang.org", "GOVCS": "*:off"}


def _go_module_resolves(import_path: str, tag: str) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as td:
        ok, err = _run(["go", "mod", "init", "probe"], cwd=td)
        if not ok:
            return False, err
        return _run(["go", "get", "--", f"{import_path}@{tag}"], cwd=td,
                    env={**os.environ, "GOFLAGS": "-mod=mod", **MODULE_PROXY_ONLY})


def _echo_to_the_run_log(heading: str, body: str) -> None:
    print(f"::group::{heading}", file=sys.stderr)
    print(body, file=sys.stderr)
    print("::endgroup::", file=sys.stderr)


def _rejected(language: str, kind: str, value: str, allowed: str,
              blocking: bool = False) -> InstallResult:
    shown = repr(value[:80]).replace("`", "'")
    cell = shown.replace("|", r"\|")
    return InstallResult(
        language, f"(not run: {kind} is {cell})", "rejected", blocking=blocking,
        error=f"The schema gives {kind} as `{shown}`. The check builds its lookups from "
              f"strings in your schema, so it accepts only {allowed}, and skips this one. Fix the "
              f"value in your schema, or say so on this PR if you believe it is correct.")


def probe_installs(name: str, tag: str, schema: dict[str, Any]) -> list[InstallResult]:
    if not SAFE_VERSION.match(tag):
        return [_rejected("plugin", "the release tag", tag,
                          "letters, digits, and . _ + -", blocking=True)]
    version = tag[1:] if tag.startswith("v") else tag
    languages = schema.get("language", {})
    results: list[InstallResult] = []

    def record(language: str, command: str, ok: bool, error: str, blocking: bool = False) -> None:
        if not ok and error:
            _echo_to_the_run_log(f"check {language} FAILED, {command}", error)
        results.append(InstallResult(language, command, "pass" if ok else "fail",
                                     error="" if ok else error[-600:], blocking=blocking))

    if SAFE_NAME.match(name):
        url = str(schema.get("pluginDownloadURL") or "")
        command = f"download {plugin_archive.asset_name(name, version)}"
        if url and not SAFE_URL.fullmatch(url):
            results.append(_rejected("plugin", "the pluginDownloadURL", url,
                                     "an https://, github:// or gitlab:// URL without spaces or "
                                     "percent-escapes", blocking=True))
        else:
            outcome, error = plugin_archive.probe(name, version, url)
            if outcome == "unverified":
                results.append(InstallResult("plugin", command, "rejected", error=error))
            else:
                record("plugin", command, outcome == "pass", error, blocking=True)
    else:
        results.append(_rejected("plugin", "the provider name", name,
                                 "letters, digits, and . _ @ / -", blocking=True))

    def probe(language: str, kind: str, package: str | None, pattern: re.Pattern[str], allowed: str,
              runner: Callable[[], tuple[Outcome, str]], command: str) -> None:
        if not package:
            return
        if not pattern.fullmatch(package):
            results.append(_rejected(language, kind, package, allowed))
            return
        outcome, error = runner()
        if outcome == "unverified":
            results.append(InstallResult(language, command, "rejected", error=error))
        else:
            record(language, command, outcome == "pass", error)

    npm_package = languages.get("nodejs", {}).get("packageName")
    probe("nodejs", "the nodejs packageName", npm_package, NPM_NAME,
          "an npm package name: up to 214 letters, digits, and . _ -, not starting with . _ or -, "
          "with an optional scope in front",
          lambda: _npm_lookup(npm_package, version),
          f"look up {npm_package}@{version} on npm")

    python = languages.get("python")
    pypi_package = (python.get("packageName") or f"pulumi_{schema.get('name', '')}") if python is not None else None
    python_kind = ("the python packageName" if (python or {}).get("packageName")
                   else "the python package name, taken from the schema name because python "
                        "advertises no packageName")
    probe("python", python_kind, pypi_package, PYPI_NAME,
          "a PyPI project name: letters, digits, and . _ -, starting and ending with a letter or digit",
          lambda: _pypi_lookup(pypi_package or "", version),
          f"look up {pypi_package}=={version} on PyPI")

    go_import = languages.get("go", {}).get("importBasePath")

    def resolve_go() -> tuple[Outcome, str]:
        ok, error = _go_module_resolves(go_import, tag)
        return "pass" if ok else "fail", error

    probe("go", "the go importBasePath", go_import, SAFE_NAME, "letters, digits, and . _ @ / -",
          resolve_go, f"go get {go_import}@{tag}")

    return results
