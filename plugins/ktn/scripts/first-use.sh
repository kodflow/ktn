#!/bin/bash
#
# first-use.sh — the agent plugin's first-use step.
#
# Generated: do not edit the published copy, the next release replaces it.
# Run by the plugin's SessionStart hook (hooks/hooks.json) and as its MCP
# server (the mcpServers key of its plugin.json). The plugin's other hooks call
# "${CLAUDE_PLUGIN_DATA}/bin/ktn-hook" by absolute path; this puts ktn-hook and
# ktn-linter there.
#
# `claude SessionStart`: it then becomes ktn-hook with these words, and
# ktn-hook reads the session's standard input. Hooks of one event run in
# parallel, so a download hook beside the briefing left ktn-hook missing in the
# first session: the two are one command.
#
# `mcp serve`: it then becomes ktn-linter with these words. The host starts the
# server without waiting for SessionStart, so in the first session the two run
# at once: one of them installs, the other waits for it. The host gives a
# server MCP_TIMEOUT milliseconds to start (30000 when unset); the server
# leaves before that with a message rather than be killed without one. It
# installs by itself only when no hook does, as when the plugin is enabled in
# the middle of a session. Its standard output is the MCP protocol: nothing
# but ktn-linter writes there.
#
# It reuses install.sh, shipped beside it as scripts/install.sh, rather than a
# second copy of its logic: the published release of the public mirror, the
# signature of checksums.txt and the archive's checksum verified BEFORE
# extraction, a staged rename per binary. It only names the directory (KTN_INSTALL_DIR) and turns off the
# installer's edit of a .mcp.json in the current directory
# (KTN_SKIP_MCP_CONFIG=1).
#
# Fails closed: a wrong or missing signature or checksum, a download failure,
# or an archive without ktn-hook exits 1 and installs nothing usable. 1 and
# never 2, so a machine with no network keeps its session: the host reports
# the error and goes on, ktn-hook is not run, and the next session tries
# again. Writes nothing
# outside ${CLAUDE_PLUGIN_DATA}: the binaries go to bin/, the installer's
# temporary directory to tmp/, its output to first-use.log, and install.lock
# names the one process that installs. It prints nothing on stdout of its own,
# since a SessionStart hook's stdout is added to the session.
#
# The lock saves a second download. What keeps a binary whole, lock or not, is
# install.sh: it stages each one beside its place and renames it there.
#
# Runs under the bash 3.2 macOS ships: no associative array, no ${v,,}, no
# mapfile. macOS has no flock, so the lock is a directory.

set -eu

data="${CLAUDE_PLUGIN_DATA:-}"
if [ -z "$data" ]; then
    echo "ktn plugin: CLAUDE_PLUGIN_DATA is not set; nothing installed" >&2
    exit 1
fi

bin="${data}/bin"
log="${data}/first-use.log"
lock="${data}/install.lock"

mode="${1:-}"

# hand_over ARGS — becomes what the caller asked for.
hand_over() {
    case "$mode" in
        "") exit 0 ;;
        mcp) exec "${bin}/ktn-linter" "$@" ;;
        *) exec "${bin}/ktn-hook" "$@" ;;
    esac
}

# ready — the binaries this caller runs are in place.
ready() {
    [ -x "${bin}/ktn-linter" ] && { [ "$mode" = mcp ] || [ -x "${bin}/ktn-hook" ]; }
}

# Already there: every later session costs a test or two. Updates are the
# binary's own business (`ktn-linter upgrade`), never this step's.
if ready; then
    hand_over "$@"
fi

install_binaries() {
    root="${CLAUDE_PLUGIN_ROOT:-}"
    if [ -z "$root" ]; then
        root="$(cd "$(dirname "$0")/.." && pwd)"
    fi
    installer="${root}/scripts/install.sh"
    if [ ! -f "$installer" ]; then
        echo "ktn plugin: ${installer} is missing; nothing installed" >&2
        exit 1
    fi

    if ! TMPDIR="${data}/tmp" KTN_INSTALL_DIR="$bin" KTN_SKIP_MCP_CONFIG=1 \
        bash "$installer" >"$log" 2>&1 </dev/null; then
        echo "ktn plugin: installing ktn-linter into ${bin} failed; see ${log}" >&2
        tail -n 5 "$log" >&2 || true
        exit 1
    fi

    # install.sh tolerates an archive without ktn-hook (one of an old release);
    # the plugin's hooks cannot run without it.
    if [ ! -x "${bin}/ktn-hook" ]; then
        echo "ktn plugin: the release archive carries no ktn-hook; the hooks cannot run" >&2
        exit 1
    fi
    echo "ktn plugin: ktn-linter installed in ${bin}" >&2
}

# How long this caller waits for another's installation, in seconds: under the
# time the host gives it (hooks/hooks.json for the hook, MCP_TIMEOUT for the
# server).
budget=110
if [ "$mode" = mcp ]; then
    millis="${MCP_TIMEOUT:-30000}"
    case "$millis" in
        "" | *[!0-9]*) millis=30000 ;;
    esac
    budget=$((millis / 1000 - 5))
fi

# abandoned — the lock's owner is gone: killed before it could remove it. A
# lock older than any installation is abandoned too, whatever process now
# wears its number.
unowned=0
abandoned() {
    owner="$(cat "${lock}/pid" 2>/dev/null || true)"
    case "$owner" in
        "" | *[!0-9]*)
            # Just taken, the number not written yet; or never written.
            unowned=$((unowned + 1))
            [ "$unowned" -ge 5 ]
            ;;
        *)
            unowned=0
            ! kill -0 "$owner" 2>/dev/null ||
                [ -n "$(find "$lock" -maxdepth 0 -mmin +10 2>/dev/null)" ]
            ;;
    esac
}

mkdir -p "$bin" "${data}/tmp"
# The server leaves the download to the hook starting beside it, which has
# longer to make it.
if [ "$mode" = mcp ]; then
    sleep 2
fi
SECONDS=0
while ! ready; do
    if mkdir "$lock" 2>/dev/null; then
        trap 'rm -rf "$lock"' EXIT
        trap 'exit 1' HUP INT TERM
        echo "$$" >"${lock}/pid"
        ready || install_binaries
        rm -rf "$lock"
        trap - EXIT HUP INT TERM
        break
    fi
    if abandoned; then
        # A rename, so that two waiters do not both clear the same directory.
        # A second one can still move a lock taken between its test and this
        # line: the cost is a second download, never a damaged binary, since
        # install.sh renames each one into place.
        if mv "$lock" "${lock}.old.$$" 2>/dev/null; then
            rm -rf "${lock}.old.$$"
        fi
        continue
    fi
    if [ "$SECONDS" -ge "$budget" ]; then
        echo "ktn plugin: ktn-linter is still being installed in ${bin}; once it is there, reconnect the server from /mcp (see ${log})" >&2
        exit 1
    fi
    sleep 1
done
hand_over "$@"
