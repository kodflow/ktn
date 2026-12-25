#!/usr/bin/env python3
"""Write the mandatory-update floor, and never lower it.

The floor is carried by the signed roster, so whatever lands here is signed and
served as the minimum version allowed to run. Two things used to be missing.

**It was not really validated.** A shell regex accepted `v01.02.03` and
`v1.0.0-`, neither of which a SemVer comparison reads the way the tag looks.
The workflow's own comment said why that matters — "a malformed value fails
open on every client" — and then checked shape rather than grammar.

**It could go DOWN.** `repository_dispatch` is a fire-and-forget event. Two
releases in quick succession, a retried delivery, a replayed payload: the
order of arrival is not the order of release, and the last writer won
unconditionally. A floor that moves backwards silently un-mandates an update
that was already mandatory, which is the failure nobody notices — the fleet
keeps running the version we decided to stop supporting.

So a floor only ever moves forward. An older version arriving late is reported
and dropped, which is the correct outcome for a message that is merely late.

**Each raise is dated**, in required-versions.json beside the floor, oldest
first: ``[{"v": "v1.55.0"}, {"at": "2026-12-28T09:12:40Z", "v": "v1.56.0"}]``.
build_roster.py signs that list, so it is public: versions and instants only.
An entry without "at" means the date is UNKNOWN; a date is never invented, and
signing the same version again never moves one. IMMEDIATE=1, which only a
person can set, records a raise with no date, or takes the date away from the
floor already standing.
"""
import datetime
import json
import os
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import state  # noqa: E402  (the path has to be set before this can resolve)

# SemVer 2.0.0, with the leading `v` this chain publishes and without build
# metadata. Leading zeros are rejected because SemVer says a numeric identifier
# must not have them, and a comparison that disagrees with the tag is worse
# than a refused release.
#
# Build metadata (`+sha`) is refused as well: it does not participate in
# precedence, so accepting it would publish a floor two clients could order
# differently depending on how carefully they parse.
SEMVER_RE = re.compile(
    r"^v(?P<major>0|[1-9]\d*)"
    r"\.(?P<minor>0|[1-9]\d*)"
    r"\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[A-Za-z-][0-9A-Za-z-]*))*))?$"
)
FLOOR = "required-version.txt"
HISTORY = "required-versions.json"

# An instant as this chain writes it: UTC, to the second, "Z". Nothing else is
# read back, because an instant read two ways is two dates.
INSTANT_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
INSTANT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

# The newest raise older than this is kept, everything before it is dropped. It
# only has to exceed the longest delay a reader grants: a build older than the
# kept entry then gets its date, which is past that delay all the same.
KEPT = datetime.timedelta(days=30)


def licenses_dir() -> pathlib.Path:
    """Where licence state lives — delegated, never reimplemented.

    This was a second copy of the same two lines. state.licenses_dir() is the
    one place that decides, and a duplicate is how the two drift: the moment
    the default or the variable name changes in one, this file keeps reading
    somewhere else and writes the version floor into a directory nothing
    signs.
    """
    return state.licenses_dir()


def fail(message: str) -> None:
    """Abort loudly: a floor nobody can satisfy blocks every client."""
    print(f"::error::{message}")
    sys.exit(1)


def precedence(version: str) -> tuple:
    """Order two versions the way SemVer says, or raise ValueError.

    A release outranks every prerelease of the same core version, a numeric
    prerelease identifier outranks nothing alphanumeric, and a shorter run of
    identifiers loses to a longer one that starts the same way. Comparing the
    strings instead would put v1.10.0 below v1.9.0 and v1.0.0 below
    v1.0.0-rc.1 — the second of which would un-mandate a real release.
    """
    match = SEMVER_RE.match(version)
    if not match:
        raise ValueError(f"{version!r} is not a SemVer tag")
    core = (int(match.group("major")), int(match.group("minor")), int(match.group("patch")))
    prerelease = match.group("prerelease")
    if prerelease is None:
        # 1 beats the 0 every prerelease carries: 1.0.0 > 1.0.0-rc.1.
        return (core, 1, [])
    identifiers = []
    for identifier in prerelease.split("."):
        if identifier.isdigit():
            identifiers.append((0, int(identifier), ""))
        else:
            identifiers.append((1, 0, identifier))
    return (core, 0, identifiers)


def current(path: pathlib.Path) -> str:
    """The floor on record, or "" until the first release publishes one."""
    if not path.exists():
        return ""
    return path.read_text().strip()


def now() -> datetime.datetime:
    """The instant of this run: UTC, to the second. Tests replace it."""
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def instant(stamp) -> datetime.datetime:
    """Read one recorded instant, or raise ValueError."""
    if not isinstance(stamp, str) or not INSTANT_RE.fullmatch(stamp):
        raise ValueError(f"{stamp!r} is not a UTC instant to the second")
    return datetime.datetime.strptime(stamp, INSTANT_FORMAT).replace(tzinfo=datetime.timezone.utc)


def read_history(path: pathlib.Path) -> list:
    """The recorded raises, reduced to "v" and "at", or raise ValueError.

    All of it or nothing: a list with one unreadable entry would date a build
    from the wrong raise. ValueError is the only failure, so that the signer
    can leave the list out without ever stopping on it.
    """
    try:
        recorded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, RecursionError) as problem:
        raise ValueError(f"it cannot be read ({type(problem).__name__})") from problem
    if not isinstance(recorded, list) or not recorded:
        raise ValueError("it is not a non-empty list")
    history = []
    for entry in recorded:
        if not isinstance(entry, dict) or not isinstance(entry.get("v"), str):
            raise ValueError("an entry names no version")
        precedence(entry["v"])
        kept = {"v": entry["v"]}
        # Membership, not truthiness: "" or null is a corrupt date, not the
        # recorded absence of one.
        if "at" in entry:
            instant(entry["at"])
            kept["at"] = entry["at"]
        history.append(kept)
    return history


def standing_history(path: pathlib.Path, floor: str) -> list:
    """The history ending on the floor, or what can honestly replace it.

    A missing, unreadable or stale history says nothing about when the floor
    standing now was set, so it is carried over without a date.
    """
    if path.exists():
        try:
            history = read_history(path)
        except ValueError as problem:
            print(f"::warning::{HISTORY} is not usable: {problem}. Starting it again.")
        else:
            if history[-1]["v"] == floor:
                return history
            print(f"::warning::{HISTORY} does not end on the floor {floor!r}. Starting it again.")
    # A floor that is not SemVer would void the whole list at signing.
    return [{"v": floor}] if SEMVER_RE.fullmatch(floor) else []


def pruned(history: list, moment: datetime.datetime) -> list:
    """Drop what precedes the newest raise older than KEPT."""
    for index in range(len(history) - 1, -1, -1):
        entry = history[index]
        if "at" in entry and moment - instant(entry["at"]) > KEPT:
            return history[index:]
    return history


def write_history(path: pathlib.Path, history: list) -> None:
    """One line, so that a diff on the branch reads as one decision."""
    path.write_text(json.dumps(history, sort_keys=True) + "\n")


def withdraw_date(path: pathlib.Path, floor: str) -> bool:
    """Make the date of the standing floor unknown; say whether anything changed.

    Without a history that ends on the floor, its date is unknown already.
    """
    if not path.exists():
        return False
    try:
        history = read_history(path)
    except ValueError as problem:
        print(f"::warning::{HISTORY} is not usable: {problem}. It gives no date to withdraw.")
        return False
    if history[-1]["v"] != floor or "at" not in history[-1]:
        return False
    del history[-1]["at"]
    write_history(path, history)
    return True


def main() -> None:
    immediate = os.environ.get("IMMEDIATE") == "1"
    version = os.environ.get("VERSION", "").strip()
    # A dispatch with no version would blank the floor and silently disable
    # mandatory updates, which is the failure nobody notices.
    if not version:
        fail("release-published carried no version — refusing to clear the floor.")
    try:
        arriving = precedence(version)
    except ValueError as problem:
        fail(
            f"{problem}. The floor is compared with SemVer on every client and a malformed "
            "value fails open there; refusing to publish an unusable floor."
        )

    path = licenses_dir() / FLOOR
    history_path = licenses_dir() / HISTORY
    recorded = current(path)
    if recorded:
        try:
            standing = precedence(recorded)
        except ValueError:
            # Corrupt state already on the branch. Replacing it with something
            # valid is strictly better than preserving it: every client is
            # currently reading a floor it cannot parse.
            print(
                f"::warning::the recorded floor {recorded!r} is not a SemVer tag; replacing "
                f"it with {version}."
            )
        else:
            if arriving < standing:
                # Asked by a person, this is a mistake and not a late delivery.
                if immediate:
                    fail(
                        f"{version} is older than the recorded floor {recorded}; an immediate "
                        "raise cannot move it backwards. Nothing written."
                    )
                # Not an error: a late or replayed dispatch is a normal thing
                # for an at-least-once delivery to do. Dropping it is the
                # correct handling, and saying so is how a genuine mistake —
                # a rolled-back release — gets noticed.
                print(
                    f"::warning::{version} is older than the recorded floor {recorded}; the "
                    "floor does not move backwards. Dispatch order is not release order, so "
                    "this is most likely a late delivery. Nothing written."
                )
                print(json.dumps({"floor": recorded, "changed": False}))
                return
            if arriving == standing:
                if immediate and withdraw_date(history_path, recorded):
                    print(f"{recorded} is already the floor; its date is withdrawn")
                    print(json.dumps({"floor": recorded, "changed": True}))
                    return
                print(f"{recorded} is already the floor; nothing written")
                print(json.dumps({"floor": recorded, "changed": False}))
                return

    moment = now()
    raised = {"v": version}
    if not immediate:
        raised["at"] = moment.strftime(INSTANT_FORMAT)
    history = standing_history(history_path, recorded) if recorded else []
    # The history first: the two files leave in one commit, and a failure
    # between them stops the job before it.
    write_history(history_path, pruned(history + [raised], moment))
    path.write_text(version + "\n")
    print(f"floor moved from {recorded or '(none)'} to {version}")
    print(json.dumps({"floor": version, "changed": True}))


if __name__ == "__main__":
    main()
