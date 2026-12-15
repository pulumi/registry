#!/bin/bash

# Upload a built site to a new origin bucket. Expects public/, llm-docs-out/ and
# search-index.json in the working tree, and writes origin-bucket-metadata.json.

set -o errexit -o pipefail

SKIP_BROWSER_TESTS=true ./scripts/ci/sync.sh update
./scripts/ci/upload-search-index.sh
