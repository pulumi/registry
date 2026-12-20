from __future__ import annotations

import json
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

import doc_lint
import github_api
import package_list
import sdk_install_probe
import resourcedocsgen
from models import PACKAGE_NAME, DocFile, Entry, Manifest, Version, provider_name


def _load_publisher_names() -> dict[str, str]:
    try:
        return dict(json.loads(package_list.PUBLISHER_NAMES_PATH.read_text()))
    except OSError:
        return {}


def _publisher_known(publisher: str, names: dict[str, str]) -> bool:
    return not publisher or publisher in names


PULUMI_PUBLISHER_SLUG = "pulumi"
IDENTITY_CHANGE_APPROVALS = 2


def _publishes_as_pulumi(publisher: str, names: dict[str, str]) -> bool:
    return bool(publisher) and names.get(publisher, publisher).strip().lower() == PULUMI_PUBLISHER_SLUG


GITHUB_HOSTS = ("github.com", "www.github.com")


def _github_slug(repo_url: str) -> str | None:
    text = repo_url.strip()
    parts = urlsplit(text if "://" in text else f"https://{text}")
    segments = [s for s in parts.path.split("/") if s]
    if parts.hostname not in GITHUB_HOSTS or len(segments) < 2:
        return None
    return f"{segments[0]}/{segments[1].removesuffix('.git')}".lower()


def _community_repos(repo_root: Path) -> set[str]:
    try:
        document = json.loads((repo_root / package_list.PATH).read_text())
    except (OSError, json.JSONDecodeError):
        return set()
    return {e["repoSlug"].strip().lower() for e in package_list.entries(document) if e.get("repoSlug")}


def _pulumi_publisher_refused(name: str, publisher: str) -> str:
    return (f"`{name}` is a community package, but its schema declares `publisher: {publisher}`, which publishes "
            f"it to `pulumi/pulumi/{name}`. That namespace is reserved for packages Pulumi authors: the CLI "
            f"resolves a bare `{name}` there. Set `publisher` in the schema to the package's own publisher.")


def _package_name_refused(name: str) -> str:
    shown = repr(name[:80]).replace("`", "'")
    return (f"The schema names the package `{shown}`. The name becomes the package's URL in the registry, "
            "so it has to be lowercase letters, digits and hyphens, starting with a letter or digit. "
            "Fix `name` in the schema, cut a release, then comment `/check`.")


def github_owner(repo_url: str) -> str | None:
    slug = _github_slug(repo_url)
    return slug.split("/")[0] if slug else None


def _publisher_slug(publisher: str, names: dict[str, str]) -> str:
    return names.get(publisher, publisher).strip().lower()


def publisher_owners(packages: Iterable[dict[str, Any]], names: dict[str, str]) -> dict[str, set[str]]:
    owners: dict[str, set[str]] = defaultdict(set)
    for data in packages:
        slug = _publisher_slug(str(data.get("publisher") or "").strip(), names)
        owner = github_owner(str(data.get("repo_url") or ""))
        if slug and owner and slug != PULUMI_PUBLISHER_SLUG:
            owners[slug].add(owner)
    return dict(owners)


def foreign_publisher(publisher: str, repo_url: str, names: dict[str, str],
                      owners: dict[str, set[str]]) -> str | None:
    slug = _publisher_slug(publisher, names)
    owner = github_owner(repo_url)
    claimed = owners.get(slug)
    if not slug or slug == PULUMI_PUBLISHER_SLUG or owner is None or not claimed or owner in claimed:
        return None
    holders = ", ".join(f"`{o}`" for o in sorted(claimed))
    return (f"`{publisher}` publishes as `{slug}`, which belongs to packages from {holders}, but this "
            f"package's repository is owned by `{owner}`.")


def _schema_version_matches(schema_version: str, tag: str) -> bool:
    return not schema_version or schema_version.lstrip("v") == tag.lstrip("v")


def _doc_file(slug: str, sha: str, path: str) -> DocFile | None:
    data = github_api.raw_file(slug, sha, path)
    if data is None:
        return None
    text = data.decode("utf-8", "replace")
    return DocFile(path, text.count("\n") + 1, text)


def _unverifiable(entry: Entry, reason: str) -> Manifest:
    return Manifest(
        repoSlug=entry.repoSlug,
        schemaFile=entry.schemaFile,
        providerName=provider_name(entry.repoSlug, {}),
        version=Version("(none)", ""),
        owner=entry.repoSlug.split("/")[0],
        installMatrix=[],
        docLint=[],
        green=False,
        generation=False,
        docs=[],
        error=reason,
    )


def verify(entry: Entry, owners: dict[str, set[str]] | None = None) -> Manifest:
    tag = github_api.latest_release_tag(entry.repoSlug)
    if tag is None:
        return _unverifiable(entry, f"`{entry.repoSlug}` has no published GitHub release. The check "
                                    "reads the package at its latest release; publish a release (not "
                                    "just a git tag or a prerelease) and re-run `/check`.")
    sha = github_api.commit_sha_for_tag(entry.repoSlug, tag)

    schema_bytes = github_api.raw_file(entry.repoSlug, sha, entry.schemaFile)
    if schema_bytes is None:
        return _unverifiable(entry, f"Schema not found at `{entry.schemaFile}` in `{entry.repoSlug}` "
                                    f"at release `{tag}`. Check the `schemaFile` path in the package list.")
    schema = json.loads(schema_bytes)
    name = provider_name(entry.repoSlug, schema)
    if not PACKAGE_NAME.fullmatch(name):
        return _unverifiable(entry, _package_name_refused(name))
    publisher = str(schema.get("publisher", "")).strip()
    publisher_names = _load_publisher_names()
    if _publishes_as_pulumi(publisher, publisher_names):
        return _unverifiable(entry, _pulumi_publisher_refused(name, publisher))
    foreign = foreign_publisher(publisher, f"https://github.com/{entry.repoSlug}", publisher_names, owners or {})
    if foreign:
        return _unverifiable(entry, f"{foreign} A new package publishes under its own publisher. If "
                                    f"`{entry.repoSlug.split('/')[0]}` really publishes for `{publisher}`, a "
                                    f"maintainer adds the package by hand in a PR with "
                                    f"{IDENTITY_CHANGE_APPROVALS} approvals.")
    publisher_known = _publisher_known(publisher, publisher_names)
    schema_version = str(schema.get("version", "")).strip()
    schema_version_matches = _schema_version_matches(schema_version, tag)

    index = _doc_file(entry.repoSlug, sha, "docs/_index.md")
    install_doc = _doc_file(entry.repoSlug, sha, "docs/installation-configuration.md")
    docs = [d for d in (index, install_doc) if d is not None]

    with tempfile.TemporaryDirectory() as scratch:
        generated, generation_error = resourcedocsgen.generate_metadata(
            entry.repoSlug, entry.schemaFile, tag, name, into=Path(scratch))

    installs = sdk_install_probe.probe_installs(name, tag, schema)
    findings = doc_lint.find_issues(index.content if index else "")

    has_blocking_failure = any(r.blocking and r.result != "pass" for r in installs)
    green = bool(generated and not has_blocking_failure and index is not None and schema_version_matches)
    advisory_failure = any(not r.blocking and r.result not in ("pass", "absent") for r in installs)
    warnings = green and (advisory_failure or bool(findings) or (bool(publisher) and not publisher_known))

    return Manifest(
        repoSlug=entry.repoSlug,
        schemaFile=entry.schemaFile,
        providerName=name,
        version=Version(tag, sha),
        owner=entry.repoSlug.split("/")[0],
        installMatrix=installs,
        docLint=findings,
        green=green,
        warnings=warnings,
        generation=generated,
        docs=docs,
        generationError=generation_error,
        indexPresent=index is not None,
        publisher=publisher,
        publisherKnown=publisher_known,
        schemaVersion=schema_version,
        schemaVersionMatches=schema_version_matches,
    )


def _unverifiable_package(name: str, yaml_path: str, reason: str) -> Manifest:
    return Manifest(
        repoSlug="",
        schemaFile=yaml_path,
        providerName=name,
        version=Version("(none)", ""),
        owner="",
        installMatrix=[],
        docLint=[],
        green=False,
        generation=False,
        docs=[],
        error=reason,
    )


def _delisted(name: str, yaml_path: str, version: str) -> Manifest:
    return Manifest(
        repoSlug="",
        schemaFile=yaml_path,
        providerName=name,
        version=Version(version, ""),
        owner="",
        installMatrix=[],
        docLint=[],
        green=True,
        generation=True,
        docs=[],
        delisted=True,
    )


IDENTITY_FIELDS = ("publisher", "repo_url")


def _comparable(field_name: str, value: Any) -> str:
    text = str(value or "").strip()
    if field_name == "repo_url":
        return _github_slug(text) or text.lower()
    return text.lower()


def identity_changes(before: dict[str, Any] | None, after: dict[str, Any]) -> list[str]:
    if not before:
        return []
    return [f"`{name}`: `{before.get(name) or ''}` → `{after.get(name) or ''}`"
            for name in IDENTITY_FIELDS
            if _comparable(name, before.get(name)) != _comparable(name, after.get(name))]


def _automated_identity_change(name: str, changes: list[str]) -> str:
    listed = "; ".join(changes)
    return (f"This automated update changes who stands behind `{name}`: {listed}. An automated update may "
            "only move a package to a new version. When two repositories publish the same package name, "
            "each release overwrites the other's metadata. If the package really moved, a maintainer "
            "changes these fields in a reviewed PR first, and this update then applies cleanly.")


def _needs_approvals(name: str, changes: list[str], foreign: str | None, approvals: int) -> str:
    reasons = [f"This PR changes who stands behind `{name}`: {'; '.join(changes)}."] if changes else []
    reasons += [foreign] if foreign else []
    return (f"{' '.join(reasons)} That needs {IDENTITY_CHANGE_APPROVALS} approvals of the latest commit from "
            f"people with write access, and it has {approvals}. After the last approval, re-run this check.")


NEW_PACKAGE_APPROVALS = 1


def _automated_new_package(name: str, approvals: int) -> str:
    return (f"This automated update adds `{name}`, which isn't in the registry yet. A new package needs "
            f"{NEW_PACKAGE_APPROVALS} approval of the latest commit from a person with write access, and it has "
            f"{approvals}. After the approval, re-run this check.")


def verify_package_yaml(yaml_path: Path, repo_root: Path, before: dict[str, Any] | None = None,
                        automated: bool = False, approvals: int = 0,
                        owners: dict[str, set[str]] | None = None) -> Manifest:
    name = yaml_path.stem
    try:
        data = yaml.safe_load(yaml_path.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        return _unverifiable_package(name, str(yaml_path), f"`{yaml_path}` could not be read: {exc}.")

    name = str(data.get("name") or name).strip()
    version = str(data.get("version", "")).strip()
    if not version:
        return _unverifiable_package(name, str(yaml_path), f"`{yaml_path}` declares no `version`.")

    publisher = str(data.get("publisher", "")).strip()
    changes = identity_changes(before, data)
    if changes and automated:
        return _unverifiable_package(name, str(yaml_path), _automated_identity_change(name, changes))
    publisher_names = _load_publisher_names()
    foreign = foreign_publisher(publisher, str(data.get("repo_url") or ""), publisher_names, owners or {})
    if foreign and automated:
        return _unverifiable_package(name, str(yaml_path),
                                     f"{foreign} An automated update may not publish under another owner's "
                                     "publisher.")
    if (changes or foreign) and approvals < IDENTITY_CHANGE_APPROVALS:
        return _unverifiable_package(name, str(yaml_path), _needs_approvals(name, changes, foreign, approvals))
    if not before and automated and approvals < NEW_PACKAGE_APPROVALS:
        return _unverifiable_package(name, str(yaml_path), _automated_new_package(name, approvals))
    if data.get("deprecated"):
        return _delisted(name, str(yaml_path), version)

    repo = _github_slug(str(data.get("repo_url") or ""))
    if _publishes_as_pulumi(publisher, publisher_names) and repo in _community_repos(repo_root):
        return _unverifiable_package(name, str(yaml_path), _pulumi_publisher_refused(name, publisher))
    publisher_known = _publisher_known(publisher, publisher_names)

    index_path = repo_root / "themes/default/content/registry/packages" / name / "_index.md"
    try:
        text = index_path.read_text()
    except OSError:
        return _unverifiable_package(name, str(yaml_path),
                                     f"No landing page at `{index_path.relative_to(repo_root)}`. It is the "
                                     "package's front page in the registry, so it is required.")
    index = DocFile("_index.md", text.count("\n") + 1, text)

    findings = doc_lint.find_issues(index.content)

    green = bool(publisher_known)
    warnings = green and (bool(findings) or bool(changes))

    return Manifest(
        repoSlug="",
        schemaFile=str(data.get("schema_file_url") or yaml_path),
        providerName=name,
        version=Version(version, ""),
        owner=publisher,
        installMatrix=[],
        docLint=findings,
        green=green,
        warnings=warnings,
        generation=True,
        docs=[index],
        publisher=publisher,
        publisherKnown=publisher_known,
        docSourceURL="",
        identityChanges=changes,
    )
