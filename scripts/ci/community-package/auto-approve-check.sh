#!/usr/bin/env bash
# Usage: auto-approve-check.sh BASE_BRANCH HEAD_SHA
# Runs auto-approve-check on a bot update PR against the base branch's current tip and writes
# approve=true or approve=false to $GITHUB_OUTPUT.
# Needs GH_TOKEN, GITHUB_TOKEN, GITHUB_REPOSITORY, RUNNER_TEMP and GITHUB_OUTPUT.
set -euo pipefail

base_branch="$1"
head_sha="$2"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

gh api "repos/$GITHUB_REPOSITORY/compare/$base_branch...$head_sha" > "$RUNNER_TEMP/compare.json"
jq '.files // []' "$RUNNER_TEMP/compare.json" > "$RUNNER_TEMP/files.json"
merge_base="$(jq --raw-output '.merge_base_commit.sha // ""' "$RUNNER_TEMP/compare.json")"

# The check's output can quote the PR's file names; don't let the runner read it as workflow commands.
stop_token="$(openssl rand -hex 16)"
echo "::stop-commands::$stop_token"
approve=false
merges="$(jq '[.commits // [] | .[] | select((.parents | length) != 1)] | length' "$RUNNER_TEMP/compare.json")"
listed="$(jq '.commits // [] | length' "$RUNNER_TEMP/compare.json")"
total="$(jq '.total_commits // -1' "$RUNNER_TEMP/compare.json")"
if [ "$merges" != "0" ] || [ "$listed" != "$total" ]; then
  echo "Not approving: the PR has a merge commit, or GitHub didn't list all of its commits."
elif python3 "$here/cli.py" auto-approve-check --files "$RUNNER_TEMP/files.json" \
    --before "$merge_base" --after "$head_sha"; then
  approve=true
fi
echo "::$stop_token::"
echo "approve=$approve" >> "$GITHUB_OUTPUT"
