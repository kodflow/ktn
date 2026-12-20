# ktn-linter — public distribution

Public distribution channel for [ktn-linter](https://github.com/kodflow/ktn-linter),
a strict Go linter. This repository carries no source code: it holds the
universal installer and the prebuilt release binaries.

## Continuous integration

```yaml
permissions:
  id-token: write

steps:
  - uses: kodflow/ktn/setup@main
  - run: ktn-linter run ./...
```

**No key, and no repository secret.** The linter exchanges the runner's own
credentials for a token GitHub signs, and the published roster says which
accounts that covers. `id-token: write` is what lets the runner mint that
token; without it the run cannot prove it is CI and the licence check fails
with a message saying so.

**A CI run does not spend a device seat.** Your three devices stay yours.

### Which repositories a CI seat covers

A run is matched on the **numeric id of the repository's owner** — the
`repository_owner_id` GitHub writes into the token — never on who opened the
licence request. By default your licence covers repositories owned by your own
account. An organisation is a different owner with a different id, so its
repositories are covered only once that id is on your licence.

**One licence covers up to three owners**: its primary one (you, unless a
maintainer decided otherwise) and up to two more, typically organisations you
run CI in. Ask on your licence issue, giving the organisation's numeric id
(`gh api orgs/<org> --jq .id`). A maintainer adds it with a
`ciOwnerAlso:<numeric-id>` label on one of your approved requests and
re-applies `license:approved`; it is published at the next roster signature,
within about twenty minutes, with your licence's own term. `ciOwnerDrop:<id>`
removes one the same way. Each covered owner ends when your licence does.

**GitLab CI** is covered the same way, by the NUMBER of the namespace a job
runs in, on its instance. Write it in the "CI owner" field of the request as
`gitlab:<host>:<namespace id>` (for example `gitlab:gitlab.com:12345678`), never
as a path such as `group/project`, which is refused: a path can be renamed and
then taken by somebody else. A maintainer confirms it with a
`ciOwner:gitlab:<host>:<id>` label (or `ciOwnerAlso:`), and the instance is
listed in the signed roster for as long as one of its namespaces is covered.

Two things to know before you ask. Naming a GitLab namespace **replaces** your
default seat: without a "CI owner" your licence covers your own GitHub account,
and a claim for another owner leaves you with no GitHub CI seat until a
maintainer settles it. If you want to keep your GitHub CI as well, say so in the
request, and the maintainer applies `ciOwner:self` **and**
`ciOwnerAlso:gitlab:<host>:<id>`. And the request is a public issue and the
signed roster is public: the host of your GitLab instance becomes visible to
everyone, so do not name a private instance you do not want published.

When a run is refused because its owner is not covered,
`ktn-linter license status` says so and prints the id it presented:

```
Status:  NOT VALID — this roster requires CI runs to be authorised as CI, and it does not cover this GitHub account — contact the vendor
Reason:  CI_NOT_ENTITLED (no entry for this account id)
Owner:   this run presented repository_owner_id 183549249 — …
```

That id is the one to ask for. A binary older than the first release after
v1.45.4 cannot report a CI seat at all — it answers "No licence on this
machine" on every keyless runner, so `kodflow/ktn/setup` refuses even a
covered run; `setup` installs the latest release, so this resolves itself once
that release is out.

#### Example: kitsunium

Repositories of the `kitsunium` organisation (owner id `183549249`) run CI
under the `kodflow` licence (account `133899878`). The order matters, because
each step is useless without the one before it:

1. The `license status` fix (kodflow/ktn-linter) is merged **and released** —
   the setup action reads that command's verdict, and before the fix it never
   reports a CI seat.
2. This repository's support for several CI owners per licence is merged.
3. A maintainer adds `ciOwnerAlso:183549249` to an approved `kodflow` request
   (the latest enrolment, #35) and removes then re-applies
   `license:approved`. The device is already published, so this is a
   re-approval: no seat is spent and the term does not move.
4. The next roster signature (every twenty minutes) publishes
   `"ci": {"133899878": …, "183549249": …}` — both, with the same term.
5. Re-run the kitsunium workflow; `license status` reports
   `Subject: ci:kitsunium/<repo>` and `Status:  valid`.

This replaces passing a private key from a repository secret. That secret was
readable by every workflow in the repository and by everyone with write
access — and a CI credential is exactly the one that has to be revocable
without taking a person's machine offline with it. A token that expires in
minutes is a far smaller thing to hand a runner than a licence key that does
not expire at all.

`license-key` still works and is deprecated. A key passed that way is
installed as an ordinary device and **spends one of your three seats**; the
action warns when it sees one. Remove the input, grant `id-token: write`, and
the seat comes back.

The action installs the linter and verifies the licence before your workflow
continues — whichever way it was authorised. It fails there rather than
several steps later inside a lint run, because a licence problem and a lint
failure read nothing alike in a log.

## Getting a licence

Anyone with a GitHub account can ask for one; a maintainer decides.

A licence is bound to the GitHub account that opens the request. If you only
use GitLab, create a free GitHub account to ask for it.

1. **Generate a key.** `ktn-linter license create` mints a subject UUID and an
   ed25519 pair in `~/.ssh/`. The private half never leaves your machine —
   what travels is the public half.
2. **Open the issue it prints.** The command hands you a prefilled link. The
   account that opens the issue is the identity the licence is bound to;
   there is nothing else to prove.
3. **Wait for approval.** Opening the issue does nothing by itself. A
   maintainer applies the `license:approved` label, which is what publishes
   your key. Until then `ktn-linter` reports that your licence is not listed.
4. **It activates within about 20 minutes.** The roster is re-signed three
   times an hour; your licence starts working at the next signature.

### One licence per account, three devices per licence

The licence is the thing you hold: one per account, always. What it
authorises is up to **three devices** — your laptop, your desktop, one more
machine.

Each device carries its own subject UUID and its own keypair, generated on
that machine, and the private half never travels. That is not bookkeeping: a
key copied between machines cannot be revoked on one without breaking the
other, and it turns a stolen laptop into a problem for every machine you own.

**Adding a device** is the same four steps as the first one, run on the new
machine. Open a separate issue for it — one request at a time, so wait for a
decision before opening the next.

**A device inherits the licence's term.** A machine enrolled six months in
expires with the rest, not a year later: one licence, one date, one renewal.

**Out of seats?** Revoke a device you no longer use and its seat comes back
immediately. Seats are counted from published keys, so a revoked device stops
counting the moment the roster is re-signed.

**Rotating a key** reuses that device's UUID: run `ktn-linter license update`
on the machine and post the new key. Only the account the device is bound to
can rotate it, which is what stops someone claiming a UUID that is not
theirs. A rotation never extends your term — rotating a key and paying for
another year are different acts.

### Getting a key for CI

CI needs a private key in a repository secret, and a key in a secret is
readable by every workflow and by everyone with write access.

**You no longer need one.** A workflow granted `id-token: write` authorises
itself and spends no seat — see [Continuous integration](#continuous-integration).

A key is still needed for CI that is not GitHub Actions, since nothing else
can mint a token this linter knows how to check. Use one of your three device
seats for it and name it accordingly on the request, so the device you revoke
later is the one you meant.

Store the private key exactly as written, newlines included:

```bash
gh secret set KTN_LICENSE_KEY < ~/.ssh/<your-uuid>
```

The key must not be passphrase-protected — CI has nobody to type it.

### Updates are mandatory

The signed roster carries the minimum version allowed to run. When a release
raises it, an older binary refuses to start, upgrades itself, and re-runs the
command you typed — in the CLI and in the MCP daemon alike. There is no opt
out: the floor travels inside the same signed document the licence check
already reads, so it cannot be skipped by going offline.

Only one release is downloadable at a time. Older ones are removed from this
repository as each new one lands.

## Installation

```bash
curl -sSL https://raw.githubusercontent.com/kodflow/ktn/main/install.sh | bash
```

The installer resolves the latest release, verifies the signature of its
`checksums.txt`, then the archive against that file before extracting it, and
installs `ktn-linter` and `ktn-hook` into `/usr/local/bin` or `~/.local/bin`.
A missing or wrong signature or checksum installs nothing. See
[`install/README.md`](install/README.md#the-binary) for what the check needs.

Supported platforms:

| OS      | amd64 | arm64 |
| ------- | ----- | ----- |
| linux   | ✅    | ✅    |
| darwin  | ✅    | ✅    |
| windows | ✅    | —     |

## Claude Code plugin

This repository also serves as a Claude Code plugin marketplace:

```text
/plugin marketplace add kodflow/ktn
/plugin install ktn
```

The plugin registers the `ktn-linter` MCP server (live diagnostics as you
edit) and its command hooks (edits, session start, task completion). On the
first session it downloads the `ktn-linter` and `ktn-hook` binaries of the
latest release here, verified by the same installer, into its own data
directory; nothing is installed on `PATH`. It also brings:

- The `ktn:ktn` skill, which checks, repairs or upgrades that installation.
  See [`install/README.md`](install/README.md) for the procedure, with and
  without the plugin.
- `ktn:ktn-review [path]` — reviews and fixes violations phase by phase,
  using the plan the MCP tool `plan` generates.
- `ktn:ktn-comments [path]` — refactors Go doc-comments to the canonical
  `go.dev/doc/comment` style.

## Releases

This channel is rolling-latest: exactly one release is kept, so
`releases/latest` is always well defined and the repository never accumulates.

A consequence worth knowing: **older versions cannot be installed from here.**
`KTN_VERSION` only resolves while it names the current release — any earlier
tag has already been pruned and the installer fails loudly rather than
installing something else. Release candidates are never published here.

## Usage

```bash
ktn-linter run ./...
```

## Rules

`ktn-linter` runs several hundred analyzers: native KTN rules across naming,
structure, architecture, testing, performance, goroutines and modern Go
idioms, plus wrapped `go vet`, `modernize` and `staticcheck` checks. The
catalogue is generated from the running binary rather than duplicated here,
so it never drifts out of date:

```bash
ktn-linter rules                    # full catalogue, text output
ktn-linter rules --format=json      # machine-readable
ktn-linter rules --format=markdown  # for pasting into docs/PRs
```

## Configuration

```bash
ktn-linter config --generate        # write .ktn-linter.yaml with every rule
```

Per-rule severity, category filters, phase gating (`phases.enabled`) and
diff-vs-full review scope all live in `.ktn-linter.yaml`. `ktn-linter config
--generate` documents every key inline; there is no separate reference to
keep in sync.

## Provenance

Each release's archives carry a GitHub build-provenance attestation, checkable
with `gh attestation verify <archive> -R kodflow/ktn --signer-workflow kodflow/ktn/.github/workflows/attest-release.yml`. It proves the archive was
published by this repository's `attest-release` workflow, after the release
signature of `checksums.txt` was verified and every archive matched it. It does
not prove where the binary was compiled.

## License

See [LICENSE](LICENSE). All rights reserved.
