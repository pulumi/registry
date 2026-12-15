#!/bin/bash

set -o errexit -o pipefail

# Builds a PR preview into public/ and llm-docs-out/. pull-request.yml runs this in a job
# with no credentials and then publishes the result with scripts/ci/pull-request.sh in
# a job that has them.

./scripts/ci/validate-packages.sh
./scripts/ci/build.sh preview
