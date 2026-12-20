#!/usr/bin/env bash
# Prints a Slack-formatted list of the failed jobs in a workflow run, each with
# its failed step and the first error line from its log, so an alert says what
# broke without anyone opening the run.
#
# Usage: summarize-failed-jobs.sh <owner/repo> <run-id>
# Needs GH_TOKEN with actions: read.
#
# Always exits 0: a missing summary must not stop the alert that carries it.
set -uo pipefail

repo="$1"
run_id="$2"
max_jobs=15

# Text from logs and job names goes into Slack mrkdwn, where <...> is a link or
# a mention such as <!channel>.
slack_escape() {
  sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'
}

# Newer gh versions escape control characters in output unless told not to;
# older ones reject the flag but pass the log through unchanged.
job_log() {
  gh api --allow-escape-sequences "repos/${repo}/actions/jobs/$1/logs" 2>/dev/null \
    || gh api "repos/${repo}/actions/jobs/$1/logs" 2>/dev/null
}

# The jobs endpoint intermittently returns 502 for runs with large matrices.
jobs=""
listed=false
for attempt in 1 2 3; do
  if jobs=$(gh api --paginate "repos/${repo}/actions/runs/${run_id}/jobs?per_page=10&filter=latest" \
      --jq '.jobs[] | select(.conclusion == "failure" or .conclusion == "timed_out") | [.id, .name, .html_url, ([(.steps // [])[] | select(.conclusion == "failure") | .name] | join(", "))] | @tsv'); then
    listed=true
    break
  fi
  jobs=""
  (( attempt < 3 )) && sleep $((attempt * 5))
done

if [[ "$listed" != true ]]; then
  echo "Couldn't list the failed jobs; see the run."
  exit 0
fi
if [[ -z "$jobs" ]]; then
  echo "No job is marked as failed; see the run."
  exit 0
fi

total=$(wc -l <<< "$jobs" | tr -d ' ')
echo "Failed jobs (${total}):"

shown=0
while IFS=$'\t' read -r id name url step; do
  if (( shown >= max_jobs )); then
    echo "…and $((total - max_jobs)) more"
    break
  fi
  shown=$((shown + 1))
  name=$(slack_escape <<< "$name")
  step=$(slack_escape <<< "$step")
  echo "• <${url}|${name}>${step:+ — ${step}}"
  # Lines the tools print on failure, minus the runner's generic exit-code line.
  job_log "$id" \
    | perl -pe 's/\e\[[0-9;]*m//g; s/^(\xEF\xBB\xBF)?[0-9-]+T[0-9:.]+Z //' \
    | grep -E '^(Error:|error:|##\[error\]|Could not |time=.* level=ERROR)' \
    | grep -v 'Process completed with exit code' \
    | sed -E 's/^##\[error\]//' \
    | awk '!seen[$0]++' \
    | head -1 \
    | perl -CS -pe 'chomp; $_ = "    " . substr($_, 0, 300) . "\n"' \
    | slack_escape
done <<< "$jobs"

exit 0
