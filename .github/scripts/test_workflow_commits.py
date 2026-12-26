#!/usr/bin/env python3
"""Every commit in the licence workflow tolerates having nothing to commit.

A step that runs `git commit` under `set -euo pipefail` FAILS when the index is
clean, and in license-roster.yml a failed step is not cosmetic: the `sign` job
re-signs the roster only when one of the jobs it needs SUCCEEDED. The public
`Commit` step of `publish` was the one commit without the guard every other
step has, so re-applying `license:approved` to an issue whose key is already
published — the documented way to record a new label decision, such as a
`ciOwnerAlso:` grant — wrote the private state, then died on "nothing to
commit", and the roster carrying that decision was never signed by that run.

Read as text rather than as YAML: the suite is stdlib-only by design, and the
property is about the shell lines themselves.
"""
import pathlib
import re
import shlex
import unittest

WORKFLOW = pathlib.Path(__file__).resolve().parents[1] / "workflows" / "license-roster.yml"
GUARD = "git diff --cached --quiet || git commit"


class WorkflowCommitGuardTest(unittest.TestCase):
    """A clean index must be a no-op, never a failed step."""

    def commit_lines(self) -> list:
        """Every non-comment line of the workflow that runs `git commit`."""
        lines = WORKFLOW.read_text().splitlines()
        return [
            (number, line.strip())
            for number, line in enumerate(lines, start=1)
            if re.search(r"\bgit commit\b", line) and not line.strip().startswith("#")
        ]

    def test_the_workflow_commits_at_all(self):
        """The control: a reader that found nothing would pass every row below."""
        self.assertGreater(len(self.commit_lines()), 0)

    def test_every_commit_is_guarded_against_a_clean_index(self):
        """THE ROW. An identical re-approval must not fail the publish job."""
        unguarded = [f"line {n}: {text}" for n, text in self.commit_lines() if GUARD not in text]

        self.assertEqual(
            unguarded, [],
            "a `git commit` with nothing staged fails the step under set -e, and a failed "
            "publish job skips the roster signature",
        )


KEY = re.compile(r"^(?P<indent> *)(?P<dash>- )?(?P<key>[A-Za-z0-9_.-]+):(?P<value>(?: .*)?)$")

# The `git add -A` this workflow still carries, as (job, step). Each commits to
# the PRIVATE store. The list is closed: another spelling of "everything" fails,
# and a step that now names its files must leave it.
KNOWN_BROAD_STAGING = [
    ("publish", "Commit the private state"),
    ("revoke", "Commit the private state"),
    ("sign", "Commit the private state"),
]


def walk(text):
    """Yield (line, keys it sits under, job, step) for every live line.

    Not a YAML parser: it follows indentation and block scalars, which is all
    this workflow uses. A comment inside a `run: |` block is yielded, because
    GitHub substitutes expressions there too.
    """
    stack, block, job, step = [], None, "", ""
    for line in text.splitlines():
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))
        if block is not None and (not stripped or indent > block):
            yield stripped, [key for _, key in stack], job, step
            continue
        block = None
        if not stripped or stripped.startswith("#"):
            continue
        match = KEY.match(line)
        if match:
            column = indent + len(match["dash"] or "")
            while stack and stack[-1][0] >= column:
                stack.pop()
            stack.append((column, match["key"]))
            if column == 2 and stack[0][1] == "jobs":
                job, step = match["key"], ""
            if match["dash"] and match["key"] == "name":
                step = match["value"].strip()
            elif match["dash"]:
                step = ""
            if match["value"].strip()[:1] in ("|", ">"):
                block = column
        yield stripped, [key for _, key in stack], job, step


def commands(line):
    """Split one shell line into commands, each a list of words."""
    try:
        lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        words = line.split()
    current = []
    for word in words + [";"]:
        if word and set(word) <= set("();<>|&"):
            yield current
            current = []
        else:
            current.append(word)


def git_call(words):
    """(subcommand, arguments) of a git command, or (None, [])."""
    if "git" not in words:
        return None, []
    rest = words[words.index("git") + 1:]
    while rest and rest[0].startswith("-"):
        rest = rest[2:] if rest[0] in ("-C", "-c") else rest[1:]
    return (rest[0], rest[1:]) if rest else (None, [])


def is_broad(subcommand, arguments):
    """Whether this stages files nobody named."""
    if subcommand == "add":
        return any(a in (".", "--all") or re.match(r"^-[A-Za-z]*A", a) for a in arguments)
    if subcommand == "commit":
        return any(a == "--all" or re.match(r"^-[A-Za-z]*a", a) for a in arguments)
    return False


def broad_staging(text):
    """(job, step) of every command in the workflow that stages everything."""
    return sorted(
        (job, step)
        for line, _, job, step in walk(text)
        for words in commands(line)
        if is_broad(*git_call(words))
    )


def inputs_outside_env_and_if(text):
    """Lines that read a dispatch input anywhere a shell or a command could."""
    return [
        line for line, keys, _, _ in walk(text)
        if "inputs." in line and not {"env", "if"} & set(keys)
    ]


class WorkflowStagingTest(unittest.TestCase):
    """The `licenses` branch is public: what goes there is named."""

    def test_the_reader_finds_the_files_staged_by_name(self):
        """The control: a reader that found no `git add` would pass what follows."""
        named = [
            arguments
            for line, _, _, _ in walk(WORKFLOW.read_text())
            for words in commands(line)
            for subcommand, arguments in [git_call(words)]
            if subcommand == "add" and not is_broad(subcommand, arguments)
        ]

        self.assertIn(["roster.json", "roster.json.sig", "roster.signed.json"], named)

    def test_the_reader_recognises_every_way_of_staging_everything(self):
        for command in (
            "git add -A", "git add .", "git add --all", "git add -fA", "git commit -a",
            "git commit -am message", "git commit --all -m message", "git -C state add -A",
            "git diff --quiet || git add -A", "cd state && git add .;",
        ):
            with self.subTest(command=command):
                self.assertTrue(any(is_broad(*git_call(w)) for w in commands(command)))
        for command in (
            "git add required-version.txt", "git add ./file", 'git commit -m "licence: -a"',
            "git commit --amend", "git diff --cached --quiet || git commit -m x",
        ):
            with self.subTest(command=command):
                self.assertFalse(any(is_broad(*git_call(w)) for w in commands(command)))

    def test_nothing_new_stages_everything(self):
        self.assertEqual(broad_staging(WORKFLOW.read_text()), KNOWN_BROAD_STAGING)

    def test_every_step_that_pushes_to_the_public_branch_names_its_files(self):
        """By plain file name in the shell, or through stage_public.py."""
        steps = {}
        for line, _, job, step in walk(WORKFLOW.read_text()):
            steps.setdefault((job, step), []).extend(commands(line))
        public = {
            key: calls for key, calls in steps.items()
            if any(git_call(w)[0] == "push" and "HEAD:licenses" in w for w in calls)
        }
        through_script = {}
        for key, calls in public.items():
            for words in calls:
                subcommand, arguments = git_call(words)
                self.assertFalse(is_broad(subcommand, arguments), (key, words))
                if subcommand == "add":
                    for name in arguments:
                        self.assertRegex(name, r"^[a-z][a-z.-]*\.(txt|json|sig)$", key)
                if "../.github/scripts/stage_public.py" in words:
                    through_script[key] = words[2]

        self.assertEqual(
            sorted(public),
            [("publish", "Commit"), ("record-version", "Commit the floor"),
             ("revoke", "Remove the public key"), ("sign", "Commit the reconciliation"),
             ("sign", "Commit the signed pair")],
        )
        self.assertEqual(through_script, {
            ("publish", "Commit"): "publish",
            ("revoke", "Remove the public key"): "revoke",
            ("sign", "Commit the reconciliation"): "reconcile",
        })

    def test_the_version_job_stages_its_two_files_by_name(self):
        staged = [
            arguments
            for line, _, job, _ in walk(WORKFLOW.read_text())
            if job == "record-version"
            for words in commands(line)
            for subcommand, arguments in [git_call(words)]
            if subcommand == "add"
        ]

        self.assertEqual(staged, [["required-version.txt"], ["required-versions.json"]])


class SuiteTriggerTest(unittest.TestCase):
    """These tests guard the licence workflow, so a change to it must run them."""

    def test_a_change_to_the_licence_workflow_runs_the_suite(self):
        suite = WORKFLOW.with_name("scripts-test.yml").read_text()
        wanted = f'- ".github/workflows/{WORKFLOW.name}"'
        listed = [keys for line, keys, _, _ in walk(suite) if line == wanted]

        self.assertEqual(listed, [["on", "push", "paths"], ["on", "pull_request", "paths"]])


class WorkflowDispatchInputTest(unittest.TestCase):
    """A typed value is data: it reaches a script through the environment."""

    def job(self, name):
        """The live lines of one job."""
        return [line for line, _, job, _ in walk(WORKFLOW.read_text()) if job == name]

    def test_the_reader_flags_an_input_written_into_a_script(self):
        """The control, including a shell comment, which is substituted too."""
        text = (
            "jobs:\n"
            "  a:\n"
            "    if: inputs.x\n"
            "    steps:\n"
            "      - name: s\n"
            "        env:\n"
            "          X: ${{ inputs.x }}\n"
            "        run: |\n"
            "          # ${{ inputs.commented }}\n"
            "          env: ${{ inputs.fake }}\n"
            "      - run: echo ${{ inputs.inline }}\n"
            "      - uses: an/action@v1\n"
            "        with:\n"
            "          ref: ${{ github.event.inputs.ref }}\n"
        )

        self.assertEqual(
            inputs_outside_env_and_if(text),
            [
                "# ${{ inputs.commented }}",
                "env: ${{ inputs.fake }}",
                "- run: echo ${{ inputs.inline }}",
                "ref: ${{ github.event.inputs.ref }}",
            ],
        )

    def test_inputs_are_read_only_by_env_and_if(self):
        self.assertEqual(inputs_outside_env_and_if(WORKFLOW.read_text()), [])

    def test_a_typed_version_or_a_release_reaches_the_floor(self):
        self.assertIn(
            "VERSION: ${{ inputs.version || github.event.client_payload.version }}",
            self.job("record-version"),
        )

    def test_only_a_person_can_ask_for_an_immediate_raise(self):
        """Read from the dispatch input alone: a release event carries none."""
        asked = [line for line in WORKFLOW.read_text().splitlines() if "IMMEDIATE:" in line]

        self.assertEqual(
            [line.strip() for line in asked], ["IMMEDIATE: ${{ inputs.immediate && '1' || '' }}"]
        )

    def test_immediate_without_a_version_is_an_error(self):
        lines = self.job("record-version")

        self.assertIn("if: inputs.immediate && inputs.version == ''", lines)
        self.assertTrue(any(line.startswith('echo "::error::') for line in lines))


class WorkflowTypedVersionTest(unittest.TestCase):
    """A version typed by hand is checked against the releases, then committed."""

    def steps(self):
        """(name, live lines) of each step of record-version, in order."""
        found = []
        for line, _, job, step in walk(WORKFLOW.read_text()):
            if job != "record-version" or not step:
                continue
            if not found or found[-1][0] != step:
                found.append((step, []))
            found[-1][1].append(line)
        return found

    def position(self, needle):
        """Index of the one step holding a line that contains needle."""
        matches = [
            index for index, (_, lines) in enumerate(self.steps())
            if any(needle in line for line in lines)
        ]
        self.assertEqual(len(matches), 1, f"steps holding {needle!r}")
        return matches[0]

    def test_the_check_sits_between_the_write_and_the_commit(self):
        check = self.position("check_version_floor.py")

        self.assertLess(self.position("record_version.py"), check)
        self.assertLess(check, self.position("git commit"))

    def test_the_check_runs_on_manual_runs_with_what_it_reads(self):
        lines = self.steps()[self.position("check_version_floor.py")][1]

        for wanted in (
            "if: github.event_name == 'workflow_dispatch'",
            "LICENSES_DIR: state",
            "MIRROR_REPO: ${{ github.repository }}",
            "GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}",
            "run: python3 .github/scripts/check_version_floor.py",
        ):
            self.assertIn(wanted, lines)

    def test_a_refusal_stops_the_job(self):
        job = [line for line, _, job, _ in walk(WORKFLOW.read_text()) if job == "record-version"]
        check = self.steps()[self.position("check_version_floor.py")][1]

        self.assertFalse([line for line in job if "continue-on-error" in line])
        self.assertFalse([line for line in check if "||" in line])
        # A later step with its own always() would commit past the refusal.
        self.assertFalse([line for line in job if "always()" in line or "failure()" in line])


if __name__ == "__main__":
    unittest.main()
