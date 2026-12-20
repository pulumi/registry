#!/bin/bash

set -o errexit -o pipefail

# Publishes a PR preview from the site scripts/ci/pull-request-build.sh already built into
# public/.

missing=()
for name in AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY; do
    [ -n "${!name:-}" ] || missing+=("${name}")
done
if [ ${#missing[@]} -gt 0 ]; then
    echo "Cannot deploy a preview: ${missing[*]} not set."
    echo "The calling job needs id-token: write and an OIDC role for AWS."
    exit 1
fi

if [ ! -d public ]; then
    echo "No built site in public/. Run 'make ci-pull-request-build' first."
    exit 1
fi

aws sts get-caller-identity

./scripts/ci/sync.sh preview
