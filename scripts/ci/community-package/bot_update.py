from __future__ import annotations

import re
import time
import urllib.parse
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from markdown_it.token import Token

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


# Front matter keys a version update may change on a landing page; every other key must stay as it was.
PAGE_CHANGEABLE_KEYS = frozenset({"title", "meta_desc", "edit_url"})
# Keys a newly added page may set, and the layouts it may use.
PAGE_NEW_KEYS = PAGE_CHANGEABLE_KEYS | {"layout"}
PAGE_NEW_LAYOUTS = frozenset({"package", "installation", "overview"})
EDIT_URL = re.compile(r"https://github\.com/[A-Za-z0-9._~%+/-]+")
FRONT_MATTER_KEY = re.compile(r"(?P<key>[^\s#:][^:]*):")
# A Markdown link, image or reference definition target: `](target` or `[label]: target`.
LINK_TARGET = re.compile(r"\]\(\s*<?(?P<inline>[^\s)>]*)|^\s{0,3}\[[^\]]+\]:\s*<?(?P<ref>\S*?)>?(\s|$)")
SAFE_TARGET = re.compile(r"(https?://|mailto:)[^\s&\\]*|[#/.?]?[A-Za-z0-9._~%+/#?=-]*")
SCRIPT_SCHEME = re.compile(r"(java|vb)script\s*:|data\s*:\s*text/html", re.IGNORECASE)
# A character reference. Hugo's Markdown renderer can decode one inside a link target more than once, so a
# line that gains one waits for a person.
CHARACTER_REFERENCE = re.compile(r"&(#|[A-Za-z][A-Za-z0-9]*;)")
# A script or data scheme anywhere in a line, read with backslash escapes removed.
ANY_SCRIPT_SCHEME = re.compile(r"(java|vb)script:|(?<![a-z])data:", re.IGNORECASE)
# An attribute block (`{#id}`, `{.class}`, `{key=value}`), which Hugo applies to a heading of any form. Any
# attribute in a block at the end of a line counts, not just the first one.
ATTRIBUTE_BLOCK = re.compile(r"\{\s*([#.][\w-]|[\w-]+\s*=)|\{[^{}]*(=|[#.][\w-])[^{}]*\}[\s#]*$")
SAFE_DESTINATION = re.compile(r"(https?://|mailto:)\S*|[^:/?#]*([/?#].*)?", re.IGNORECASE | re.DOTALL)
STRIPPED_FROM_URLS = re.compile(r"[\x00-\x20\x7f]")


def _split_page(text: str) -> tuple[str, str] | None:
    """The page's front matter and body, or None if it doesn't open with a `---` block."""
    lines = text.split("\n")
    if not lines or lines[0].rstrip("\r") != "---":
        return None
    for i, line in enumerate(lines[1:], start=1):
        if line.rstrip("\r") == "---":
            return "\n".join(lines[1:i]), "\n".join(lines[i + 1:])
    return None


def _front_matter(text: str) -> dict[Any, Any] | None:
    keys = [m["key"] for line in text.split("\n") if (m := FRONT_MATTER_KEY.match(line))]
    if len(keys) != len(set(keys)):
        return None
    try:
        parsed = yaml.safe_load(text) if text.strip() else {}
    except yaml.YAMLError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _unsafe_line(line: str) -> bool:
    if PAGE_MARKUP.search(line) or SCRIPT_SCHEME.search(line) or CHARACTER_REFERENCE.search(line):
        return True
    if ANY_SCRIPT_SCHEME.search(line.replace("\\", "")) or ATTRIBUTE_BLOCK.search(line):
        return True
    for match in LINK_TARGET.finditer(line):
        target = match["inline"] if match["inline"] is not None else match["ref"]
        if target and not SAFE_TARGET.fullmatch(target):
            return True
    return False


def _tokens(tokens: list[Token]) -> list[Token]:
    flat: list[Token] = []
    for token in tokens:
        flat.append(token)
        flat.extend(_tokens(token.children or []))
    return flat


def _unsafe_destinations(body: str) -> list[str]:
    """Link and image targets, as a CommonMark parser decodes them, that aren't http(s), mailto or relative."""
    # Imported here so the community package check, which shares this module, doesn't need it installed.
    from markdown_it import MarkdownIt

    parser = MarkdownIt("commonmark")
    parser.validateLink = lambda url: True  # type: ignore[method-assign]
    unsafe: list[str] = []
    for token in _tokens(parser.parse(body)):
        if token.type == "html_block" or token.type == "html_inline":
            unsafe.append(token.content)
        target = token.attrs.get("href") if token.type == "link_open" else token.attrs.get("src")
        if token.type in ("link_open", "image") and isinstance(target, str):
            decoded = STRIPPED_FROM_URLS.sub("", urllib.parse.unquote(target))
            if not SAFE_DESTINATION.fullmatch(decoded) or CHARACTER_REFERENCE.search(decoded) or "\\" in decoded:
                unsafe.append(target)
    return unsafe


SHORTCODE = re.compile(r"\{\{[<%]")
SHORTCODE_TAG = re.compile(r"\{\{(?P<delim>[<%])\s*(?P<close>/)?\s*(?P<name>[\w./-]+)(?P<rest>.*?)(?P=delim)\}\}")


def _segments(lines: list[str]) -> list[tuple[int, int]]:
    """The runs of lines between shortcode lines, as (start, end). Hugo renders a shortcode's inner text on
    its own, so a fence can't run from one side of a shortcode to the other."""
    runs: list[tuple[int, int]] = []
    start = 0
    for i, line in enumerate(lines + ["{{<"]):
        if SHORTCODE.search(line):
            if i > start:
                runs.append((start, i))
            start = i + 1
    return runs


def _raw_lines(lines: list[str]) -> set[int]:
    """Lines whose innermost enclosing shortcode is a `{{< >}}` one. Hugo doesn't read that inner text as
    Markdown unless the template asks it to, so a fence there is no code block."""
    closed = {m["name"] for line in lines for m in SHORTCODE_TAG.finditer(line) if m["close"]}
    stack: list[tuple[str, str]] = []
    raw: set[int] = set()
    for i, line in enumerate(lines):
        if stack and stack[-1][1] == "<" and not SHORTCODE.search(line):
            raw.add(i)
        for m in SHORTCODE_TAG.finditer(line):
            if m["close"]:
                names = [name for name, _ in stack]
                if m["name"] in names:
                    del stack[len(names) - 1 - names[::-1].index(m["name"]):]
            elif m["name"] in closed and not m["rest"].rstrip().endswith("/"):
                stack.append((m["name"], m["delim"]))
    return raw


def _line_contexts(body: str) -> list[str]:
    """Whether each line of the body is a shortcode, raw shortcode text, code, or text, reading each run
    between shortcodes as its own CommonMark document."""
    from markdown_it import MarkdownIt

    lines = body.split("\n")
    contexts = ["shortcode"] * len(lines)
    for start, end in _segments(lines):
        contexts[start:end] = ["text"] * (end - start)
        for token in MarkdownIt("commonmark").parse("\n".join(lines[start:end])):
            if token.type in ("fence", "code_block") and token.map:
                first, last = token.map
                contexts[start + first:start + last] = ["code"] * (last - first)
    for i in _raw_lines(lines):
        contexts[i] = "raw"
    return contexts


def _unsafe_items(body: str) -> dict[str, int]:
    """Every line that looks unsafe, fenced or not, keyed by whether it is code, and every unsafe destination
    the parser finds, in the whole body and in each run between shortcodes. Keying lines by where they sit means
    a line that was already in a code block counts as new once it's moved out of one."""
    lines = body.split("\n")
    items = [f"{context}:{line}" for line, context in zip(lines, _line_contexts(body)) if _unsafe_line(line)]
    items += _unsafe_destinations(body)
    for start, end in _segments(lines):
        items += ["run:" + item for item in _unsafe_destinations("\n".join(lines[start:end]))]
    counts: dict[str, int] = {}
    for item in items:
        counts[item] = counts.get(item, 0) + 1
    return counts


def page_refusal(filename: str, before: str | None, after: str) -> str | None:
    """Return why this change to a landing page needs a person, or None if it is safe to publish unreviewed.

    Only `title`, `meta_desc` and `edit_url` may change in the front matter, and the body may not gain HTML,
    a shortcode, or a link whose target isn't http(s), mailto or relative. Lines in code fences count too,
    so a fence the check reads differently from Hugo can't hide anything. Every line is checked on its own,
    whatever Markdown it belongs to, so a line that gains a character reference, a script or data scheme, or
    an attribute block waits for a person too.
    """
    new = _split_page(after)
    old = _split_page(before) if before is not None else None
    if new is None or (before is not None and old is None):
        return f"`{filename}` doesn't open with a front matter block"
    new_fm = _front_matter(new[0])
    old_fm = _front_matter(old[0]) if old is not None else {}
    if new_fm is None or old_fm is None:
        return f"`{filename}` has front matter that couldn't be read or repeats a key"
    if old is None:
        extra = sorted(str(k) for k in new_fm if k not in PAGE_NEW_KEYS)
        layout = new_fm.get("layout", "package")
        if extra or not (isinstance(layout, str) and layout in PAGE_NEW_LAYOUTS):
            return f"`{filename}` is a new page with front matter beyond the usual keys"
    else:
        changed = sorted(str(k) for k in set(old_fm) | set(new_fm)
                         if k not in PAGE_CHANGEABLE_KEYS and not _same(old_fm, new_fm, k))
        if changed:
            return f"`{filename}` changes its front matter: " + ", ".join(_shown_field(k) for k in changed)
    for key in ("title", "meta_desc"):
        if key in new_fm and not isinstance(new_fm[key], str):
            return f"`{filename}` has a `{key}` that isn't text"
    if "edit_url" in new_fm and not (isinstance(new_fm["edit_url"], str) and EDIT_URL.fullmatch(new_fm["edit_url"])):
        return f"`{filename}` has an `edit_url` that isn't a GitHub link"
    old_unsafe = _unsafe_items(old[1]) if old is not None else {}
    for item, count in _unsafe_items(new[1]).items():
        if count > old_unsafe.get(item, 0):
            return f"`{filename}` adds HTML, a Hugo shortcode or a link that isn't http(s), mailto or relative"
    return None


def page_paths(files: list[dict[str, Any]]) -> list[tuple[str, bool]]:
    """The landing pages a version update changes, each with whether it is newly added."""
    return [(str(f.get("filename")), f.get("status") == "added")
            for f in files if PACKAGE_PAGE.fullmatch(str(f.get("filename") or ""))]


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
    if new_parts[2] == PINNED_HOST and old_parts[3:PINNED_SEGMENT] != new_parts[3:PINNED_SEGMENT]:
        return "`schema_file_url` moved to a different repository"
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


# How far ahead of the check's clock `updated_on` may be, for clock skew between the bot and the runner.
UPDATED_ON_SLACK = 2 * 24 * 60 * 60


def _updated_on_refusal(before: Any, after: Any, now: float) -> str | None:
    if not isinstance(after, int) or isinstance(after, bool):
        return "`updated_on` isn't a timestamp"
    if isinstance(before, int) and after < before:
        return "`updated_on` moved backwards"
    if after > now + UPDATED_ON_SLACK:
        return "`updated_on` is in the future"
    return None


def _version_key(version: str) -> tuple[tuple[int, int, int], bool, list[tuple[int, int, str]]]:
    """Semantic version precedence: the core, then a release above its prereleases, then each identifier."""
    match = VERSION.fullmatch(version)
    assert match is not None
    pre = match[4][1:].split(".") if match[4] else []
    # Numeric identifiers sort numerically and below alphanumeric ones.
    ids = [(0, int(i), "") if i.isdigit() else (1, 0, i) for i in pre]
    return (int(match[1]), int(match[2]), int(match[3])), match[4] is None, ids


def _version_refusal(before: Any, after: str) -> str | None:
    if not isinstance(before, str) or not VERSION.fullmatch(before):
        return "the old `version` isn't a semantic version"
    if _version_key(after) < _version_key(before):
        return "the new `version` is older than the old one"
    if before.removeprefix("v") == after.removeprefix("v"):
        return "`version` changed without a new version number"
    return None


def _same(before: dict[Any, Any], after: dict[Any, Any], key: Any) -> bool:
    if (key in before) != (key in after):
        return False
    old, new = before.get(key), after.get(key)
    return type(old) is type(new) and old == new


def field_refusal(before: Any, after: Any, tag_commit: TagCommit | None = None,
                  now: float | None = None) -> str | None:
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
    if "version" in changed and (refusal := _version_refusal(old_version, version)):
        return refusal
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
        return _updated_on_refusal(before.get("updated_on"), after.get("updated_on"),
                                   time.time() if now is None else now)
    return None


# A version update rewrites only these top-level lines, each a plain one-line `key: value`.
VERSION_LINE = re.compile(r"(?P<key>version|schema_file_url|updated_on):(?P<value>.*)")
PLAIN_VALUE = re.compile(r" [A-Za-z0-9][A-Za-z0-9._~%+:/-]*")
UPDATED_ON_VALUE = re.compile(r" [0-9]{9,11}")


def _other_lines(text: str) -> list[str] | None:
    """The file's lines without its version lines, or None if a version line isn't plain or repeats."""
    others: list[str] = []
    seen: set[str] = set()
    for line in text.split("\n"):
        match = VERSION_LINE.fullmatch(line)
        if match is None:
            others.append(line)
            continue
        value_form = UPDATED_ON_VALUE if match["key"] == "updated_on" else PLAIN_VALUE
        if match["key"] in seen or not value_form.fullmatch(match["value"]):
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


CHECK_WORKFLOW_PATH = ".github/workflows/auto-approve-for-auto-merge.yml"
PR_WORKFLOW_PATH = ".github/workflows/pull-request.yml"
PUBLISH_JOB = "Check published packages"


def _latest_run(runs: Any, path: str, head_sha: str) -> dict[str, Any] | None:
    candidates = [run for run in (runs or {}).get("workflow_runs", []) if isinstance(run, dict)
                  and str(run.get("path") or "").split("@")[0] == path and run.get("head_sha") == head_sha
                  and run.get("event") == "pull_request"] if isinstance(runs, dict) else []
    return max(candidates, key=lambda run: (int(run.get("run_number") or 0), int(run.get("run_attempt") or 0)),
               default=None)


def publish_check_run(runs: Any, head_sha: str, trigger: Any = None) -> tuple[int | None, str | None]:
    """The pull request workflow run whose check-publish job to read, or why the approver should wait.

    Both the bot update check and the pull request workflow start the approver when they finish, so whichever
    finishes first finds the other still running and leaves the approval to the second. `trigger` is the run
    that started the approver, as the event reports it: it stands in for the API's copy, which can lag behind.
    """
    if isinstance(runs, dict) and isinstance(trigger, dict) and type(trigger.get("id")) is int:
        others = [run for run in runs.get("workflow_runs", []) if not (isinstance(run, dict)
                                                                       and run.get("id") == trigger["id"])]
        runs = {**runs, "workflow_runs": [*others, trigger]}
    check, pr_run = _latest_run(runs, CHECK_WORKFLOW_PATH, head_sha), _latest_run(runs, PR_WORKFLOW_PATH, head_sha)
    if check is None or check.get("status") != "completed":
        return None, "the bot update check hasn't finished at this commit"
    if check.get("conclusion") != "success":
        return None, "the bot update check didn't pass at this commit"
    if pr_run is None or pr_run.get("status") != "completed":
        return None, "the pull request workflow hasn't finished at this commit"
    if pr_run.get("conclusion") != "success":
        return None, "the pull request workflow didn't pass at this commit"
    run_id = pr_run.get("id")
    if type(run_id) is not int:
        return None, "the pull request workflow run has no id"
    return run_id, None


def publish_check_refusal(jobs: Any) -> str | None:
    """Why check-publish, in a finished pull request workflow run, doesn't let the approver approve."""
    found = [job for job in (jobs or {}).get("jobs", []) if isinstance(job, dict)
             and job.get("name") == PUBLISH_JOB] if isinstance(jobs, dict) else []
    if len(found) != 1:
        return f"the pull request workflow has {len(found)} `{PUBLISH_JOB}` jobs; expected 1"
    if found[0].get("conclusion") != "success":
        return f"`{PUBLISH_JOB}` didn't pass at this commit"
    return None


def pulls_updated_since(fetch_page: Callable[[int], Any], cutoff: str, max_pages: int = 30) -> list[Any]:
    """Every pull request updated at or after `cutoff` (an ISO 8601 UTC time), reading pages of the pulls API,
    newest update first, until one ends before the cutoff."""
    pulls: list[Any] = []
    for page in range(1, max_pages + 1):
        batch = fetch_page(page)
        if not isinstance(batch, list):
            raise ValueError(f"page {page} of pull requests isn't a list")
        recent = [pr for pr in batch if isinstance(pr, dict) and str(pr.get("updated_at") or "") >= cutoff]
        pulls += recent
        if len(recent) < len(batch) or not batch:
            return pulls
    raise ValueError(f"more than {max_pages} pages of pull requests were updated since {cutoff}")


def all_pages(fetch_page: Callable[[int], Any], per_page: int = 100, max_pages: int = 50) -> list[Any]:
    """Every item of a list endpoint, reading `page=1, 2, ...` until a page comes back short."""
    items: list[Any] = []
    for page in range(1, max_pages + 1):
        batch = fetch_page(page)
        if not isinstance(batch, list):
            raise ValueError(f"page {page} isn't a list")
        items += batch
        if len(batch) < per_page:
            return items
    raise ValueError(f"more than {max_pages} pages")


def unexpected_approvals(pulls: Any, reviews: dict[int, Any], app_login: str) -> list[str]:
    """Approvals by the approver app on anything but an open bot update PR, one line each."""
    found: list[str] = []
    for pr in pulls if isinstance(pulls, list) else []:
        if not isinstance(pr, dict) or type(pr.get("number")) is not int:
            continue
        number = pr["number"]
        is_bot_update = ((pr.get("user") or {}).get("login") == BOT_LOGIN
                         and str((pr.get("head") or {}).get("ref") or "").endswith(BOT_BRANCH_SUFFIX)
                         and (pr.get("base") or {}).get("ref") == BASE_BRANCH)
        for review in reviews.get(number) or []:
            if (isinstance(review, dict) and (review.get("user") or {}).get("login") == app_login
                    and review.get("state") == "APPROVED" and not is_bot_update):
                found.append(f"#{number} by {(pr.get('user') or {}).get('login')} on "
                             f"{(pr.get('head') or {}).get('ref')}")
                break
    return found
