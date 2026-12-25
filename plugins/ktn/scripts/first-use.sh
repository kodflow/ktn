#!/bin/bash
#
# first-use.sh — the agent plugin's first-use step.
#
# Generated: do not edit the published copy, the next release replaces it.
# Run by the plugin's SessionStart hook (hooks/hooks.json). The plugin's
# other hooks and the mcpServers key of its plugin.json call
# "${CLAUDE_PLUGIN_DATA}/bin/ktn-hook" and ".../ktn-linter" by absolute path;
# this puts both there.
#
# With arguments (`claude SessionStart`), it then becomes ktn-hook with them,
# and ktn-hook reads the session's standard input. Hooks of one event run in
# parallel, so a download hook beside the briefing left ktn-hook missing in the
# first session: the two are one command.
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
# temporary directory to tmp/, its output to first-use.log. It prints nothing
# on stdout of its own, since a SessionStart hook's stdout is added to the
# session: what is there is ktn-hook's.
#
# Runs under the bash 3.2 macOS ships: no associative array, no ${v,,}, no
# mapfile.

set -eu

data="${CLAUDE_PLUGIN_DATA:-}"
if [ -z "$data" ]; then
    echo "ktn plugin: CLAUDE_PLUGIN_DATA is not set; nothing installed" >&2
    exit 1
fi

bin="${data}/bin"

# hand_over ARGS — becomes ktn-hook when the hook asked for it.
hand_over() {
    if [ "$#" -gt 0 ]; then
        exec "${bin}/ktn-hook" "$@"
    fi
    exit 0
}

# Already there: every later session costs two tests. Updates are the
# binary's own business (`ktn-linter upgrade`), never this step's.
if [ -x "${bin}/ktn-linter" ] && [ -x "${bin}/ktn-hook" ]; then
    hand_over "$@"
fi

root="${CLAUDE_PLUGIN_ROOT:-}"
if [ -z "$root" ]; then
    root="$(cd "$(dirname "$0")/.." && pwd)"
fi
installer="${root}/scripts/install.sh"
if [ ! -f "$installer" ]; then
    echo "ktn plugin: ${installer} is missing; nothing installed" >&2
    exit 1
fi

mkdir -p "$bin" "${data}/tmp"
log="${data}/first-use.log"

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
hand_over "$@"
