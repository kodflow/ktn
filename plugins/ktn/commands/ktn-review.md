---
name: ktn-review
description: |
  Review and fix KTN-Linter violations across every enabled rule, phase by
  phase, using the plan the MCP tool `plan` already generates. Reads each
  rule's good/bad example before touching code and never suppresses a
  violation. Run via `/ktn-review [path]` when installed in a project, or
  `/ktn:ktn-review [path]` under the plugin.
ktn-managed: true
---

# /ktn-review (plugin: /ktn:ktn-review) — KTN Violation Review & Fix

Read the doctrine in `ktn-review/doctrine.md` and the pipeline in
`ktn-review/pipeline.md` before touching anything — they define what a
minimal, non-suppressing fix means on this project and the phase order
that keeps sequential structural changes from invalidating parallel work.

Call the MCP tool `plan` (`mcp__ktn-linter__plan`, or
`mcp__plugin_ktn_ktn-linter__plan` under the plugin) with `path` set to the
absolute directory to review (the project root for the whole tree); the plan
covers it and every package below it. Pass `plan_mode` only to force one of
auto (default), surgical, package, batched, migration or legacy. The tool
writes nothing: its result carries `markdown`, `files` (the plan and context
documents with their content) and `total_violations`. Zero violations
means nothing to do — report that and stop; Phase 9 health advisories are
informational only, not something this skill acts on.

Otherwise, dispatch `ktn-review-orchestrator` with the `path` and the plan
documents from the `files` of the result. It
works the phases in the order `pipeline.md` describes — structural phases
sequentially with a re-scan between each, later phases fanned out by
each chain's touched-file set once the tracer finds its call sites — and
validates every fix with `ktn-go-validator` before moving on, retrying a
failed fix against `ktn-violation-fixer` up to twice before reporting it
unresolved.

After the orchestrator returns, output a JSON summary:

```json
{
  "phases_completed": <int>,
  "violations_fixed": <int>,
  "violations_unresolved": [{"file": "...", "rule": "...", "message": "...", "reason": "..."}],
  "files_touched": ["..."]
}
```

`message` is the original diagnostic text (rule + file + message is the
unresolved-violation fingerprint `pipeline.md`'s Phase 6 convergence
loop uses — deliberately not line number, which a later fix elsewhere
in the file can shift); `reason` explains why it stayed unresolved
(e.g. "gofmt failure persisted after 2 retries").
