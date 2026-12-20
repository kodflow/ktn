#!/usr/bin/env python3
"""Tests for a GitLab namespace as a CI account in the roster.

A GitLab CI run proves itself with the ``namespace_id`` of its job token, and
the binary looks the account up under ``gitlab:<host>:<id>`` in the roster's
``ci`` block, trusting only the instances listed in ``gitlab_issuers``. These
tests pin the three halves of writing that: the request names a NUMBER and
never a path, a maintainer's label confirms it, and the roster carries the key
and the issuer — with nothing at all changed for a roster that has no GitLab
key.

Every host is fictitious (``.example``) except gitlab.com, which is the
instance the vendor lists first.
"""
import contextlib
import io
import json
import os
import re
import shutil
import sys
import unittest

import test_ci_beneficiary as base

load = base.load
MAC, WIN, KEY = base.MAC, base.WIN, base.KEY
MEMBER_ID = base.MEMBER_ID
NAMESPACE = "82001"
OTHER_NAMESPACE = "82002"
HOSTED = "gitlab:gitlab.com:" + NAMESPACE
SELF_MANAGED = "gitlab:git.example:" + NAMESPACE
TERM = "2027-03-01T00:00:00Z"


class KeyGrammarTest(unittest.TestCase):
    """state.ci_key: the ONE validator, spelled exactly as the binary spells it."""

    def setUp(self):
        self.state = load("state")

    def test_what_the_binary_accepts_is_accepted(self):
        """The cases of the SDK's own tests, in their canonical spelling."""
        for key in (
            "70000001",
            "gitlab:gitlab.com:42",
            "gitlab:git.example:8443:42",
            "gitlab:a-b.c9.example:18446744073709551615",
            "gitlab:" + "a" * 63 + ".example:1",
        ):
            with self.subTest(key=key):
                self.assertEqual(self.state.ci_key(key), key)

    def test_a_host_is_folded_and_a_default_port_dropped(self):
        """The binary computes the key that way, so a key spelled otherwise never matches."""
        self.assertEqual(self.state.ci_key("gitlab:GitLab.COM:42"), "gitlab:gitlab.com:42")
        self.assertEqual(self.state.ci_key("gitlab:git.example:443:42"), "gitlab:git.example:42")
        self.assertEqual(self.state.ci_key("gitlab:git.example:8443:42"), "gitlab:git.example:8443:42")

    def test_what_the_binary_would_refuse_is_refused(self):
        """Every one of these would be published as a key no run could present."""
        refused = [
            "", " 42", "42 ", "42\n", "-1", "4 2",
            # ASCII digits only: str.isdigit() is true for both, and neither is
            # what a token carries.
            "²", "٤٢", "gitlab:gitlab.com:٤٢",
            # The binary has no `github:` spelling written yet; the 2.0 release does it.
            "github:42",
            "gitlab", "gitlab:", "gitlab:gitlab.com", "gitlab:gitlab.com:", "gitlab::42",
            "GitLab:gitlab.com:42",
            # An id is a decimal number with one spelling.
            "gitlab:gitlab.com:0", "gitlab:gitlab.com:042", "gitlab:gitlab.com:+42",
            "gitlab:gitlab.com:4_2", "gitlab:gitlab.com:42" + "0" * 19,
            # A path or a name, which can be taken over after a rename.
            "gitlab:gitlab.com:groupe", "gitlab:gitlab.com:groupe/projet",
            "gitlab:groupe/projet:42", "gitlab:gitlab.com/groupe:42",
            "gitlab:https://gitlab.com:42", "gitlab:user@gitlab.com:42",
            "gitlab:gitlab.com?x=1:42", "gitlab:gitlab.com#x:42",
            # Host shapes.
            "gitlab:.example:42", "gitlab:git..example:42", "gitlab:git.example.:42",
            "gitlab:git example:42", "gitlab:gît.example:42", "gitlab:git_x.example:42",
            "gitlab:" + "a" * 254 + ":42",
            # Ports.
            "gitlab:git.example:0:42", "gitlab:git.example:65536:42",
            "gitlab:git.example:08443:42", "gitlab:git.example:84a3:42",
            "gitlab:git.example:1:2:42", "gitlab:git.example::42",
        ]
        for key in refused:
            with self.subTest(key=key):
                self.assertIsNone(self.state.ci_key(key))

    def test_a_non_string_is_refused_not_a_crash(self):
        for value in (None, 42, ["42"], {"a": 1}):
            with self.subTest(value=value):
                self.assertIsNone(self.state.ci_key(value))

    def test_an_issuer_is_the_host_of_the_key(self):
        self.assertEqual(self.state.gitlab_issuer("gitlab:gitlab.com:42"), "https://gitlab.com")
        self.assertEqual(self.state.gitlab_issuer("gitlab:git.example:8443:42"), "https://git.example:8443")
        self.assertIsNone(self.state.gitlab_issuer("42"))
        self.assertIsNone(self.state.gitlab_issuer("gitlab:gitlab.com:groupe"))


class ClaimTest(base.CIBeneficiaryTestCase):
    """parse_request.py: the form names a NUMBER, and a path is refused."""

    def request(self, ci_owner, author="a-member", author_id=MEMBER_ID):
        os.environ["BODY"] = base.body(MAC, ci_owner)
        os.environ["AUTHOR"] = author
        os.environ["AUTHOR_ID"] = author_id
        self.addCleanup(lambda: os.path.exists("/tmp/subject.pub") and os.unlink("/tmp/subject.pub"))
        load("parse_request").main()

    def refused(self, ci_owner):
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            with self.assertRaises(SystemExit) as raised:
                self.request(ci_owner)
        self.assertNotEqual(raised.exception.code, 0)
        return captured.getvalue()

    def test_a_gitlab_namespace_is_recorded_as_a_claim(self):
        self.request(HOSTED)

        self.assertEqual(self.outputs()["ci_owner"], HOSTED)

    def test_a_claim_is_written_in_the_binarys_spelling(self):
        self.request("gitlab:GitLab.com:" + NAMESPACE)

        self.assertEqual(self.outputs()["ci_owner"], HOSTED)

    def test_a_github_claim_is_unchanged(self):
        """The two spellings that already worked, byte for byte."""
        self.request("some-org")
        self.assertEqual(self.outputs()["ci_owner"], "some-org")

    def test_a_github_numeric_claim_is_unchanged(self):
        self.request(base.ORG_ID)
        self.assertEqual(self.outputs()["ci_owner"], base.ORG_ID)

    def test_a_gitlab_claim_is_never_an_entitlement(self):
        """A claim stays inert: only a maintainer's label decides."""
        self.request(HOSTED)
        load("record_owner").record_ci_beneficiary(MEMBER_ID, HOSTED, [])

        self.assertNotIn("beneficiary", self.ci_owners()[MEMBER_ID])

    def test_a_path_is_refused_and_the_message_asks_for_the_number(self):
        """CA2: `groupe/projet` names a namespace that can be renamed and retaken."""
        for path in (
            "groupe/projet",
            "groupe/sous-groupe/projet",
            "gitlab:gitlab.com:groupe",
            "gitlab:gitlab.com:groupe/projet",
            "https://gitlab.com/groupe",
            "gitlab.com/groupe",
        ):
            with self.subTest(path=path):
                message = self.refused(path)
                self.assertIn("NUMBER", message)
                self.assertIn("gitlab:<host>:<namespace id>", message)

    def test_invalid_hosts_and_numbers_are_refused_at_entry(self):
        for claim in (
            "gitlab:gitlab.com:042", "gitlab:gitlab.com:0", "gitlab:gitlab.com:٤٢",
            "gitlab:git..example:42", "gitlab:.example:42", "gitlab:gît.example:42",
            "gitlab:git.example:70000:42", "gitlab:git.example:0:42",
            "gitlab:user@git.example:42", "gitlab:gitlab.com:", "gitlab:",
            "github:42",
        ):
            with self.subTest(claim=claim):
                self.refused(claim)

    def test_a_non_ascii_digit_claim_is_refused(self):
        """`"٤٢".isdigit()` is true; a token never carries it."""
        self.refused("٤٢")


class LabelTest(base.CIBeneficiaryTestCase):
    """record_owner.py: the three labels accept the GitLab key."""

    def record(self, claimed="", labels=(), account_id=MEMBER_ID):
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            load("record_owner").record_ci_beneficiary(account_id, claimed, list(labels))
        return captured.getvalue()

    def test_ciowner_names_a_gitlab_beneficiary(self):
        self.record(claimed=HOSTED, labels=[f"ciOwner:{HOSTED}"])

        entry = self.ci_owners()[MEMBER_ID]
        self.assertEqual(entry["beneficiary"], HOSTED)
        self.assertEqual(entry["decidedBy"], "maintainer")

    def test_ciowner_normalises_the_host(self):
        self.record(labels=["ciOwner:gitlab:GitLab.com:" + NAMESPACE])

        self.assertEqual(self.ci_owners()[MEMBER_ID]["beneficiary"], HOSTED)

    def test_the_same_namespace_spelled_twice_is_one_answer(self):
        self.record(labels=[f"ciOwner:{HOSTED}", "ciOwner:gitlab:GITLAB.com:" + NAMESPACE])

        self.assertEqual(self.ci_owners()[MEMBER_ID]["beneficiary"], HOSTED)

    def test_two_different_gitlab_labels_refuse_to_decide(self):
        message = self.record(
            claimed=HOSTED, labels=[f"ciOwner:{HOSTED}", f"ciOwner:gitlab:gitlab.com:{OTHER_NAMESPACE}"]
        )

        self.assertIn("disagreeing", message)
        self.assertNotIn("beneficiary", self.ci_owners()[MEMBER_ID])

    def test_a_github_and_a_gitlab_label_disagree(self):
        message = self.record(labels=[f"ciOwner:{NAMESPACE}", f"ciOwner:{HOSTED}"])

        self.assertIn("disagreeing", message)
        self.assertFalse((self.licenses / "ci-owners.json").exists())

    def test_a_github_label_is_unchanged(self):
        self.record(claimed="some-org", labels=[f"ciOwner:{base.ORG_ID}"])

        self.assertEqual(self.ci_owners()[MEMBER_ID]["beneficiary"], base.ORG_ID)

    def test_ciowner_self_still_means_the_requester(self):
        self.record(claimed=HOSTED, labels=["ciOwner:self"])

        self.assertEqual(self.ci_owners()[MEMBER_ID]["beneficiary"], MEMBER_ID)

    def test_a_path_label_is_reported_and_decides_nothing(self):
        """Silently ignoring it left a maintainer believing they had granted a seat."""
        for label in (
            "ciOwner:gitlab:gitlab.com:groupe/projet",
            "ciOwner:groupe/projet",
            "ciOwner:gitlab:gitlab.com:042",
            "ciOwner:gitlab:gitlab.com:٤٢",
        ):
            with self.subTest(label=label):
                message = self.record(claimed=HOSTED, labels=[label])
                self.assertIn("::warning::", message)
                self.assertIn(label, message)
                self.assertNotIn("beneficiary", self.ci_owners()[MEMBER_ID])

    def test_also_adds_a_gitlab_owner_beside_the_primary(self):
        self.record(labels=[f"ciOwner:{base.ORG_ID}", f"ciOwnerAlso:{HOSTED}"])

        entry = self.ci_owners()[MEMBER_ID]
        self.assertEqual(entry["beneficiary"], base.ORG_ID)
        self.assertEqual(entry["also"], [HOSTED])

    def test_drop_removes_it(self):
        self.record(labels=[f"ciOwnerAlso:{HOSTED}"])
        self.record(labels=[f"ciOwnerDrop:{HOSTED}"])

        self.assertNotIn("ciOwnerAlso", json.dumps(self.ci_owners()))
        self.assertNotIn("also", self.ci_owners().get(MEMBER_ID, {}))

    def test_a_bad_also_label_is_reported(self):
        message = self.record(labels=["ciOwnerAlso:gitlab:gitlab.com:groupe/projet"])

        self.assertIn("::warning::", message)
        self.assertFalse((self.licenses / "ci-owners.json").exists())

    def test_the_cap_counts_gitlab_owners_too(self):
        """MAX_ADDITIONAL_CI_OWNERS is the licence's bound, whatever the forge."""
        three = [
            f"ciOwnerAlso:{HOSTED}",
            f"ciOwnerAlso:{SELF_MANAGED}",
            f"ciOwnerAlso:{base.ORG_ID}",
        ]
        message = self.record(labels=three)

        self.assertIn("at most 2", message)
        self.assertFalse((self.licenses / "ci-owners.json").exists())

    def test_also_and_drop_of_one_key_contradict(self):
        message = self.record(labels=[f"ciOwnerAlso:{HOSTED}", f"ciOwnerDrop:gitlab:GitLab.com:{NAMESPACE}"])

        self.assertIn("both adds and drops", message)

    def test_github_label_limit_bounds_the_host(self):
        """GitHub caps a label name at 50 characters; that bounds the host.

        Documented in CLAUDE.md: 34 characters for `ciOwner:` and 30 for the
        two others, less the digits of the namespace id.
        """
        state = load("state")
        self.assertEqual(state.max_label_host("ciOwner:", "1"), 33)
        self.assertEqual(state.max_label_host("ciOwnerAlso:", "1"), 29)
        self.assertEqual(state.max_label_host("ciOwnerDrop:", "12345678"), 22)
        host = "a" * 22
        self.assertEqual(len(f"ciOwnerDrop:gitlab:{host}:12345678"), 50)
        self.assertEqual(len(f"ciOwnerDrop:gitlab:{host}a:12345678"), 51)


class ChainTestCase(base.CIBeneficiaryTestCase):
    """The approval chain end to end, then the roster it signs."""

    def setUp(self):
        super().setUp()
        self.candidate = self.licenses.parent / "candidate"
        os.environ["CANDIDATE_DIR"] = str(self.candidate)
        self.addCleanup(os.environ.pop, "CANDIDATE_DIR", None)
        self.addCleanup(lambda: os.path.exists("/tmp/subject.pub") and os.unlink("/tmp/subject.pub"))

    def approve(self, uuid=MAC, login="a-member", account_id=MEMBER_ID, ci_owner=None, labels=()):
        """Request, then approve, the way the `publish` job runs its scripts."""
        os.environ["BODY"] = base.body(uuid, ci_owner)
        os.environ["AUTHOR"] = login
        os.environ["AUTHOR_ID"] = account_id
        os.environ["LABELS_JSON"] = json.dumps([{"name": name} for name in labels])
        with contextlib.redirect_stdout(io.StringIO()):
            load("parse_request").main()
        claimed = self.outputs()["ci_owner"]
        shutil.move("/tmp/subject.pub", self.licenses / f"{uuid}.pub")
        issue = str(int(uuid[:8], 16) % 100000)
        for name, arguments in (
            ("record_owner", [uuid, login, account_id, issue, claimed]),
            ("record_expiry", [uuid]),
        ):
            saved = sys.argv
            sys.argv = [f"{name}.py", *arguments]
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    load(name).main()
            finally:
                sys.argv = saved

    def build(self) -> dict:
        """Run build_roster.main() and return the roster it wrote."""
        with contextlib.redirect_stdout(io.StringIO()):
            load("build_roster").main()
        return json.loads(self.raw())

    def raw(self) -> str:
        return (self.candidate / "roster.json").read_text()

    def term(self, account_id=MEMBER_ID):
        recorded = load("state").account_term(self.licenses, account_id)
        return recorded


class EndToEndTest(ChainTestCase):
    def test_a_gitlab_request_ends_as_a_key_and_an_issuer(self):
        """CA1: request, label, roster."""
        self.approve(ci_owner=HOSTED, labels=[f"ciOwner:{HOSTED}"])

        roster = self.build()

        self.assertEqual(roster["ci"], {HOSTED: {"exp": self.term()}})
        self.assertEqual(roster["gitlab_issuers"], ["https://gitlab.com"])

    def test_without_the_label_the_request_publishes_nothing(self):
        """The claim alone grants no seat and lists no issuer."""
        self.approve(ci_owner=HOSTED)

        roster = self.build()

        self.assertNotIn("ci", roster)
        self.assertNotIn("gitlab_issuers", roster)

    def test_a_github_request_keeps_its_bare_number(self):
        """CA3: no `github:` prefix is written."""
        self.approve(ci_owner="some-org", labels=[f"ciOwner:{base.ORG_ID}"])

        roster = self.build()

        self.assertEqual(list(roster["ci"]), [base.ORG_ID])
        self.assertNotIn("github:", self.raw())
        self.assertNotIn("gitlab_issuers", roster)

    # --- the holder who already has a GitHub seat and names a GitLab space ---
    #
    # With no entry in ci-owners.json a holder is covered by default for their
    # own GitHub account. Writing a GitLab key in "CI owner" is a CLAIM about
    # someone else's CI, and an unresolved claim publishes no primary seat at
    # all: the GitHub seat they had disappears at approval. The logic is the
    # one an organisation claim already has; these tests pin its consequence for
    # GitLab so a maintainer is not surprised by it.

    def test_the_default_seat_is_the_holders_own_github_account(self):
        self.approve()

        self.assertEqual(list(self.build()["ci"]), [MEMBER_ID])

    def test_an_unresolved_gitlab_claim_removes_the_default_github_seat(self):
        self.approve(ci_owner=HOSTED)

        roster = self.build()

        self.assertNotIn("ci", roster)
        self.assertNotIn("gitlab_issuers", roster)

    def test_ciowner_gitlab_replaces_the_github_seat_for_good(self):
        self.approve(ci_owner=HOSTED, labels=[f"ciOwner:{HOSTED}"])

        self.assertEqual(list(self.build()["ci"]), [HOSTED])

    def test_also_alone_does_not_give_the_github_seat_back(self):
        """The claim is still unresolved, so there is still no primary."""
        self.approve(ci_owner=HOSTED, labels=[f"ciOwnerAlso:{HOSTED}"])

        roster = self.build()

        self.assertEqual(list(roster["ci"]), [HOSTED])
        self.assertNotIn(MEMBER_ID, roster["ci"])

    def test_self_and_also_keep_both_seats(self):
        """The combination to give a holder who keeps GitHub CI AND adds GitLab."""
        self.approve(ci_owner=HOSTED, labels=["ciOwner:self", f"ciOwnerAlso:{HOSTED}"])

        roster = self.build()

        self.assertEqual(sorted(roster["ci"]), sorted([MEMBER_ID, HOSTED]))
        self.assertEqual(roster["gitlab_issuers"], ["https://gitlab.com"])

    def test_one_licence_may_cover_both_forges(self):
        self.approve(ci_owner=HOSTED, labels=[f"ciOwner:{base.ORG_ID}", f"ciOwnerAlso:{HOSTED}"])

        roster = self.build()

        self.assertEqual(sorted(roster["ci"]), sorted([base.ORG_ID, HOSTED]))
        self.assertEqual(roster["gitlab_issuers"], ["https://gitlab.com"])

    def test_the_same_number_on_two_forges_is_two_accounts(self):
        """A number means nothing alone: the key says which forge and which instance."""
        self.approve(labels=[
            f"ciOwner:{NAMESPACE}",
            f"ciOwnerAlso:{HOSTED}",
            f"ciOwnerAlso:{SELF_MANAGED}",
        ])

        roster = self.build()

        self.assertEqual(
            sorted(roster["ci"]), sorted([NAMESPACE, HOSTED, SELF_MANAGED]), "three accounts, never merged"
        )
        self.assertEqual(roster["gitlab_issuers"], ["https://git.example", "https://gitlab.com"])

    def test_two_keys_of_one_host_list_one_issuer(self):
        self.approve(labels=[
            f"ciOwner:{HOSTED}",
            f"ciOwnerAlso:gitlab:gitlab.com:{OTHER_NAMESPACE}",
        ])

        roster = self.build()

        self.assertEqual(len(roster["ci"]), 2)
        self.assertEqual(roster["gitlab_issuers"], ["https://gitlab.com"])

    def test_a_port_is_another_instance(self):
        self.approve(labels=[
            "ciOwner:gitlab:git.example:" + NAMESPACE,
            "ciOwnerAlso:gitlab:git.example:8443:" + NAMESPACE,
        ])

        roster = self.build()

        self.assertEqual(roster["gitlab_issuers"], ["https://git.example", "https://git.example:8443"])

    def test_dropping_the_last_key_of_a_host_withdraws_the_issuer(self):
        """An instance is trusted only while a published key needs it."""
        self.approve(labels=[f"ciOwner:{HOSTED}", f"ciOwnerAlso:{SELF_MANAGED}"])
        self.assertEqual(self.build()["gitlab_issuers"], ["https://git.example", "https://gitlab.com"])

        self.approve(labels=[f"ciOwner:{HOSTED}", f"ciOwnerDrop:{SELF_MANAGED}"])
        roster = self.build()

        self.assertEqual(roster["gitlab_issuers"], ["https://gitlab.com"])
        self.assertEqual(list(roster["ci"]), [HOSTED])

        self.approve(labels=[f"ciOwner:{base.ORG_ID}", f"ciOwnerDrop:{HOSTED}"])
        roster = self.build()

        self.assertNotIn("gitlab_issuers", roster)
        self.assertEqual(list(roster["ci"]), [base.ORG_ID])

    def test_revoking_the_last_device_withdraws_key_and_issuer(self):
        self.approve(labels=[f"ciOwner:{HOSTED}"])
        (self.licenses / f"{MAC}.pub").unlink()

        roster = self.build()

        self.assertNotIn("ci", roster)
        self.assertNotIn("gitlab_issuers", roster)

    def test_a_roster_without_a_gitlab_key_is_byte_for_byte_what_it_was(self):
        """Nothing GitLab-shaped leaks into the signed bytes of a GitHub-only roster.

        The signature covers the exact serialisation, so "same fields" is not
        enough: the whole string is compared with a golden one, the two window
        instants (which are the clock's) replaced on both sides.
        """
        self.approve(ci_owner="some-org", labels=[f"ciOwner:{base.ORG_ID}"])

        self.build()
        raw = self.raw()

        fingerprint = json.loads(raw)["subjects"][MAC]["fp"]
        golden = (
            '{"ci":{"%s":{"exp":"%s"}},"exp":"@","iat":"@",'
            '"subjects":{"%s":{"exp":"%s","fp":"%s"}}}'
        ) % (base.ORG_ID, self.term(), MAC, self.term(), fingerprint)
        windowless = re.sub(r'"exp":"[^"]*","iat":"[^"]*"', '"exp":"@","iat":"@"', raw)
        self.assertEqual(windowless, golden)


class ConstructionTest(base.CIBeneficiaryTestCase):
    """build_roster.py checks the private store again: it can be hand-edited."""

    def setUp(self):
        super().setUp()
        self.module = load("build_roster")

    def enrol(self, uuid=MAC, login="a-member", account_id=MEMBER_ID, term=TERM):
        (self.licenses / "owners.json").write_text(json.dumps({uuid: login}))
        (self.licenses / "accounts.json").write_text(json.dumps({login: {"id": account_id}}))
        (self.licenses / "licences.json").write_text(json.dumps({login: {"expiresAt": term}}))
        (self.licenses / f"{uuid}.pub").write_text(KEY + "\n")

    def entitlements(self, owners):
        (self.licenses / "ci-owners.json").write_text(json.dumps({MEMBER_ID: owners}))
        with contextlib.redirect_stdout(io.StringIO()) as captured:
            result = self.module.ci_entitlements(self.licenses)
        self.captured = captured.getvalue()
        return result

    def test_a_key_the_binary_would_refuse_is_never_published_as_primary(self):
        self.enrol()
        for bad in (
            "gitlab:GitLab.com:" + NAMESPACE,  # not the folded spelling
            "gitlab:gitlab.com:042",
            "gitlab:gitlab.com:groupe/projet",
            "gitlab:gitlab.com:٤٢",
            "gitlab:git.example:443:" + NAMESPACE,
            "gitlab:git..example:" + NAMESPACE,
            "github:" + NAMESPACE,
            "٤٢",
            "some-org",
        ):
            with self.subTest(key=bad):
                self.assertEqual(self.entitlements({"beneficiary": bad}), {})
                self.assertIn("::error::", self.captured)

    def test_a_bad_additional_key_is_dropped_and_the_good_one_kept(self):
        self.enrol()

        result = self.entitlements({"beneficiary": base.ORG_ID, "also": [HOSTED, "gitlab:gitlab.com:groupe", "github:7"]})

        self.assertEqual(sorted(result), sorted([base.ORG_ID, HOSTED]))

    def test_a_gitlab_key_carries_the_licences_term(self):
        self.enrol()

        self.assertEqual(self.entitlements({"beneficiary": HOSTED}), {HOSTED: {"exp": TERM}})

    def test_two_licences_naming_one_gitlab_key_publish_the_later_term(self):
        self.enrol()
        (self.licenses / "owners.json").write_text(json.dumps({MAC: "a-member", WIN: "b-member"}))
        (self.licenses / "accounts.json").write_text(json.dumps(
            {"a-member": {"id": MEMBER_ID}, "b-member": {"id": "70000006"}}))
        (self.licenses / "licences.json").write_text(json.dumps(
            {"a-member": {"expiresAt": TERM}, "b-member": {"expiresAt": "2028-06-01T00:00:00Z"}}))
        (self.licenses / f"{WIN}.pub").write_text(KEY + "\n")
        (self.licenses / "ci-owners.json").write_text(json.dumps(
            {MEMBER_ID: {"beneficiary": HOSTED}, "70000006": {"beneficiary": HOSTED}}))

        with contextlib.redirect_stdout(io.StringIO()):
            result = self.module.ci_entitlements(self.licenses)

        self.assertEqual(result, {HOSTED: {"exp": "2028-06-01T00:00:00Z"}})

    def test_issuers_come_only_from_the_keys_actually_published(self):
        """An issuer is derived, never stored: no key, no issuer."""
        mod = self.module
        self.assertEqual(mod.gitlab_issuers({}), [])
        self.assertEqual(mod.gitlab_issuers({"70000001": {}}), [])
        self.assertEqual(
            mod.gitlab_issuers({
                "gitlab:z.example:1": {}, "gitlab:gitlab.com:2": {}, "gitlab:gitlab.com:3": {}, "5": {},
            }),
            ["https://gitlab.com", "https://z.example"],
        )

    def test_a_malformed_key_that_reaches_the_issuer_step_yields_no_issuer(self):
        """Defence in depth: nothing unparseable is ever listed as trusted."""
        self.assertEqual(
            self.module.gitlab_issuers({"gitlab:gitlab.com:groupe": {}, "gitlab:Gitlab.com:1": {}}), []
        )


if __name__ == "__main__":
    unittest.main()
