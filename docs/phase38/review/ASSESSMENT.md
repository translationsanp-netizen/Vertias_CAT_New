# Phase 38.1 — Visual Assessment

*Judged as an enterprise buyer would judge it, not as the person who built it.*

---

## The headline judgement

**The product is saleable on six screens and not yet on four.**

Ten captures grade A. They show a real CAT editor with genuine leverage, a review queue with
recorded decisions, QA that finds a specific terminology violation, a portfolio with named owners, and
a delivery attestation that a recipient can independently verify. That is a stronger evidence base
than most competitors' product pages carry, because it is specific and in places unflattering.

Seven grade B: real, populated, but not the image you would lead with. One grades C and two grade D,
and all three of those are **empty states** — a screen showing "No templates yet", a screen showing
four zeros and "Last successful run: Never", and a linguistic-quality page showing zeros across every
tile. Those must not appear on a public site until they are seeded.

The distance between "we have screenshots" and "we have a product website" is entirely about whether
the site is willing to lead with the four screens that make an argument — **C05, C09, C10, C17** — and
to leave the other sixteen out rather than pad a gallery.

---

## Which screens communicate quality immediately

**C05, the translation workspace, is the best image in the set.** It is the only capture where a buyer
who knows CAT tools can check the work in one glance: "Electricity Service Connection Agreement"
opposite "Vereinbarung über den Netzanschluss für Elektrizität", a 101% Context match offered against
that exact sentence, `r2 · REV` proving this segment has been through review, and a termbase panel on
the same screen. Nothing is staged. A competitor's marketing page would use this image.

**C17, the signed delivery attestation, is the most differentiated.** "Signed and verified", Ed25519,
key id `demo-key-1`, schema 1.0, signing authority, manifest fingerprint. It even discloses the
advisory state honestly: *"some advisory quality findings were open when the deliverable was
produced."* Phase 37 established that no competitor in scope demonstrates independently verifiable
delivery. This screen is why that claim can be made.

**C09, the reviewer workspace, is the most improved.** Three days ago this page rendered blank — React
error #31, an object rendered as a child. It now shows a reviewer's KPIs, four documents at four
stages, warnings per document, and a recorded decision: *"approved by Priya Raman — Linguistic review
complete; terminology verified."* That sentence is review history stated as a fact. It is the whole
"accountable delivery" argument in one column.

**C10, quality assurance, is the most persuasive to a sceptic.** It shows `term.missing_preferred` —
German used "Lieferant" where the termbase requires "Auftragnehmer" — beside a number mismatch and a
length warning. It is specific, checkable, and shows the product finding fault with its own output.
No marketing department invented that.

**C01 and C02** carry the enterprise weight: thirteen computed KPIs, two live projects, named
translator and reviewer per row, QA gate badges. They say "operations platform", not "editor".

**C16** is close behind: package reference, approved revision, per-file SHA-256, a named client
acknowledgement, and a six-entry immutable delivery history.

---

## Which screens look unfinished or confusing

**C14 — process templates. Do not publish.** "No templates yet. Create one above to get started." The
only populated content is the create form. This is an empty state, and publishing it would be the
exact failure the five-class register exists to prevent.

**C15 — SLA escalations. Do not publish as-is.** Four KPIs at zero and "Last successful run: Never".
The prose is honest and, after this review's fix, correctly laid out — but it demonstrates a
configuration surface, not operation. There is a genuine argument here (deadlines modelled against
business calendars, escalation that notifies and never advances a stage) and it currently has no
visual support.

**C11 — linguistic quality. Publish only behind a limitation block.** Every figure is zero because no
MQM framework is seeded. The page's own copy is unusually honest — *"an empty list means nothing was
evaluated — not that the translation is clean"* — but a page of zeros cannot carry a claim.

**C13 — operational report. Usable, with one visible blemish.** Two sidebar items are highlighted at
once. Small, cosmetic, and entirely avoidable before this image is used at scale.

**C12 — reporting. Now correct, but it has history.** It displayed **110.4% and 173.0% completion**
because the per-project row divided total by done instead of done by total. That is fixed and the
capture replaced; anyone who saw the earlier version should be told it was a real defect rather than
quietly handed a new file.

---

## Where the screenshots belong

**Homepage.** Lead with **C05**, and put **C17** in the delivery-integrity section low on the page
where its weight lands after the argument has been made. Use **C09** in the review section and **C01**
as the single "this is an operations platform" image. Everything else stays off the homepage. A
homepage with six product images has no argument; one with three or four has.

**Dedicated capability pages**, in this order of strength:

| Page | Primary evidence | Supporting |
|---|---|---|
| Translation production | **C05** | C03, C06 |
| Review and approval | **C09** | R05 (with caution), C10 |
| Quality assurance | **C10** | C11 (limitation block) |
| Delivery integrity | **C17** | C16, R06 |
| Translation memory | C07 | R03 |
| Terminology | C08 | — |
| Reporting | C12, C13 | — |
| Identity and access | C18, C19 | — |
| API platform | C20 | — |
| Workflow and SLA | C03 | C14, C15 — **withheld until seeded** |

**Not on the homepage at all:** C04 (a modal), C07, C08, C11, C12, C13, C14, C15, C18, C19, C20.
They are capability evidence, not brand imagery.

---

## Which recordings need to be better

Six recordings exist and **they are the weakest part of the package.** They are real, and they are
honest about being screencasts at 6 fps — but only two are usable as marketing motion:

- **R02** (7.5 s) is the only recording showing the real working loop: portfolio → workspace → CAT
  editor, with a 101% match offered and a segment placed. It is the primary motion asset.
- **R06** (3.5 s) is the strongest short loop: delivery record → signed attestation in one continuous
  move.

The other four should not carry a claim:

- **R04** (1.5 s) does not resolve a finding.
- **R05** (1.8 s) does not exercise an approval decision.
- **R01** (2.7 s) and **R03** (2.3 s) are motion hints rather than demonstrations.

**Before the site ships**, three recordings should be re-made at 20–30 s with a proper capture path:
the review decision actually being recorded, a QA finding actually being resolved, and a delivery
transitioning ready → delivered → acknowledged → verified. Those three are the product's real
argument, and right now none of them exists on video.

---

## Which capabilities still lack visual evidence

Ranked by how much the website needs them:

1. **A refusal.** The strongest integrity claim is that the system stops you: `409
   DELIVERY_IMMUTABLE_STATE` on an acknowledged package, and signing that fails closed when no key is
   configured. Both are verified over the API and neither has a screenshot. This is the single largest
   evidence gap in the package.
2. **Document ingestion.** Twenty-four formats is a real capability and there is no capture of it. The
   empty dropzone proves nothing, but a completed upload with extraction options would.
3. **Adjudication and reopening.** The audited `reopen-revision` path is described in the documentation
   and invisible in the captures.
4. **A populated workflow instance.** C03 shows stages per document but not a stage timeline with real
   transitions.
5. **Tracked changes.** The review screen advertises "Docs w/ Pending Changes: 0". The feature exists;
   the demo has no pending changes to show.
6. **Escalation that fired.** See C15.
7. **A configured MQM evaluation.** See C11.

The first two matter most. Everything else can wait for a later pass.

---

## Completeness verdict

**Coverage:** comprehensive. Twenty screens across production, quality, delivery, reporting,
administration and identity — every Phase 38 planned area is represented except ingestion and login,
both dropped deliberately and for stated reasons.

**Density:** seventeen of twenty are populated interfaces. The three that are not should be withheld,
not explained.

**Credibility:** high. The set includes a terminology violation, an advisory QA state on a signed
delivery, and documents at 0% completion. Those are the details that make the rest believable. A
demonstration where everything is green would read as a mockup.

**Suitability for public marketing:** **sufficient to start, with four conditions.** Do not publish
C14 or C15. Publish C11 only behind a limitation block. Fix the C13 nav state. Re-make the review and
QA recordings. With those conditions met, this set supports a credible enterprise product site today.
