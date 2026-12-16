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

        # For each PR commit, if a bucket exists for it, delete it.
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
                if aws s3api head-bucket --bucket "$pr_bucket_name" 2>/dev/null; then
                    aws s3 rb "s3://${pr_bucket_name}" --force
                    remove_param_for_commit "$commit" "$(aws_region)"
                else
                    echo "Unable to delete ${pr_bucket_name}. Skipping."
                fi
            else
                echo "No bucket found for commit ${commit}. Skipping."
            fi
        done

        # Post a PR comment that any links to previously built previews will no longer work.
        post_github_pr_comment \
            "Site previews for this pull request have been removed. ✨" \
            $pr_comment_api_url
    else
        echo "PR action was ${pr_action}. Skipping."
    fi
fi
