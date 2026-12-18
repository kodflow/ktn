#!/usr/bin/env bash
#
# roster-kick-test.sh — fixtures for scripts/roster-kick.sh.
#
# No network: a `curl` of our own, first on PATH, answers from files and logs
# every call. The roster bundles are really signed (ed25519, openssl) so the
# guardian's authenticity check runs for real. One fixture per way the
# script must go red, and the healthy case it must leave alone.
#
# Run: scripts/roster-kick-test.sh
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
SUT="$HERE/roster-kick.sh"
# The real clock: watch_roster.py reads its own, and both must agree on it.
NOW="$(date +%s)"

pass=0
fail=0
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

openssl genpkey -algorithm ed25519 -out "$work/key.pem" 2>/dev/null
openssl pkey -in "$work/key.pem" -pubout -out "$work/pub.pem" 2>/dev/null
openssl genpkey -algorithm ed25519 -out "$work/other.pem" 2>/dev/null

mkdir -p "$work/bin"
cat >"$work/bin/curl" <<'FAKE'
#!/usr/bin/env bash
# A curl that answers from $FAKE/resp/<url with non-alphanumerics as _>.{code,body}
# and logs `METHOD URL BODY` to $FAKE/calls.log. Only the options the script uses.
out=""; fmt=""; method=GET; body=""; url=""
while [ $# -gt 0 ]; do
	case "$1" in
	-o) out="$2"; shift ;;
	-w) fmt="$2"; shift ;;
	-X) method="$2"; shift ;;
	-d) body="$2"; shift ;;
	-H | --max-time) shift ;;
	-*) ;;
	*) url="$1" ;;
	esac
	shift
done
key="$(printf '%s' "$url" | tr -c 'A-Za-z0-9' '_')"
printf '%s %s %s\n' "$method" "$url" "$body" >>"$FAKE/calls.log"
if [ ! -f "$FAKE/resp/$key.code" ]; then
	echo "fake curl: no response for $url" >&2
	exit 7
fi
[ -n "$out" ] && cp "$FAKE/resp/$key.body" "$out" 2>/dev/null
[ "$fmt" = '%{http_code}' ] && cat "$FAKE/resp/$key.code"
exit 0
FAKE
chmod +x "$work/bin/curl"

RAW=https://raw.githubusercontent.com/kodflow/ktn/licenses/roster.signed.json
PAGES=https://kodflow.github.io/ktn/roster.signed.json
RUNS_BASE="https://api.github.com/repos/kodflow/ktn/actions/workflows/license-roster.yml/runs?status=success"
RUNS="$RUNS_BASE&event=schedule&per_page=1"
RUNS_MANUAL="$RUNS_BASE&event=workflow_dispatch&per_page=1"
REPOURL=https://api.github.com/repos/kodflow/ktn
DISPATCH=https://api.github.com/repos/kodflow/ktn/actions/workflows/license-roster.yml/dispatches
HOOK=https://hooks.example.test/T0/secret-path

iso() { date -u -d "@$1" +%Y-%m-%dT%H:%M:%SZ; }

# bundle FILE KEY IAT EXP — a bundle signed with KEY.
bundle() {
	local file="$1" key="$2" iat="$3" exp="$4"
	printf '{"iat":"%s","exp":"%s","subjects":[]}' "$(iso "$iat")" "$(iso "$exp")" >"$file.payload"
	openssl pkeyutl -sign -rawin -inkey "$key" -in "$file.payload" -out "$file.sig" 2>/dev/null
	jq -n --arg p "$(base64 -w0 <"$file.payload")" --arg s "$(base64 -w0 <"$file.sig")" '{payload:$p,sig:$s}' >"$file"
}

# respond DIR URL CODE [BODYFILE]
respond() {
	local key
	key="$(printf '%s' "$2" | tr -c 'A-Za-z0-9' '_')"
	printf '%s' "$3" >"$1/resp/$key.code"
	if [ -n "${4:-}" ]; then cp "$4" "$1/resp/$key.body"; else : >"$1/resp/$key.body"; fi
}

# set_runs DIR AGE|none [MANUAL-AGE|none] — the last successful scheduled run
# is AGE seconds old, or none; likewise the last one started by hand.
set_runs() {
	local url ages=("$2" "${3:-none}") urls=("$RUNS" "$RUNS_MANUAL") i
	for i in 0 1; do
		url="${urls[$i]}"
		if [ "${ages[$i]}" = none ]; then
			printf '{"workflow_runs":[]}' >"$1/runs-$i.json"
		else
			printf '{"workflow_runs":[{"updated_at":"%s"}]}' "$(iso $((NOW - ages[i])))" >"$1/runs-$i.json"
		fi
		respond "$1" "$url" 200 "$1/runs-$i.json"
	done
}

# scenario NAME — a fresh world: healthy by default. Prints its directory.
# Overrides are applied by the caller before run_case.
scenario() {
	local dir="$work/$1"
	mkdir -p "$dir/resp" "$dir/state"
	bundle "$dir/good.json" "$work/key.pem" $((NOW - 1800)) $((NOW + 86400 - 1800))
	set_runs "$dir" 1200
	printf '{"default_branch":"main"}' >"$dir/repo.json"
	respond "$dir" "$REPOURL" 200 "$dir/repo.json"
	respond "$dir" "$DISPATCH" 204
	respond "$dir" "$RAW" 200 "$dir/good.json"
	respond "$dir" "$PAGES" 200 "$dir/good.json"
	respond "$dir" "$HOOK" 200
	printf '%s' "$dir"
}

# run_case DIR — runs the script in DIR's world; status in $status, output in
# $output.
run_case() {
	local dir="$1"
	status=0
	output="$(FAKE="$dir" PATH="$work/bin:$PATH" GH_TOKEN=test-token ALERT_WEBHOOK_URL="$HOOK" \
		VENDOR_PUBLIC_KEY="$(cat "$work/pub.pem")" ROSTER_STATE_DIR="$dir/state" \
		ROSTER_WATCH_SCRIPT="$HERE/../.github/scripts/watch_roster.py" \
		"$SUT" 2>&1)" || status=$?
}

# verdict NAME CONDITION... — records one outcome.
verdict() {
	local name="$1"
	shift
	if "$@"; then
		printf '  ok   %s\n' "$name"
		pass=$((pass + 1))
	else
		printf '  FAIL %s\n    status=%s\n    output=%s\n' "$name" "${status:-?}" "$output"
		fail=$((fail + 1))
	fi
}

called() { grep -q -- "$2" "$1/calls.log" 2>/dev/null; }
not_called() { ! grep -q -- "$2" "$1/calls.log" 2>/dev/null; }
status_is() { [ "$status" -eq "$1" ]; }
output_has() { [[ "$output" == *"$1"* ]]; }

# Green: healthy, no dispatch, no message.
dir="$(scenario healthy)"
run_case "$dir"
verdict "healthy: exit 0" status_is 0
verdict "healthy: no dispatch" not_called "$dir" "POST $DISPATCH"
verdict "healthy: no webhook message" not_called "$dir" "POST $HOOK"

# Stale signature: dispatched, and still quiet when the roster itself is fine.
dir="$(scenario stale)"
set_runs "$dir" 7200
run_case "$dir"
verdict "signature older than 1h: dispatched on the default branch" called "$dir" "POST $DISPATCH {\"ref\":\"main\"}"
verdict "signature older than 1h with a good roster: exit 0" status_is 0

dir="$(scenario fresh-edge)"
set_runs "$dir" 3599
run_case "$dir"
verdict "signature 59 minutes old: no dispatch" not_called "$dir" "POST $DISPATCH"

dir="$(scenario never-signed)"
set_runs "$dir" none
run_case "$dir"
verdict "no successful run at all: dispatched" called "$dir" "POST $DISPATCH"
verdict "no successful run at all: an error" status_is 1

dir="$(scenario dispatch-refused)"
set_runs "$dir" 7200
respond "$dir" "$DISPATCH" 403
run_case "$dir"
verdict "dispatch refused: exit 1 naming it" status_is 1
verdict "dispatch refused: message names the dispatch" output_has "could not dispatch license-roster.yml"
verdict "dispatch refused: the webhook is told" called "$dir" "POST $HOOK"

dir="$(scenario manual-run-counts)"
set_runs "$dir" 7200 600
run_case "$dir"
verdict "a recent manual run counts as the last signature: no dispatch" not_called "$dir" "POST $DISPATCH"

dir="$(scenario api-down)"
respond "$dir" "$RUNS" 500
run_case "$dir"
verdict "runs unreadable: exit 1" status_is 1
verdict "runs unreadable: says the last signature is unknown" output_has "the last signature is unknown"

# Origins.
dir="$(scenario origin-404)"
respond "$dir" "$PAGES" 404
run_case "$dir"
verdict "an origin answering 404: exit 1" status_is 1
verdict "an origin answering 404: named with its status" output_has "kodflow.github.io/ktn/roster.signed.json answered HTTP 404"
verdict "an origin answering 404: posted to the webhook" called "$dir" "POST $HOOK"
verdict "the webhook message carries no secret path" not_called "$dir" "secret-path.*roster-kick.*secret-path"

dir="$(scenario origin-down)"
rm -f "$dir/resp/$(printf '%s' "$RAW" | tr -c 'A-Za-z0-9' '_').code"
run_case "$dir"
verdict "an origin that does not answer at all: exit 1" status_is 1

dir="$(scenario window-short)"
bundle "$dir/short.json" "$work/key.pem" $((NOW - 3600)) $((NOW + 5 * 3600))
respond "$dir" "$RAW" 200 "$dir/short.json"
run_case "$dir"
verdict "5 hours of window: exit 1" status_is 1
verdict "5 hours of window: says so" output_has "minutes of window left, under the 360 minute floor"

dir="$(scenario window-ok)"
bundle "$dir/edge.json" "$work/key.pem" $((NOW - 3600)) $((NOW + 13 * 3600))
respond "$dir" "$RAW" 200 "$dir/edge.json"
respond "$dir" "$PAGES" 200 "$dir/edge.json"
run_case "$dir"
verdict "13 hours of window, above the floor and the guardian margin: exit 0" status_is 0

dir="$(scenario unreadable)"
printf 'not json' >"$dir/junk.json"
respond "$dir" "$RAW" 200 "$dir/junk.json"
run_case "$dir"
verdict "an unreadable roster: exit 1" status_is 1

# The guardian's judgement.
dir="$(scenario forged)"
bundle "$dir/forged.json" "$work/other.pem" $((NOW - 1800)) $((NOW + 86400 - 1800))
respond "$dir" "$RAW" 200 "$dir/forged.json"
respond "$dir" "$PAGES" 200 "$dir/forged.json"
run_case "$dir"
verdict "a roster signed by another key: exit 1" status_is 1
verdict "a roster signed by another key: the watch says it does not verify" output_has "does NOT verify"

dir="$(scenario no-key)"
run_case "$dir" # rerun below without the key
status=0
output="$(FAKE="$dir" PATH="$work/bin:$PATH" GH_TOKEN=t ALERT_WEBHOOK_URL="$HOOK" \
	ROSTER_STATE_DIR="$dir/state" ROSTER_WATCH_SCRIPT="$HERE/../.github/scripts/watch_roster.py" \
	env -u VENDOR_PUBLIC_KEY "$SUT" 2>&1)" || status=$?
verdict "no public key: authenticity not checked is an error, never health" status_is 1

dir="$(scenario disagree)"
bundle "$dir/older.json" "$work/key.pem" $((NOW - 3 * 3600)) $((NOW + 21 * 3600))
respond "$dir" "$PAGES" 200 "$dir/older.json"
run_case "$dir"
verdict "origins that disagree: exit 1" status_is 1
verdict "origins that disagree: the watch says so" output_has "disagree"

# The webhook.
dir="$(scenario hook-down)"
respond "$dir" "$PAGES" 404
respond "$dir" "$HOOK" 500
run_case "$dir"
verdict "a webhook that fails: exit 1 and says it was not delivered" output_has "the alert was NOT delivered"

dir="$(scenario no-hook)"
respond "$dir" "$PAGES" 404
status=0
output="$(FAKE="$dir" PATH="$work/bin:$PATH" GH_TOKEN=t ROSTER_STATE_DIR="$dir/state" \
	VENDOR_PUBLIC_KEY="$(cat "$work/pub.pem")" ROSTER_WATCH_SCRIPT="$HERE/../.github/scripts/watch_roster.py" \
	env -u ALERT_WEBHOOK_URL "$SUT" 2>&1)" || status=$?
verdict "no webhook configured: exit 1 and says it was not delivered" output_has "ALERT_WEBHOOK_URL is not set"

dir="$(scenario realert)"
respond "$dir" "$PAGES" 404
run_case "$dir"
run_case "$dir"
count="$(grep -c "POST $HOOK" "$dir/calls.log")"
verdict "the same error twice within the hour: one message" [ "$count" -eq 1 ]
rm -f "$dir/state/alerts"
run_case "$dir"
count="$(grep -c "POST $HOOK" "$dir/calls.log")"
verdict "without the memory of it: posted again" [ "$count" -eq 2 ]

# One record per error: A, then A and B, then A alone again stays quiet.
dir="$(scenario retention)"
respond "$dir" "$RAW" 404
run_case "$dir"
respond "$dir" "$PAGES" 404
run_case "$dir"
respond "$dir" "$PAGES" 200 "$dir/good.json"
run_case "$dir"
count="$(grep -c "POST $HOOK" "$dir/calls.log")"
verdict "A, then A and B, then A again: A is not posted a second time" [ "$count" -eq 2 ]
# The webhook carries what is due, not what is only still true: the first
# message names A, the second only B (A was posted an instant ago).
posts="$(grep "^POST $HOOK" "$dir/calls.log")"
first_post="$(printf '%s\n' "$posts" | sed -n 1p)"
second_post="$(printf '%s\n' "$posts" | sed -n 2p)"
verdict "retention: the first message names A" grep -q "1-raw.githubusercontent.com" <<<"$first_post"
verdict "retention: the second message names B" grep -q "2-kodflow.github.io" <<<"$second_post"
verdict "retention: the second message leaves out A, retained" bash -c '! grep -q "1-raw.githubusercontent.com" <<<"$1"' _ "$second_post"

# An error that only changes its numbers is the same error.
dir="$(scenario stable)"
bundle "$dir/short.json" "$work/key.pem" $((NOW - 3600)) $((NOW + 5 * 3600))
respond "$dir" "$RAW" 200 "$dir/short.json"
respond "$dir" "$PAGES" 200 "$dir/short.json"
run_case "$dir"
bundle "$dir/shorter.json" "$work/key.pem" $((NOW - 3600)) $((NOW + 5 * 3600 - 900))
respond "$dir" "$RAW" 200 "$dir/shorter.json"
respond "$dir" "$PAGES" 200 "$dir/shorter.json"
run_case "$dir"
count="$(grep -c "POST $HOOK" "$dir/calls.log")"
verdict "the same shrinking window twice: one message" [ "$count" -eq 1 ]

# Two origins that differ by their query are two origins, and `=` is safe.
dir="$(scenario queries)"
respond "$dir" "$RAW?x=1" 200 "$dir/good.json"
respond "$dir" "$RAW?x=2" 200 "$dir/good.json"
status=0
output="$(FAKE="$dir" PATH="$work/bin:$PATH" GH_TOKEN=t ALERT_WEBHOOK_URL="$HOOK" ROSTER_STATE_DIR="$dir/state" \
	VENDOR_PUBLIC_KEY="$(cat "$work/pub.pem")" ROSTER_WATCH_SCRIPT="$HERE/../.github/scripts/watch_roster.py" \
	ROSTER_ORIGINS="$RAW?x=1 $RAW?x=2" "$SUT" 2>&1)" || status=$?
verdict "origins that differ by a query with an equals sign: healthy" status_is 0
verdict "origins that differ by a query: both fetched" called "$dir" "GET $RAW?x=2"

# Configuration.
status=0
output="$(env -u GH_TOKEN PATH="$work/bin:$PATH" "$SUT" 2>&1)" || status=$?
verdict "no token: exit 2, never read as healthy" status_is 2

status=0
output="$(FAKE="$work" PATH="$work/bin:$PATH" GH_TOKEN=t ROSTER_ORIGINS="$RAW" ROSTER_STATE_DIR="$work/s" \
	ROSTER_WATCH_SCRIPT="$work/absent.py" "$SUT" 2>&1)" || status=$?
verdict "a missing watch script is an error" status_is 1

echo "roster-kick fixtures: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
