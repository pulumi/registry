#!/bin/bash

set -o errexit -o pipefail

source ./scripts/ci/common.sh

destination_bucket="$(jq -r ".bucket" "$(origin_bucket_metadata_filepath)")"

# Upload the `search-index.json` file to S3 where it can be accessed by the update search index cron.
aws s3 cp "search-index.json" "s3://${destination_bucket}/registry/search-index.json" --acl public-read --region "$(aws_region)"
