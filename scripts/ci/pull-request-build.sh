#!/bin/bash

set -o errexit -o pipefail

# Builds a PR preview into public/ and llm-docs-out/. pull-request.yml runs this in a job
# with no credentials and then publishes the result with scripts/ci/pull-request.sh in
# a job that has them.

# A package whose docs can't be generated fails the PR, so it never reaches master. The
# production build skips such a package, keeps its last deployed docs, and builds the others. While master is
# skipping one, every PR build that regenerates it fails until it's fixed.
export RESOURCEDOCSGEN_FAIL_ON_SKIP=1

./scripts/ci/validate-packages.sh
./scripts/ci/build.sh preview
