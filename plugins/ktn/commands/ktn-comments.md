---
name: ktn-comments
description: |
  Refactor Go doc-comments to the canonical go.dev/doc/comment style.
  Drops Javadoc-style Params:/Returns: blocks. Preserves `//:` intention
  markers and `See: <repo>#<n>` issue annotations.
  Run via `/ktn-comments [path]` when installed in a project,
  `/ktn:ktn-comments [path]` under the plugin, or `ktn-linter skill
  comments [path]`.
ktn-managed: true
---

# /ktn-comments (plugin: /ktn:ktn-comments) — Go Doc Comment Refactor (KTN doctrine)

Read the doctrine in `ktn-comments/doctrine.md` then walk the target
path. For every Go declaration, ensure the doc comment follows the
canonical go.dev/doc/comment style (free prose, first line starts with
the declaration name). For every `//:` block-intention comment, ensure
it begins with an action verb. Preserve any block annotated with
`See: <repo>#<n>` or `//ktn:keep`.

After edits, run `gofmt -w` and `ktn-linter run --only-rule
KTN-COMMENT-FUNC` on the touched files. Fix any remaining diagnostic
before moving on. There is no equivalent check for `//:` block-intention
rewrites — KTN-COMMENT-BLOCK was removed, so a pass scoped to it reports
nothing whatever the file contains.

Output a JSON summary:

```json
{
  "files": <int>,
  "edits": [{"path": "...", "decl": "...", "kind": "doc|block"}],
  "preserved": [{"path": "...", "reason": "issue-link|ktn:keep"}],
  "unresolved": [{"path": "...", "reason": "..."}],
  "out_of_scope_skipped": [{"path": "...", "reason": "..."}]
}
```
