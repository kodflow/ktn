#!/usr/bin/env python3
"""Tests for stage_public.py, through the workflow steps that call it.

Each test builds a workspace shaped like a run's (the scripts, a checkout of a
throwaway `licenses` branch, a private directory), lets the REAL scripts write
into it, then runs the shell of the step exactly as license-roster.yml carries
it and reads the commit that reached the origin.

A file missing from that commit is a licence or a revocation nobody published,
so what is compared is the whole list of changes, never a sample of it.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent
WORKFLOW = SCRIPTS.parent / "workflows" / "license-roster.yml"

FIRST = "11111111-2222-4333-8444-555555555555"
SECOND = "66666666-7777-4888-9999-aaaaaaaaaaaa"
NEW = "bbbbbbbb-cccc-4ddd-8eee-ffffffffffff"
HOLDER, HOLDER_ID = "a-holder", "4242"
TERM = "2031-03-01T00:00:00Z"
SEED_MESSAGE = "seed"

# Every commercial file, with one entry an approval could have left in it.
COMMERCIAL = {
    "accounts.json": {HOLDER: {"id": HOLDER_ID}},
    "account-quotas.json": {HOLDER_ID: 5},
    "account-terms.json": {HOLDER_ID: {"expiresAt": TERM}},
    "ci-owners.json": {HOLDER_ID: {"beneficiary": HOLDER_ID}},
    "device-owners.json": {FIRST: HOLDER_ID, SECOND: HOLDER_ID},
    "licences.json": {HOLDER: {"expiresAt": TERM}},
    "owners.json": {FIRST: HOLDER},
    "quotas.json": {HOLDER: 5},
    "unresolved-accounts.json": {"login:gone": {}},
}


def shell_of(job, step):
    """The `run:` text of one step, as the runner would hand it to bash."""
    lines = WORKFLOW.read_text().splitlines()
    start = lines.index(f"  {job}:")
    start = lines.index(f"      - name: {step}", start)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith("      - "):
            break
        if line.startswith("        run: ") and line.strip() != "run: |":
            return line.strip()[len("run: "):]
        if line == "        run: |":
            block = []
            for body in lines[index + 1:]:
                if body.strip() and not body.startswith(" " * 10):
                    break
                block.append(body[10:])
            return "\n".join(block)
    raise AssertionError(f"no shell in step {step!r} of job {job!r}")


class Workspace:
    """One run's directories, thrown away with the test."""

    def __init__(self, test, private_store=True):
        holder = tempfile.TemporaryDirectory()
        test.addCleanup(holder.cleanup)
        self.root = pathlib.Path(holder.name) / "workspace"
        self.state = self.root / "state"
        self.private = self.root / "private"
        self.origin = pathlib.Path(holder.name) / "origin.git"
        self.output = pathlib.Path(holder.name) / "github_output"
        self.output.touch()
        self.key = pathlib.Path(holder.name) / "subject.pub"
        (self.root / ".github").mkdir(parents=True)
        (self.root / ".github" / "scripts").symlink_to(SCRIPTS)
        self.private.mkdir()
        # Nothing of the machine's own git configuration: a hook or an ignore
        # rule of whoever runs the suite must not decide these tests.
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": holder.name,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LICENSES_DIR": "state",
            "GITHUB_OUTPUT": str(self.output),
            "RUNNER_TEMP": holder.name,
        }
        if private_store:
            self.env["PRIVATE_STATE_DIR"] = str(self.private)
        self.books = self.private if private_store else self.state
        self.git("init", "--quiet", "--bare", str(self.origin), cwd=self.root)
        self.git("init", "--quiet", "--initial-branch=licenses", str(self.state), cwd=self.root)
        self.git("remote", "add", "origin", str(self.origin))

    def git(self, *arguments, cwd=None):
        return subprocess.run(
            ["git", *arguments], cwd=cwd or self.state, env=self.env, check=True,
            stdout=subprocess.PIPE, text=True,
        ).stdout

    def write(self, name, payload, where=None):
        text = payload if isinstance(payload, str) else json.dumps(payload) + "\n"
        ((where or self.state) / name).write_text(text)

    def seed(self, **extra):
        """A branch with two published devices of one account, committed."""
        self.write("README.md", "state\n")
        self.write("required-version.txt", "v1.0.0\n")
        for name in ("roster.json", "roster.json.sig", "roster.signed.json"):
            self.write(name, "{}\n")
        for uuid in (FIRST, SECOND):
            self.write(f"{uuid}.pub", f"key of {uuid}\n")
            # As record_expiry.py writes it, so an identical approval is a no-op.
            self.write(f"{uuid}.meta.json", json.dumps({"expiresAt": TERM}, indent=2) + "\n")
        self.write("enrolments.json", {"1": {"subject": FIRST, "at": TERM},
                                       "2": {"subject": SECOND, "at": TERM}})
        self.write("decisions.jsonl", {"id": "0", "outcome": "seed"})
        for name in ("accounts.json", "account-terms.json", "device-owners.json"):
            self.write(name, COMMERCIAL[name], self.books)
        for name, payload in extra.get("files", {}).items():
            self.write(name, payload)
        self.commit_seed()
        return self

    def commit_seed(self):
        self.git("add", "--all")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                 "commit", "--quiet", "--allow-empty", "-m", SEED_MESSAGE)
        self.git("push", "--quiet", "origin", "HEAD:licenses")
        self.before = self.head()

    def run(self, script, cwd=None, **env):
        """Run one step's shell as GitHub does: bash -e, from its directory."""
        return subprocess.run(
            ["bash", "-e", "-c", script], cwd=cwd or self.root, env={**self.env, **env},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="surrogateescape",
        )

    def script(self, script, **env):
        """Run a step that writes state, which has to succeed."""
        done = self.run(script, **env)
        if done.returncode:
            raise AssertionError(done.stdout)
        return done.stdout

    def outputs(self):
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines())

    def head(self):
        """What the origin serves."""
        return self.git("rev-parse", "licenses", cwd=self.origin).strip()

    def published(self):
        """{file: A, M or D} of the ONE commit that reached the origin."""
        commits = self.git("rev-list", f"{self.before}..{self.head()}", cwd=self.origin).split()
        if not commits:
            return {}
        if len(commits) != 1:
            raise AssertionError(f"{len(commits)} commits instead of one")
        fields = self.git("diff-tree", "-r", "-z", "--no-renames", "--name-status",
                          "--no-commit-id", commits[0], cwd=self.origin).split("\0")
        return dict(zip(fields[1::2], fields[0::2]))

    # The three steps, each preceded by what writes its files in the workflow.

    def approve(self, uuid, issue="3", labels=(), key="a new key\n"):
        self.key.write_text(key)
        self.script(
            shell_of("publish", "Publish the public key").replace("/tmp/subject.pub", str(self.key)),
            UUID=uuid, AUTHOR=HOLDER, AUTHOR_ID=HOLDER_ID, ISSUE=issue, CI_OWNER="",
            LABELS_JSON=json.dumps([{"name": name} for name in labels]),
        )

    def commit_publication(self, uuid):
        return self.run(shell_of("publish", "Commit"), cwd=self.state, UUID=uuid)

    def revoke(self, issue):
        self.script(shell_of("revoke", "Resolve the subject"), ISSUE=issue, AUTHOR=HOLDER,
                    AUTHOR_ID=HOLDER_ID, BODY="")
        return self.commit_revocation(self.outputs()["uuid"])

    def commit_revocation(self, uuid):
        return self.run(shell_of("revoke", "Remove the public key"), cwd=self.state, UUID=uuid)

    def reconcile(self, *events):
        """Every step of `sign` that can write into the checkout before the commit."""
        for step in ("Report whether any state is still keyed by login",
                     "Move the commercial half off the public branch",
                     "Report what the public branch discloses",
                     "Check how much life the previous roster had left"):
            self.script(shell_of("sign", step))
        listing = self.root / "events.jsonl"
        listing.write_text("".join(json.dumps(event) + "\n" for event in events))
        self.script(f"python3 .github/scripts/reconcile_decisions.py {listing}")

    def commit_reconciliation(self):
        return self.run(shell_of("sign", "Commit the reconciliation"), cwd=self.state,
                        APPLIED=self.outputs().get("applied", "0"))


def revocation(issue, identity="900"):
    return {"id": identity, "event": "labeled", "created_at": "2030-01-01T00:00:00Z",
            "label": "license:revoked", "issue": issue}


class StagePublicTest(unittest.TestCase):
    def assertPublished(self, workspace, done, expected):
        """The step succeeded, its commit is exactly this, and nothing is left over."""
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(workspace.published(), expected)
        self.assertEqual(
            workspace.git("status", "--porcelain", "--ignored"), "", "a change was left behind"
        )


class EveryExpectedFileIsPublishedTest(StagePublicTest):
    """A file a script wrote and the commit lacks is a lost licence or revocation."""

    ROSTER = {"roster.json": json.dumps({"exp": "2031-01-01T00:00:00Z"})}

    def test_an_approval_publishes_the_key_its_term_and_its_enrolment(self):
        w = Workspace(self).seed()
        w.approve(NEW)

        self.assertPublished(w, w.commit_publication(NEW), {
            f"{NEW}.pub": "A", f"{NEW}.meta.json": "A", "enrolments.json": "M",
        })

    def test_a_renewal_publishes_the_new_date_of_every_device(self):
        """One licence, one date: the label restamps the siblings too."""
        w = Workspace(self).seed()
        w.approve(FIRST, labels=["expireAt:2032-06-01"])

        self.assertPublished(w, w.commit_publication(FIRST), {
            f"{FIRST}.pub": "M", f"{FIRST}.meta.json": "M", f"{SECOND}.meta.json": "M",
            "enrolments.json": "M",
        })

    def test_the_first_approval_without_a_private_store_publishes_the_account_files(self):
        """There they are the only record of who holds the device and until when."""
        w = Workspace(self, private_store=False)
        w.commit_seed()
        w.approve(NEW, labels=["ciOwner:self"])

        self.assertPublished(w, w.commit_publication(NEW), {
            f"{NEW}.pub": "A", f"{NEW}.meta.json": "A", "enrolments.json": "A",
            "accounts.json": "A", "account-terms.json": "A", "ci-owners.json": "A",
            "device-owners.json": "A",
        })

    def test_an_identical_approval_publishes_nothing_and_succeeds(self):
        w = Workspace(self).seed()
        w.approve(FIRST, issue="1", key=f"key of {FIRST}\n")

        self.assertPublished(w, w.commit_publication(FIRST), {})

    def test_a_revocation_removes_the_key_and_its_sidecar_in_one_commit(self):
        w = Workspace(self).seed()

        self.assertPublished(w, w.revoke("1"), {f"{FIRST}.pub": "D", f"{FIRST}.meta.json": "D"})

    def test_a_revocation_of_a_device_with_no_sidecar_removes_the_key(self):
        w = Workspace(self).seed()
        w.git("rm", "--quiet", f"{FIRST}.meta.json")
        w.commit_seed()

        self.assertPublished(w, w.revoke("1"), {f"{FIRST}.pub": "D"})

    def test_a_revocation_already_landed_publishes_nothing_and_succeeds(self):
        w = Workspace(self).seed()
        w.revoke("1")
        w.before = w.head()

        self.assertPublished(w, w.commit_revocation(FIRST), {})

    def test_a_reconciled_revocation_removes_the_key_and_its_sidecar_in_one_commit(self):
        w = Workspace(self).seed(files=self.ROSTER)
        w.reconcile(revocation("1"), revocation("2", "901"))

        self.assertPublished(w, w.commit_reconciliation(), {
            "decisions.jsonl": "M",
            f"{FIRST}.pub": "D", f"{FIRST}.meta.json": "D",
            f"{SECOND}.pub": "D", f"{SECOND}.meta.json": "D",
        })

    def test_the_move_to_the_private_store_removes_every_commercial_file(self):
        w = Workspace(self).seed(files={**self.ROSTER, **COMMERCIAL})
        w.reconcile()

        self.assertPublished(
            w, w.commit_reconciliation(), {name: "D" for name in COMMERCIAL}
        )

    def test_the_first_reconciliation_publishes_the_ledger_it_creates(self):
        w = Workspace(self, private_store=False)
        w.commit_seed()
        w.reconcile(revocation("1"))

        self.assertPublished(w, w.commit_reconciliation(), {"decisions.jsonl": "A"})

    def test_an_ignored_licence_is_still_published(self):
        """An ignore rule must not be able to lose a licence quietly."""
        w = Workspace(self).seed()
        (w.state / ".git" / "info" / "exclude").write_text("*.pub\n")
        w.approve(NEW)

        self.assertPublished(w, w.commit_publication(NEW), {
            f"{NEW}.pub": "A", f"{NEW}.meta.json": "A", "enrolments.json": "M",
        })


def add(name):
    return lambda w: w.write(name, "surprise\n")


def ignored(w):
    (w.state / ".git" / "info" / "exclude").write_text("*.tmp\n")
    w.write("left.tmp", "surprise\n")


def linked(w):
    (w.state / "link").symlink_to("README.md")


def renamed(w):
    w.git("mv", "README.md", "READ.md")


def nested(w):
    w.git("init", "--quiet", "inner")


# (what happened, the names the message must hold as repr shows them)
SURPRISES = {
    "untracked": (add("notes.txt"), ["'notes.txt'"]),
    "a space": (add("two words.txt"), ["'two words.txt'"]),
    "a newline": (add("two\nlines.txt"), [r"'two\nlines.txt'"]),
    "an option": (add("--all"), ["'--all'"]),
    "in a directory": (lambda w: ((w.state / "d").mkdir(), add("d/x.pub")(w)), ["'d/x.pub'"]),
    "modified": (add("README.md"), ["'README.md' (modified)"]),
    "deleted": (lambda w: (w.state / "roster.json").unlink(), ["'roster.json' (deleted)"]),
    "renamed": (renamed, ["'README.md' (deleted)", "'READ.md' (added)"]),
    "ignored": (ignored, ["'left.tmp'"]),
    "a link": (linked, ["'link' (not a regular file)"]),
    "a repository": (nested, ["'inner/' (not a regular file)"]),
}


class AnythingElseStopsTheStepTest(StagePublicTest):
    """Neither published nor forgotten: named, and the step fails."""

    def prepared(self, step):
        """A workspace holding this step's legitimate changes, and its commit."""
        w = Workspace(self).seed(files=EveryExpectedFileIsPublishedTest.ROSTER)
        if step == "publish":
            w.approve(NEW)
            return w, lambda: w.commit_publication(NEW)
        if step == "revoke":
            return w, lambda: w.commit_revocation(FIRST)
        w.reconcile(revocation("1"))
        return w, w.commit_reconciliation

    def assertStopped(self, workspace, done, *named):
        self.assertNotEqual(done.returncode, 0, "the step went on")
        for name in named:
            self.assertIn(name, done.stdout)
        self.assertEqual(workspace.head(), workspace.before, "something was pushed")
        self.assertEqual(workspace.git("rev-parse", "HEAD").strip(), workspace.before)

    def test_a_surprise_stops_each_step_and_is_named(self):
        for step in ("publish", "revoke", "reconcile"):
            for kind, (surprise, named) in SURPRISES.items():
                with self.subTest(step=step, kind=kind):
                    w, commit = self.prepared(step)
                    surprise(w)

                    self.assertStopped(w, commit(), *named)

    def test_every_surprise_is_named_not_only_the_first(self):
        w, commit = self.prepared("publish")
        add("one.txt")(w)
        add("two.txt")(w)

        self.assertStopped(w, commit(), "'one.txt'", "'two.txt'")

    def test_an_approval_publishes_no_other_key(self):
        w, commit = self.prepared("publish")
        w.write(f"{SECOND}.pub", "another key\n")

        self.assertStopped(w, commit(), f"'{SECOND}.pub' (modified)")

    def test_an_approval_removes_no_key(self):
        w, commit = self.prepared("publish")
        (w.state / f"{FIRST}.pub").unlink()

        self.assertStopped(w, commit(), f"'{FIRST}.pub' (deleted)")

    def test_a_key_that_is_a_link_is_not_published(self):
        w, commit = self.prepared("publish")
        (w.state / f"{NEW}.pub").unlink()
        (w.state / f"{NEW}.pub").symlink_to("README.md")

        self.assertStopped(w, commit(), f"'{NEW}.pub' (not a regular file)")

    def test_an_account_file_is_not_published_beside_a_private_store(self):
        for step in ("publish", "revoke", "reconcile"):
            with self.subTest(step=step):
                w, commit = self.prepared(step)
                for name, payload in COMMERCIAL.items():
                    w.write(name, payload)

                self.assertStopped(w, commit(), *(f"'{name}' (added)" for name in COMMERCIAL))

    def test_a_revocation_removes_no_other_device(self):
        w, commit = self.prepared("revoke")
        (w.state / f"{SECOND}.pub").unlink()

        self.assertStopped(w, commit(), f"'{SECOND}.pub' (deleted)")

    def test_a_revocation_with_no_subject_fails(self):
        """It would match nothing and read as one that had already landed."""
        w = Workspace(self).seed()

        self.assertStopped(w, w.commit_revocation(""), "canonical v4 uuid")

    def test_a_reconciliation_publishes_no_key(self):
        w, commit = self.prepared("reconcile")
        w.write(f"{NEW}.pub", "a key\n")

        self.assertStopped(w, commit(), f"'{NEW}.pub' (added)")

    def test_a_reconciliation_never_drops_the_ledger(self):
        w, commit = self.prepared("reconcile")
        (w.state / "decisions.jsonl").unlink()

        self.assertStopped(w, commit(), "'decisions.jsonl' (deleted)")

    def test_without_a_private_store_no_account_file_is_removed(self):
        """They are then the only copy of who holds what."""
        w = Workspace(self, private_store=False).seed()
        (w.state / "account-terms.json").unlink()

        self.assertStopped(w, w.commit_reconciliation(), "'account-terms.json' (deleted)")

    def test_an_unknown_step_is_refused(self):
        w = Workspace(self).seed()
        done = w.run(f"{sys.executable} ../.github/scripts/stage_public.py sign", cwd=w.state)

        self.assertStopped(w, done, "'sign' is not a step")


if __name__ == "__main__":
    unittest.main()
