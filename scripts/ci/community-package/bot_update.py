from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

PACKAGE_YAML = re.compile(r"themes/default/data/registry/packages/(?P<name>[a-z0-9][a-z0-9-]*)\.yaml")
PACKAGE_PAGE = re.compile(r"themes/default/content/registry/packages/(?P<name>[a-z0-9][a-z0-9-]*)/"
                          r"(?P<page>_index|installation-configuration)\.md")
MAX_FILES = 3
PACKAGE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
VERSION = re.compile(r"v?[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.+-]+)?")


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


def update_refusal(root: Path, package: str, version: str) -> str | None:
    """Return why the files generated for one package can't be used as they are, or None if they can."""
    if not PACKAGE_NAME.fullmatch(package):
        return f"`{package}` is not a package name"
    if not VERSION.fullmatch(version):
        return f"`{version}` is not a version"
    paths: list[str] = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            return f"`{path.relative_to(root).as_posix()}` is not a regular file"
        if path.is_file():
            paths.append(path.relative_to(root).as_posix())
    if not paths:
        return "no files were generated"
    if len(paths) > MAX_FILES:
        return f"{len(paths)} files were generated; a version update changes at most {MAX_FILES}"
    has_yaml = False
    for filename in paths:
        match = PACKAGE_YAML.fullmatch(filename) or PACKAGE_PAGE.fullmatch(filename)
        if not match:
            return f"`{filename}` is not a package version file"
        if match["name"] != package:
            return f"`{filename}` is not a file of the package `{package}`"
        has_yaml = has_yaml or bool(PACKAGE_YAML.fullmatch(filename))
    if not has_yaml:
        return "the package's YAML was not generated"
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: bot_update.py DIR PACKAGE VERSION", file=sys.stderr)
        return 2
    root, package, version = argv
    refusal = update_refusal(Path(root), package, version)
    if refusal:
        print(f"::error::Not publishing {package}@{version}: {refusal}.")
        return 1
    print(f"The files generated for {package}@{version} are the ones a version update changes.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
