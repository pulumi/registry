#!/bin/bash

set -o errexit -o pipefail

# This script handles closed pull requests by finding all of their associated site-preview
# buckets and deleting them.

# See if we have the requisite credentials. If not, we might be in a fork, so exit.
if [ -z "${AWS_ACCESS_KEY_ID:-}" ] || [ -z "${AWS_SECRET_ACCESS_KEY:-}" ]; then
    echo "Missing secret tokens. Exiting."
    exit
fi

source ./scripts/ci/common.sh

# The s5cmd release the deploy workflows pin (see the "Install s5cmd" steps).
S5CMD_VERSION="2.3.0"
S5CMD_SHA256="de0fdbfa3aceae55e069ba81a0fc17b2026567637603734a387b2fca06c299b4"

# Puts s5cmd on PATH, downloading the pinned release if it isn't there already. The script
# installs it itself, not a workflow step, because a pull_request workflow runs the closed
# PR's copy of the workflow file: a new step would never reach branches cut before it.
ensure_s5cmd() {
    if command -v s5cmd >/dev/null 2>&1; then
        return 0
    fi

    local dir
    dir="$(mktemp -d)"
    # Each step returns on failure itself: the caller runs this in an `if`, where errexit is off.
    curl -fsSL -o "${dir}/s5cmd.tar.gz" \
        "https://github.com/peak/s5cmd/releases/download/v${S5CMD_VERSION}/s5cmd_${S5CMD_VERSION}_Linux-64bit.tar.gz" || return 1
    echo "${S5CMD_SHA256}  ${dir}/s5cmd.tar.gz" | sha256sum --check --strict || return 1
    tar -xz -C "$dir" s5cmd < "${dir}/s5cmd.tar.gz" || return 1
    PATH="${dir}:${PATH}"
}

# Empties a bucket and removes it. A preview bucket holds ~120,000 objects. `aws s3 rb --force`
# deletes them one request at a time and took ~13 minutes per bucket; s5cmd sends batched
# DeleteObjects calls (1,000 keys each) in parallel.
delete_bucket() {
    local bucket=$1

    # s5cmd rm exits nonzero when the wildcard matches nothing (a bucket that's already
    # empty), so don't stop on it here: rb refuses a bucket with anything left in it.
    s5cmd --log error rm "s3://${bucket}/*" || echo "s5cmd rm reported an error for ${bucket}; checking that it's empty."
    aws s3 rb "s3://${bucket}"
}

if [[ "$GITHUB_EVENT_NAME" == "pull_request" && ! -z "$GITHUB_EVENT_PATH" ]]; then
    event="$(cat "$GITHUB_EVENT_PATH")"
    pr_number="$(echo $event | jq -r ".number")"
    pr_action="$(echo $event | jq -r ".action")"

    if [[ "$pr_action" == "closed" ]]; then
        pr_comment_api_url="$(echo $event | jq -r ".pull_request._links.comments.href")"

        # Find all commits associated with the PR. The API lists at most 250, 100 per page.
        # -f fails the job on an HTTP error rather than quietly finding no commits.
        pr_commit_shas=""
        for page in 1 2 3; do
            page_json="$(curl \
                -sf \
                -H "Authorization: token ${GITHUB_TOKEN}" \
                -H "Accept: application/vnd.github.v3+json" \
                "https://api.github.com/repos/pulumi/$(repo_name)/pulls/${pr_number}/commits?per_page=100&page=${page}")"
            pr_commit_shas+="$(echo "$page_json" | jq -r ".[].sha")"$'\n'
            if [[ "$(echo "$page_json" | jq 'length')" -lt 100 ]]; then
                break
            fi
        done

        # For each PR commit, if a bucket exists for it, delete it. A bucket that fails to
        # delete doesn't stop the others; the job fails at the end instead.
        failed_buckets=()
        failed_params=()
        for commit in $pr_commit_shas; do
            pr_bucket_name="$(get_bucket_for_commit $commit)"

            # A test deploy of a PR commit records its bucket under the same commit, and the
            # test site may still be served from it. Only delete this PR's preview buckets.
            if [[ -n "$pr_bucket_name" && "$pr_bucket_name" != *"-origin-pr-${pr_number}-"* ]]; then
                echo "Bucket ${pr_bucket_name} for commit ${commit} is not a preview of this PR. Skipping."
            elif [ ! -z "$pr_bucket_name" ]; then
                echo "Found bucket ${pr_bucket_name} associated with commit ${commit}."
                echo "Attempting to delete..."

                # aws s3api head-bucket is a quick way to determine whether the bucket exists
                # and we have access to it.
                head_status=0
                head_output="$(aws s3api head-bucket --bucket "$pr_bucket_name" 2>&1)" || head_status=$?
                if [[ $head_status -eq 0 ]]; then
                    if ! ensure_s5cmd; then
                        echo "Could not install s5cmd; skipping ${pr_bucket_name}."
                        failed_buckets+=("$pr_bucket_name")
                        continue
                    fi
                    if ! delete_bucket "$pr_bucket_name"; then
                        echo "Failed to delete ${pr_bucket_name}."
                        failed_buckets+=("$pr_bucket_name")
                    elif ! remove_param_for_commit "$commit" "$(aws_region)"; then
                        echo "Deleted ${pr_bucket_name}, but could not remove the SSM entry for ${commit}."
                        failed_params+=("$commit")
                    fi
                elif [[ "$head_output" == *"(404)"* ]]; then
                    # The bucket is gone but its SSM entry is left, e.g. from an earlier run
                    # that couldn't remove it. Remove it now.
                    echo "${pr_bucket_name} no longer exists. Removing its SSM entry."
                    remove_param_for_commit "$commit" "$(aws_region)" || failed_params+=("$commit")
                else
                    echo "Unable to delete ${pr_bucket_name}. Skipping."
                fi
            else
                echo "No bucket found for commit ${commit}. Skipping."
            fi
        done

        if [[ ${#failed_buckets[@]} -gt 0 ]]; then
            echo "Could not delete: ${failed_buckets[*]}. Re-run this job to retry them, or the daily bucket-cleanup-testing workflow will remove them."
        fi
        if [[ ${#failed_params[@]} -gt 0 ]]; then
            echo "Could not remove the SSM entries for: ${failed_params[*]}. Re-run this job to retry them."
        fi
        if [[ ${#failed_buckets[@]} -gt 0 || ${#failed_params[@]} -gt 0 ]]; then
            exit 1
        fi

        # Post a PR comment that any links to previously built previews will no longer work.
        post_github_pr_comment \
            "Site previews for this pull request have been removed. ✨" \
            $pr_comment_api_url
    else
        echo "PR action was ${pr_action}. Skipping."
    fi
fi
