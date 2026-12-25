#!/usr/bin/env python3
"""Tests for record_version.py — the floor that gets signed.

Whatever lands in required-version.txt is carried by the signed roster as the
minimum version allowed to run, so it reaches every client authenticated. Two
ways that goes wrong: a value the client cannot parse (which fails open there,
silently), and a value that goes DOWN (which un-mandates an update that was
already mandatory, equally silently).
"""
import contextlib
import datetime
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("record_version.py")


def load_script():
    """Import record_version.py by path; it is a script, not a package module."""
    spec = importlib.util.spec_from_file_location("record_version", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FloorTestCase(unittest.TestCase):
    """A licences directory, and one delivery at a time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.licenses = pathlib.Path(self.tmp.name) / "licenses"
        self.licenses.mkdir()
        os.environ["LICENSES_DIR"] = str(self.licenses)
        os.environ.pop("IMMEDIATE", None)
        for key in ("LICENSES_DIR", "VERSION", "IMMEDIATE"):
            self.addCleanup(os.environ.pop, key, None)
        self.module = load_script()
        self.floor = self.licenses / self.module.FLOOR

    def dispatch(self, version):
        """Deliver one release-published event."""
        os.environ["VERSION"] = version
        self.module.main()


class RecordVersionTest(FloorTestCase):
    """What may be written, and in which direction."""

    def test_the_first_release_sets_the_floor(self):
        self.dispatch("v1.8.13")

        self.assertEqual(self.floor.read_text().strip(), "v1.8.13")

    def test_a_newer_release_raises_it(self):
        self.dispatch("v1.8.13")

        self.dispatch("v1.9.0")

        self.assertEqual(self.floor.read_text().strip(), "v1.9.0")

    def test_an_older_release_arriving_late_does_not_lower_it(self):
        """THE defect: repository_dispatch is fire-and-forget.

        A retried delivery, a replayed payload or two releases in quick
        succession arrive in an order that is not the order they were released
        in. The last writer used to win, which un-mandates an update nobody
        gets told about.
        """
        self.dispatch("v1.9.0")

        self.dispatch("v1.8.14")

        self.assertEqual(self.floor.read_text().strip(), "v1.9.0")

    def test_ten_is_not_below_nine(self):
        """A string comparison would put v1.10.0 under v1.9.0 and lower the floor."""
        self.dispatch("v1.9.0")

        self.dispatch("v1.10.0")

        self.assertEqual(self.floor.read_text().strip(), "v1.10.0")

    def test_a_prerelease_does_not_displace_its_release(self):
        """v1.10.0-rc.1 is BELOW v1.10.0, and would otherwise un-mandate it."""
        self.dispatch("v1.10.0")

        self.dispatch("v1.10.0-rc.1")

        self.assertEqual(self.floor.read_text().strip(), "v1.10.0")

    def test_a_release_supersedes_its_own_prerelease(self):
        self.dispatch("v2.0.0-rc.2")

        self.dispatch("v2.0.0")

        self.assertEqual(self.floor.read_text().strip(), "v2.0.0")

    def test_prereleases_are_ordered_the_way_semver_says(self):
        """Numeric identifiers rank below alphanumeric ones, and rc.2 beats rc.1."""
        self.assertLess(
            self.module.precedence("v1.0.0-1"), self.module.precedence("v1.0.0-alpha")
        )
        self.assertLess(
            self.module.precedence("v1.0.0-rc.1"), self.module.precedence("v1.0.0-rc.2")
        )
        self.assertLess(
            self.module.precedence("v1.0.0-rc"), self.module.precedence("v1.0.0-rc.1")
        )

    def test_an_empty_dispatch_is_refused(self):
        """Blanking the floor disables mandatory updates with no message."""
        with self.assertRaises(SystemExit) as raised:
            self.dispatch("")

        self.assertNotEqual(raised.exception.code, 0)
        self.assertFalse(self.floor.exists())

    def test_the_shapes_that_a_client_would_misread_are_refused(self):
        """Each of these passed the old shell regex.

        A floor is compared with SemVer on the client, where a malformed value
        fails open — so the grammar is checked here, where it is one run.
        """
        for version in ("v01.2.3", "v1.2.3-", "v1.2.3+build", "1.2.3", "v1.2", "vX.Y.Z"):
            with self.subTest(version=version):
                self.setUp()
                with self.assertRaises(SystemExit):
                    self.dispatch(version)
                self.assertFalse(self.floor.exists())

    def test_a_corrupt_recorded_floor_is_replaced(self):
        """Every client is already reading something it cannot parse.

        Preserving it would be preserving the outage; the valid value wins and
        the run says it did.
        """
        self.floor.write_text("latest\n")

        self.dispatch("v1.9.0")

        self.assertEqual(self.floor.read_text().strip(), "v1.9.0")


DAY = datetime.timedelta(days=1)


class RaiseHistoryTest(FloorTestCase):
    """When the floor moved: the list that says since when a version is required.

    An entry without "at" means "date unknown". A date is never invented, and
    never moves once given, except by an explicit immediate raise.
    """

    def setUp(self):
        super().setUp()
        self.history = self.licenses / "required-versions.json"
        self.clock = datetime.datetime(2027, 1, 10, 9, 12, 40, tzinfo=datetime.timezone.utc)
        self.module.now = lambda: self.clock

    def entries(self):
        """The recorded history, decoded."""
        return json.loads(self.history.read_text())

    def stand(self, floor, entries=None):
        """Put a floor on the branch, and optionally a history beside it."""
        self.floor.write_text(floor + "\n")
        if entries is not None:
            text = entries if isinstance(entries, str) else json.dumps(entries)
            self.history.write_text(text)

    def immediately(self, version):
        """Deliver one raise that grants no delay."""
        os.environ["IMMEDIATE"] = "1"
        self.dispatch(version)

    def files(self):
        """The bytes of both files; None for the one that is absent."""
        return tuple(
            path.read_bytes() if path.exists() else None for path in (self.floor, self.history)
        )

    def test_a_newer_version_is_appended_with_its_instant(self):
        self.stand("v1.55.0", [{"v": "v1.55.0"}])

        self.dispatch("v1.56.0")

        self.assertEqual(self.floor.read_text(), "v1.56.0\n")
        self.assertEqual(
            self.entries(), [{"v": "v1.55.0"}, {"v": "v1.56.0", "at": "2027-01-10T09:12:40Z"}]
        )

    def test_the_first_passage_does_not_invent_the_date_of_the_standing_floor(self):
        self.stand("v1.55.0")

        self.dispatch("v1.56.0")

        self.assertEqual(
            self.entries(), [{"v": "v1.55.0"}, {"v": "v1.56.0", "at": "2027-01-10T09:12:40Z"}]
        )

    def test_the_very_first_floor_is_dated(self):
        self.dispatch("v1.56.0")

        self.assertEqual(self.entries(), [{"v": "v1.56.0", "at": "2027-01-10T09:12:40Z"}])

    def test_signing_the_same_version_twice_keeps_the_date(self):
        self.stand("v1.55.0")
        self.dispatch("v1.56.0")
        before = self.files()
        self.clock += DAY

        self.dispatch("v1.56.0")

        self.assertIsNotNone(before[1])
        self.assertEqual(self.files(), before)

    def test_an_older_version_changes_neither_file(self):
        self.stand("v1.55.0")
        self.dispatch("v1.56.0")
        before = self.files()
        self.clock += DAY

        self.dispatch("v1.55.1")

        self.assertIsNotNone(before[1])
        self.assertEqual(self.files(), before)

    def test_a_history_that_cannot_be_trusted_is_taken_over_from_the_floor(self):
        rows = {
            "not JSON": "[{",
            "not a list": {"v": "v1.55.0"},
            "an empty list": [],
            "not an object": ["v1.55.0"],
            "no version": [{"at": "2027-01-01T00:00:00Z"}],
            "a version that is not SemVer": [{"v": "1.54"}, {"v": "v1.55.0"}],
            "an empty date": [{"at": "", "v": "v1.55.0"}],
            "a null date": [{"at": None, "v": "v1.55.0"}],
            "a date with an offset": [{"at": "2027-01-01T00:00:00+00:00", "v": "v1.55.0"}],
            "a date with a fraction": [{"at": "2027-01-01T00:00:00.5Z", "v": "v1.55.0"}],
            "a day that does not exist": [{"at": "2027-02-30T00:00:00Z", "v": "v1.55.0"}],
            "a last entry that is not the floor": [{"at": "2027-01-01T00:00:00Z", "v": "v1.54.0"}],
        }
        for name, entries in rows.items():
            with self.subTest(name):
                self.stand("v1.55.0", entries)
                output = io.StringIO()

                with contextlib.redirect_stdout(output):
                    self.dispatch("v1.56.0")

                self.assertIn("::warning::", output.getvalue())
                self.assertEqual(
                    self.entries(),
                    [{"v": "v1.55.0"}, {"v": "v1.56.0", "at": "2027-01-10T09:12:40Z"}],
                )

    def test_a_corrupt_floor_is_not_carried_into_the_history(self):
        """One entry that is not SemVer would void the whole list at signing."""
        self.stand("latest")

        self.dispatch("v1.56.0")

        self.assertEqual(self.entries(), [{"v": "v1.56.0", "at": "2027-01-10T09:12:40Z"}])

    def test_an_immediate_raise_is_appended_without_a_date(self):
        self.stand("v1.55.0", [{"v": "v1.55.0"}])

        self.immediately("v1.56.0")

        self.assertEqual(self.floor.read_text(), "v1.56.0\n")
        self.assertEqual(self.entries(), [{"v": "v1.55.0"}, {"v": "v1.56.0"}])

    def test_an_immediate_replay_takes_the_date_of_the_floor_away(self):
        self.stand("v1.55.0")
        self.dispatch("v1.56.0")

        self.immediately("v1.56.0")

        self.assertEqual(self.floor.read_text(), "v1.56.0\n")
        self.assertEqual(self.entries(), [{"v": "v1.55.0"}, {"v": "v1.56.0"}])

    def test_an_immediate_replay_with_no_history_writes_nothing(self):
        """Without a history the date is unknown already."""
        self.stand("v1.56.0")

        self.immediately("v1.56.0")

        self.assertEqual(self.files(), (b"v1.56.0\n", None))

    def test_an_immediate_older_version_fails(self):
        self.stand("v1.55.0")
        self.dispatch("v1.56.0")
        before = self.files()

        with self.assertRaises(SystemExit) as raised:
            self.immediately("v1.55.1")

        self.assertNotEqual(raised.exception.code, 0)
        self.assertEqual(self.files(), before)

    def test_only_one_spelling_asks_for_an_immediate_raise(self):
        """The workflow passes "1" or nothing; anything else keeps the delay."""
        for value in ("", "0", "false"):
            with self.subTest(value=value):
                self.setUp()
                os.environ["IMMEDIATE"] = value

                self.dispatch("v1.56.0")

                self.assertEqual(self.entries()[-1]["at"], "2027-01-10T09:12:40Z")

    def test_two_raises_keep_both_dates(self):
        self.stand("v1.55.0")
        self.dispatch("v1.56.0")
        self.clock += 3 * DAY

        self.dispatch("v1.57.0")

        self.assertEqual(
            self.entries(),
            [
                {"v": "v1.55.0"},
                {"v": "v1.56.0", "at": "2027-01-10T09:12:40Z"},
                {"v": "v1.57.0", "at": "2027-01-13T09:12:40Z"},
            ],
        )

    def test_pruning_keeps_the_newest_raise_older_than_thirty_days(self):
        """Thirty days exactly is not older than thirty days; one second more is."""
        entries = [
            {"v": "v1.50.0"},
            {"v": "v1.51.0", "at": "2026-11-01T00:00:00Z"},
            {"v": "v1.52.0", "at": "2026-12-11T09:12:39Z"},
            {"v": "v1.53.0", "at": "2026-12-11T09:12:40Z"},
        ]
        self.stand("v1.53.0", entries)

        self.dispatch("v1.54.0")

        self.assertEqual(
            self.entries(), entries[2:] + [{"v": "v1.54.0", "at": "2027-01-10T09:12:40Z"}]
        )

    def test_a_raise_thirty_days_old_prunes_nothing(self):
        entries = [{"v": "v1.50.0"}, {"v": "v1.51.0", "at": "2026-12-11T09:12:40Z"}]
        self.stand("v1.51.0", entries)

        self.dispatch("v1.52.0")

        self.assertEqual(
            self.entries(), entries + [{"v": "v1.52.0", "at": "2027-01-10T09:12:40Z"}]
        )

    def test_an_undated_raise_is_pruned_after_its_successor_ages(self):
        self.stand("v1.55.0")
        self.immediately("v1.56.0")
        os.environ.pop("IMMEDIATE")
        self.dispatch("v1.57.0")
        self.clock += 31 * DAY

        self.dispatch("v1.58.0")

        self.assertEqual(
            self.entries(),
            [
                {"v": "v1.57.0", "at": "2027-01-10T09:12:40Z"},
                {"v": "v1.58.0", "at": "2027-02-10T09:12:40Z"},
            ],
        )

    def test_the_clock_is_read_in_utc_to_the_second(self):
        instant = load_script().now()

        self.assertEqual(instant.utcoffset(), datetime.timedelta(0))
        self.assertEqual(instant.microsecond, 0)


if __name__ == "__main__":
    unittest.main()
