#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import http.client
import json
import os
import re
import subprocess
import sys
import traceback
import urllib.error
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

import bot_update
import comment_commands
import fact_sheet
import github_api
import models
import package_list
import resourcedocsgen
import verify_entry


def _write_step_summary(text: str) -> None:
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(text + "\n")


def _rejection_sheet(offending: list[str]) -> str:
    lines = ["## ❌ This PR changes files outside the community package allowlist", "",
             "**Not ready.** A community package PR may only touch the package list "
             f"(`{package_list.PATH}`) and, when a new publisher needs onboarding, the publisher "
             f"allowlist (`{package_list.PUBLISHER_NAMES_PATH}`). The following files are generated and "
             "committed automatically after merge, so remove them and push again:", ""]
    lines += [f"- `{f}`" for f in offending]
    return "\n".join(lines)


def _nothing_to_check_sheet() -> str:
    return (f"## ℹ️ Nothing to check\n\nNo entries were added to `{package_list.PATH}` in this PR. "
            "A community package PR adds one entry to that file.")


def verdict_for(manifests: list[models.Manifest]) -> str:
    if any(not m.green for m in manifests):
        return "fail"
    return "warn" if any(m.warnings for m in manifests) else "pass"


def _write_verdict(out: Path, verdict: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / comment_commands.VERDICT_FILE).write_text(verdict)


def _write_sheet(out: Path, name: str, sheet: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / name).write_text(sheet)
    _write_step_summary(sheet)
    print(sheet)


def _crash_sheet(failure: BaseException) -> str:
    return ("## ❌ The check could not run\n\n**Not ready.** The check itself failed before it "
            "could reach a verdict, so this package is unverified. The fault is in the check, "
            f"not in the package.\n\n```\n{failure}\n```")


def run_check(args: argparse.Namespace) -> int:
    try:
        return _check(args)
    except Exception as failure:
        _write_sheet(Path(args.out), "000.factsheet.md", _crash_sheet(failure))
        _write_verdict(Path(args.out), "broken")
        traceback.print_exc()
        return 2


# A rejected package exits 0: the verdict reaches the PR through verdict.txt, and a non-zero exit
# would file a workflow-failure issue for a check that worked. Only a crash exits non-zero.
def _check(args: argparse.Namespace) -> int:
    out = Path(args.out)
    offending = package_list.files_outside_allowlist(
        Path(args.changed_files).read_text().splitlines())
    if offending:
        _write_sheet(out, "000.factsheet.md", _rejection_sheet(offending))
        _write_verdict(out, "fail")
        return 0
    entries = package_list.added_entries(package_list.at_ref(args.diff), package_list.current())
    if not entries:
        _write_sheet(out, "000.factsheet.md", _nothing_to_check_sheet())
        _write_verdict(out, "nothing")
        return 0
    resourcedocsgen.ensure_built()
    owners = _publisher_owners_at(_merge_base(args.diff))
    manifests = []
    for index, entry in enumerate(entries):
        manifest = verify_entry.verify(entry, owners)
        _write_sheet(out, f"{index:03d}.factsheet.md", fact_sheet.render(manifest))
        manifests.append(manifest)
    _write_verdict(out, verdict_for(manifests))
    return 0


def run_preview(args: argparse.Namespace) -> int:
    pull = github_api.pull_request(args.pr)
    base = github_api.file_content_at(github_api.repo(), str(package_list.PATH), pull["base"]["sha"])
    head = github_api.file_content_at(github_api.repo(), str(package_list.PATH), pull["head"]["sha"])
    package_list.PATH.write_text(head)
    entries = package_list.added_entries(base, head)
    if not entries:
        print("no added entries to preview")
        return 0
    resourcedocsgen.ensure_built()
    for entry in entries:
        tag = github_api.latest_release_tag(entry.repoSlug)
        if tag is None:
            print(f"no published release for {entry.repoSlug}; skipping its preview metadata")
            continue
        name = _schema_name(entry, tag)
        if not models.PACKAGE_NAME.fullmatch(name):
            print(f"{entry.repoSlug} names its package {name[:80]!r}; skipping its preview metadata")
            continue
        resourcedocsgen.generate_metadata(entry.repoSlug, entry.schemaFile, tag, name)
    return 0


def _schema_name(entry: models.Entry, tag: str) -> str:
    schema = github_api.raw_file(entry.repoSlug, tag, entry.schemaFile)
    return models.provider_name(entry.repoSlug, json.loads(schema) if schema else {})


def run_fetch_pr(args: argparse.Namespace) -> int:
    out = Path(args.out)
    changed = github_api.pull_request_files(args.pr)
    Path(args.changed_files).write_text("\n".join(changed) + "\n")
    offending = package_list.files_outside_allowlist(changed)
    if offending:
        _write_sheet(out, "000.factsheet.md", _rejection_sheet(offending))
        _write_verdict(out, "fail")
        return 0
    head = str(github_api.pull_request(args.pr)["head"]["sha"])
    for path in package_list.ALLOWED_PATHS:
        path.write_text(github_api.file_content_at(github_api.repo(), str(path), head))
    return 0


PACKAGE_YAML_DIR = Path("themes/default/data/registry/packages")


def _changed_package_yamls(base_ref: str) -> list[Path]:
    changed = subprocess.run(["git", "diff", "--name-only", f"{base_ref}...HEAD"],
                             capture_output=True, text=True).stdout
    return [Path(f) for f in changed.splitlines()
            if f.endswith(".yaml") and Path(f).parent == PACKAGE_YAML_DIR]


AUTOMATION_ACCOUNTS = {"pulumi-bot"}


def is_automated(author: str) -> bool:
    return not author or author in AUTOMATION_ACCOUNTS or author.endswith("[bot]")


def _merge_base(base_ref: str) -> str:
    return subprocess.run(["git", "merge-base", base_ref, "HEAD"],
                          capture_output=True, text=True, check=True).stdout.strip()


def _package_yamls_at(commit: str) -> list[dict[str, Any]]:
    listed = subprocess.run(["git", "ls-tree", "-r", "--name-only", commit, "--", str(PACKAGE_YAML_DIR)],
                            capture_output=True, text=True, check=True).stdout.split()
    return [data for path in listed if path.endswith(".yaml") and (data := _yaml_at(commit, Path(path)))]


def _publisher_owners_at(commit: str) -> dict[str, set[str]]:
    return verify_entry.publisher_owners(_package_yamls_at(commit), verify_entry._load_publisher_names())


def _yaml_at(commit: str, path: Path) -> dict[str, Any] | None:
    shown = subprocess.run(["git", "show", f"{commit}:{path}"], capture_output=True, text=True)
    if shown.returncode != 0:
        return None
    loaded = yaml.safe_load(shown.stdout)
    return loaded if isinstance(loaded, dict) else {}


REVIEW_VERDICTS = {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}
WRITE_PERMISSIONS = {"admin", "maintain", "write"}


def has_write_access(login: str) -> bool:
    try:
        permission = github_api.request(f"/repos/{github_api.repo()}/collaborators/{login}/permission")
    except urllib.error.HTTPError as e:
        print(f"cannot read the permission of {login}: {e}", file=sys.stderr)
        return False
    return (permission or {}).get("permission") in WRITE_PERMISSIONS


def approvers(reviews: list[dict[str, Any]], head_sha: str,
              can_write: Callable[[str], bool] = has_write_access) -> set[str]:
    verdicts: dict[str, dict[str, Any]] = {}
    for review in reviews:
        login = (review.get("user") or {}).get("login")
        if login and review.get("state") in REVIEW_VERDICTS:
            verdicts[str(login)] = review
    return {login for login, review in verdicts.items()
            if review["state"] == "APPROVED" and review.get("commit_id") == head_sha
            and not is_automated(login) and can_write(login)}


def _load_reviews(path: str) -> list[dict[str, Any]]:
    if not path:
        return []
    loaded = json.loads(Path(path).read_text())
    return loaded if isinstance(loaded, list) else []


def run_check_publish(args: argparse.Namespace) -> int:
    out = Path(args.out)
    automated = is_automated(args.author)
    approvals = len(approvers(_load_reviews(args.reviews), args.head_sha))
    changed = _changed_package_yamls(args.diff)
    if not changed:
        print("no package YAML changed in this PR")
        return 0

    repo_root = Path.cwd()
    merge_base = _merge_base(args.diff)
    owners = _publisher_owners_at(merge_base)
    failed = False
    for index, yaml_path in enumerate(sorted(changed)):
        before = _yaml_at(merge_base, yaml_path)
        manifest = verify_entry.verify_package_yaml(yaml_path, repo_root, before, automated, approvals, owners)
        if manifest.delisted:
            print(f"{manifest.providerName} is delisted; nothing to check")
            continue
        _write_sheet(out, f"{index:03d}.factsheet.md", fact_sheet.render(manifest))
        if not manifest.green:
            failed = True
    return 1 if failed else 0


COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
# A refusal can quote a file name from the PR; keep it on one line so it can't start a workflow command.
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _package_yaml_at(path: str, ref: str) -> str:
    return github_api.file_content_at(github_api.repo(), path, ref)


def _tag_commit(slug: str, tag: str) -> str | None:
    try:
        return github_api.commit_sha_for_tag(slug, tag)
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as e:
        print(f"cannot look up tag {tag}: {type(e).__name__}", file=sys.stderr)
        return None


def _auto_approve_refusal(files: list[dict[str, Any]], before_ref: str, after_ref: str,
                          load: Callable[[str, str], str], tag_commit: bot_update.TagCommit) -> str | None:
    if refusal := bot_update.auto_approve_refusal(files):
        return refusal
    if not (COMMIT_SHA.fullmatch(before_ref) and COMMIT_SHA.fullmatch(after_ref)):
        return "the check wasn't given the commits to compare"
    path = bot_update.package_yaml_path(files)
    assert path is not None
    try:
        before_text, after_text = load(path, before_ref), load(path, after_ref)
        before, after = yaml.safe_load(before_text), yaml.safe_load(after_text)
    except (OSError, ValueError, yaml.YAMLError, KeyError, http.client.HTTPException) as e:
        print(f"cannot read {path}: {type(e).__name__}", file=sys.stderr)
        return "the package's YAML couldn't be read at both commits"
    if refusal := (bot_update.field_refusal(before, after, tag_commit)
                   or bot_update.line_refusal(before_text, after_text)):
        return refusal
    for page, added in bot_update.page_paths(files):
        try:
            page_before = None if added else load(page, before_ref)
            page_after = load(page, after_ref)
        except (OSError, ValueError, KeyError, http.client.HTTPException) as e:
            print(f"cannot read {page}: {type(e).__name__}", file=sys.stderr)
            return f"`{page}` couldn't be read at both commits"
        try:
            refusal = bot_update.page_refusal(page, page_before, page_after)
        except ImportError:
            return "the Markdown parser the landing page check needs isn't installed"
        if refusal:
            return refusal
    return None


def run_auto_approve_check(args: argparse.Namespace,
                           load: Callable[[str, str], str] = _package_yaml_at,
                           tag_commit: bot_update.TagCommit = _tag_commit) -> int:
    files = json.loads(Path(args.files).read_text())
    refusal = _auto_approve_refusal(files if isinstance(files, list) else [], args.before, args.after, load,
                                    tag_commit)
    if refusal:
        refusal = CONTROL_CHARS.sub(" ", refusal)
        print(f"Not approving: {refusal}.")
        _write_step_summary(f"Left for a maintainer to approve: {refusal}.")
        return 1
    print("A version update of one existing package.")
    return 0


def run_bot_update_pr(args: argparse.Namespace) -> int:
    found = bot_update.bot_pull_request(json.loads(Path(args.pulls).read_text()), args.head_sha, github_api.repo())
    if isinstance(found, str):
        print(f"Not approving: {found}.", file=sys.stderr)
        _write_step_summary(f"Not approved: {found}.")
        return 1
    number, base_sha = found
    print(f"pr={number}")
    print(f"base={base_sha}")
    return 0


def run_publish_check(args: argparse.Namespace) -> int:
    trigger = json.loads(Path(args.trigger_run).read_text()) if args.trigger_run else None
    run_id, wait = bot_update.publish_check_run(json.loads(Path(args.runs).read_text()), args.head_sha, trigger)
    if run_id is None:
        print(f"Not approving yet: {wait}.", file=sys.stderr)
        print("ready=false")
        return 0
    jobs = github_api.request(f"/repos/{github_api.repo()}/actions/runs/{run_id}/jobs?per_page=100")
    if refusal := bot_update.publish_check_refusal(jobs):
        print(f"Not approving: {refusal}.", file=sys.stderr)
        _write_step_summary(f"Not approved: {refusal}.")
        return 1
    print("ready=true")
    return 0


def _all_reviews(number: int) -> list[Any]:
    return bot_update.all_pages(
        lambda page: github_api.request(f"/repos/{github_api.repo()}/pulls/{number}/reviews?per_page=100&page={page}"))


def run_approval_audit(args: argparse.Namespace) -> int:
    if args.pulls:
        pulls = json.loads(Path(args.pulls).read_text())
    else:
        since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=args.since_minutes)
        pulls = bot_update.pulls_updated_since(
            lambda page: github_api.request(f"/repos/{github_api.repo()}/pulls?state=all&sort=updated"
                                            f"&direction=desc&per_page=100&page={page}"),
            since.strftime("%Y-%m-%dT%H:%M:%SZ"))
    reviews = {pr["number"]: _all_reviews(pr["number"])
               for pr in pulls if isinstance(pr, dict) and type(pr.get("number")) is int}
    found = bot_update.unexpected_approvals(pulls, reviews, args.app_login)
    for line in found:
        print(f"The approver app approved {line}, which isn't a bot update.", file=sys.stderr)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a") as fh:
            fh.write(f"found={len(found)}\n")
    if found:
        _write_step_summary("The approver app approved pull requests that aren't bot updates:\n\n"
                            + "\n".join(f"- {line}" for line in found))
    return 1 if found else 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="community-package")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check")
    check.add_argument("--diff", metavar="BASEREF", required=True)
    check.add_argument("--changed-files", metavar="PATH", required=True)
    check.add_argument("--out", default=".")
    check.set_defaults(run=run_check)

    fetch_pr = sub.add_parser("fetch-pr")
    fetch_pr.add_argument("--pr", type=int, required=True)
    fetch_pr.add_argument("--changed-files", metavar="PATH", required=True)
    fetch_pr.add_argument("--out", default=".")
    fetch_pr.set_defaults(run=run_fetch_pr)

    check_publish = sub.add_parser("check-publish")
    check_publish.add_argument("--diff", metavar="BASEREF", required=True)
    check_publish.add_argument("--author", default="", help="Login of the PR's author")
    check_publish.add_argument("--reviews", default="", metavar="PATH", help="JSON array of the PR's reviews")
    check_publish.add_argument("--head-sha", default="", help="Commit the reviews must approve")
    check_publish.add_argument("--out", default=".")
    check_publish.set_defaults(run=run_check_publish)

    auto_approve = sub.add_parser("auto-approve-check")
    auto_approve.add_argument("--files", metavar="PATH", required=True,
                              help="JSON array of the PR's changed files, as the GitHub compare API lists them")
    auto_approve.add_argument("--before", metavar="SHA", required=True,
                              help="Commit the PR branched from (the compare API's merge base)")
    auto_approve.add_argument("--after", metavar="SHA", required=True, help="The PR's head commit")
    auto_approve.set_defaults(run=run_auto_approve_check)

    bot_pr = sub.add_parser("bot-update-pr")
    bot_pr.add_argument("--pulls", metavar="PATH", required=True,
                        help="JSON array of open pull requests, as the GitHub pulls API lists them")
    bot_pr.add_argument("--head-sha", required=True, help="The commit the first check passed")
    bot_pr.set_defaults(run=run_bot_update_pr)

    publish = sub.add_parser("publish-check")
    publish.add_argument("--runs", metavar="PATH", required=True,
                         help="JSON of the workflow runs at the commit, as the GitHub runs API lists them")
    publish.add_argument("--head-sha", required=True, help="The commit the approver would approve")
    publish.add_argument("--trigger-run", metavar="PATH",
                         help="JSON of the workflow run that started the approver, from its workflow_run event")
    publish.set_defaults(run=run_publish_check)

    audit = sub.add_parser("approval-audit")
    audit.add_argument("--pulls", metavar="PATH",
                       help="JSON array of pull requests to check, as the GitHub pulls API lists them")
    audit.add_argument("--since-minutes", type=int, default=90,
                       help="Without --pulls, check every pull request updated in this many minutes")
    audit.add_argument("--app-login", required=True, help="The approver app's login, ending in [bot]")
    audit.set_defaults(run=run_approval_audit)

    preview = sub.add_parser("preview")
    preview.add_argument("--pr", type=int, required=True)
    preview.set_defaults(run=run_preview)

    report = sub.add_parser("report")
    report.add_argument("--from", dest="handoff", default=".", metavar="DIR",
                        help="Directory holding the check's fact-sheets and verdict")
    report.set_defaults(run=lambda args: comment_commands.report(Path(args.handoff)))
    sub.add_parser("sweep").set_defaults(run=lambda _: comment_commands.sweep())
    sub.add_parser("check-command").set_defaults(run=lambda _: comment_commands.check_command())
    sub.add_parser("preview-command").set_defaults(run=lambda _: comment_commands.preview_command())
    sub.add_parser("preview-failed").set_defaults(run=lambda _: comment_commands.preview_failed())

    args = parser.parse_args(argv)
    return int(args.run(args))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
