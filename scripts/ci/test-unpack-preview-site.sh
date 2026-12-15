#!/bin/bash

# Tests for scripts/ci/unpack-preview-site.sh: archives the preview-deploy job must accept, and ones it
# must refuse without writing anything. Needs tar and zstd; no network.
#
# Run directly (./scripts/ci/test-unpack-preview-site.sh) or via `make test-unpack-preview-site`.

set -o errexit -o pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
unpack="$repo/scripts/ci/unpack-preview-site.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

failures=0

# Usage: pack <name> <tar args...>  (run from the staging directory)
pack() {
    local name=$1
    shift
    tar -cf - "$@" | zstd -q -o "$work/$name.tar.zst"
}

# Usage: expect_ok <name>
expect_ok() {
    local out="$work/out-$1"
    if "$unpack" "$work/$1.tar.zst" "$out" > "$work/log" 2>&1; then
        echo "ok   - accepts $1"
    else
        echo "FAIL - rejected $1:" >&2
        cat "$work/log" >&2
        failures=$((failures + 1))
    fi
}

# Usage: expect_rejected <name> [<archive path, or "" for the named fixture> [<expected message>]]
expect_rejected() {
    local out="$work/out-$1"
    if "$unpack" "${2:-$work/$1.tar.zst}" "$out" > "$work/log" 2>&1; then
        echo "FAIL - accepted $1" >&2
        failures=$((failures + 1))
    elif [ -e "$out" ]; then
        echo "FAIL - rejected $1 but wrote to $out" >&2
        failures=$((failures + 1))
    elif [ -n "${3:-}" ] && ! grep -qF -- "$3" "$work/log"; then
        echo "FAIL - rejected $1 without \"$3\":" >&2
        cat "$work/log" >&2
        failures=$((failures + 1))
    else
        echo "ok   - rejects $1"
    fi
}

stage="$work/stage"
mkdir -p "$stage/public/registry" "$stage/llm-docs-out/registry" "$stage/other" "$stage/public-other" "$stage/llm-docs-out2"
echo page > "$stage/public/registry/index.html"
echo doc > "$stage/llm-docs-out/registry/llm-docs.json"
echo x > "$stage/other/file"
echo x > "$stage/public-other/file"
echo x > "$stage/llm-docs-out2/file"
echo x > "$stage/public/registry/new
line"
ln -s ../../other/file "$stage/public/registry/link"
ln "$stage/public/registry/index.html" "$stage/public/registry/hard"
mkfifo "$stage/public/fifo"

cd "$stage"
pack good public/registry/index.html llm-docs-out
pack symlink public/registry/link
pack hardlink public/registry/index.html public/registry/hard
pack fifo public/fifo
pack outside other
pack sibling-prefix public-other/file
pack sibling-prefix-llm llm-docs-out2/file
pack newline-name public/registry/index.html "public/registry/new
line"
pack dot-prefix ./public/registry/index.html
pack absolute -P "$stage/public/registry/index.html"
pack dotdot -P public/registry/../../other/file
pack public-only public/registry/index.html

expect_ok good
expect_ok public-only
expect_ok newline-name
if [ "$(cat "$work/out-good/public/registry/index.html")" != page ] || [ ! -f "$work/out-good/llm-docs-out/registry/llm-docs.json" ]; then
    echo "FAIL - good archive did not unpack its files" >&2
    failures=$((failures + 1))
fi

expect_rejected symlink "" "aren't regular files"
expect_rejected hardlink "" "aren't regular files"
expect_rejected fifo "" "aren't regular files"
expect_rejected outside "" "outside public/"
expect_rejected sibling-prefix "" "outside public/"
expect_rejected sibling-prefix-llm "" "outside public/"
expect_rejected dot-prefix "" "outside public/"
expect_rejected absolute "" "outside public/"
expect_rejected dotdot "" "outside public/"

size=$(wc -c < "$work/good.tar.zst")
head -c $((size / 2)) "$work/good.tar.zst" > "$work/truncated.tar.zst"
expect_rejected truncated
cat "$work/good.tar.zst" > "$work/trailing-junk.tar.zst"
echo "not zstd" >> "$work/trailing-junk.tar.zst"
expect_rejected trailing-junk
echo "not zstd" > "$work/garbage.tar.zst"
expect_rejected garbage
expect_rejected missing "$work/missing.tar.zst" "is not a regular file"
ln -s "$work/good.tar.zst" "$work/linked.tar.zst"
expect_rejected linked-archive "$work/linked.tar.zst" "is not a regular file"

# The workflow calls the script with no destination, so it unpacks into the working directory.
mkdir -p "$work/default-dest"
if (cd "$work/default-dest" && "$unpack" "$work/good.tar.zst" > "$work/log" 2>&1) && [ -f "$work/default-dest/public/registry/index.html" ]; then
    echo "ok   - unpacks into the working directory by default"
else
    echo "FAIL - default destination:" >&2
    cat "$work/log" >&2
    failures=$((failures + 1))
fi

if [ "$failures" -gt 0 ]; then
    echo "$failures test(s) failed" >&2
    exit 1
fi
echo "All unpack-preview-site tests passed."
