#!/usr/bin/env bash
# report-failure.sh NAME LOG...: say which tests failed in a workflow run (smoke.yml, slow.yml).
# Prints an annotation, which can be read without a login (a job's log can't). With
# OPEN_ISSUE=1, a scheduled run, it also opens the issue "Scheduled NAME failed on main", or
# comments on the one that is open. Needs RUN (the run's address), and for the issue REPO and
# GH_TOKEN. The names come from pytest's summary lines, so the run needs f and E in its -r:
# a bare -rs drops them, and issue #917 listed nothing.
set -euo pipefail
name=$1
shift
logs=()
for f in "$@"; do if [ -f "$f" ]; then logs+=("$f"); fi; done
sum=
if [ ${#logs[@]} -gt 0 ]; then
	sum=$(grep -hE '^(FAILED|ERROR) ' "${logs[@]}" | cut -c1-300 | head -40 || true)
	# Stopped before pytest's summary (a time limit, a crash): how each log ends.
	[ -n "$sum" ] || sum="No test is named as failed. The end of each log:
$(for f in "${logs[@]}"; do echo "== $f"; tail -n 12 "$f" | cut -c1-300; done)"
else
	sum="No log: the run stopped before its tests started."
fi
echo "::error title=$name failed::$(printf '%s\n' "$sum" | awk 'BEGIN { ORS = "%0A" } { gsub(/\r/, ""); gsub(/%/, "%25"); print }')"
[ "${OPEN_ISSUE:-}" = 1 ] || exit 0
title="Scheduled $name failed on main"
body=$(mktemp)
trap 'rm -f "$body"' EXIT
{ echo "$title: $RUN"; echo; echo '```'; printf '%s\n' "$sum"; echo '```'; } > "$body"
open=$(gh issue list -R "$REPO" --state open --search "in:title \"$title\"" --json number --jq '.[0].number // empty')
if [ -n "$open" ]; then gh issue comment "$open" -R "$REPO" -F "$body"
else gh issue create -R "$REPO" --title "$title" -F "$body"; fi
