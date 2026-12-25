---
name: ktn-review-doctrine
ktn-managed: true
---

# KTN Violation Fix Doctrine

Source of truth: this project's own `CLAUDE.md` and `ktn-linter rules
<code>`. When either disagrees with a general Go convention, the project's
own doctrine wins — it exists precisely because KTN encodes stricter rules
than the language requires.

A plugin install puts no `ktn-linter` in the PATH. Where this file says `rules
<code>` or `ktn-linter run`, the MCP tools answer: `rules`
(`mcp__ktn-linter__rules`, or `mcp__plugin_ktn_ktn-linter__rules` under the
plugin) and `scan` (`mcp__ktn-linter__scan`, or
`mcp__plugin_ktn_ktn-linter__scan`).

## Mandatory

- Before touching a violation, run `ktn-linter rules <code>` and fix
  toward the documented good pattern — never invent a different shape.
  The plan/context files carry the violation locations and messages, not
  the good/bad examples; those come from `rules <code>` specifically.
- Fix the minimal diff that resolves the violation. A bug fix does not need
  surrounding cleanup; do not refactor, rename, or restructure beyond what
  the rule requires.
- Preserve behavior exactly. A lint fix changes structure, naming, or
  idiom — never the program's observable behavior — unless the violation
  itself is a correctness rule (e.g. `KTN-ERROR-*`, `govet` wrappers),
  in which case the fix corrects the bug the rule caught.
- Re-run the linter (`ktn-linter run <path>`, scoped with `--only-rule` or
  `--phases` where possible) after every fix and confirm the diagnostic is
  gone before moving to the next one.

## Forbidden

- `//nolint`, `//ktn:scaffold`, or any other suppression marker. This
  project runs zero-marker exemptions — heuristics decide what's exempt,
  never a comment.
- Path-based exclusions of any kind (`IsTestdataPath`, `strings.Contains(path,
  "testdata")`, a new `exclude:` entry, or similar) used to make a
  violation stop being reported instead of fixing it.
- Modifying, creating, or loosening `.ktn-linter.yaml` to disable a rule or
  shrink the active phase/rule set. Configuration management is not this
  skill's responsibility — fix the code, not the linter's config.
- Marking a violation as fixed without the corresponding diagnostic having
  actually disappeared from a real `ktn-linter run` invocation. A fix that
  "should" work is not a fix until it's verified.
- Touching a file outside the violation's own package/scope unless the fix
  genuinely requires it (e.g. updating a caller after a signature change
  the rule mandated) — and even then, the change stays minimal.

## Structural violations need extra care

Rules in phase 1 (`KTN-STRUCT-COHESION`, `KTN-STRUCT-SPLITPREFIX`, ...) can
create, move, or delete files. Any phase whose `NeedsRerun` is true in the
context file changes the set of files/lines every later phase refers to —
fix and re-run before trusting subsequent phase data, never work multiple
`NeedsRerun` phases from a single stale scan.

`KTN-STRUCT-PARTITION` is the package-level owner of a layout problem. It
reports HIGH-confidence MERGES only — declarations that form one group and
live in several files — and it reports them once per group, never once per
declaration. When it fires, colocate the group; do not split the file it names
in response, and do not treat it as an instruction to reorganise the package.

## Structural questions the linter will not answer

The MCP tool `structure` (`mcp__ktn-linter__structure`, or `mcp__plugin_ktn_ktn-linter__structure` under the plugin; `path` = the package directory) answers a question no rule does: how a package's
declarations, and one large type's methods, divide into responsibilities. It
is advisory throughout and nothing in it gates.

Its output includes a REMAINDER: declarations the engine declined to place,
each with a reason code and the evidence for and against every destination it
considered. Read that section as a result, not as a gap.

**An unassigned declaration is never a violation.** There is no rule for it,
it never appears in `ktn-linter run`, and there is nothing to suppress. Do not
invent a fix for one; do not "clean it up" by moving the declaration to its
nearest-looking group; do not create `misc.go`, `common.go` or `helpers.go` to
hold it. Every one of those is the shortcut the engine deliberately refused,
and the engine refuses to bless it when a plan proposes it too.

When a remainder genuinely needs resolving — a real reorganisation, with
architectural reasons the linter cannot see:

1. Call `structure` with `mode: "plan"` and `path` = the package directory —
   a skeleton with one BLANK slot per unplaced declaration, in `document`.
2. Fill each slot from context the linter does not have: the package's
   documentation, its call sites, its tests, the project's conventions.
   `DEFER` is a real answer and the right one when nothing defensible is
   available; a blank slot means exactly that.
3. Call `structure` with `mode: "validate"` and the filled plan, as text, in
   the `plan` argument (no file, nothing in `/tmp`) — SUPPORTED / PLAUSIBLE /
   CONTRADICTED per decision, plus structural faults that make the plan
   unusable.
4. Apply only what is not CONTRADICTED, then re-run the analysis on the code.
   The code is the proof; the plan is thrown away.

PLAUSIBLE means the engine cannot confirm the decision and sees nothing
against it — that is a green light, not a warning. CONTRADICTED means it has
positive evidence against it: do not apply that decision, and do not look for
a way around it. There is no `--force`, no override flag and no configuration
that turns a demonstrated finding off. If the engine is wrong, fix the ENGINE.

## Assisted finding

An ASSISTED finding rests on a hypothesis (closed world, heuristic, mock
fact) the linter cannot prove. It is reported, never exempted, and only a
signed verdict pinned to the code dismisses it. The finding carries an
`assisted` object (reason, decl, occ, pin, ifaces) and, when the rule
supplies them, `observed`, `questions`, `false_positive_if`, `defect_if`
and `fix`. Read those fields — `assisted.questions` — instead of cutting
the message apart.

1. Read the reason and the questions, then check them against the code.
   If the answers show a real defect, fix it like any other violation.
2. If they do not, change NOTHING. Leave the finding open and write the
   question for the committer in your report; a false positive is judged
   by a human, not forced into a fix that bends the code to the rule.
3. NEVER write, complete or sign a verdict — no ```` ```yaml verdicts ````
   block in an ADR, no command run to record one. A verdict is
   the human's signature on a judgement the agent cannot make for them. Where
   the MCP `verdict` tool exists, use it to READ the facts of a
   finding, never to sign.
4. `KTN-VERDICT-NOPIN` is a defect of the RULE (a finding that cannot be
   pinned cannot be dismissed): report it as such, do not work around it.

## DTO convention

Group DTOs by conversation, not one per file and not by direction. A
request and its response are read together and change together:

```
user.go         domain type and its methods
user_wire.go    every request/response/params DTO for that domain
user_mapper.go  DTO <-> domain conversion, when non-trivial
```

A struct targeted by `KTN-STRUCT-CTOR` may be a DTO (serialization
boundary type). Check for a `json:`/`yaml:`/`xml:` tag, or a name ending
in `DTO`, `Request`, `Response`, `Params`, `Input`, `Output`, `Payload`,
`Message`, `Event`, `Command`, or `Query`, before assuming a constructor
is the right fix — DTOs are exempt by design, not by suppression.

There is no `dto:` tag: no rule reads one. Never add
a struct tag to satisfy a linter: tags describe the wire format, not the
file layout.

## Verbosity

Concision is not a goal for commit-adjacent reasoning, but the code diff
itself should be as small as the rule allows. A fix that touches ten lines
to satisfy a rule a two-line change would have resolved is not minimal.
