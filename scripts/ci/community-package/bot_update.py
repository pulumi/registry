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
