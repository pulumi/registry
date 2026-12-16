from __future__ import annotations

import re
from typing import Any

PACKAGE_YAML = re.compile(r"themes/default/data/registry/packages/(?P<name>[a-z0-9][a-z0-9-]*)\.yaml")
PACKAGE_PAGE = re.compile(r"themes/default/content/registry/packages/(?P<name>[a-z0-9][a-z0-9-]*)/"
                          r"(?P<page>_index|installation-configuration)\.md")
MAX_FILES = 3


def _refusal_for(change: dict[str, Any]) -> tuple[str | None, str | None]:
    filename = str(change.get("filename") or "")
    status = str(change.get("status") or "")
    if match := PACKAGE_YAML.fullmatch(filename):
        if status != "modified":
            return None, f"`{filename}` is {status or 'changed'}; only an existing package's YAML may change"
        return match["name"], None
    if match := PACKAGE_PAGE.fullmatch(filename):
        allowed = {"modified", "added"} if match["page"] == "installation-configuration" else {"modified"}
        if status not in allowed:
            return None, f"`{filename}` is {status or 'changed'}"
        return match["name"], None
    return None, f"`{filename}` is not a package version file"


def auto_approve_refusal(files: list[dict[str, Any]]) -> str | None:
    """Return why a bot PR changing these files needs a person, or None if it is a plain version update."""
    if not files:
        return "the PR changes no files"
    if len(files) > MAX_FILES:
        return f"the PR changes {len(files)} files; a version update changes at most {MAX_FILES}"
    names: set[str] = set()
    has_yaml = False
    for change in files:
        name, refusal = _refusal_for(change)
        if refusal:
            return refusal
        assert name is not None
        names.add(name)
        has_yaml = has_yaml or bool(PACKAGE_YAML.fullmatch(str(change.get("filename"))))
    if len(names) > 1:
        return "the PR changes more than one package: " + ", ".join(sorted(names))
    if not has_yaml:
        return "the PR doesn't change the package's YAML"
    return None


def package_yaml_path(files: list[dict[str, Any]]) -> str | None:
    """The package YAML a version update changes, once `auto_approve_refusal` has passed the files."""
    for change in files:
        filename = str(change.get("filename") or "")
        if PACKAGE_YAML.fullmatch(filename):
            return filename
    return None


# The only fields a version update rewrites. A change to any other field waits for a maintainer.
VERSION_FIELDS = frozenset({"version", "schema_file_url", "updated_on"})
VERSION = re.compile(r"v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
                     r"(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?")
FIELD_NAME = re.compile(r"[a-z][a-z0-9_]*")
SCHEMA_URL = re.compile(r"https://[A-Za-z0-9.-]+(/[A-Za-z0-9._~%+-]+)+")
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


def _shown_field(name: str) -> str:
    return f"`{name}`" if FIELD_NAME.fullmatch(name) else "a field with an unusual name"


def _version_swaps(before: str, after: str) -> set[tuple[str, str]]:
    return {(before, after), (before.removeprefix("v"), after.removeprefix("v"))}


def _segment_moves_with_version(old: str, new: str, swaps: set[tuple[str, str]]) -> bool:
    if old == new:
        return True
    if COMMIT_SHA.fullmatch(old) and COMMIT_SHA.fullmatch(new):
        return True
    return any(was and old.replace(was, now) == new for was, now in swaps)


def _schema_url_refusal(before: str, after: str, swaps: set[tuple[str, str]]) -> str | None:
    if not SCHEMA_URL.fullmatch(after):
        return "the new `schema_file_url` isn't a plain https URL"
    old_parts, new_parts = before.split("/"), after.split("/")
    if len(old_parts) != len(new_parts) or old_parts[:3] != new_parts[:3]:
        return "`schema_file_url` moved to a different host or path"
    if not all(_segment_moves_with_version(o, n, swaps) for o, n in zip(old_parts[3:], new_parts[3:])):
        return "`schema_file_url` changed more than the version in its path"
    return None


def _updated_on_refusal(before: Any, after: Any) -> str | None:
    if not isinstance(after, int) or isinstance(after, bool):
        return "`updated_on` isn't a timestamp"
    if isinstance(before, int) and after < before:
        return "`updated_on` moved backwards"
    return None


def _same(before: dict[Any, Any], after: dict[Any, Any], key: Any) -> bool:
    if (key in before) != (key in after):
        return False
    old, new = before.get(key), after.get(key)
    return type(old) is type(new) and old == new


def field_refusal(before: Any, after: Any) -> str | None:
    """Return why this change to a package's YAML needs a person, or None if it only moves the version."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        return "the package's YAML couldn't be read as a mapping"
    changed = sorted(str(k) for k in set(before) | set(after) if not _same(before, after, k))
    others = [name for name in changed if name not in VERSION_FIELDS]
    if others:
        return "the update changes " + ", ".join(_shown_field(name) for name in others)

    version = after.get("version")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        return "the new `version` isn't a semantic version"
    old_version = before.get("version")
    swaps = _version_swaps(old_version, version) if isinstance(old_version, str) else set()

    if "schema_file_url" in changed:
        if "version" not in changed:
            return "`schema_file_url` changed without a new `version`"
        old_url, new_url = before.get("schema_file_url"), after.get("schema_file_url")
        if not isinstance(old_url, str) or not isinstance(new_url, str):
            return "`schema_file_url` was added, removed or isn't text"
        if refusal := _schema_url_refusal(old_url, new_url, swaps):
            return refusal
    if "updated_on" in changed:
        return _updated_on_refusal(before.get("updated_on"), after.get("updated_on"))
    return None
