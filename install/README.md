# Installing ktn-linter

This is the reference the `ktn:ktn` plugin skill points to. It exists as a
standalone document, not inline in the skill, so the steps stay correct even
if the skill's own wording drifts — read this first if the two ever disagree.

There are two ways to run ktn-linter with the agent, and they do not mix:

1. **The plugin** (`/plugin install ktn`): nothing else to install.
2. **Without the plugin**: install the binary, then wire it per user and
   per project.

## 1. With the plugin

The plugin carries its own wiring and fetches its own binaries:

- the `mcpServers` entry of `plugins/ktn/.claude-plugin/plugin.json` starts `${CLAUDE_PLUGIN_DATA}/bin/ktn-linter mcp serve` (the plugin ships no `.mcp.json`);
- `plugins/ktn/hooks/hooks.json` runs `${CLAUDE_PLUGIN_DATA}/bin/ktn-hook` as
  command hooks on `PostToolUse` (`Edit|Write`), `SessionStart` and
  `TaskCompleted`;
- `plugins/ktn/hooks/first-use.json` runs `plugins/ktn/scripts/first-use.sh`
  at session start. When `ktn-linter` or `ktn-hook` is missing from
  `${CLAUDE_PLUGIN_DATA}/bin`, it runs the plugin's copy of `install.sh`
  into that directory: latest release of this repository, signature of
  `checksums.txt` then checksum of the archive verified before extraction,
  nothing installed when either is wrong or missing, nothing written outside
  `${CLAUDE_PLUGIN_DATA}`. Its log is `${CLAUDE_PLUGIN_DATA}/first-use.log`.

Checking the signature needs nothing more than macOS 10.15.4 or later, or a
current Linux, already has: an `openssl` that supports ed25519, or
`ssh-keygen` from OpenSSH 8.1 or later. With neither, or without network, the
session goes on with no ktn-linter, and the next session tries again.
`ssh-keygen` can check releases from 1.55.0 on.

`/ktn:ktn-review` needs ktn-linter 1.55.0 or later: it calls the MCP tool
`plan`, which older releases do not have.

These files are generated from the ktn-linter release they were published
with and must not be edited here: the release workflow republishes them and
fails when a published byte differs from its source.

On the very first session the MCP server can start before the binaries are
there and show as failed in `/mcp`; reconnect it there, or start a new
session, once `${CLAUDE_PLUGIN_DATA}/bin/ktn-linter version` answers.

Upgrade with `"${CLAUDE_PLUGIN_DATA}/bin/ktn-linter" upgrade`; the first-use
step only installs what is missing.

## 2. Without the plugin

### The binary

```bash
curl -sSL https://raw.githubusercontent.com/kodflow/ktn/main/install.sh | bash
```

Resolves the latest release, verifies the signature of `checksums.txt`, then
the archive against that file before extracting, and installs `ktn-linter` and
`ktn-hook` into `/usr/local/bin` when writable, falling back to `~/.local/bin`
otherwise. `install.sh` at the root of this repository is the one installer:
the setup action runs it, and the plugin carries the same file.

The signature is checked with what the machine has:

| Tool | Releases it can check |
| ---- | --------------------- |
| an `openssl` that supports ed25519, such as OpenSSL 3 | every signed release |
| `ssh-keygen` from OpenSSH 8.1 or later (macOS 10.15.4 and later) | 1.55.0 and later |

With neither, or for an older release with `ssh-keygen` alone, the installer
refuses, installs nothing and says what to install. On macOS:

```bash
brew install openssl@3
curl -sSL https://raw.githubusercontent.com/kodflow/ktn/main/install.sh | OPENSSL="$(brew --prefix openssl@3)/bin/openssl" bash
```

Already installed? Use `ktn-linter upgrade` rather than rerunning the
installer — it is the same checksum-verified replacement in place, and it
additionally retries via a non-interactive `sudo -n` when the install
directory itself needs elevated rights to replace (a root-owned
`/usr/local/bin` being the common case). `-n` never prompts: with no cached
credential or passwordless rule, it fails fast with a clear error instead of
hanging.

### The hooks, once per user

```bash
ktn-linter hook install
```

Writes the command hooks that run `ktn-hook` (by its absolute path, never a
name looked up in `PATH`) into `~/.claude/settings.json`: `PostToolUse`,
`SessionStart`, `TaskCompleted`. A second run writes nothing; entries an
older release wrote are replaced in place, every other entry keeps its bytes.

### The MCP server, per project

From the project root:

```bash
ktn-linter mcp install
```

Writes the `ktn-linter` entry of the project's `.mcp.json`, launched as
`ktn-linter mcp serve`. Idempotent: an existing entry is left alone, every
other entry keeps its bytes. `--no-hooks` skips the hooks it would otherwise
add to `.claude/settings.json`.

## 3. Verify

Standalone install:

```bash
ktn-linter version
```

In the agent, run `/mcp` and confirm `ktn-linter` shows as connected. If the
binary is installed but `/mcp` does not see it, the install landed somewhere
not on the `PATH` the agent resolves — re-check the install directory
against `echo "$PATH"` rather than reinstalling.

Plugin install:

```bash
"${CLAUDE_PLUGIN_DATA}/bin/ktn-linter" version
```

Then run `/mcp` to reconnect the server. `PATH` plays no part here: the
plugin starts its binaries by absolute path.
