#!/usr/bin/env bash
# Usage: auto-approve-check.sh BASE_SHA HEAD_SHA
# Runs auto-approve-check on a bot update PR and writes approve=true or approve=false to $GITHUB_OUTPUT.
# Needs GH_TOKEN, GITHUB_TOKEN, GITHUB_REPOSITORY, RUNNER_TEMP and GITHUB_OUTPUT.
set -euo pipefail

base_sha="$1"
head_sha="$2"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

gh api "repos/$GITHUB_REPOSITORY/compare/$base_sha...$head_sha" > "$RUNNER_TEMP/compare.json"
jq '.files // []' "$RUNNER_TEMP/compare.json" > "$RUNNER_TEMP/files.json"
merge_base="$(jq --raw-output '.merge_base_commit.sha // ""' "$RUNNER_TEMP/compare.json")"

# The check's output can quote the PR's file names; don't let the runner read it as workflow commands.
stop_token="$(openssl rand -hex 16)"
echo "::stop-commands::$stop_token"
approve=false
if python3 "$here/cli.py" auto-approve-check --files "$RUNNER_TEMP/files.json" \
    --before "$merge_base" --after "$head_sha"; then
  approve=true
fi
echo "::$stop_token::"
echo "approve=$approve" >> "$GITHUB_OUTPUT"
