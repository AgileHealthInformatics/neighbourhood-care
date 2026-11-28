# Neighbourhood Care Coordinator

A proof of concept application for integrated neighbourhood teams (INTs) to manage people in a community setting across multiple care teams. It is built around the priority cohorts and care planning ambition in the Neighbourhood Health Framework (DHSC and NHS England, March 2026), and is packaged as a four-container Docker application: the neighbourhood web application, PostgreSQL, a simulated Single Patient Record (SPR) that the application interoperates with over FHIR, and a separate metadata catalogue that describes the data both systems hold.

**Every person, organisation, address and record in this application is synthetic. It is not for clinical use.**

![Overview](docs/screenshots/dash.png)

## Running it

You need Docker with the Compose plugin.

```bash
cp .env.example .env        # optional: change the port or database password
docker compose up --build
```

Open http://localhost:8000 and choose a practitioner to act as. The simulated SPR console is at http://localhost:8100 and its simulated patient view at http://localhost:8100/patient-view. The metadata catalogue is at http://localhost:8200. The database is created and seeded with a fictional neighbourhood on first start. To reset to fresh synthetic data:

```bash
docker compose down -v && docker compose up --build
```

An existing database volume from an earlier version is upgraded automatically on start-up, so a reset is only needed if you want fresh synthetic data.

API documentation (OpenAPI) is at http://localhost:8000/docs.

### Without Docker

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
PORT=8100 uvicorn spr.main:app --port 8100 &                          # simulated SPR
SPR_BASE_URL=http://127.0.0.1:8100 uvicorn app.main:app --reload       # uses SQLite: neighbourhood_care.db
uvicorn catalogue.main:app --port 8200 &                               # metadata catalogue (synthetic data unless DATABASE_URL is set)
pytest                                                                 # 49 tests
```

## What it demonstrates

The application treats the person, not the organisation, as the unit of care. A single neighbourhood record is shared by ten teams drawn from general practice, NHS community and mental health services, the local authority, a hospice, a social prescribing service and a community pharmacy. Each team works on the same caseload through its own lens.

**Shared caseload and risk stratification.** Every person on the neighbourhood list is placed in the framework's high-priority cohorts (frailty, end of life, care home residents, housebound, multiple long-term conditions) and given a transparent risk tier. The score is deliberately simple and every contributing factor is shown on the record, so the logic can be challenged. A real deployment would replace it with a validated, locally calibrated tool.

**Personalised care and support plan.** One plan per person, opening with what matters to them in their own words, then goals each owned by a named team, advance care planning and ReSPECT status, and a review date. The overview tracks the proportion of people with complex needs who have an agreed plan against the 95% by 2027 ambition, and lists the highest-risk people without one.

**Care team and lead professional.** Teams join a person's care team either by accepting a referral or by direct addition (for example after an MDT decision). One practitioner, from any team, is the named lead professional.

**Referrals and tasks across organisational boundaries.** Referrals flow between teams, including through the neighbourhood single point of access. Only the receiving team can accept or decline, and acceptance automatically adds that team to the care team. Tasks can be assigned to any team or individual and come from care plans, referrals or MDTs.

**MDT case management.** Meetings have case lists, suggested by risk score. Discussion and outcomes are recorded against each person, and actions agreed in the meeting become tasks for the owning team.

**Information governance as a first-class concern.** Access to a record requires a legitimate relationship: registration with the practice, active membership of the care team, a pending referral to the team, or the person's consent to sharing across the neighbourhood team. People who have not consented appear as restricted records to teams without a direct relationship. Emergency (break-glass) access is available with a mandatory reason, lasts four hours and is flagged in the audit trail. Every view, change and denied access is audited.

**Interoperability from the start.** Each record can be exported as a FHIR R4 Bundle shaped towards HL7 UK Core (Patient, Condition, CareTeam, CarePlan, Goal, ServiceRequest, Task), with NHS numbers in the national identifier system and conditions coded in SNOMED CT. Synthetic NHS numbers come from the 999 test range and are Modulus 11 valid. The JSON API at `/api/patients` respects the same access rules.

## Interoperating with a Single Patient Record

The `spr` service is a stand-in for the national Single Patient Record, shaped by what DHSC and NHS England have published about it: it connects to existing sources rather than replacing them (the GP record and a regional shared care record are queried), holds pathology and vaccinations in central stores, applies tiered role-based access, exposes a FHIR R4 API, and gives patients a view of their record to which they can contribute. **It is not an NHS England service and does not represent the actual SPR design.**

The integration demonstrates a division of responsibilities that the earlier version of the proof of concept did not have. The SPR is the source of the clinical picture. The neighbourhood application keeps only what no source system holds (who is in the care team, referrals, tasks, MDT decisions) and authors the personalised care plan, which it publishes to the SPR.

![SPR panel on the neighbourhood record](docs/screenshots/spr_panel.png)

**Relationship-asserted, tiered access.** Every SPR request carries the practitioner's identity, an access tier and the legitimate relationship the neighbourhood application has computed (registered practice, care team membership, pending referral, consent, or break-glass). The SPR refuses requests with no relationship and logs every access against the asserted basis. Tiers decide what comes back: clinical roles see everything; adult social care sees conditions, allergies, admissions and the care plan; a social prescribing link worker sees allergies and the care plan only, and is told what was withheld. In a live service the tier and relationship would come from CIS2 and national RBAC rather than request headers.

**Provenance and semantic flags.** Every item shows its source (GP, ShCR, central pathology, central vaccination, patient). Because the SPR federates differently coded sources, it applies an illustrative ICD-10 to SNOMED CT map at query time and flags three kinds of problem: hospital diagnoses coded in ICD-10 that are probably duplicates of GP-recorded conditions (including non-equivalent mappings, such as I48.9 being broader than atrial fibrillation), hospital diagnoses not yet in the GP record, and local hospital codes with no national meaning. These are the semantic governance questions a federated SPR inherits, made visible.

**Reconciliation.** Diagnoses present in the SPR but missing from the neighbourhood record are listed with an option to bring them in, which immediately updates the person's cohorts and risk score.

**Care plan publication and the patient's voice.** Saving a care plan publishes it to the SPR as a FHIR CarePlan with contained Goals, versioned by the SPR. The person can open their record in the simulated patient view and add to "what matters to me" in their own words. The next time a professional opens the record, the contribution appears with an option to adopt it into the plan, which republishes it. Patient contributions are preserved by the SPR across professional updates. The overview shows how many agreed plans are visible through the SPR.

![Patient contribution arriving in the care plan](docs/screenshots/spr_plan.png)

**Graceful degradation.** If the SPR is unreachable, or has no record for a newly registered person, the application says so and carries on with its own data.

| SPR endpoint | Purpose |
| --- | --- |
| `GET /fhir/metadata` | CapabilityStatement |
| `GET /fhir/Patient/$summary?identifier=https://fhir.nhs.uk/Id/nhs-number\|{nhs}` | Tier-filtered summary Bundle across sources, with an OperationOutcome listing withheld types |
| `PUT /fhir/CarePlan/{id}` | Contribute or replace the personalised care and support plan (clinical and care tiers) |
| `GET /fhir/CarePlan?patient={nhs}` | Retrieve the plan |
| `/` and `/patient-view/{nhs}` | SPR console (sources, flags, concept map, access log) and simulated patient view |

## Metadata catalogue

The `catalogue` service is a registry in the ISO/IEC 11179 tradition, influenced by METeOR. It describes the data held by the neighbourhood application and the SPR as governed, shared meaning rather than as a list of fields, and it checks itself against the running systems.

![Metadata catalogue overview](docs/screenshots/cat_home.png)

**Meaning separated from representation and implementation.** Object classes (Person, Care plan, Referral and so on) and properties form data element concepts. A data element pairs a concept with a value domain, so one concept can have several registered representations: "Person: frailty status" is represented by the original eFI category, the eFI2 score and the Clinical Frailty Scale; "Condition: diagnosis" by SNOMED CT, ICD-10 and a local hospital code. Bindings then record where each data element is implemented (a database column, a FHIR path in either system, an SPR request header, or a run-time derivation) and with what fidelity: exact, mapped, approximate, lossy, or carried only as text.

**Registration as governance.** Every item has a steward, a registration status (Candidate, Recorded, Qualified, Standard, Superseded, Retired), a version and a history, and sits in a layer: national core (referenced national standards and SPR content), regional (the shared care record's local codes) or neighbourhood extension (local operationalisations such as the risk tier, each linked to the national concept it refines). The eFI category is registered as superseded by eFI2, and the catalogue reports that the neighbourhood application still depends on it.

**Value maps with explicit equivalence.** Seven maps record how values translate between domains, including the illustrative ICD-10 to SNOMED CT map the SPR applies and the local-to-FHIR maps the neighbourhood application uses. Each row states whether the correspondence is equivalent, wider, narrower or approximate, so that, for example, the collapse of "Pending" and "Accepted" referrals into FHIR "active" is visible.

**Linked to decisions, not datasets.** Eight decision contexts (caseload risk stratification, care plan coverage against the 95% ambition, MDT case review, record access, reconciliation of hospital diagnoses, referral triage, end of life co-ordination, medicines and results review) name the data elements each decision relies on and what "good enough" means for it. The catalogue measures each requirement against the data.

**Conformance checked against the live systems.** On start-up and on demand the catalogue tests every binding: schema coverage of the neighbourhood database (including drift between the application model and the database), completeness, and conformance to the value domain, using NHS number Modulus 11, SNOMED CT Verhoeff and LOINC Mod 10 check digits, ICD-10, postcode and date formats, and permissible values. It runs the same checks over the FHIR the neighbourhood application exports, the care plans it publishes, and the SPR's summaries. In Docker it reads the live neighbourhood database, so publishing care plans or adding a patient changes its results. Its first run found a genuine error in this proof of concept: goals not yet started were exported with a goal-achievement code that is not in the FHIR value set. That has been fixed.

**Issues register.** Eleven authored issues (for example, sex exported as administrative gender, end of life wishes flattened into narrative, organisations identified by name rather than ODS code) sit alongside issues the engine detects on every run: nonconforming values, superseded elements still in use, registered elements that no system implements, undocumented columns, schema drift and unmet requirements.

**Exports.** The whole registry and latest conformance report as JSON; data elements and bindings as CSV; and a CSV shaped for a CSV plus JScript import into Sparx Enterprise Architect, with object classes, value domains and data elements as stereotyped classes and registry attributes as tagged values.

| Page | Purpose |
| --- | --- |
| `/` | Counts by layer and status, fidelity summary, decision contexts at a glance |
| `/elements`, `/elements/{id}` | Search and full registration detail, sibling representations, derivations, bindings with conformance, decisions and issues |
| `/concepts` | The meaning layer: object classes and data element concepts with their representations |
| `/value-domains`, `/value-maps/{id}` | Representations, permissible values and maps with equivalence |
| `/contexts` | Decision contexts with measured fitness-for-purpose |
| `/alignment` | Matrix of data elements against systems, showing fidelity |
| `/conformance`, `/issues` | Engine results and the issues register; re-run on demand |
| `/exports`, `/api/...` | JSON, CSV and Sparx EA exports; JSON API |

## Suggested walkthrough

1. Sign in as **Jo Pennington** (Neighbourhood care co-ordinator, SPoA). Review the overview: care plan coverage against the ambition, cohorts, risk tiers and workload across teams.
2. Open the **Patients** list, filter to the end of life cohort, and open a record. Note the access basis banner, the risk explanation, the care team, and the plan opening with what matters to the person.
3. Make a referral from the record to Adult Social Care.
4. **Switch user** to **Karen Whitlock** (social worker). The referral is in her team's worklist. Accept it and see Adult Social Care added to the person's care team.
5. Open the next **MDT**, record an outcome for a listed person and create an action. It appears in the owning team's task list.
6. Switch to **Dee Harper** (social prescribing link worker). Some records are now restricted. Use emergency access on one, then open **Audit** and filter to break-glass events.
7. On any record, follow **FHIR bundle** to see the interoperable representation.

To demonstrate the SPR integration:

8. As **Jo Pennington**, press **Publish agreed plans to SPR** on the overview, then open the SPR console at http://localhost:8100 to see the contributions and access log.
9. Open a record with a recent hospital admission. In the **From the Single Patient Record** panel, note the source badges, a possible duplicate coded in ICD-10, a local hospital code that cannot be interpreted, and a diagnosis listed under "In the SPR but not in the neighbourhood record". Add it, and watch the risk score change.
10. Follow **Open the person's view** from the care plan, add to "what matters to me" as the patient, then return to the record and adopt it into the plan.
11. Switch to **Dee Harper** (social prescribing) and open a record: the SPR panel now shows only what the support tier permits, and says what was withheld.

To explore the metadata catalogue (http://localhost:8200, also linked from the footer of the app and the SPR console):

12. On **Concepts**, find "Person: frailty status" and "Condition: diagnosis": each concept has several registered representations.
13. Open **Person: frailty, eFI category**: superseded, still bound in the neighbourhood database, with the successor it should be replaced by.
14. Open **Alignment** with "only elements in two or more systems" ticked to see where meaning survives exchange and where it degrades.
15. Open **Decision contexts**, then **Reconciliation of hospital diagnoses**: the SPR's local hospital codes and probable duplicates make the data unfit for that decision, measured.
16. Publish care plans in the app, then **Re-run checks** on the Conformance page and watch the care plan coverage context change.

## Architecture

```
browser ──HTTP──> app (FastAPI, Jinja2 UI, JSON API, FHIR export) ──FHIR R4──> spr (simulated SPR)
                    │ SQLAlchemy 2.0                                              ├─ federated: GP record, shared care record
                    ▼                                                            ├─ central: pathology, vaccinations
                  db (PostgreSQL 16, named volume)                               └─ care plans, access log, patient view
browser ──HTTP──> spr /patient-view (the person's own view and contributions)
browser ──HTTP──> catalogue (metadata registry) ──reads──> db, plus the SPR content and the app's FHIR output for its checks
```

| Path | Purpose |
| --- | --- |
| `app/models.py` | Domain model: Neighbourhood, CareTeam, Practitioner, Patient, Condition, TeamInvolvement, CarePlan, CarePlanGoal, Referral, Task, Contact, MDTMeeting, MDTCase, AccessGrant, AuditEvent |
| `app/services.py` | Cohort rules, risk scoring, NHS number validation, access control, audit |
| `app/main.py` | Web routes, JSON API, FHIR endpoint |
| `app/fhir.py` | Projection of the internal model to FHIR R4 (UK Core shaped) |
| `app/spr_client.py` | SPR client: relationship and tier headers, summary parsing, reconciliation, care plan publication |
| `spr/` | Simulated SPR: data enrichment and concept map (`data.py`), FHIR API, console and patient view (`main.py`) |
| `catalogue/` | Metadata catalogue: metamodel (`model.py`), registered content (`content.py`), conformance engine (`checks.py`), web UI and exports (`main.py`) |
| `app/seed.py` | Synthetic neighbourhood, ten teams, 44 people, plans, referrals, tasks, contacts and MDTs |
| `tests/` | End-to-end tests including access control, break-glass, referral flow and FHIR output |

The Person sits at the centre of the model, with teams related to the person through time-bounded involvements rather than owning the person. This mirrors the shift the framework describes from organisational ownership to shared responsibility for a population.

## Limitations of the proof of concept

This is a demonstration of the concepts, not a candidate system. In particular:

* There is no authentication. A live service would use NHS Care Identity Service 2 (CIS2) for health staff and an equivalent for local authority and VCSE staff, with role-based access control rather than team membership alone.
* Demographics are entered locally. A live service would trace and verify against the Personal Demographics Service.
* Clinical data is held in the application. A live service would read from and write to the GP record, community and social care systems and the local shared care record, rather than duplicating them.
* The FHIR output declares UK Core profiles but has not been validated against the implementation guide.
* Consent is a single flag. Real consent, objection and legal basis for sharing (including direct care under the common law duty of confidentiality and UK GDPR) are more nuanced and need Caldicott Guardian and DPO input.
* The risk score is illustrative and uncalibrated, and uses the original eFI categories; eFI2 is replacing eFI in GP systems.
* The metadata catalogue's content is authored in code rather than through a registration workflow with review and approval; its SPR checks use the SPR's base synthetic content rather than querying the running SPR; and references to national standards are by name, not by live link to the NHS Data Model and Dictionary or a terminology server.
* The simulated SPR holds its data in memory (contributed care plans reset when it restarts), takes identity and relationship from request headers rather than signed tokens, uses an illustrative concept map rather than the published ICD-10 to SNOMED CT map, and is not a model of the national SPR's actual architecture, data scope or governance.
* No clinical safety case (DCB0129/DCB0160), DSPT, accessibility audit or penetration test has been undertaken.

## Licence and data

Synthetic data only. Telephone numbers use the Ofcom range reserved for drama (01632). Postcodes use a fictional RV area.
The code is open source under the MIT Licence. You may use, copy, adapt and redistribute it, including commercially, provided the copyright notice and licence text are kept. It is provided without warranty and is not for clinical use.
