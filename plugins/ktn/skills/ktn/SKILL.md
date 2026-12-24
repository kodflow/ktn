---
name: ktn
description: This skill should be used when the user wants to "install ktn-linter", "set up ktn-linter", "upgrade ktn-linter", asks why the ktn-linter MCP server or its hooks are not responding, or wants Go code linted with ktn-linter.
---

# ktn — install, check or upgrade ktn-linter

With this plugin enabled there is nothing to install by hand. The plugin
runs its two binaries, `ktn-linter` and `ktn-hook`, from its own data
directory, `${CLAUDE_PLUGIN_DATA}/bin`, and never looks them up in `PATH`:

- the `mcpServers` key of its `plugin.json` starts `${CLAUDE_PLUGIN_DATA}/bin/ktn-linter mcp serve`;
- its `hooks/hooks.json` runs `${CLAUDE_PLUGIN_DATA}/bin/ktn-hook` on
  `PostToolUse` (edits), `SessionStart` and `TaskCompleted`;
- its first-use step (`hooks/first-use.json`, a `SessionStart` hook) puts
  both binaries there when they are missing: it downloads the latest
  release of https://github.com/kodflow/ktn, verifies the signature of
  the release's `checksums.txt` and the archive against it before
  extracting, and installs nothing if either check fails. It uses OpenSSL 3.0
  or later, or the `ssh-keygen` macOS ships (releases from 1.55.0 on). Its
  log is `${CLAUDE_PLUGIN_DATA}/first-use.log`.

`install/README.md` at the root of https://github.com/kodflow/ktn is the
reference for every other way to install ktn-linter.

## 1. Check the binaries

```bash
"${CLAUDE_PLUGIN_DATA}/bin/ktn-linter" version
```

If the file is missing, read `${CLAUDE_PLUGIN_DATA}/first-use.log`: it
says which download or which checksum failed. Then start a new session, or
run the first-use step yourself. Claude Code substitutes
`${CLAUDE_PLUGIN_DATA}` in the text of a skill but does not export it to
Bash, so the command passes it explicitly:

```bash
CLAUDE_PLUGIN_DATA="${CLAUDE_PLUGIN_DATA}" bash "${CLAUDE_PLUGIN_ROOT}/scripts/first-use.sh"
```

## 2. Check the MCP server

Run `/mcp` and look for the plugin's `ktn-linter` server. On the very first
session the server can start before the first-use step has finished; it
then shows as failed. Once the binaries are there, reconnect it from `/mcp`
or start a new session.

## 3. Upgrade

```bash
"${CLAUDE_PLUGIN_DATA}/bin/ktn-linter" upgrade
```

It replaces the binary in place after the same checksum verification. The
first-use step never upgrades: it only installs what is missing.

## Without the plugin

A project that does not use this plugin installs the binary with the
universal installer and wires itself with `ktn-linter mcp install` and
`ktn-linter hook install`; `install/README.md` gives the commands. With the
plugin enabled, those per-project entries are not needed.
