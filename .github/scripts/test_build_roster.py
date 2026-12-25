#!/usr/bin/env python3
"""Tests for build_roster.py — the document every client authenticates against.

The roster is the only statement ktn-linter trusts. What it says about CI
entitlement decides who gets a free seat, so the cases that matter here are the
ones where an account should NOT appear.
"""
import base64
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import re
import struct
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("build_roster.py")
GATE = pathlib.Path(__file__).with_name("parse_request.py")
MAC = "eb56f295-9428-49b1-9dc3-0ebc6e383444"
WIN = "11111111-2222-4333-8444-555555555555"


def fixture_key(material: bytes = b"ktn test fixture key, not real!!") -> str:
    """A structurally valid ssh-ed25519 line; see test_parse_request.py.

    The fingerprint is taken from the decoded blob, so a fixture has to be a
    real RFC 8709 key blob — and assembling it here rather than pasting one
    keeps every line in this repository out of a secret scanner's sights.
    """
    blob = struct.pack(">I", 11) + b"ssh-ed25519" + struct.pack(">I", len(material)) + material
    return "ssh-ed25519 " + base64.b64encode(blob).decode()


PUBLIC_KEY = fixture_key() + "\n"


def load_script():
    """Import build_roster.py by path; it is a script, not a package module."""
    spec = importlib.util.spec_from_file_location("build_roster", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RosterTestCase(unittest.TestCase):
    """Shared fixture: a licences directory in the shape the workflow builds."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.licenses = pathlib.Path(self.tmp.name) / "licenses"
        self.licenses.mkdir()
        os.environ["LICENSES_DIR"] = str(self.licenses)
        self.addCleanup(os.environ.pop, "LICENSES_DIR", None)
        self.module = load_script()

    def write(self, name, payload):
        """Write one of the state files."""
        (self.licenses / name).write_text(json.dumps(payload) + "\n")

    def publish(self, uuid):
        """Publish a device's key, which is what makes it active."""
        (self.licenses / f"{uuid}.pub").write_text(PUBLIC_KEY)

    def enrol(self, uuid, login="a-holder", account_id="70000001", term=None, published=True):
        """Record a device the way the approval chain does."""
        owners_path = self.licenses / "owners.json"
        owners = json.loads(owners_path.read_text()) if owners_path.exists() else {}
        owners[uuid] = login
        owners_path.write_text(json.dumps(owners) + "\n")

        if account_id:
            accounts_path = self.licenses / "accounts.json"
            accounts = json.loads(accounts_path.read_text()) if accounts_path.exists() else {}
            accounts[login] = {"id": account_id}
            accounts_path.write_text(json.dumps(accounts) + "\n")

        if term:
            licences_path = self.licenses / "licences.json"
            licences = json.loads(licences_path.read_text()) if licences_path.exists() else {}
            licences[login] = {"expiresAt": term}
            licences_path.write_text(json.dumps(licences) + "\n")

        if published:
            self.publish(uuid)

    def entitlements(self):
        """Run the entitlement computation the roster publishes."""
        return self.module.ci_entitlements(self.licenses)

    def roster(self):
        """Build the roster and return it decoded."""
        self.module.main()
        return json.loads((self.licenses / "roster.json").read_text())


class CIEntitlementTest(RosterTestCase):
    """Who may claim a free CI seat, and — mostly — who may not."""

    def test_an_active_licence_is_entitled(self):
        """The ordinary case: a licence with a published device covers its CI."""
        self.enrol(MAC, term="2027-03-01T00:00:00Z")

        self.assertEqual(self.entitlements(), {"70000001": {"exp": "2027-03-01T00:00:00Z"}})

    def test_the_key_is_the_numeric_id_not_the_login(self):
        """A login can be renamed and a released one reclaimed by someone else.

        Matching a CI run on the name would turn a freed handle into a way in;
        GitHub does not reissue an account id.
        """
        self.enrol(MAC, login="a-holder", account_id="42")

        self.assertIn("42", self.entitlements())
        self.assertNotIn("a-holder", self.entitlements())

    def test_an_account_with_no_active_device_is_not_entitled(self):
        """A licence nobody uses should not keep handing out free CI.

        Revocation removes the published key, so this needs no separate
        revocation path — CI stops with the last device.
        """
        self.enrol(MAC, term="2027-03-01T00:00:00Z")
        (self.licenses / f"{MAC}.pub").unlink()

        self.assertEqual(self.entitlements(), {})

    def test_an_account_with_no_recorded_id_is_not_entitled(self):
        """Every licence issued before accounts.json existed looks like this.

        They keep working as devices; they simply get no CI seat until their
        next approval records an id. Inventing one is not an option.
        """
        self.enrol(MAC, account_id="", term="2027-03-01T00:00:00Z")

        self.assertEqual(self.entitlements(), {})

    def test_one_account_does_not_entitle_another(self):
        """Entitlement follows the licence, and a licence is one account."""
        self.enrol(MAC, login="a-holder", account_id="1")
        self.enrol(WIN, login="someone-else", account_id="2", published=False)

        self.assertEqual(list(self.entitlements()), ["1"])

    def test_the_term_is_the_licence_term(self):
        """CI expires exactly when the devices do — one licence, one date."""
        self.enrol(MAC, term="2028-12-31T00:00:00Z")

        self.assertEqual(self.entitlements()["70000001"]["exp"], "2028-12-31T00:00:00Z")

    def test_an_account_with_no_term_is_entitled_without_one(self):
        """A missing term reads as "none recorded", never as "already expired".

        The client treats an absent expiry the same way, so a licence that
        predates licences.json must not lose its CI over the gap.
        """
        self.enrol(MAC, term=None)

        self.assertEqual(self.entitlements(), {"70000001": {}})


class RosterDocumentTest(RosterTestCase):
    """What ends up in the signed bytes."""

    def test_the_ci_block_is_omitted_when_empty(self):
        """An absent "ci" and an empty one mean the same thing to the client.

        Leaving the key out keeps the signed bytes identical to what older
        rosters looked like.
        """
        self.enrol(MAC, account_id="")

        self.assertNotIn("ci", self.roster())

    def test_the_ci_block_is_published_when_present(self):
        self.enrol(MAC, term="2027-03-01T00:00:00Z")

        roster = self.roster()

        self.assertEqual(roster["ci"], {"70000001": {"exp": "2027-03-01T00:00:00Z"}})

    def test_subjects_are_unaffected_by_the_ci_block(self):
        """The device path must not change shape because CI gained one."""
        self.enrol(MAC, term="2027-03-01T00:00:00Z")

        roster = self.roster()

        self.assertIn(MAC, roster["subjects"])
        self.assertIn("fp", roster["subjects"][MAC])

    def test_an_empty_state_directory_still_builds(self):
        """The schedule must succeed with zero subjects, not crash."""
        roster = self.roster()

        self.assertEqual(roster["subjects"], {})
        self.assertNotIn("ci", roster)


class FloorHistoryTest(RosterTestCase):
    """The dates of the version floor, carried beside it as "minvs"."""

    HISTORY = [{"v": "v1.55.0"}, {"at": "2027-01-10T09:12:40Z", "v": "v1.56.0"}]

    def floor(self, version="v1.56.0", history=None):
        """Put a floor on the branch, and optionally a history beside it."""
        (self.licenses / "required-version.txt").write_text(version + "\n")
        if history is not None:
            text = history if isinstance(history, str) else json.dumps(history)
            (self.licenses / "required-versions.json").write_text(text)

    def signed_bytes(self):
        """The bytes to be signed, the two window stamps blanked."""
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.module.main()
        self.output = output.getvalue()
        raw = (self.licenses / "roster.json").read_text()
        return re.sub(r'"exp":"[^"]*","iat":"[^"]*"', '"exp":"@","iat":"@"', raw)

    TODAY = '{"exp":"@","iat":"@","minv":"v1.56.0","subjects":{}}'

    def test_a_history_ending_on_the_floor_is_published(self):
        self.floor(history=self.HISTORY)

        self.assertEqual(self.roster()["minvs"], self.HISTORY)

    def test_only_the_version_and_the_date_are_published(self):
        self.floor(history=[{"v": "v1.56.0", "note": "not for the public"}])

        self.assertEqual(self.roster()["minvs"], [{"v": "v1.56.0"}])

    def test_no_history_leaves_the_bytes_as_they_were(self):
        self.floor()

        self.assertEqual(self.signed_bytes(), self.TODAY)
        self.assertNotIn("::warning::", self.output)

    def test_a_history_that_cannot_be_trusted_is_left_out_with_a_warning(self):
        rows = {
            "not JSON": "[{",
            "nested past what the parser follows": "[" * 100000,
            "not a list": {"v": "v1.56.0"},
            "a version that is not SemVer": [{"v": "latest"}, {"v": "v1.56.0"}],
            "a date that cannot be read": [{"at": "yesterday", "v": "v1.56.0"}],
            "a last entry below the floor": [{"v": "v1.55.0"}],
            "a last entry above the floor": [{"v": "v1.57.0"}],
        }
        for name, history in rows.items():
            with self.subTest(name):
                self.floor(history=history)

                self.assertEqual(self.signed_bytes(), self.TODAY)
                self.assertIn("::warning::", self.output)

    def test_a_history_that_is_not_a_file_does_not_stop_the_build(self):
        self.floor()
        (self.licenses / "required-versions.json").mkdir()

        self.assertEqual(self.signed_bytes(), self.TODAY)
        self.assertIn("::warning::", self.output)

    def test_no_floor_publishes_no_history(self):
        (self.licenses / "required-versions.json").write_text(json.dumps(self.HISTORY))

        self.assertNotIn("minvs", self.roster())

    def test_two_builds_publish_the_same_history(self):
        self.floor(history=self.HISTORY)

        first = self.roster()["minvs"]

        self.assertEqual(self.roster()["minvs"], first)


class UnusableKeyTest(RosterTestCase):
    """One bad key on the branch must cost one device, never every signature."""

    def test_a_key_that_will_not_decode_does_not_stop_the_build(self):
        """THE defect: this raised, and the raise took the roster with it.

        No roster means no signature, and no signature means the whole parc
        stops inside 24 hours — over a single malformed file that only one
        device depends on.
        """
        self.enrol(MAC)
        (self.licenses / f"{WIN}.pub").write_text("ssh-ed25519 AAAAB3NzaC1lZDI1NTE5AAAAIA\n")

        roster = self.roster()

        self.assertIn(MAC, roster["subjects"])
        self.assertNotIn(WIN, roster["subjects"])

    def test_a_key_that_is_only_shaped_like_one_is_omitted(self):
        """The quiet half: b64decode discards what it does not recognise.

        The subject used to be published with a fingerprint computed over
        whatever survived that — matching no device, and saying nothing.
        """
        self.enrol(MAC)
        (self.licenses / f"{WIN}.pub").write_text("ssh-ed25519 AAAAtestfixturenotarealkeyAA\n")

        self.assertNotIn(WIN, self.roster()["subjects"])

    def test_a_key_the_gate_accepts_is_one_this_can_fingerprint(self):
        """The two scripts must agree, or a published key is a dead subject.

        parse_request.py decides what reaches the branch; this decides what
        reaches the roster. A key accepted there and unreadable here is the
        shape of the outage above.
        """
        spec = importlib.util.spec_from_file_location("parse_request", GATE)
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        line = fixture_key()

        gate.validate_ed25519(line)

        self.assertTrue(self.module.fingerprint(line).startswith("SHA256:"))


if __name__ == "__main__":
    unittest.main()
