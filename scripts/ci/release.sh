#!/bin/bash

# Point the site at the origin bucket named in origin-bucket-metadata.json.

set -o errexit -o pipefail

./scripts/ci/login.sh

./scripts/ci/run-pulumi.sh update
./scripts/ci/invalidate-docs-cdn.sh
./scripts/ci/make-s3-redirects.sh
