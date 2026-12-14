#!/usr/bin/env bash
# Copy stdin to stdout with a zero-width space after each @ that GitHub would
# read as a mention, so text written by a model can't ping people or teams.
# An @ after a word character or / (user@host, a URL's /@user) is left alone.
set -euo pipefail
export LC_ALL=C
exec sed -E 's/(^|[^A-Za-z0-9_\/])@([A-Za-z0-9])/\1@\xe2\x80\x8b\2/g'
