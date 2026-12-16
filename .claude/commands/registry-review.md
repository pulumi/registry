---
description: Review registry changes for quality before committing (checks code, YAML, CI, and infrastructure).
---

# Registry Review Command

**Use this when:** You're working on registry changes and want to check quality before committing, or when you want feedback without the full PR approval workflow.

---

## Usage

`/registry-review [PR_NUMBER]`

Reviews `pulumi/registry` changes for code quality, YAML validity, CI correctness, and infrastructure safety.

The `PR_NUMBER` argument is optional. If not provided, the command will auto-detect scope from IDE context (open files), uncommitted changes, or branch changes.

---

## Scope Detection

The review is provided directly in the conversation (never posted with `gh pr comment`). Full tool access is available. Scope is auto-detected from:

1. Open files in IDE (from system reminders)
2. Uncommitted changes (git status)
3. Branch changes (git merge-base)

---

## Instructions for Registry Review

Always provide your review directly in the conversation. Do NOT use `gh pr comment` to post to PRs.

Before beginning your review, you must determine the scope of changes to review:

**If a PR number is provided** ({{arg}}):

- Use `gh pr view {{arg}}` to retrieve the PR title, description, and metadata
- Use `gh pr diff {{arg}}` to get the full diff of changes
- Review the PR changes according to the criteria below.
- After completing your review, provide it in the conversation formatted appropriately for display in the terminal.

**If no PR number is provided**, follow these steps IN ORDER:

#### Step 1: Check for open files in IDE

DO NOT RUN ANY COMMANDS YET. First check the conversation context:

- Look for system reminders about files open in the IDE
- If you find an open file mentioned, read that file and review it
- Stop and offer to review additional files if desired
- Skip to Step 4 if this applies

#### Step 2: Check for uncommitted changes

If Step 1 didn't apply, check the gitStatus at the start of the conversation:

- Look for modified (M) or untracked (??) files in the git status
- If there are uncommitted changes, use `git diff` and `git status` to see what changed
- Review those specific files
- Skip to Step 4 if this applies

#### Step 3: Compare against branch point

ONLY if Steps 1 and 2 didn't apply:

- Use `git merge-base --fork-point master HEAD` to find the ancestor branch point
- Use `git diff $(git merge-base --fork-point master HEAD)...HEAD` to compare current branch against its immediate ancestor
- If `--fork-point` fails (no reflog), fall back to `git diff $(git merge-base master HEAD)...HEAD`
- Review all changed files in the branch

#### Step 4: Perform the review

Once scope is determined, review the changes according to the criteria below. Provide the review in the conversation formatted appropriately for display in the terminal. Include the scope of files reviewed in your summary and offer to review additional files if desired.

## Review Criteria

For complete review criteria, see [review-criteria.md](_common/review-criteria.md) (shared with pr-review and other skills).

**Quick reference**: Check Go code quality, CI workflow correctness, provider YAML validity, build system compatibility, infrastructure safety, BUILD-AND-DEPLOY.md currency, community package list integrity, and general spelling/grammar/links.
