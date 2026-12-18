#!/usr/bin/env bash
#
# roster-kick.sh — re-run the roster signature and watch it, from a scheduler
# that is not GitHub's.
#
# Every ktn-linter binary checks its licence in the signed roster, valid 24
# hours. license-roster.yml signs it again every 20 minutes on GitHub's own
# `schedule`, and GitHub does not promise to run a scheduled workflow: runs are
# delayed or dropped (a 26 hour gap already outlasted the window, and the
# guardian, roster-watch.yml, runs on the same scheduler and falls with it).
# This script is the part that does not depend on it. A timer on a host of
# ours (scripts/roster-kick.timer, every 15 minutes) runs it:
#
#   1. reads the last SUCCESSFUL run of the signing workflow; when it is older
#      than ROSTER_MAX_AGE_SECONDS (1 hour), triggers license-roster.yml by
#      workflow_dispatch (the workflow already accepts it);
#   2. fetches every origin of the roster; any answer but 200, or a window
#      (`exp` minus now) under ROSTER_MIN_WINDOW_SECONDS (6 hours), is an error;
#   3. runs .github/scripts/watch_roster.py, the guardian's own judgement, over
#      what those origins served;
#   4. on any error posts one message to the webhook ALERT_WEBHOOK_URL.
#
# It writes nothing to the repository and signs nothing: its token may only
# start a workflow. Needs bash, curl, jq and python3, and openssl when a
# public key is configured.
#
# Configuration, all from the environment — the token and the webhook address
# are never written in this repository:
#   GH_TOKEN            required. Actions: write on this one repository.
#   ALERT_WEBHOOK_URL   where an error is posted (JSON with `text` and
#                       `content`, so Slack, Mattermost and Discord accept it).
#                       Without it the error is on stderr and the exit status.
#   VENDOR_PUBLIC_KEY   the PUBLIC half of the signing key (PEM), for the
#   VENDOR_PUBLIC_KEY_FILE  authenticity check — the value, or a file holding
#                       it. Without either the guardian reports that the check
#                       could not be made, which is an error.
#   ROSTER_ORIGINS      whitespace-separated origin URLs; default the two the
#                       client reads. A test origin goes here (CLAUDE.md).
#   ROSTER_REPO, ROSTER_WORKFLOW, GITHUB_API_URL, ROSTER_MAX_AGE_SECONDS,
#   ROSTER_MIN_WINDOW_SECONDS, ROSTER_STATE_DIR, ROSTER_REALERT_SECONDS
#                       defaults below.
#
# Exit: 0 healthy, 1 an error was found (and posted), 2 a missing setting or
# tool, so a broken timer is never read as a healthy roster.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$HERE/.." && pwd)"

REPO="${ROSTER_REPO:-kodflow/ktn}"
WORKFLOW="${ROSTER_WORKFLOW:-license-roster.yml}"
API="${GITHUB_API_URL:-https://api.github.com}"
MAX_AGE="${ROSTER_MAX_AGE_SECONDS:-3600}"
MIN_WINDOW="${ROSTER_MIN_WINDOW_SECONDS:-21600}"
REALERT="${ROSTER_REALERT_SECONDS:-3600}"
STATE_DIR="${ROSTER_STATE_DIR:-${XDG_STATE_HOME:-${HOME:-/tmp}/.local/state}/roster-kick}"
ORIGINS="${ROSTER_ORIGINS:-https://raw.githubusercontent.com/kodflow/ktn/licenses/roster.signed.json https://kodflow.github.io/ktn/roster.signed.json}"
WATCH="${ROSTER_WATCH_SCRIPT:-$REPO_ROOT/.github/scripts/watch_roster.py}"
NOW="$(date +%s)"

for tool in curl jq python3; do
	if ! command -v "$tool" >/dev/null 2>&1; then
		echo "roster-kick: $tool is required and was not found" >&2
		exit 2
	fi
done
# The guardian verifies the signature with openssl, and only when a key is set.
if { [ -n "${VENDOR_PUBLIC_KEY:-}" ] || [ -n "${VENDOR_PUBLIC_KEY_FILE:-}" ]; } && ! command -v openssl >/dev/null 2>&1; then
	echo "roster-kick: openssl is required to verify the signature and was not found" >&2
	exit 2
fi
if [ -z "${GH_TOKEN:-}" ]; then
	echo "roster-kick: GH_TOKEN is not set (Actions: write on $REPO)" >&2
	exit 2
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
errors=()

# api METHOD PATH [BODY] — one call to the GitHub API; the body and the status
# land in $work/api.body and $work/api.code. The token goes to $API and to
# nothing else.
api() {
	local method="$1" path="$2" body="${3:-}" args=()
	args=(-sS --max-time 30 -o "$work/api.body" -w '%{http_code}' -X "$method"
		-H "Authorization: Bearer $GH_TOKEN" -H 'Accept: application/vnd.github+json'
		-H 'X-GitHub-Api-Version: 2022-11-28')
	if [ -n "$body" ]; then
		args+=(-d "$body")
	fi
	if ! curl "${args[@]}" "$API$path" >"$work/api.code" 2>"$work/api.err"; then
		echo 000 >"$work/api.code"
	fi
}

# 1. The last signature that succeeded. A successful run of this workflow is
# not always a signature: an opened request runs the `dedupe` job alone and
# still concludes `success`. A scheduled run, or one started by hand, always
# signs, so the newest of those two is what is read. A label that signed in
# between only makes the next dispatch an extra, harmless re-signature.
last_success=""
for event in schedule workflow_dispatch; do
	api GET "/repos/$REPO/actions/workflows/$WORKFLOW/runs?status=success&event=$event&per_page=1"
	if [ "$(cat "$work/api.code")" = 200 ]; then
		found="$(jq -r '.workflow_runs[0].updated_at // empty' "$work/api.body")"
		# ISO 8601 UTC sorts as text.
		if [[ "$found" > "$last_success" ]]; then
			last_success="$found"
		fi
	else
		errors+=("could not read the $event runs of $WORKFLOW (HTTP $(cat "$work/api.code")): the last signature is unknown")
	fi
done

stale=0
if [ -z "$last_success" ]; then
	stale=1
	[ "${#errors[@]}" -gt 0 ] || errors+=("no successful scheduled or manual run of $WORKFLOW was found")
else
	last_epoch="$(jq -rn --arg t "$last_success" '$t | fromdateiso8601' 2>/dev/null || echo 0)"
	if [ $((NOW - last_epoch)) -gt "$MAX_AGE" ]; then
		stale=1
	fi
fi

# Stale or unknown: sign now. The dispatch is the remedy; its failure is an
# error, since nothing else will start the signature.
if [ "$stale" -eq 1 ]; then
	api GET "/repos/$REPO"
	branch="$(jq -r '.default_branch // empty' "$work/api.body" 2>/dev/null)"
	branch="${branch:-main}"
	api POST "/repos/$REPO/actions/workflows/$WORKFLOW/dispatches" "{\"ref\":\"$branch\"}"
	if [ "$(cat "$work/api.code")" = 204 ]; then
		echo "roster-kick: last signature ${last_success:-unknown}, older than ${MAX_AGE}s: $WORKFLOW dispatched on $branch"
	else
		errors+=("could not dispatch $WORKFLOW on $branch (HTTP $(cat "$work/api.code")): the roster is not being re-signed")
	fi
fi

# 2. Every origin: 200, and a window of at least MIN_WINDOW left.
served=()
index=0
for url in $ORIGINS; do
	index=$((index + 1))
	file="$work/origin-$index.json"
	code="$(curl -sS --max-time 30 -o "$file" -w '%{http_code}' "$url" 2>/dev/null || echo 000)"
	# The guardian splits its arguments at the first `=` and keys them by name:
	# a name with none, and unique per origin, whatever the URLs look like.
	name="$index-$(printf '%s' "$url" | sed -E 's#^[a-z]+://##; s#\?.*$##; s#=#_#g')"
	if [ "$code" != 200 ]; then
		errors+=("origin $name answered HTTP $code instead of 200")
		: >"$file"
	else
		exp="$(jq -r '.payload | @base64d | fromjson | .exp' "$file" 2>/dev/null || true)"
		exp_epoch="$(jq -rn --arg t "$exp" '$t | fromdateiso8601' 2>/dev/null || true)"
		if [ -z "$exp_epoch" ]; then
			errors+=("origin $name serves a roster whose expiry cannot be read")
		elif [ $((exp_epoch - NOW)) -lt "$MIN_WINDOW" ]; then
			errors+=("origin $name serves a roster with $(((exp_epoch - NOW) / 60)) minutes of window left, under the $((MIN_WINDOW / 60)) minute floor")
		fi
	fi
	served+=("$name=$file")
done

# 3. The guardian's judgement of the signature, authenticity included.
if [ -f "$WATCH" ]; then
	key_file=""
	if [ -n "${VENDOR_PUBLIC_KEY:-}" ]; then
		key_file="$work/vendor.pub"
		printf '%s\n' "$VENDOR_PUBLIC_KEY" >"$key_file"
	elif [ -r "${VENDOR_PUBLIC_KEY_FILE:-}" ]; then
		key_file="$VENDOR_PUBLIC_KEY_FILE"
	fi
	report="$work/report.md"
	if watched="$(SIGNER_LAST_SUCCESS="$last_success" VENDOR_PUBLIC_KEY_FILE="$key_file" \
		REPORT_PATH="$report" RUNNER_TEMP="$work" GITHUB_OUTPUT='' \
		python3 -I "$WATCH" "${served[@]}" 2>"$work/watch.err")"; then
		if printf '%s\n' "$watched" | grep -qx 'alarm=true'; then
			# One error per finding (the bullets before "What to check"), so that
			# each is told apart, and remembered, on its own.
			found_any=0
			while IFS= read -r finding; do
				errors+=("the watch: ${finding#- }")
				found_any=1
			done < <(awk '/^## /{exit} /^- /{print}' "$report" 2>/dev/null)
			if [ "$found_any" -eq 0 ]; then
				errors+=("the watch judged the served roster unhealthy and left no finding to read")
			fi
		fi
	else
		errors+=("watch_roster.py failed: $(head -c 300 "$work/watch.err")")
	fi
else
	errors+=("$WATCH is missing: the signature was not judged")
fi

# 4. Healthy, or one message.
if [ "${#errors[@]}" -eq 0 ]; then
	echo "roster-kick: healthy (last signature $last_success, ${index} origin(s) answered 200)"
	rm -f "$STATE_DIR/alerts" 2>/dev/null
	exit 0
fi

message="roster-kick ($REPO): $(printf '%s; ' "${errors[@]}")"
printf '%s\n' "$message" >&2

# An error is posted once per ROSTER_REALERT_SECONDS: an outage lasts hours and
# the timer fires every 15 minutes. What identifies an error is its text without
# the digits, so a window that shrinks by a minute between two ticks is still the
# same error, and one record per error is kept, so one that returns after
# another came and went is still known. A new error is posted at once, and the
# first one always is. An error that is gone is forgotten.
state="$STATE_DIR/alerts"
keys=()
for error in "${errors[@]}"; do
	keys+=("$(printf '%s' "$error" | tr -d '0-9' | cksum | cut -d' ' -f1)")
done
declare -A seen
if [ -r "$state" ]; then
	while read -r seen_key seen_at; do
		seen["$seen_key"]="$seen_at"
	done <"$state"
fi
# The webhook carries only the errors that are due; stderr (above) has them all.
fresh=0
due_errors=()
for i in "${!keys[@]}"; do
	key="${keys[$i]}"
	if [ -z "${seen[$key]:-}" ] || [ $((NOW - seen[$key])) -ge "$REALERT" ]; then
		fresh=1
		due_errors+=("${errors[$i]}")
	fi
done
if [ "$fresh" -eq 0 ]; then
	exit 1
fi
message="roster-kick ($REPO): $(printf '%s; ' "${due_errors[@]}")"

if [ -n "${ALERT_WEBHOOK_URL:-}" ]; then
	payload="$(jq -cn --arg m "$message" '{text: $m, content: $m}')"
	code="$(curl -sS --max-time 30 -o /dev/null -w '%{http_code}' -X POST \
		-H 'Content-Type: application/json' -d "$payload" "$ALERT_WEBHOOK_URL" 2>/dev/null || echo 000)"
	case "$code" in
	2??)
		# Every error present now is recorded: those just posted at NOW, the
		# others keep the time they were posted.
		if mkdir -p "$STATE_DIR" 2>/dev/null; then
			: >"$state.new"
			for key in "${keys[@]}"; do
				if [ -z "${seen[$key]:-}" ] || [ $((NOW - seen[$key])) -ge "$REALERT" ]; then
					printf '%s %s\n' "$key" "$NOW" >>"$state.new"
				else
					printf '%s %s\n' "$key" "${seen[$key]}" >>"$state.new"
				fi
			done
			mv "$state.new" "$state"
		fi
		;;
	*) echo "roster-kick: the webhook answered HTTP $code: the alert was NOT delivered" >&2 ;;
	esac
else
	echo "roster-kick: ALERT_WEBHOOK_URL is not set: the alert was NOT delivered" >&2
fi
exit 1
