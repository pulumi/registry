#!/bin/bash

# Build the site for a deploy: public/, llm-docs-out/ and search-index.json. Needs no cloud
# credentials.

set -o errexit -o pipefail

# Hugo reads these while rendering. Unset, the site builds without search.
for name in ALGOLIA_APP_ID ALGOLIA_APP_SEARCH_KEY DEPLOYMENT_ENVIRONMENT; do
    if [[ -z "${!name:-}" ]]; then
        echo "${name} is not set." >&2
        exit 1
    fi
done

./scripts/ci/build.sh update
./scripts/generate-search-index.sh
