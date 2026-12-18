# Actively exploited vulnerability: internal procedure

For a vulnerability in ktn-linter that is being actively exploited, Regulation
(EU) 2024/2847 (Cyber Resilience Act), article 14, obliges the manufacturer to
notify through the single reporting platform operated by ENISA, the European
Union Agency for Cybersecurity. Reporting duties apply from 11 September 2026.

A vulnerability is actively exploited when there is reliable evidence that a
malicious actor has exploited it in a product without the system owner's
permission. When in doubt, treat it as exploited and start the clock.

The clock starts when the manufacturer becomes aware of the exploitation, not
when a fix exists.

## Steps

| Deadline | Deliverable |
|---|---|
| Without undue delay and in any event within 24 hours | Early warning on the ENISA single reporting platform: that the vulnerability is actively exploited and, where known, the Member States where the product is available. |
| Without undue delay and in any event within 72 hours | Vulnerability notification: general information on the product, the exploit and its nature, corrective or mitigating measures taken, and what users can do, plus the sensitivity of the information if known. |
| 14 days after a corrective measure is available | Final report: description of the vulnerability and its severity and impact, the threat actor if known, the patch or mitigation applied. |

Separately, as soon as the manufacturer becomes aware of the active
exploitation, and without waiting for a fix, inform the affected users with the
mitigation advice available (article 14). When a corrective measure is
available, announce it as well (release notes and a published security
advisory).

## Who does what

1. Whoever learns of the exploitation opens a draft repository security
   advisory on this repository and writes the awareness time (UTC) in it.
2. The maintainer decides whether it is actively exploited and files the early
   warning within 24 hours, then the notification within 72 hours.
3. The fix goes out as a release (it is signed and attested like any other).
4. The maintainer files the final report and publishes the advisory.

Keep the time of each step in the advisory: the deadlines are checked against
them.

## Rehearsal

The procedure is rehearsed with a draft advisory titled "[EXERCICE] ..." that
is closed and never published.
