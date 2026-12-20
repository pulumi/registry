#!/bin/bash

# Unpacks the site archive that the preview-build job hands to preview-deploy, after checking
# that it holds only regular files and directories under public/ and llm-docs-out/.
#
# Usage: ./scripts/ci/unpack-preview-site.sh <site.tar.zst> [<destination directory>]

set -o errexit -o nounset -o pipefail

archive=${1:?usage: unpack-preview-site.sh <site.tar.zst> [<destination directory>]}
dest=${2:-.}

fail() {
    echo "::error::$1" >&2
    if [ -n "${2:-}" ]; then
        head -n 5 "$2" | sed 's/^/  /' >&2
    fi
    exit 1
}

if [ ! -f "$archive" ] || [ -L "$archive" ]; then
    fail "site archive is not a regular file: $archive"
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

zstd -dc "$archive" | tar -tvf - > "$work/entries.txt"
zstd -dc "$archive" | tar -tf - > "$work/paths.txt"

if grep -v '^[-d]' "$work/entries.txt" > "$work/bad.txt"; then
    fail "site archive holds entries that aren't regular files or directories:" "$work/bad.txt"
fi

if grep -vE '^(public|llm-docs-out)(/|$)' "$work/paths.txt" > "$work/bad.txt" ||
   grep -E '(^|/)\.\.(/|$)' "$work/paths.txt" >> "$work/bad.txt"; then
    fail "site archive holds paths outside public/ and llm-docs-out/:" "$work/bad.txt"
fi

mkdir -p "$dest"
zstd -dc "$archive" | tar --no-same-owner --no-same-permissions -xf - -C "$dest"
