#!/bin/bash

set -o errexit -o pipefail

# Build the search index from the Hugo output in public/ and write it to search-index.json.
# scripts/ci/upload-search-index.sh copies that file to the origin bucket.
node ./scripts/search/main.js
