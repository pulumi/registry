from __future__ import annotations

import base64
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

FACT_SHEET_MARKER = "<!-- community-package-fact-sheet -->"
FACT_SHEET_AUTHOR = "github-actions[bot]"

TIMEOUT_SECONDS = 30
ATTEMPTS = 4
TRANSIENT_STATUSES = frozenset({500, 502, 503, 504})
NOT_FOUND = 404


def repo() -> str:
    return os.environ.get("REPO") or os.environ["GITHUB_REPOSITORY"]


def _retryable(req: urllib.request.Request, error: OSError | http.client.HTTPException) -> bool:
    if req.get_method() != "GET":
        return False
    if isinstance(error, urllib.error.HTTPError):
        return error.code in TRANSIENT_STATUSES
    return isinstance(error, (TimeoutError, ConnectionError, urllib.error.URLError,
                              http.client.HTTPException))


def _read(req: urllib.request.Request) -> bytes:
    for attempt in range(ATTEMPTS):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
                return bytes(resp.read())
        except (OSError, http.client.HTTPException) as e:
            if attempt == ATTEMPTS - 1 or not _retryable(req, e):
                raise
            print(f"{req.full_url}: {e}; retrying", file=sys.stderr)
            time.sleep(2 ** attempt)
    raise AssertionError("the last attempt returns or raises")


def request(path: str, method: str = "GET", body: dict[str, Any] | None = None) -> Any:
    encoded = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"https://api.github.com{path}", data=encoded, method=method)
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Accept", "application/vnd.github+json")
    if encoded is not None:
        req.add_header("Content-Type", "application/json")
    payload = _read(req)
    return json.loads(payload) if payload else None


def raw_file(slug: str, ref: str, path: str) -> bytes | None:
    url = f"https://raw.githubusercontent.com/{slug}/{ref}/{path}"
    try:
        return _read(urllib.request.Request(url))
    except urllib.error.HTTPError as e:
        if e.code == NOT_FOUND:
            return None
        raise


def latest_release_tag(slug: str) -> str | None:
    try:
        return str(request(f"/repos/{slug}/releases/latest")["tag_name"])
    except urllib.error.HTTPError as e:
        if e.code == NOT_FOUND:
            return None
        raise


ANNOTATED_TAG = "tag"


def commit_sha_for_tag(slug: str, tag: str) -> str:
    ref = request(f"/repos/{slug}/git/refs/tags/{tag}")["object"]
    if ref["type"] == ANNOTATED_TAG:
        return str(request(f"/repos/{slug}/git/tags/{ref['sha']}")["object"]["sha"])
    return str(ref["sha"])


def file_content_at(slug: str, path: str, ref: str) -> str:
    encoded = request(f"/repos/{slug}/contents/{path}?ref={ref}")["content"]
    return base64.b64decode(encoded).decode()


def pull_request(pr: int) -> dict[str, Any]:
    return dict(request(f"/repos/{repo()}/pulls/{pr}"))


def pull_request_head(pr: int) -> tuple[str, str]:
    pull = pull_request(pr)
    return str(pull["user"]["login"]), str(pull["head"]["sha"])


def is_first_party(pull: dict[str, Any]) -> bool:
    head_repo = (pull["head"].get("repo") or {}).get("full_name")
    return bool(head_repo) and head_repo == pull["base"]["repo"]["full_name"]


def pull_request_is_first_party(pr: int) -> bool:
    return is_first_party(pull_request(pr))


def open_pull_requests() -> list[dict[str, Any]]:
    return list(request(f"/repos/{repo()}/pulls?state=open&per_page=100"))


def add_reaction(comment_id: str, content: str) -> None:
    try:
        request(f"/repos/{repo()}/issues/comments/{comment_id}/reactions", "POST", {"content": content})
    except Exception:
        pass


def post_comment(pr: int, body: str) -> dict[str, Any]:
    return dict(request(f"/repos/{repo()}/issues/{pr}/comments", "POST", {"body": body}) or {})


def edit_comment(comment_id: int, body: str) -> None:
    request(f"/repos/{repo()}/issues/comments/{comment_id}", "PATCH", {"body": body})


def issue_comments(pr: int) -> list[dict[str, Any]]:
    comments: list[dict[str, Any]] = []
    page = 1
    while True:
        batch = request(f"/repos/{repo()}/issues/{pr}/comments?per_page=100&page={page}")
        comments += [dict(c) for c in batch]
        if len(batch) < 100:
            return comments
        page += 1


def fact_sheet_comment(pr: int) -> dict[str, Any] | None:
    for comment in issue_comments(pr):
        author = (comment.get("user") or {}).get("login")
        if author == FACT_SHEET_AUTHOR and FACT_SHEET_MARKER in (comment.get("body") or ""):
            return comment
    return None


def checked_marker(sha: str) -> str:
    return f"<!-- community-package-checked: {_short(sha)} -->"


def fact_sheet_reports(pr: int, sha: str) -> bool:
    comment = fact_sheet_comment(pr)
    if comment is None:
        return False
    return checked_marker(sha) in str(comment.get("body") or "")


def _minutes_since(timestamp: str) -> int:
    moment = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return int((datetime.now(timezone.utc) - moment).total_seconds() // 60)


def pull_request_file_entries(pr: int) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    page = 1
    while True:
        batch = request(f"/repos/{repo()}/pulls/{pr}/files?per_page=100&page={page}")
        entries += [dict(f) for f in batch]
        if len(batch) < 100:
            return entries
        page += 1


def file_paths(entries: list[dict[str, Any]]) -> list[str]:
    paths: list[str] = []
    for entry in entries:
        paths.append(str(entry["filename"]))
        if entry.get("previous_filename"):
            paths.append(str(entry["previous_filename"]))
    return paths


def pull_request_files(pr: int) -> list[str]:
    return file_paths(pull_request_file_entries(pr))


def _short(sha: str) -> str:
    return sha[:12]


def dispatch_run_label(pr: int, sha: str) -> str:
    return f"Community package check · PR #{pr} · {_short(sha)}"


def dispatch_check(workflow_file: str, pr: int, sha: str) -> None:
    dispatch_workflow(workflow_file, {"pr": str(pr), "head": _short(sha)})


def _dispatched_runs(workflow_file: str) -> list[dict[str, Any]]:
    return list(request(f"/repos/{repo()}/actions/workflows/{workflow_file}/runs"
                        f"?event=workflow_dispatch&per_page=100")["workflow_runs"])


def _run_title(run: dict[str, Any]) -> str:
    return str(run.get("display_title") or run.get("name") or "")


def minutes_since_dispatch(workflow_file: str, pr: int) -> int | None:
    mine = [r for r in _dispatched_runs(workflow_file) if f"PR #{pr} ·" in _run_title(r)]
    if not mine:
        return None
    return _minutes_since(str(max(mine, key=lambda r: str(r["created_at"]))["created_at"]))


def dispatch_workflow(workflow_file: str, inputs: dict[str, str]) -> None:
    ref = os.environ.get("DEFAULT_BRANCH") or "master"
    request(f"/repos/{repo()}/actions/workflows/{workflow_file}/dispatches", "POST",
            {"ref": ref, "inputs": inputs})
