# 02 — Organizational Architecture

**Research date:** 2026-12-03.

## 1. The four assets, and why they must not be conflated

| Asset | What it is | What it is not | Governs |
|---|---|---|---|
| **Afghan Notary Public (ANP)** | The institutional organizational foundation; the legal and organizational standing behind the business | Not a product; not a brand for software | Legal identity, institutional credibility, notarial authority where lawfully held |
| **Translation Management Unit (TMU)** | The operating language-services business unit; runs translation operations and coordinates the professional network | Not a software vendor that happens to translate; not a marketplace operator | Service delivery, project management, quotations, contracts, quality |
| **VeritasCAT** | The enterprise translation technology platform built by TMU; used internally and licensed commercially | Not TMU's internal tool only; not a different company; not a subsidiary | Product development, tenancy, workflow, quality, evidence |
| **Professional Network** | The people whose capacity TMU coordinates to deliver human language services | **Not** VeritasCAT subscribers or users; **not** a public directory; **not** a freelance marketplace | Delivery capacity for Line B |

```
                ┌─────────────────────────────────────────┐
                │      Afghan Notary Public (ANP)         │
                │   institutional / legal foundation      │
                └───────────────────┬─────────────────────┘
                                    │
                ┌───────────────────▼─────────────────────┐
                │   Translation Management Unit (TMU)     │
                │   operating language-services business  │
                └───────┬───────────────────────┬─────────┘
                        │                       │
            builds/operates│                   │coordinates
                        │                       │
        ┌───────────────▼──────────┐   ┌────────▼─────────────────┐
        │      VeritasCAT         │   │  Professional Network    │
        │  technology platform    │   │  linguists, specialists, │
        │  internal + commercial  │   │  revisers, QA            │
        └───────┬──────────────────┘   └──────────────────────────┘
                │
        sold to external customers (Line A)
        and to integrated accounts (Line C)
```

## 2. The seven non-interchangeability rules

Each rule prevents a specific category of false claim. They are stated as prohibitions because each one
corresponds to a mistake that would be easy to make in website copy or a sales conversation.

**Rule 1 — The network is not the user base.**
Never: "over 2,000 people use VeritasCAT." Network membership is an *operational relationship with TMU*,
not a software licence, registration, or login. **No evidence reviewed in this phase indicates that
network members have VeritasCAT accounts.**

**Rule 2 — A subscription is not a service contract.**
A VeritasCAT subscription sells **access to software**. A TMU agreement sells **completed translation
work under defined obligations**. They have different instruments, different obligations, different
liability, and different delivery risk. Never describe a subscription as including translation.

**Rule 3 — Software capability is not service capacity.**
Never: "VeritasCAT translates into 40 languages." The software does not translate; TMU's network does.
Conversely, never infer software features from the network's existence — a network of specialists does
not imply the platform has specialist-routing functionality (it does not; see `11`).

**Rule 4 — ANP's standing is not a product certification.**
ANP provides institutional foundation and, where lawfully applicable, notarial authority. That is **not**
ISO certification, not a security attestation, not an accreditation of the software, and not a guarantee
of translation accuracy. The permanent prohibition list applies in full.

**Rule 5 — TMU competing with LSPs is a fact to be managed, not hidden.**
VeritasCAT's SaaS customers include LSPs; TMU bids for the same institutional contracts those LSPs bid
for. This must not be misrepresented in either direction — neither "we don't compete with you" (false)
nor silence that becomes a trust problem on discovery. `13` §3 makes it an owner decision.

**Rule 6 — "Certified translation" is a legal claim, not a marketing word.**
Certified/official translation is offered "where legally authorized and applicable." Its availability
depends on jurisdiction and on the status of the individual translator. It must never be listed as
universally available, and no page may imply a certification authority ANP does not hold.

**Rule 7 — Internal use does not prove external fitness.**
VeritasCAT running TMU's operations is real evidence of *operational fitness under one organization's
processes*. It is **not** evidence of multi-customer SaaS readiness, which requires tenancy hardening,
entitlements, billing and support that do not yet exist (`10`, `11`).

## 3. How each asset appears on the public website

| Asset | Where it appears | How it is described |
|---|---|---|
| ANP | `/about`, footer, trust pages | Institutional foundation and origin; legal standing. Not as a product feature. |
| TMU | `/services`, `/about`, quotations | The operating language-services business; who delivers, who you contract with |
| VeritasCAT | `/platform`, `/features/*`, `/pricing` | The software product; subscription licensing |
| Professional Network | `/network` (with strict limits) | TMU's coordinated delivery capacity — described **qualitatively**, with the 2,000+ figure gated behind `12` |

**Placement principle:** ANP appears where **credibility** is established, TMU appears where **work is
contracted**, VeritasCAT appears where **software is evaluated**. Mixing them on one page is what makes
a site read as a marketplace or an agency pretending to be a software company.

## 4. Contracting entities

An important unresolved question, flagged rather than answered: **which entity signs which contract?**

- A VeritasCAT SaaS subscription needs a licensor entity, terms of service, a privacy notice, and a
  data-processing agreement.
- A TMU managed-service contract needs a service provider entity, statements of work, and liability for
  delivery.

Whether both are ANP, whether TMU contracts in its own name, and how a combined Line C agreement is
papering (one agreement with two schedules, or two linked agreements) is a **legal and organizational
decision for the owner**, not a research finding. It is listed in `13` §4.

**Why it matters commercially:** a Line C customer signing one agreement expects one accountable party.
If the software is licensed by one entity and the services delivered by another, the website must not
imply a single guarantee. Nothing in this package asserts one.

## 5. What the architecture implies for how work is actually done

The organizational shape has a practical consequence that is easy to miss: **TMU is simultaneously
VeritasCAT's operator, its first customer, and its sales channel.**

- As **operator**, TMU's delivery needs drive the roadmap (competence records, revision attribution,
  acceptance evidence).
- As **first customer**, TMU's own tender submissions are the highest-fidelity test of whether the
  platform's evidence capability is adequate.
- As **sales channel**, TMU's managed-service relationships are the natural route to Line C integrated
  accounts — a client that trusts TMU with projects is the easiest prospect for a platform subscription.

That triple role is an advantage, and it is also why the internal-use evidence must not be overclaimed
as external readiness (Rule 7).
