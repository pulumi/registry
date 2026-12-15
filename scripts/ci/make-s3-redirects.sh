#!/bin/bash

set -o errexit -o pipefail

source ./scripts/ci/common.sh

# Create an S3 object for each of the items in the redirect list so it returns a 301
# redirect (instead of serving the HTML with a meta-redirect). This ensures the right HTTP
# response code is returned for search engines and enables better support for URL anchors.

destination_bucket="$(cat "$(origin_bucket_metadata_filepath)" | jq -r ".bucket")"
region="$(aws_region)"

IFS="|"

# Apply the redirects from all files, a few at a time: one AWS CLI process per redirect all at once
# needs more memory than a standard runner has.
max_jobs=16
running=0
failed=0
for redirect_file in ./scripts/redirects/*.txt; do
    [[ -f "$redirect_file" ]] || continue
    while read key location; do
        [[ -z "$key" ]] && continue
        echo "Redirecting $key to $location"
        aws s3api put-object \
            --key "$key" \
            --website-redirect-location "$location" \
            --bucket "$destination_bucket" \
            --acl public-read \
            --region "$region" > /dev/null &
        running=$((running + 1))
        if (( running >= max_jobs )); then
            wait -n || failed=$((failed + 1))
            running=$((running - 1))
        fi
    done < "$redirect_file"
done

while (( running > 0 )); do
    wait -n || failed=$((failed + 1))
    running=$((running - 1))
done

if (( failed > 0 )); then
    echo "ERROR: $failed redirect(s) failed to apply"
    exit 1
fi
