#!/bin/bash

# Tests for which buckets scripts/ci/list-buckets.sh reports as deletable. aws and curl are
# stubbed, so this needs only bash and jq; no network.
#
# Run directly (./scripts/ci/test-list-buckets.sh) or via `make test-list-buckets`.

set -o errexit -o pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

failures=0

# The stubs read their answers from files in $FIXTURES:
#   buckets            the names S3 lists, newest first
#   metadata/<bucket>  that bucket's registry/metadata.json, if it has one
#   tagged/<bucket>    present if the bucket has the CleanupStarted tag
#   pulls/<number>     the pull request's state
#   live               the name of the bucket serving the site
mkdir -p "$work/bin"

cat > "$work/bin/aws" <<'STUB'
#!/bin/bash
case "$*" in
    *list-buckets*)
        jq -R -s 'split("\n") | map(select(length > 0)) | map({id: .})' "$FIXTURES/buckets"
        ;;
    "s3 cp s3://"*)
        bucket=${3#s3://}
        cat "$FIXTURES/metadata/${bucket%%/*}" 2>/dev/null
        ;;
    *get-bucket-tagging*)
        [ -e "$FIXTURES/tagged/$4" ] && echo '{"TagSet":[{"Key":"CleanupStarted","Value":"2026-01-01T00:00:00Z"}]}'
        ;;
    *)
        exit 1
        ;;
esac
STUB

cat > "$work/bin/curl" <<'STUB'
#!/bin/bash
url=${*: -1}
case "$url" in
    */pulls/*)
        state=$(cat "$FIXTURES/pulls/${url##*/}" 2>/dev/null) || exit 22
        echo "{\"state\":\"$state\"}"
        ;;
    */metadata.json)
        echo "{\"bucket\":\"$(cat "$FIXTURES/live" 2>/dev/null)\"}"
        ;;
    *)
        exit 22
        ;;
esac
STUB
chmod +x "$work/bin/aws" "$work/bin/curl"

# Usage: fixtures   (starts an empty set)
fixtures() {
    rm -rf "$work/fixtures"
    mkdir -p "$work/fixtures/metadata" "$work/fixtures/tagged" "$work/fixtures/pulls"
    : > "$work/fixtures/buckets"
}

# Usage: bucket <name> [name recorded in its metadata.json]
bucket() {
    echo "$1" >> "$work/fixtures/buckets"
    if [ $# -gt 1 ]; then
        printf '{"url":"http://example.test","bucket":"%s","timestamp":1,"commit":"abc"}' "$2" > "$work/fixtures/metadata/$1"
    fi
}

# Usage: expect_deletables <description> <environment> <push|pr> <expected names, one per line>
expect_deletables() {
    local actual
    actual=$(cd "$repo" && PATH="$work/bin:$PATH" FIXTURES="$work/fixtures" GITHUB_TOKEN=x \
        DEPLOYMENT_ENVIRONMENT="$2" ./scripts/ci/list-buckets.sh "$3" --only-deletables | sort)
    if [ "$actual" == "$(echo -n "$4" | sort)" ]; then
        echo "ok   - $1"
    else
        echo "FAIL - $1: got [$(echo $actual)], want [$(echo $4)]" >&2
        failures=$((failures + 1))
    fi
}

fixtures
bucket registry--origin-pr-5-aaaaaaaa registry--origin-pr-5-aaaaaaaa
bucket registry--origin-pr-6-bbbbbbbb registry--origin-pr-6-bbbbbbbb
echo closed > "$work/fixtures/pulls/5"
echo open > "$work/fixtures/pulls/6"
expect_deletables "pr: a closed pull request's preview is deletable, an open one's isn't" "" pr \
    "registry--origin-pr-5-aaaaaaaa"

fixtures
bucket registry--origin-pr-5-aaaaaaaa
bucket registry--origin-pr-6-bbbbbbbb
echo closed > "$work/fixtures/pulls/5"
echo open > "$work/fixtures/pulls/6"
expect_deletables "pr: a preview without metadata.json follows its pull request's state" "" pr \
    "registry--origin-pr-5-aaaaaaaa"

fixtures
bucket registry--origin-pr-8-dddddddd
touch "$work/fixtures/tagged/registry--origin-pr-8-dddddddd"
expect_deletables "pr: a bucket already marked for cleanup stays deletable" "" pr \
    "registry--origin-pr-8-dddddddd"

fixtures
bucket registry--origin-pr-5-aaaaaaaa some-other-bucket
bucket registry--origin-pr-6-bbbbbbbb registry--origin-pr-5-zzzzzzzz
echo closed > "$work/fixtures/pulls/5"
echo open > "$work/fixtures/pulls/6"
expect_deletables "pr: the listed name decides, whatever metadata.json records" "" pr \
    "registry--origin-pr-5-aaaaaaaa"

fixtures
echo registry-production-origin-push-00 > "$work/fixtures/live"
for i in 00 01 02 03 04 05 06 07 08 09 10 11; do
    bucket "registry-production-origin-push-$i" "registry-production-origin-push-$i"
done
bucket registry-production-origin-push-12 some-other-bucket
expect_deletables "push: only buckets more than 10 behind the live one, by listed name" production push \
    "registry-production-origin-push-11
registry-production-origin-push-12"

fixtures
echo registry-production-origin-push-00 > "$work/fixtures/live"
bucket registry-production-origin-push-01 registry-production-origin-push-00
for i in 02 03 04 05 06 07 08 09 10 11 12 13; do
    bucket "registry-production-origin-push-$i" "registry-production-origin-push-$i"
done
expect_deletables "push: metadata.json can't make another bucket count as the live one" production push ""

if [ "$failures" -gt 0 ]; then
    echo "$failures test(s) failed." >&2
    exit 1
fi
echo "All list-buckets tests passed."
