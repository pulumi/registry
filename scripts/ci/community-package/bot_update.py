from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

PACKAGE_YAML = re.compile(r"themes/default/data/registry/packages/(?P<name>[a-z0-9][a-z0-9-]*)\.yaml")
PACKAGE_PAGE = re.compile(r"themes/default/content/registry/packages/(?P<name>[a-z0-9][a-z0-9-]*)/"
                          r"(?P<page>_index|installation-configuration)\.md")
MAX_FILES = 3
# Raw HTML (tags, comments, doctype) or a Hugo shortcode in an added page line.
PAGE_MARKUP = re.compile(r"<[A-Za-z!/?]|\{\{[<%]")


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
    for change in files:
        if refusal := _page_markup_refusal(change):
            return refusal
    return None


def _page_markup_refusal(change: dict[str, Any]) -> str | None:
    filename = str(change.get("filename") or "")
    if not PACKAGE_PAGE.fullmatch(filename):
        return None
    patch = change.get("patch")
    if not isinstance(patch, str):
        return f"GitHub didn't return the diff of `{filename}`, so its new lines couldn't be checked"
    for line in patch.split("\n"):
        if line.startswith("+") and PAGE_MARKUP.search(line):
            return f"`{filename}` adds HTML or a Hugo shortcode"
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


# Looks up the commit a tag points to in a GitHub repository: (owner/repo, tag) -> SHA, or None.
TagCommit = Callable[[str, str], str | None]
# A schema URL pinned to a commit names it here: https://raw.githubusercontent.com/<owner>/<repo>/<sha>/...
PINNED_HOST, PINNED_SEGMENT = "raw.githubusercontent.com", 5
# The tag a pinned package's release workflow puts on the commit it publishes the schema from.
PINNED_TAG = "sdk/go/v{version}"


def _segment_moves_with_version(old: str, new: str, swaps: set[tuple[str, str]]) -> bool:
    return old == new or any(was and old.replace(was, now) == new for was, now in swaps)


def _pinned_commit(old_parts: list[str], new_parts: list[str]) -> str | None:
    """The new commit if the URL only re-pins a raw.githubusercontent.com ref from one commit to another."""
    i = PINNED_SEGMENT
    if len(new_parts) <= i or new_parts[2] != PINNED_HOST or old_parts[3:i] != new_parts[3:i]:
        return None
    old, new = old_parts[i], new_parts[i]
    return new if old != new and COMMIT_SHA.fullmatch(old) and COMMIT_SHA.fullmatch(new) else None


def _schema_url_refusal(before: str, after: str, swaps: set[tuple[str, str]], version: str,
                        tag_commit: TagCommit | None) -> str | None:
    if not SCHEMA_URL.fullmatch(after):
        return "the new `schema_file_url` isn't a plain https URL"
    old_parts, new_parts = before.split("/"), after.split("/")
    if len(old_parts) != len(new_parts) or old_parts[:3] != new_parts[:3]:
        return "`schema_file_url` moved to a different host or path"
    pinned = _pinned_commit(old_parts, new_parts)
    if not all(_segment_moves_with_version(o, n, swaps) or (i == PINNED_SEGMENT and pinned)
               for i, (o, n) in enumerate(zip(old_parts, new_parts)) if i >= 3):
        return "`schema_file_url` changed more than the version in its path"
    if pinned:
        slug = "/".join(new_parts[3:PINNED_SEGMENT])
        tag = PINNED_TAG.format(version=version.removeprefix("v"))
        if tag_commit is None or tag_commit(slug, tag) != pinned:
            return f"the commit `schema_file_url` is pinned to isn't the one tagged `{tag}`"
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


def field_refusal(before: Any, after: Any, tag_commit: TagCommit | None = None) -> str | None:
    """Return why this change to a package's YAML needs a person, or None if it only moves the version.

    `tag_commit` checks a schema URL pinned to a commit against the release tag for the new version;
    without it, a re-pinned commit is left for a person.
    """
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
        if refusal := _schema_url_refusal(old_url, new_url, swaps, version, tag_commit):
            return refusal
    if "updated_on" in changed:
        return _updated_on_refusal(before.get("updated_on"), after.get("updated_on"))
    return None


# A version update rewrites only these top-level lines, each a plain one-line `key: value`.
VERSION_LINE = re.compile(r"(?P<key>version|schema_file_url|updated_on):(?P<value>.*)")
PLAIN_VALUE = re.compile(r" [A-Za-z0-9][A-Za-z0-9._~%+:/-]*")


def _other_lines(text: str) -> list[str] | None:
    """The file's lines without its version lines, or None if a version line isn't plain or repeats."""
    others: list[str] = []
    seen: set[str] = set()
    for line in text.split("\n"):
        match = VERSION_LINE.fullmatch(line)
        if match is None:
            others.append(line)
            continue
        if match["key"] in seen or not PLAIN_VALUE.fullmatch(match["value"]):
            return None
        seen.add(match["key"])
    return others


def line_refusal(before: str, after: str) -> str | None:
    """Return why this change to a package's YAML text needs a person, or None if only version lines changed.

    The site build reads the file with other YAML libraries than this check, so the text must also show
    that nothing outside `version`, `schema_file_url` and `updated_on` changed.
    """
    old, new = _other_lines(before), _other_lines(after)
    if new is None:
        return "`version`, `schema_file_url` or `updated_on` isn't a single plain line"
    if old != new:
        return "a line other than `version`, `schema_file_url` or `updated_on` changed"
    return None


BOT_LOGIN = "pulumi-bot"
BOT_BRANCH_SUFFIX = "/publish-metadata"
BASE_BRANCH = "master"


def bot_pull_request(pulls: Any, head_sha: str, repo: str) -> tuple[int, str] | str:
    """Return the number and base commit of the one open bot update PR at head_sha, or why there isn't one."""
    if not COMMIT_SHA.fullmatch(head_sha):
        return "the run didn't name a commit"
    matches = [pr for pr in pulls if isinstance(pr, dict) and (pr.get("head") or {}).get("sha") == head_sha] \
        if isinstance(pulls, list) else []
    if len(matches) != 1:
        return f"{len(matches)} open pull requests are at the checked commit; expected 1"
    pr = matches[0]
    head, base = pr.get("head") or {}, pr.get("base") or {}
    number, base_sha = pr.get("number"), base.get("sha")
    if pr.get("state") != "open":
        return "the pull request isn't open"
    if (pr.get("user") or {}).get("login") != BOT_LOGIN:
        return f"the pull request wasn't opened by {BOT_LOGIN}"
    if (head.get("repo") or {}).get("full_name") != repo:
        return "the pull request's branch isn't in this repository"
    if not str(head.get("ref") or "").endswith(BOT_BRANCH_SUFFIX):
        return f"the pull request's branch doesn't end in {BOT_BRANCH_SUFFIX}"
    if base.get("ref") != BASE_BRANCH:
        return f"the pull request doesn't target {BASE_BRANCH}"
    if type(number) is not int or number <= 0 or not COMMIT_SHA.fullmatch(str(base_sha or "")):
        return "the pull request's number or base commit is missing"
    return number, str(base_sha)
