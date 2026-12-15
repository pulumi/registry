#!/bin/bash

# Pack the built site into one archive, so the build job can hand it to the upload job as an
# artifact. scripts/ci/unpack-site.sh is the other half.

set -o errexit -o pipefail

source ./scripts/ci/common.sh

archive="${1:?Usage: $0 <archive>}"

mkdir -p llm-docs-out

log "Packing the built site into ${archive}..."
tar --use-compress-program zstdmt -cf "$archive" public llm-docs-out search-index.json
log "Packed $(du -h "$archive" | cut -f1)."
