# OncoExtract — Oncology Research Extract & Cohort Pipeline

An end-to-end pipeline that simulates the full lifecycle of a clinical research
data request in an oncology setting — from an ethics-approved request, through
extraction from an Epic-modelled electronic medical record (EMR), to a
de-identified, REDCap-ready research extract with full documentation.

> ⚠️ **Synthetic data only.** This repository contains **NO real patient data** —
> all records are programmatically generated. The HREC reference, requestor name,
> and request ID are fictional and used solely to demonstrate workflow structure.
> This is a self-initiated portfolio project, not affiliated with any institution.

---

## Why this project exists

Health services research depends on the *secondary use* of routinely collected
clinical data. In practice, a researcher submits a data request, an analyst
clarifies the requirements, extracts the relevant cohort from the EMR under an
approved ethics and governance framework, de-identifies it, and hands it over as
a documented, reproducible extract.

OncoExtract reproduces that workflow end-to-end on synthetic data. It is built to
demonstrate practical competency in clinical data extraction, oncology
informatics, de-identification, data quality assurance, and research-support
delivery — the day-to-day work of a research data analyst embedded in EMR and
health services research teams.

Rather than focusing on modelling or prediction, the project deliberately
emphasises the parts that make clinical data *usable and compliant*:
data lineage, governance, reproducibility, and clear documentation.

---

## What it does

The pipeline answers a single, realistic research request:

> *"We need a de-identified research cohort of breast and lung cancer patients
> diagnosed in the last three years who received systemic treatment, including
> their diagnosis, staging, performance status, treatment, and outcome data."*

To deliver this, OncoExtract runs five layers:

| Layer | Stage | Output |
|-------|-------|--------|
| **0** | Data request intake | Config-driven request context + HREC reference |
| **1** | Raw / source | Synthetic FHIR R4 oncology bundles |
| **2** | Staging | Epic Clarity-style + Caboodle-style tables (DuckDB) |
| **3** | Cohort & QA | mCODE-aligned SQL cohort, auditable QA, de-identification |
| **4** | Delivery | REDCap CSV + data dictionary + summary figure + handover note |

---

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│ LAYER 0  Data Request Intake                                  │
│          HREC reference · requestor · scope · consent basis   │
├──────────────────────────────────────────────────────────────┤
│ LAYER 1  Raw / Source                                         │
│          Synthetic FHIR R4 bundles                            │
│          Patient · Condition · Observation ×2 · MedicationReq │
├──────────────────────────────────────────────────────────────┤
│ LAYER 2  Staging  (Epic architecture modelled)                │
│          ┌ Clarity (transactional / normalised)               │
│          │  clarity_patient · clarity_condition               │
│          │  clarity_observation · clarity_medication_request  │
│          └ Caboodle (analytics / denormalised)                │
│             caboodle_dim_cancer_patient   ← one row/patient   │
│             caboodle_fact_treatment       ← one row/drug      │
├──────────────────────────────────────────────────────────────┤
│ LAYER 3  Cohort / Extract                                     │
│          mCODE-aligned SQL inclusion/exclusion                │
│          Auditable QA (fail / warn, Kahn framework)           │
│          Safe Harbour de-identification                       │
├──────────────────────────────────────────────────────────────┤
│ LAYER 4  Delivery                                             │
│          REDCap CSV · data dictionary · figure · handover     │
└──────────────────────────────────────────────────────────────┘
```

### Epic Clarity / Caboodle modelling

Epic's production EMR stores data across two warehouses. OncoExtract replicates
that split deliberately, because understanding *why* the two layers exist is core
to working with Epic research data:

| Warehouse | Style | Purpose |
|-----------|-------|---------|
| **Clarity** | Relational / normalised (transactional) | Source-of-truth, audited |
| **Caboodle** | Dimensional / denormalised (analytics) | Reporting & cohort queries |

The Caboodle tables are built from Clarity via `CREATE TABLE AS SELECT` joins —
the same ETL pattern used in practice.

### mCODE alignment

Clinical elements are mapped to **mCODE v4.0.0** (HL7 FHIR Implementation Guide,
active as of 2025-02-16) — the minimal Common Oncology Data Elements standard:

| Field | mCODE element |
|-------|---------------|
| `icd10_code` / `snomed_code` | `PrimaryCancerCondition.code` |
| `cancer_stage` | `TNMClinicalStageGroup` (AJCC 8th ed.) |
| `ecog_score` | `CancerRelatedPerformanceStatus` (LOINC 89247-1) |
| `tumour_marker_value` | `TumorMarkerTest.valueQuantity` |
| `drug_list` | `CancerRelatedMedicationRequest` |

---

## Data lineage & traceability

Every delivered field can be traced from the de-identified extract back through
both warehouse layers to the source FHIR resource. This end-to-end lineage is the
core competency in research-support analytics: knowing exactly where each output
value originates and how it was transformed.

| Extract field | Caboodle | Clarity | FHIR resource | Standard |
|---|---|---|---|---|
| `diagnosis_date_shifted` | dim_cancer_patient.diagnosis_date | clarity_condition.onset_date | Condition.onsetDateTime | — |
| `cancer_stage` | dim_cancer_patient.cancer_stage | clarity_condition.cancer_stage | Condition.stage | AJCC 8th |
| `icd10_code` / `snomed_code` | dim_cancer_patient | clarity_condition | Condition.code | ICD-10 / SNOMED CT |
| `ecog_score` | dim_cancer_patient.ecog_score | clarity_observation.value_num | Observation | LOINC 89247-1 |
| `tumour_marker_value` | dim_cancer_patient.tumour_marker_value | clarity_observation.value_num | Observation.valueQuantity | LOINC 85319-2 / 2857-1 |
| `drug_list` | (fact_treatment) | clarity_medication_request | MedicationRequest | RxNorm |
| `days_dx_to_first_tx` | derived in cohort SQL | — | derived | — |

---

## De-identification

Applied in line with Safe Harbour principles and simulated HREC conditions:

| Transformation | Method |
|----------------|--------|
| Patient ID | SHA-256 salted hash → 12-char `research_id` |
| Age | 10-year band (`age_band_dx`); raw age removed |
| All dates | Consistent per-patient shift ±180 days |
| Geography | AU state → 6-region taxonomy |
| Removed fields | `pat_id`, `birth_date`, exact state, raw dates |

Date shifts are seeded per patient, so diagnosis, treatment, and death dates all
shift by the **same offset** for a given patient — preserving interval arithmetic
such as `days_dx_to_first_tx` after de-identification.

---

## Data quality assurance

QA runs before any extract is released, and results are written to an auditable
`qa_report.json`. Checks are classified by severity and by data quality dimension
(following the Kahn framework: *conformance*, *completeness*, *plausibility*):

- **Hard fails** (duplicate IDs, age < 18, negative treatment intervals, missing
  diagnosis dates) **halt the pipeline** — no extract is released.
- **Soft warns** (missing stage, ECOG, or tumour marker) are logged for review
  but do not block delivery.

---

## Tools & technologies

| Tool | Role in the project |
|------|---------------------|
| **Python 3** | Pipeline orchestration, FHIR parsing, de-identification |
| **DuckDB** | In-process analytical SQL warehouse (Clarity & Caboodle layers) |
| **SQL** | Cohort definition, inclusion/exclusion logic, dimensional joins |
| **pandas** | Tabular transformation and extract assembly |
| **matplotlib** | Static cohort summary figure (reproducible reporting) |
| **PyYAML** | Configuration-driven, parameterised request handling |
| **FHIR R4** | Source clinical data standard (Synthea-style oncology bundles) |
| **mCODE v4.0.0** | Oncology data element alignment |
| **REDCap** | Delivery format (import-ready CSV + data dictionary) |
| **Power BI** | Dashboard layer (fed from the same Caboodle tables) |

Standards referenced: ICD-10, SNOMED CT, LOINC, RxNorm, AJCC 8th edition staging.

---

## Project structure

```
oncoextract/
├── oncoextract_pipeline.py        ← single-file pipeline (run this)
├── config.yaml                    ← data-request configuration
├── requirements.txt
├── README.md
└── data/
    ├── raw/                       ← synthetic FHIR R4 JSON bundles (Layer 1)
    ├── staging/
    │   └── clarity_caboodle.duckdb     ← Clarity + Caboodle tables (Layer 2)
    └── extract/
        ├── redcap_extract_DR2025_0042.csv   ← REDCap import-ready cohort
        ├── redcap_data_dictionary.csv       ← 21-field data dictionary
        ├── cohort_definition.sql            ← reproducible cohort SQL
        ├── qa_report.json                   ← auditable QA report
        ├── cohort_summary.png               ← cohort overview figure
        └── handover_note.md                 ← extract documentation
```

---

## Setup & run

```bash
pip install -r requirements.txt

# Run with the default config
python oncoextract_pipeline.py

# Or supply a different data request
python oncoextract_pipeline.py --config my_request.yaml
```

The entire workflow is **config-driven**: cohort criteria, generation parameters,
and de-identification settings all live in `config.yaml`, so a new data request is
a config change rather than a code change.

> **Note:** the data dictionary choice labels assume 10-year age bands. If you
> change `age_band_years` in the config, update the `choices` column in the
> dictionary accordingly.

---

## Using real open data

The pipeline generates its own synthetic FHIR data so it runs out of the box, but
it is designed to ingest real synthetic-EMR datasets. Recommended open, free
sources (no Kaggle / GitHub):

- **Synthea / SyntheticMass** — synthetic FHIR R4 patient records (no application
  required): https://synthea.mitre.org/downloads
- **Synthea OMOP CDM** — relational-format synthetic data on AWS Open Data:
  https://registry.opendata.aws/synthea-omop/
- **mCODE Implementation Guide** — oncology data standard:
  https://hl7.org/fhir/us/mcode/
- **MIMIC-IV Demo** — 100-patient open demo (no credentialing):
  https://registry.opendata.aws/mimic-iv-demo/

---

## Honest positioning

This is a **synthetic portfolio project**, built to demonstrate understanding of
the tools and workflows used in clinical research-support analytics — FHIR, Epic's
data architecture, mCODE, REDCap, and ethics-compliant de-identification. It is
**not** a substitute for production EMR experience, and is presented as a
self-initiated learning project rather than institutional work.

---

## License

Released under the MIT License. Synthetic data only — no real patient information
is included or implied.
