#!/bin/bash
set -euo pipefail

# Get current website bucket.
bucket="$(curl -fsS https://www.pulumi.com/registry/metadata.json | jq -r '.bucket')"
if [[ -z "$bucket" || "$bucket" == "null" ]]; then
    echo "Couldn't read the current bucket from metadata.json" >&2
    exit 1
fi

echo "Downloading current site to public dir...."
aws s3 cp "s3://${bucket}/registry/" public/registry/ --recursive --only-show-errors

node ./scripts/run-browser-tests.js
