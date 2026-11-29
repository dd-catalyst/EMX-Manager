#!/bin/sh
# Pass the reviewed native EMX argv after "sh -s --". Keep solver artifacts
# on the compute node and reserve stdout for the completed Touchstone file.
set -eu
umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/emxm.XXXXXXXX")
printf 'Remote work directory: %s\n' "$work" >&2
cd "$work"
"$@" --format=touchstone -s network.s4p >&2
test -s network.s4p
cat network.s4p
