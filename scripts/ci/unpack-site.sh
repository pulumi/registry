#!/bin/bash

# Unpack the archive written by scripts/ci/package-site.sh into the working tree. It is
# extracted to a scratch directory and checked before anything is moved into place, so the
# upload only ever sends files that were in the archive: the three expected entries, holding
# nothing but regular files and directories.

set -o errexit -o pipefail

source ./scripts/ci/common.sh

archive="${1:?Usage: $0 <archive>}"
expected=(llm-docs-out public search-index.json)

scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT

log "Unpacking ${archive}..."
tar --zstd -xf "$archive" -C "$scratch" --no-same-owner --no-same-permissions

found="$(find "$scratch" -mindepth 1 -maxdepth 1 -printf '%f\n' | sort | tr '\n' ' ')"
if [[ "$found" != "${expected[*]} " ]]; then
    echo "Unexpected entries in ${archive}: ${found}" >&2
    exit 1
fi

if [[ ! -d "$scratch/public" || ! -d "$scratch/llm-docs-out" || ! -f "$scratch/search-index.json" ]]; then
    echo "${archive} does not hold a public/ directory, an llm-docs-out/ directory and a search-index.json file." >&2
    exit 1
fi

unexpected="$(find "$scratch" -mindepth 1 ! -type f ! -type d -print -quit)"
if [[ -n "$unexpected" ]]; then
    echo "${archive} holds something other than files and directories: ${unexpected#"$scratch"/}" >&2
    exit 1
fi

for entry in "${expected[@]}"; do
    rm -rf "./${entry}"
    mv "$scratch/$entry" "./${entry}"
done

log "Unpacked the built site."
