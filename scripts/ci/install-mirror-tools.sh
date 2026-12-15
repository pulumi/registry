#!/bin/bash
# Builds the named registry-mirror-tools commands into bin/ at the commit pinned in
# scripts/generate-versioned-docs.sh. The workflow step that runs this passes the
# credentials for the private module through GIT_CONFIG_* variables.
#
# Usage: scripts/ci/install-mirror-tools.sh registry-mirror-discover [registry-mirror-publish]

set -o errexit -o nounset -o pipefail

if [[ $# -eq 0 ]]; then
    echo "Usage: $0 <tool> [<tool>...]" >&2
    exit 2
fi

REPO_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
COMMIT="$(grep -m1 '^REGISTRY_MIRROR_TOOLS_COMMIT=' "$REPO_ROOT/scripts/generate-versioned-docs.sh" | cut -d'"' -f2 || true)"
if [[ -z "$COMMIT" ]]; then
    echo "Could not read REGISTRY_MIRROR_TOOLS_COMMIT from scripts/generate-versioned-docs.sh" >&2
    exit 1
fi

# Keep these modules out of the Go caches the job saves for other builds.
GO_TMP="$(mktemp -d)"
trap 'rm -rf "$GO_TMP"' EXIT

for tool in "$@"; do
    echo "Building ${tool}@${COMMIT}..."
    GOBIN="$REPO_ROOT/bin" GOPRIVATE=github.com/pulumi/registry-mirror-tools \
        GOMODCACHE="$GO_TMP/mod" GOCACHE="$GO_TMP/build" GOFLAGS=-modcacherw \
        go install "github.com/pulumi/registry-mirror-tools/cmd/${tool}@${COMMIT}"
done
