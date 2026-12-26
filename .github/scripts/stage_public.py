#!/usr/bin/env python3
"""Stage what one step publishes on the `licenses` branch, by name, or refuse.

That branch is public. Three steps of license-roster.yml write a set of files
that varies from run to run, so each one declares here which files it may add,
modify or delete, and nothing else is staged.

A change the step did not declare FAILS it, before anything is staged. Leaving
the file out quietly would be the other mistake: a revocation or a licence that
a script wrote and nobody published, in a run that reports success.

What each step declares, and what writes it:

``publish``
    ``<uuid>.pub`` of the approved subject (the workflow), ``enrolments.json``
    (record_owner.py), and ``<uuid>.meta.json`` of ANY device, because an
    ``expireAt:`` label restamps the whole licence (record_expiry.py). Without
    a private store, the account files those two scripts write as well.
``revoke``
    the deletion of ``<uuid>.pub`` and ``<uuid>.meta.json``, that subject only.
``reconcile``
    ``decisions.jsonl``, and the deletion of any device's ``<uuid>.pub`` and
    ``<uuid>.meta.json`` (reconcile_decisions.py). With a private store, the
    deletion of the commercial files (migrate_private_state.py).

IGNORED files count. An ignore rule that matched a declared file would hide a
licence from the commit, and one that matched any other file would hide the
surprise; so both are listed, and a declared file is staged whatever the rules
say.

USAGE, from the root of the public checkout:
    stage_public.py publish <uuid> | revoke <uuid> | reconcile
"""
import pathlib
import re
import stat
import subprocess
import sys

# state.py owns where licence state lives and how it is keyed.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import state  # noqa: E402  (the path has to be set before this can resolve)

# The shape parse_request.py accepts a subject in, so the shape of every name
# the approval chain can have written.
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"

WRITTEN = frozenset({"added", "modified"})
DELETED = frozenset({"deleted"})

# The commercial files an approval writes. The other names in
# state.COMMERCIAL_FILES are only read by it.
APPROVAL_ACCOUNT_FILES = (
    "accounts.json",
    "account-terms.json",
    "ci-owners.json",
    "device-owners.json",
)


def fail(message: str) -> None:
    print(f"::error::{message}")
    sys.exit(1)


def has_private_store(public: pathlib.Path) -> bool:
    """Whether the commercial files live elsewhere; set-but-equal counts as no."""
    return state.private_for(public).resolve() != public.resolve()


def declared(step: str, uuid: str, private_store: bool) -> list:
    """The (name pattern, kinds of change) this step may publish."""
    if step == "publish":
        account_files = () if private_store else APPROVAL_ACCOUNT_FILES
        return [
            (re.escape(uuid) + r"\.pub", WRITTEN),
            (UUID + r"\.meta\.json", WRITTEN),
            (r"enrolments\.json", WRITTEN),
        ] + [(re.escape(name), WRITTEN) for name in account_files]
    if step == "revoke":
        return [(re.escape(uuid) + r"\.(pub|meta\.json)", DELETED)]
    moved_away = state.COMMERCIAL_FILES if private_store else ()
    return [
        (r"decisions\.jsonl", WRITTEN),
        (UUID + r"\.(pub|meta\.json)", DELETED),
    ] + [(re.escape(name), DELETED) for name in moved_away]


def changes(root: pathlib.Path) -> list:
    """Every (path, kind) that differs from HEAD, ignored files included.

    NUL-separated, so a name holding a space or a newline is one name. Without
    rename detection a move is what it is on the branch: one file deleted and
    another added, each judged by its own name.
    """
    listing = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--no-renames",
         "--untracked-files=all", "--ignored=matching"],
        cwd=root, check=True, stdout=subprocess.PIPE,
    ).stdout
    found = []
    for record in filter(None, listing.split(b"\0")):
        code, path = record[:2].decode(), record[3:].decode("utf-8", "surrogateescape")
        try:
            mode = (root / path).lstat().st_mode
        except FileNotFoundError:
            found.append((path, "deleted"))
            continue
        if not stat.S_ISREG(mode):
            # A link publishes its target's path, and a directory listed here
            # is a repository of its own. No step writes either.
            found.append((path, "not a regular file"))
        else:
            found.append((path, "added" if code in ("??", "!!") or code[0] == "A" else "modified"))
    return found


def main() -> None:
    step, *rest = sys.argv[1:] or [""]
    uuid = rest[0] if rest else ""
    if step not in ("publish", "revoke", "reconcile"):
        fail(f"{step!r} is not a step that publishes licence state")
    # An empty subject would match nothing, and a revocation that finds nothing
    # to publish looks exactly like one that had already landed.
    if step != "reconcile" and not re.fullmatch(UUID, uuid):
        fail(f"{step} needs the subject it is for; {uuid!r} is not a canonical v4 uuid")

    root = pathlib.Path(".")
    rules = declared(step, uuid, has_private_store(root))
    found = changes(root)
    unexpected = [
        (path, kind)
        for path, kind in found
        if not any(kind in kinds and re.fullmatch(name, path) for name, kinds in rules)
    ]
    if unexpected:
        # repr: a newline in a name must not start another workflow command.
        for path, kind in unexpected:
            print(f"::error::{path!r} ({kind}) is not something the {step} step publishes")
        fail(
            f"{len(unexpected)} unexpected change(s) in the public checkout. Nothing was "
            "published. If the change is legitimate, declare it in stage_public.py."
        )

    paths = [path for path, _ in found]
    if paths:
        # --force: a declared file is published even if an ignore rule matches.
        subprocess.run(
            ["git", "--literal-pathspecs", "add", "--force", "--", *paths], cwd=root, check=True
        )
    print(f"{step}: staged {len(paths)} change(s)")


if __name__ == "__main__":
    main()
