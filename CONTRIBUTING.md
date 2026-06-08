# OncoExtract — Build Notes & Review Checklist

> Internal working document for the build team. Captures the design decisions
> that make this project stand out, plus the points we **must not** get wrong
> before pushing to GitHub or showing it to a reviewer.

This project is positioned as a **research data analyst** portfolio piece for a
clinical/oncology EMR research-support role (Peter Mac style). The goal is to
signal *"I understand clinical data extraction, governance, and reproducibility
end-to-end"* — **not** to look like an ML/AI engineering project.

---

## Part 1 — Features that make this stand out (keep & polish these)

These are the deliberate differentiators. If we're short on time, protect these
over adding new features.

### 1. Epic Clarity / Caboodle dual-warehouse modelling
This is the single biggest signal. Epic stores data in two warehouses — Clarity
(normalised, transactional) and Caboodle (denormalised, analytics). We replicate
both, and build Caboodle from Clarity via `CREATE TABLE AS SELECT`. A reviewer
who knows Epic will immediately recognise this. **Do not flatten it into one
layer to "simplify" — the two-layer split is the whole point.**

### 2. Data lineage / traceability table (in README)
A table that traces every output field: `extract field → Caboodle → Clarity →
FHIR resource → coding standard`. This is the core skill in research-support
analytics — knowing exactly where each value comes from and how it was
transformed. **This is a "must keep" — it's one of the strongest, cheapest wins.**

### 3. mCODE v4.0.0 alignment
Clinical fields map to real mCODE FHIR profiles (PrimaryCancerCondition,
TNMClinicalStageGroup, TumorMarkerTest, etc.). Use **version 4.0.0** (active since
2025-02-16) — do not write "STU3" or omit the version.

### 4. Auditable QA with fail / warn severity
QA writes to `qa_report.json` and classifies checks by the **Kahn framework**
(conformance / completeness / plausibility). Hard fails (duplicate IDs, age < 18,
negative treatment intervals) **halt the pipeline** — no extract is released.
Soft warns are logged but don't block. This shows real data-governance thinking.

### 5. Config-driven, parameterised workflow (`config.yaml`)
Cohort criteria, generation params, and de-id settings live in `config.yaml`, so
a new data request is a config change, not a code change. This maps directly to
the job's "manage multiple requests" and "reproducible analytics" language.

### 6. Real REDCap data dictionary format
The dictionary uses REDCap's actual import column order (form_name,
section_header, field_type, choices, branching_logic, identifier, required, etc.)
with branching logic (e.g. `death_date` only shows if `vital_status = '2'`) and
all `identifier` flags blank (because it's de-identified). This proves we've seen
a real REDCap dictionary, not just guessed.

### 7. Privacy-preserving date shifting
Date shifts are seeded **per patient**, so diagnosis / treatment / death dates
all shift by the same offset — interval fields like `days_dx_to_first_tx` stay
valid after de-identification. This is a subtle, correct detail reviewers notice.

---

## Part 2 — Things we MUST get right before pushing (review checklist)

### Critical correctness
- [ ] **`STRING_AGG(DISTINCT ...)` is NOT used directly.** DuckDB silently ignores
      `DISTINCT` inside `STRING_AGG` (GitHub issue #11269), which would desync
      `drug_list` from `n_drugs`. We pre-`SELECT DISTINCT` in a CTE, then
      `STRING_AGG(... ORDER BY ...)`. **Verify this is still in place after any SQL edits.**
- [ ] **Deterministic output.** Random seed comes from config; `STRING_AGG` uses
      `ORDER BY`; date shifts are seeded. Running twice must give identical
      extracts. Test this — run the pipeline twice and diff the CSVs.
- [ ] **mCODE version is 4.0.0** everywhere (README, data dictionary, code
      comments). No "STU3".
- [ ] **ECOG profile name is `CancerRelatedPerformanceStatus`** (mCODE v4), not
      the older `CancerRelatedECOG`.

### Governance & safety (this is a clinical-data project — non-negotiable)
- [ ] **Synthetic-data warning banner** is at the top of the README, the handover
      note, and the pipeline docstring. State clearly: no real data, fictional
      HREC ref/requestor, not affiliated with any institution.
- [ ] **No real patient data, ever.** Even by accident. Don't swap in a "real"
      dataset that requires a data use agreement (e.g. credentialed MIMIC-IV) and
      then commit its contents. Synthea / SyntheticMass / MIMIC-IV *demo* only.
- [ ] **`.gitignore` excludes generated `data/` outputs** so we don't bloat the
      repo or accidentally commit large generated files. (Keep `data/.gitkeep`
      or document the folder structure instead.)
- [ ] **Identifier flags blank** in the data dictionary, with a note that
      identifiers are removed pre-export.

### Power BI — the one real gap
- [ ] The job ad asks specifically for **Power BI**. A `.pbix` file is a binary a
      reviewer can't preview on GitHub. **Action: connect Power BI to the DuckDB
      extract, build 3–4 visuals (cohort size, age bands, stage by cancer type,
      days-to-treatment), and commit 1–2 screenshots to `/docs/screenshots/`.**
      Without a visual, "Power BI" in the tools list looks unsupported.
- [ ] If we don't do the screenshots, soften the README wording to "designed to
      feed a Power BI dashboard" rather than claiming one exists. Don't overstate.

### Repo hygiene / professionalism
- [ ] `requirements.txt` with pinned minimums (`duckdb>=1.1`, `pandas>=2.0`,
      `pyyaml`, `matplotlib`).
- [ ] `LICENSE` file (MIT). GitHub's "Add file → Create new file → LICENSE" gives
      a template.
- [ ] README renders cleanly (tables, code blocks) — preview before pushing.
- [ ] Commit history looks intentional — meaningful messages, not "update" x10.
- [ ] No secrets, no API keys, no real email addresses anywhere.

### Honest positioning (protect our credibility)
- [ ] The "Honest Positioning" section stays in the README. This is a **synthetic
      learning project**, not production EMR work. In interviews/CV, frame it as
      *"self-initiated, built with synthetic data to demonstrate I understand the
      workflow end-to-end — I haven't had production Epic access."* **Never imply
      we did this inside a hospital.** Overstating this backfires badly.

---

## Part 3 — Optional polish (only if time allows)

- A short `Makefile` (`make run`, `make clean`) — signals reproducible workflow.
- A `tests/` folder with a couple of `pytest` checks (e.g. "no negative
  intervals", "research_id is unique", "de-id removed birth_date") — turns the QA
  story into something demonstrable.
- A one-paragraph "data request intake form" as a separate `request_form.md` to
  make Layer 0 tangible.
- Brief inline comments in `cohort_definition.sql` explaining each
  inclusion/exclusion clause (some are already there — keep them).

---

## Division of labour (suggested)

| Area | Owner | Notes |
|------|-------|-------|
| Core pipeline & SQL | | Verify the `STRING_AGG` fix survives edits |
| Power BI + screenshots | | The one real gap — prioritise this |
| README / data lineage / docs | | Keep wording honest, no overstatement |
| QA tests + repo hygiene | | `.gitignore`, `LICENSE`, `requirements.txt` |

---

## The one-line summary for the team

> Build a *governance-grade, reproducible* oncology research extract — the value
> is in lineage, de-identification, QA discipline, and clear documentation, not in
> volume of code or ML. Keep it honest, keep it Epic-shaped, and don't skip the
> Power BI visual.
