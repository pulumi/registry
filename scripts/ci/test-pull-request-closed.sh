#!/bin/bash

# Tests for how scripts/ci/pull-request-closed.sh cleans up a closed pull request's preview
# buckets. aws, s5cmd and curl are stubbed, so this needs only bash and jq; no network.
#
# Run directly (./scripts/ci/test-pull-request-closed.sh) or via `make test-pull-request-closed`.

set -o errexit -o pipefail

repo=$(cd "$(dirname "$0")/../.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

failures=0

# The stubs read and change state in files under $FIXTURES:
#   commits            the pull request's commit SHAs, one per line
#   params/<sha>       the bucket SSM records for that commit
#   buckets/<bucket>   the bucket exists; the file holds its object count
#   forbidden/<bucket> head-bucket is refused for that bucket
#   no-rb/<bucket>     aws s3 rb fails for that bucket
#   ssm-fail/<sha>     deleting that commit's SSM entry fails
#   comments           every PR comment the script posts
mkdir -p "$work/bin" "$work/bin-s5cmd"

cat > "$work/bin/aws" <<'STUB'
#!/bin/bash
sha_of() { local name=${1#/registry/commits/}; echo "${name%/bucket}"; }
case "$1 $2" in
    "ssm get-parameter")
        sha=$(sha_of "$4")
        if [ -e "$FIXTURES/params/$sha" ]; then
            cat "$FIXTURES/params/$sha"
        else
            echo "An error occurred (ParameterNotFound) when calling the GetParameter operation" >&2
            exit 254
        fi
        ;;
    "ssm delete-parameter")
        sha=$(sha_of "$4")
        if [ -e "$FIXTURES/ssm-fail/$sha" ]; then
            echo "An error occurred (ThrottlingException) when calling the DeleteParameter operation" >&2
            exit 254
        elif [ -e "$FIXTURES/params/$sha" ]; then
            rm "$FIXTURES/params/$sha"
        else
            echo "An error occurred (ParameterNotFound) when calling the DeleteParameter operation" >&2
            exit 254
        fi
        ;;
    "s3api head-bucket")
        if [ -e "$FIXTURES/forbidden/$4" ]; then
            echo "An error occurred (403) when calling the HeadBucket operation: Forbidden" >&2
            exit 254
        elif [ ! -e "$FIXTURES/buckets/$4" ]; then
            echo "An error occurred (404) when calling the HeadBucket operation: Not Found" >&2
            exit 254
        fi
        ;;
    "s3 rb")
        bucket=${3#s3://}
        if [ -e "$FIXTURES/no-rb/$bucket" ] || [ "$(cat "$FIXTURES/buckets/$bucket")" != 0 ]; then
            echo "remove_bucket failed: s3://$bucket" >&2
            exit 1
        fi
        rm "$FIXTURES/buckets/$bucket"
        ;;
    *)
        echo "unexpected aws call: $*" >&2
        exit 1
        ;;
esac
STUB

cat > "$work/bin-s5cmd/s5cmd" <<'STUB'
#!/bin/bash
target=${*: -1}
bucket=${target#s3://}
echo 0 > "$FIXTURES/buckets/${bucket%%/*}"
STUB

cat > "$work/bin/curl" <<'STUB'
#!/bin/bash
url=${*: -1}
case "$url" in
    */pulls/*/commits*page=1)
        jq -R -s 'split("\n") | map(select(length > 0)) | map({sha: .})' "$FIXTURES/commits"
        ;;
    */pulls/*/commits*)
        echo '[]'
        ;;
    https://comments.test/*)
        echo "$*" >> "$FIXTURES/comments"
        ;;
    *)
        exit 22
        ;;
esac
STUB
chmod +x "$work/bin/aws" "$work/bin/curl" "$work/bin-s5cmd/s5cmd"

cat > "$work/event.json" <<'EVENT'
{"number": 7, "action": "closed", "pull_request": {"_links": {"comments": {"href": "https://comments.test/7"}}}}
EVENT

# Usage: fixtures   (starts an empty set)
fixtures() {
    rm -rf "$work/fixtures"
    mkdir -p "$work/fixtures"/{params,buckets,forbidden,no-rb,ssm-fail}
    : > "$work/fixtures/commits"
    : > "$work/fixtures/comments"
}

# Usage: preview <sha> [bucket]   records the commit and its bucket in SSM
preview() {
    echo "$1" >> "$work/fixtures/commits"
    echo "${2:-registry-testing-origin-pr-7-$1}" > "$work/fixtures/params/$1"
}

# Usage: bucket <name>   creates the bucket with some objects in it
bucket() {
    echo 3 > "$work/fixtures/buckets/$1"
}

# Usage: run [extra PATH dir]   runs the script, keeping its exit status in $status
run() {
    status=0
    (cd "$repo" && PATH="${1:+$1:}$work/bin:$PATH" FIXTURES="$work/fixtures" \
        AWS_ACCESS_KEY_ID=x AWS_SECRET_ACCESS_KEY=x GITHUB_TOKEN=x DEPLOYMENT_ENVIRONMENT=testing \
        GITHUB_EVENT_NAME=pull_request GITHUB_EVENT_PATH="$work/event.json" \
        ./scripts/ci/pull-request-closed.sh) > "$work/out" 2>&1 || status=$?
}

# Usage: expect <description> <exit status> <buckets left> <SSM entries left> <comments posted>
expect() {
    local buckets params comments
    buckets=$(ls "$work/fixtures/buckets" | sort | xargs)
    params=$(ls "$work/fixtures/params" | sort | xargs)
    comments=$(wc -l < "$work/fixtures/comments" | tr -d ' ')
    if [[ "$status" == "$2" && "$buckets" == "$3" && "$params" == "$4" && "$comments" == "$5" ]]; then
        echo "ok   - $1"
    else
        echo "FAIL - $1: got exit $status, buckets [$buckets], params [$params], comments $comments;" \
            "want exit $2, buckets [$3], params [$4], comments $5" >&2
        sed 's/^/       /' "$work/out" >&2
        failures=$((failures + 1))
    fi
}

fixtures
preview a1; bucket registry-testing-origin-pr-7-a1
preview a2; bucket registry-testing-origin-pr-7-a2
echo b1 >> "$work/fixtures/commits"
run "$work/bin-s5cmd"
expect "deletes every preview bucket and its SSM entry, then comments" 0 "" "" 1

fixtures
preview a1; bucket registry-testing-origin-pr-7-a1
preview a2 registry-testing-origin-push-a2; bucket registry-testing-origin-push-a2
run "$work/bin-s5cmd"
expect "leaves a bucket that isn't this PR's preview" 0 "registry-testing-origin-push-a2" "a2" 1

fixtures
preview a1; bucket registry-testing-origin-pr-7-a1; touch "$work/fixtures/no-rb/registry-testing-origin-pr-7-a1"
preview a2; bucket registry-testing-origin-pr-7-a2
run "$work/bin-s5cmd"
expect "a bucket that won't delete keeps its SSM entry, the rest go on, and the job fails" 1 \
    "registry-testing-origin-pr-7-a1" "a1" 0

fixtures
preview a1; bucket registry-testing-origin-pr-7-a1; touch "$work/fixtures/ssm-fail/a1"
preview a2; bucket registry-testing-origin-pr-7-a2
run "$work/bin-s5cmd"
expect "an SSM entry that won't delete fails the job without stopping the rest" 1 "" "a1" 0
rm "$work/fixtures/ssm-fail/a1"
run "$work/bin-s5cmd"
expect "a re-run removes the SSM entry of a bucket that's already gone" 0 "" "" 1

fixtures
preview a1; bucket registry-testing-origin-pr-7-a1; touch "$work/fixtures/forbidden/registry-testing-origin-pr-7-a1"
run "$work/bin-s5cmd"
expect "a bucket head-bucket can't reach is skipped and keeps its SSM entry" 0 \
    "registry-testing-origin-pr-7-a1" "a1" 1

if command -v s5cmd > /dev/null 2>&1; then
    echo "skip - s5cmd is installed here, so the failed-install case can't run"
else
    fixtures
    preview a1; bucket registry-testing-origin-pr-7-a1
    run
    expect "a bucket s5cmd can't be installed for keeps its SSM entry, and the job fails" 1 \
        "registry-testing-origin-pr-7-a1" "a1" 0
fi

if [ "$failures" -gt 0 ]; then
    echo "$failures test(s) failed." >&2
    exit 1
fi
echo "All pull-request-closed tests passed."
