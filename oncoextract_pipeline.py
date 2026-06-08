"""
OncoExtract — Oncology Research Extract & Cohort Pipeline
==========================================================
Simulates an end-to-end clinical research data-request lifecycle for an
oncology research-support context (Peter Mac / PMCC style).

  Layer 0  Data-request intake    (config-driven banner + HREC reference)
  Layer 1  Raw / source layer     (synthetic FHIR R4 oncology bundles)
  Layer 2  Staging layer          (Epic Clarity-style + Caboodle-style, DuckDB)
  Layer 3  Cohort / extract       (mCODE-aligned SQL, auditable QA, de-id)
  Layer 4  Delivery               (REDCap CSV + data dictionary + handover +
                                    static cohort summary figure)

⚠️  SYNTHETIC DATA ONLY. No real patient data. HREC ref / requestor are fictional.

Requirements
  pip install -r requirements.txt

Run
  python oncoextract_pipeline.py            # uses config.yaml
  python oncoextract_pipeline.py --config my_request.yaml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
import datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import yaml

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    _HAS_MPL = True
except ImportError:
    _HAS_MPL = False


# ── Paths ───────────────────────────────────────────────────────────────────

BASE_DIR    = Path(__file__).parent
RAW_DIR     = BASE_DIR / "data" / "raw"
STAGING_DB  = BASE_DIR / "data" / "staging" / "clarity_caboodle.duckdb"
EXTRACT_DIR = BASE_DIR / "data" / "extract"
DOCS_DIR    = BASE_DIR / "docs"

for _d in [RAW_DIR, STAGING_DB.parent, EXTRACT_DIR, DOCS_DIR]:
    _d.mkdir(parents=True, exist_ok=True)


# ── Reference clinical data ───────────────────────────────────────────────────

CANCER_META: dict[str, dict[str, str]] = {
    "breast": {"icd10": "C50.9", "snomed": "254837009",
               "display": "Malignant neoplasm of breast"},
    "lung":   {"icd10": "C34.9", "snomed": "363358000",
               "display": "Malignant neoplasm of lung"},
}

TREATMENTS: dict[str, list[tuple[str, str, str]]] = {
    "breast": [
        ("paclitaxel", "56946", "Chemotherapy"),
        ("trastuzumab", "224905", "Targeted Therapy"),
        ("tamoxifen", "10324", "Endocrine Therapy"),
        ("anastrozole", "49797", "Endocrine Therapy"),
        ("capecitabine", "194000", "Chemotherapy"),
        ("pertuzumab", "1298944", "Targeted Therapy"),
        ("palbociclib", "1601385", "Targeted Therapy"),
    ],
    "lung": [
        ("carboplatin", "40048", "Chemotherapy"),
        ("pemetrexed", "358919", "Chemotherapy"),
        ("pembrolizumab", "1547545", "Immunotherapy"),
        ("osimertinib", "1860484", "Targeted Therapy"),
        ("nivolumab", "1597876", "Immunotherapy"),
        ("erlotinib", "352111", "Targeted Therapy"),
        ("atezolizumab", "1792776", "Immunotherapy"),
    ],
}

STAGES: dict[str, list[str]] = {
    "breast": ["Stage I", "Stage IIA", "Stage IIB", "Stage III", "Stage IV"],
    "lung":   ["Stage I", "Stage IB", "Stage II", "Stage IIIA", "Stage IV"],
}

ETHNICITIES  = ["Caucasian", "Asian", "African", "Hispanic", "Other", "Unknown"]
AU_STATES    = ["VIC", "NSW", "QLD", "SA", "WA"]
STATE_REGION = {
    "VIC": "Southeast", "NSW": "Southeast", "ACT": "Southeast",
    "QLD": "Northeast", "SA": "Central", "WA": "West",
    "TAS": "Island", "NT": "North",
}
MARKER_META: dict[str, tuple[str, str, str, float, float]] = {
    "breast": ("85319-2", "CA 15-3", "U/mL", 45.0, 28.0),
    "lung":   ("2857-1", "CEA", "ng/mL", 12.0, 8.0),
}


# ══════════════════════════════════════════════════════════════════════════════
# CONFIG
# ══════════════════════════════════════════════════════════════════════════════

def load_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        sys.exit(f"✗ Config not found: {path}")
    with open(path) as f:
        return yaml.safe_load(f)


# ══════════════════════════════════════════════════════════════════════════════
# LAYER 0 — DATA REQUEST INTAKE
# ══════════════════════════════════════════════════════════════════════════════

def print_intake_banner(cfg: dict[str, Any]) -> None:
    r = cfg["request"]
    print(f"""
╔══════════════════════════════════════════════════════════════════╗
║  OncoExtract  │  Data Request {r['id']:<33}║
║  Peter Mac Centre for Health Services Research in Cancer          ║
╠══════════════════════════════════════════════════════════════════╣
║  HREC Ref   : {r['hrec_ref']:<52}║
║  Requestor  : {r['requestor']:<52}║
║  Consent    : {r['consent_basis']:<52}║
║  Data Class : {r['classification']:<52}║
║  Status     : EXTRACT IN PROGRESS                                ║
╚══════════════════════════════════════════════════════════════════╝
""")


# ══════════════════════════════════════════════════════════════════════════════
# LAYER 1 — SYNTHETIC FHIR R4 BUNDLE GENERATION
# ══════════════════════════════════════════════════════════════════════════════

def _rand_date(rng: random.Random, start: datetime.date,
               end: datetime.date) -> datetime.date:
    delta = (end - start).days
    return start if delta <= 0 else start + datetime.timedelta(
        days=rng.randint(0, delta))


def _make_bundle(rng: random.Random, pid: str, cancer: str,
                 cohort_start: datetime.date, cohort_end: datetime.date,
                 today: datetime.date) -> dict[str, Any]:
    sex = ("female" if cancer == "breast" and rng.random() < 0.98
           else rng.choice(["male", "female"]))

    while True:
        birth_date = datetime.date(rng.randint(1935, 1992),
                                   rng.randint(1, 12), rng.randint(1, 28))
        dx_date = _rand_date(rng, cohort_start,
                             cohort_end - datetime.timedelta(days=90))
        age_dx = (dx_date - birth_date).days // 365
        if 18 <= age_dx < 90:
            break

    deceased   = rng.random() < 0.27
    death_date = (_rand_date(rng, dx_date + datetime.timedelta(days=60), today)
                  if deceased else None)
    stage      = rng.choice(STAGES[cancer])
    ecog       = rng.choices([0, 1, 2, 3], weights=[0.35, 0.40, 0.18, 0.07])[0]
    treatments = rng.sample(TREATMENTS[cancer], k=rng.randint(1, 3))

    m_loinc, m_name, m_unit, m_mu, m_sd = MARKER_META[cancer]
    marker_val = round(max(abs(rng.gauss(m_mu, m_sd)), 0.5), 1)
    meta = CANCER_META[cancer]

    bundle: dict[str, Any] = {
        "resourceType": "Bundle", "type": "collection",
        "entry": [
            {"resource": {
                "resourceType": "Patient", "id": pid, "gender": sex,
                "birthDate": str(birth_date),
                "deceasedDateTime": str(death_date) if death_date else None,
                "address": [{"country": "AU", "state": rng.choice(AU_STATES)}],
                "extension": [{"url": "ethnicity",
                               "valueString": rng.choice(ETHNICITIES)}]}},
            {"resource": {
                "resourceType": "Condition", "id": f"cond-{pid}",
                "subject": {"reference": f"Patient/{pid}"},
                "code": {"coding": [
                    {"system": "http://hl7.org/fhir/sid/icd-10",
                     "code": meta["icd10"], "display": meta["display"]},
                    {"system": "http://snomed.info/sct",
                     "code": meta["snomed"], "display": meta["display"]}]},
                "onsetDateTime": str(dx_date),
                "stage": [{"summary": {"coding": [{"code": stage}]}}]}},
            {"resource": {
                "resourceType": "Observation", "id": f"ecog-{pid}",
                "code": {"coding": [{"system": "http://loinc.org",
                                     "code": "89247-1",
                                     "display": "ECOG performance status"}]},
                "subject": {"reference": f"Patient/{pid}"},
                "effectiveDateTime": str(dx_date), "valueInteger": ecog}},
            {"resource": {
                "resourceType": "Observation", "id": f"marker-{pid}",
                "code": {"coding": [{"system": "http://loinc.org",
                                     "code": m_loinc, "display": m_name}]},
                "subject": {"reference": f"Patient/{pid}"},
                "effectiveDateTime": str(
                    dx_date + datetime.timedelta(days=rng.randint(0, 21))),
                "valueQuantity": {"value": marker_val, "unit": m_unit}}},
        ],
    }

    for i, (drug, rxnorm, cls) in enumerate(treatments):
        tx_start = dx_date + datetime.timedelta(days=rng.randint(14, 50))
        bundle["entry"].append({"resource": {
            "resourceType": "MedicationRequest", "id": f"med-{pid}-{i}",
            "status": "completed", "subject": {"reference": f"Patient/{pid}"},
            "medicationCodeableConcept": {
                "coding": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                            "code": rxnorm, "display": drug}], "text": drug},
            "authoredOn": str(tx_start),
            "extension": [{"url": "treatmentClass", "valueString": cls}]}})

    return bundle


def generate_fhir_bundles(cfg: dict[str, Any], today: datetime.date,
                          cohort_start: datetime.date,
                          cohort_end: datetime.date
                          ) -> list[tuple[str, str, dict]]:
    g = cfg["generation"]
    n = g["n_patients"]
    print(f"\n[LAYER 1] Generating {n} synthetic FHIR R4 oncology bundles...")
    rng = random.Random(g["random_seed"])

    n_breast = int(n * g["breast_proportion"])
    results: list[tuple[str, str, dict]] = []
    pid_counter = 1

    for cancer, count in [("breast", n_breast), ("lung", n - n_breast)]:
        for _ in range(count):
            pid = f"PT{pid_counter:05d}"
            bundle = _make_bundle(rng, pid, cancer, cohort_start,
                                  cohort_end, today)
            (RAW_DIR / f"{pid}.json").write_text(
                json.dumps(bundle, default=str, indent=2))
            results.append((pid, cancer, bundle))
            pid_counter += 1

    print(f"  ✓ {len(results)} FHIR bundles written → {RAW_DIR}")
    return results


# ══════════════════════════════════════════════════════════════════════════════
# LAYER 2 — FHIR → CLARITY + CABOODLE STAGING
# ══════════════════════════════════════════════════════════════════════════════

def stage_fhir(bundles, con: duckdb.DuckDBPyConnection) -> None:
    print("\n[LAYER 2] Parsing FHIR → Epic Clarity / Caboodle staging (DuckDB)...")
    rows_pt, rows_cond, rows_obs, rows_med = [], [], [], []

    for pid, cancer, bundle in bundles:
        by_type: dict[str, list[dict]] = {}
        for entry in bundle["entry"]:
            r = entry["resource"]
            by_type.setdefault(r["resourceType"], []).append(r)

        pt = by_type["Patient"][0]
        eth = next((x["valueString"] for x in pt.get("extension", [])
                    if x.get("url") == "ethnicity"), "Unknown")
        rows_pt.append({
            "pat_id": pid, "birth_date": pt["birthDate"], "sex": pt["gender"],
            "state": (pt.get("address") or [{}])[0].get("state", "VIC"),
            "ethnicity": eth,
            "vital_status": "Deceased" if pt.get("deceasedDateTime") else "Alive",
            "death_date": pt.get("deceasedDateTime"), "cancer_type": cancer})

        for cond in by_type.get("Condition", []):
            codings = cond["code"]["coding"]
            icd10  = next((c["code"] for c in codings
                           if "icd-10" in c.get("system", "")), None)
            snomed = next((c["code"] for c in codings
                           if "snomed" in c.get("system", "")), None)
            try:
                stage = cond["stage"][0]["summary"]["coding"][0]["code"]
            except (KeyError, IndexError):
                stage = None
            rows_cond.append({
                "condition_id": cond["id"], "pat_id": pid, "icd10_code": icd10,
                "snomed_code": snomed, "dx_display": codings[0].get("display", ""),
                "onset_date": cond.get("onsetDateTime"), "cancer_stage": stage})

        for obs in by_type.get("Observation", []):
            c0 = (obs["code"].get("coding") or [{}])[0]
            val_n = (obs.get("valueInteger")
                     or (obs.get("valueQuantity") or {}).get("value"))
            val_u = (obs.get("valueQuantity") or {}).get("unit")
            rows_obs.append({
                "obs_id": obs["id"], "pat_id": pid, "loinc_code": c0.get("code"),
                "obs_display": c0.get("display", ""),
                "eff_date": obs.get("effectiveDateTime"),
                "value_num": val_n, "value_unit": val_u})

        for med in by_type.get("MedicationRequest", []):
            coding = med["medicationCodeableConcept"]["coding"][0]
            drug_cls = next((x["valueString"] for x in med.get("extension", [])
                             if x.get("url") == "treatmentClass"), "Chemotherapy")
            rows_med.append({
                "med_req_id": med["id"], "pat_id": pid,
                "rxnorm_code": coding["code"], "drug_name": coding["display"],
                "drug_class": drug_cls, "authored_date": med.get("authoredOn"),
                "status": med.get("status", "completed")})

    con.register("_pt_df",   pd.DataFrame(rows_pt))
    con.register("_cond_df", pd.DataFrame(rows_cond))
    con.register("_obs_df",  pd.DataFrame(rows_obs))
    con.register("_med_df",  pd.DataFrame(rows_med))

    # Clarity (transactional / normalised)
    con.execute("CREATE OR REPLACE TABLE clarity_patient            AS SELECT * FROM _pt_df")
    con.execute("CREATE OR REPLACE TABLE clarity_condition          AS SELECT * FROM _cond_df")
    con.execute("CREATE OR REPLACE TABLE clarity_observation        AS SELECT * FROM _obs_df")
    con.execute("CREATE OR REPLACE TABLE clarity_medication_request AS SELECT * FROM _med_df")

    # Caboodle dim (analytics / denormalised)
    con.execute("""
        CREATE OR REPLACE TABLE caboodle_dim_cancer_patient AS
        SELECT
            p.pat_id, p.sex, p.state, p.ethnicity, p.vital_status,
            p.death_date, p.cancer_type, c.icd10_code, c.snomed_code,
            c.onset_date AS diagnosis_date, c.cancer_stage,
            date_diff('year', CAST(p.birth_date AS DATE),
                      CAST(c.onset_date AS DATE))  AS age_at_diagnosis,
            date_diff('year', CAST(p.birth_date AS DATE),
                      CURRENT_DATE)                AS age_at_extract,
            ecog.value_num                         AS ecog_score,
            mkr.obs_display                        AS tumour_marker_name,
            mkr.value_num                          AS tumour_marker_value,
            mkr.value_unit                         AS tumour_marker_unit
        FROM clarity_patient          p
        LEFT JOIN clarity_condition   c    ON p.pat_id = c.pat_id
        LEFT JOIN clarity_observation ecog ON p.pat_id = ecog.pat_id
                                          AND ecog.loinc_code = '89247-1'
        LEFT JOIN clarity_observation mkr  ON p.pat_id = mkr.pat_id
                                          AND mkr.loinc_code IN ('85319-2','2857-1')
    """)

    con.execute("""
        CREATE OR REPLACE TABLE caboodle_fact_treatment AS
        SELECT r.med_req_id, r.pat_id, r.drug_name, r.drug_class,
               r.rxnorm_code, r.authored_date AS treatment_start_date,
               p.cancer_type
        FROM clarity_medication_request r
        JOIN clarity_patient p ON r.pat_id = p.pat_id
    """)

    print("  ✓ Clarity  │ patient · condition · observation · medication_request")
    print("  ✓ Caboodle │ dim_cancer_patient · fact_treatment")


# ══════════════════════════════════════════════════════════════════════════════
# LAYER 3 — COHORT EXTRACTION + AUDITABLE QA
# ══════════════════════════════════════════════════════════════════════════════

_COHORT_SQL = """\
-- =============================================================================
-- OncoExtract: mCODE-Aligned Cohort Definition
-- Request: {req_id}  |  HREC: {hrec}
-- Generated: {run_date}
-- =============================================================================
WITH base_cohort AS (
    SELECT
        pat_id, sex, age_at_diagnosis, age_at_extract, state, ethnicity,
        vital_status, death_date, cancer_type, icd10_code, snomed_code,
        diagnosis_date, cancer_stage, ecog_score,
        tumour_marker_name, tumour_marker_value, tumour_marker_unit
    FROM caboodle_dim_cancer_patient
    WHERE cancer_type IN ({cancer_list})                       -- INCLUSION: cancer type
      AND CAST(diagnosis_date AS DATE)
            BETWEEN DATE '{cohort_start}' AND DATE '{cohort_end}'  -- INCLUSION: dx window
      AND age_at_diagnosis >= {min_age}                        -- INCLUSION: adult
      AND age_at_diagnosis <  {max_age}                        -- EXCLUSION: privacy threshold
),
distinct_tx AS (
    SELECT DISTINCT pat_id, drug_name, drug_class, treatment_start_date
    FROM caboodle_fact_treatment
),
treated AS (                                                   -- INCLUSION: >=1 systemic tx
    SELECT DISTINCT pat_id FROM distinct_tx
    WHERE pat_id IN (SELECT pat_id FROM base_cohort)
),
tx_agg AS (
    SELECT
        pat_id,
        COUNT(DISTINCT drug_name)                          AS n_drugs,
        STRING_AGG(drug_name,  ' | ' ORDER BY drug_name)   AS drug_list,
        STRING_AGG(drug_class, ' | ' ORDER BY drug_class)  AS treatment_classes,
        MIN(CAST(treatment_start_date AS DATE))            AS first_treatment_date
    FROM distinct_tx
    GROUP BY pat_id
)
SELECT
    b.*, t.n_drugs, t.drug_list, t.treatment_classes, t.first_treatment_date,
    date_diff('day', CAST(b.diagnosis_date AS DATE),
              t.first_treatment_date)                       AS days_dx_to_first_tx
FROM base_cohort  b
INNER JOIN treated tr ON b.pat_id = tr.pat_id
LEFT  JOIN tx_agg  t  ON b.pat_id = t.pat_id
ORDER BY b.cancer_type, b.diagnosis_date, b.pat_id
"""


def extract_cohort(cfg: dict[str, Any], con: duckdb.DuckDBPyConnection,
                   today, cohort_start, cohort_end) -> pd.DataFrame:
    print("\n[LAYER 3] Applying mCODE-aligned inclusion/exclusion criteria...")
    c = cfg["cohort"]
    cancer_list = ", ".join(f"'{x}'" for x in c["cancer_types"])
    sql = _COHORT_SQL.format(
        req_id=cfg["request"]["id"], hrec=cfg["request"]["hrec_ref"],
        run_date=str(today), cancer_list=cancer_list,
        cohort_start=str(cohort_start), cohort_end=str(cohort_end),
        min_age=c["min_age"], max_age=c["max_age"])
    df = con.execute(sql).df()
    (EXTRACT_DIR / "cohort_definition.sql").write_text(sql)

    n_b = int((df.cancer_type == "breast").sum())
    n_l = int((df.cancer_type == "lung").sum())
    print(f"  ✓ Cohort: {len(df)} patients  (Breast: {n_b}  Lung: {n_l})")
    return df


def run_qa(df: pd.DataFrame, cfg: dict[str, Any], today) -> dict:
    """Auditable QA. Hard fails stop the pipeline; soft warns are logged."""
    print("\n[LAYER 3a] Data quality checks (Kahn framework: conformance / "
          "completeness / plausibility)...")

    # (label, count, severity, dimension)
    checks = [
        ("Duplicate pat_id",                int(df.pat_id.duplicated().sum()),
         "FAIL", "conformance"),
        ("Age at diagnosis < 18",           int((df.age_at_diagnosis < 18).sum()),
         "FAIL", "plausibility"),
        ("Negative days_dx_to_first_tx",    int((df.days_dx_to_first_tx < 0).sum()),
         "FAIL", "plausibility"),
        ("Missing diagnosis_date",          int(df.diagnosis_date.isna().sum()),
         "FAIL", "completeness"),
        ("Missing cancer_stage",            int(df.cancer_stage.isna().sum()),
         "WARN", "completeness"),
        ("Missing ecog_score",              int(df.ecog_score.isna().sum()),
         "WARN", "completeness"),
        ("Missing tumour_marker_value",     int(df.tumour_marker_value.isna().sum()),
         "WARN", "completeness"),
    ]

    results, hard_failures = [], 0
    for label, count, severity, dim in checks:
        passed = count == 0
        if not passed and severity == "FAIL":
            hard_failures += 1
        icon = "✓" if passed else ("✗" if severity == "FAIL" else "⚠")
        print(f"    [{icon}] ({severity:<4} · {dim:<12}) {label}: {count}")
        results.append({"check": label, "count": count, "severity": severity,
                        "dimension": dim, "status": "PASS" if passed else severity})

    report = {
        "request_id": cfg["request"]["id"], "run_date": str(today),
        "cohort_size": len(df), "hard_failures": hard_failures,
        "overall_status": "FAIL" if hard_failures else "PASS",
        "checks": results,
    }
    (EXTRACT_DIR / "qa_report.json").write_text(json.dumps(report, indent=2))
    print(f"  ✓ QA report → {EXTRACT_DIR / 'qa_report.json'}  "
          f"(overall: {report['overall_status']})")

    if hard_failures:
        sys.exit(f"\n✗ Pipeline halted: {hard_failures} hard QA failure(s). "
                 f"Extract NOT released. See qa_report.json.")
    return report


# ── De-identification ──────────────────────────────────────────────────────────

def deidentify(df: pd.DataFrame, cfg: dict[str, Any]) -> pd.DataFrame:
    print("\n[LAYER 3b] De-identification (Safe Harbour + HREC conditions)...")
    d = cfg["deidentification"]
    salt, hlen = d["salt"], d["hash_length"]
    band_yrs, shift_max = d["age_band_years"], d["date_shift_max_days"]

    def hash_pid(pid: str) -> str:
        return hashlib.sha256(f"{salt}|{pid}".encode()).hexdigest()[:hlen].upper()

    def age_band(age: Any) -> str:
        if pd.isna(age):
            return "Unknown"
        a = int(age)
        low = (a // band_yrs) * band_yrs
        if low < 30:
            return "<30"
        if low >= 80:
            return "80+"
        return f"{low}-{low + band_yrs - 1}"

    def shift_date(val: Any, days: int) -> str | None:
        if pd.isna(val) or val is None:
            return None
        try:
            dt = datetime.date.fromisoformat(str(val)[:10])
            return str(dt + datetime.timedelta(days=days))
        except (ValueError, TypeError):
            return None

    out = df.copy()
    rng = random.Random(salt)
    shifts = {pid: rng.randint(-shift_max, shift_max)
              for pid in sorted(out.pat_id.unique())}

    out["research_id"] = out.pat_id.apply(hash_pid)
    out["age_band_dx"] = out.age_at_diagnosis.apply(age_band)
    out["region"]      = out.state.map(STATE_REGION).fillna("Other")
    out["tumour_marker_value"] = out.tumour_marker_value.round(1)

    for new_col, src in [("diagnosis_date_shifted", "diagnosis_date"),
                         ("first_treatment_date_shifted", "first_treatment_date"),
                         ("death_date_shifted", "death_date")]:
        out[new_col] = out.apply(
            lambda r, s=src: shift_date(r[s], shifts.get(r.pat_id, 0)), axis=1)

    drop = ["pat_id", "birth_date", "age_at_diagnosis", "age_at_extract",
            "state", "diagnosis_date", "first_treatment_date", "death_date"]
    out.drop(columns=[c for c in drop if c in out.columns], inplace=True)

    order = ["research_id", "cancer_type", "sex", "age_band_dx", "region",
             "ethnicity", "icd10_code", "snomed_code", "cancer_stage",
             "diagnosis_date_shifted", "ecog_score", "tumour_marker_name",
             "tumour_marker_value", "tumour_marker_unit", "vital_status",
             "death_date_shifted", "n_drugs", "drug_list", "treatment_classes",
             "first_treatment_date_shifted", "days_dx_to_first_tx"]
    out = out[[c for c in order if c in out.columns]]

    print(f"  ✓ research_id : SHA-256 salted hash ({hlen}-char)")
    print(f"  ✓ age_band_dx : {band_yrs}-year bands (raw age removed)")
    print(f"  ✓ dates       : consistent per-patient shift ±{shift_max} days")
    print("  ✓ region      : AU state generalised; identifiers removed")
    return out


# ══════════════════════════════════════════════════════════════════════════════
# LAYER 4 — DELIVERY
# ══════════════════════════════════════════════════════════════════════════════

# REDCap data dictionary — real REDCap import column order.
# Columns: field_name, form_name, section_header, field_type, field_label,
#          choices, field_note, validation, val_min, val_max,
#          identifier, branching_logic, required, mcode_element
_DD_COLS = ["field_name", "form_name", "section_header", "field_type",
            "field_label", "choices_calculations", "field_note",
            "text_validation", "validation_min", "validation_max",
            "identifier", "branching_logic", "required_field", "mcode_element"]

_DD_ROWS: list[tuple] = [
    ("research_id", "demographics", "Identification", "text",
     "Research Participant ID", "", "Pseudonymised; key file held by data custodian.",
     "", "", "", "", "", "y", ""),
    ("cancer_type", "demographics", "", "radio", "Cancer Type",
     "1, Breast | 2, Lung", "Derived from ICD-10 grouping.", "", "", "",
     "", "", "y", "PrimaryCancerCondition"),
    ("sex", "demographics", "", "radio", "Sex at Birth",
     "1, Male | 2, Female | 3, Other | 9, Unknown", "FHIR Patient.gender; not gender identity.",
     "", "", "", "", "", "y", "Patient.gender"),
    ("age_band_dx", "demographics", "", "dropdown", "Age Band at Diagnosis (10-yr)",
     "1, <30 | 2, 30-39 | 3, 40-49 | 4, 50-59 | 5, 60-69 | 6, 70-79 | 7, 80+",
     "Age-banded for de-identification per HREC conditions.", "", "", "",
     "", "", "y", ""),
    ("region", "demographics", "", "dropdown", "Geographic Region (Generalised)",
     "1, Southeast | 2, Northeast | 3, Central | 4, West | 5, Island | 6, North",
     "AU state generalised to reduce re-identification risk.", "", "", "",
     "", "", "", ""),
    ("ethnicity", "demographics", "", "dropdown", "Self-Reported Ethnicity",
     "1, Caucasian | 2, Asian | 3, African | 4, Hispanic | 5, Other | 9, Unknown",
     "FHIR us-core-ethnicity extension.", "", "", "", "", "", "", ""),
    ("icd10_code", "diagnosis_treatment", "Diagnosis", "text", "ICD-10 Diagnosis Code",
     "", "WHO ICD-10 2023 edition.", "", "", "", "", "", "y",
     "PrimaryCancerCondition.code"),
    ("snomed_code", "diagnosis_treatment", "", "text", "SNOMED CT Concept Code",
     "", "SNOMED CT AU Edition.", "", "", "", "", "", "", "PrimaryCancerCondition.code"),
    ("cancer_stage", "diagnosis_treatment", "", "dropdown", "AJCC Cancer Stage (8th Ed.)",
     "1, Stage I | 2, Stage IB | 3, Stage II | 4, Stage IIA | 5, Stage IIB | 6, Stage III | 7, Stage IIIA | 8, Stage IV",
     "AJCC 8th edition; source Condition.stage.", "", "", "", "", "", "",
     "TNMClinicalStageGroup"),
    ("diagnosis_date_shifted", "diagnosis_treatment", "", "text",
     "Diagnosis Date (Date-Shifted)", "",
     "Shifted ±180 d; consistent within patient.", "date_ymd", "", "",
     "", "", "y", "PrimaryCancerCondition.onsetDateTime"),
    ("ecog_score", "diagnosis_treatment", "", "radio", "ECOG Performance Status (Baseline)",
     "0, Fully active | 1, Restricted | 2, Ambulatory | 3, Limited self-care | 4, Disabled",
     "LOINC 89247-1; at/near diagnosis.", "", "", "", "", "", "",
     "CancerRelatedPerformanceStatus"),
    ("tumour_marker_name", "diagnosis_treatment", "", "text", "Tumour Marker Name",
     "", "LOINC coded.", "", "", "", "", "", "", "TumorMarkerTest"),
    ("tumour_marker_value", "diagnosis_treatment", "", "text", "Tumour Marker Value (Baseline)",
     "", "U/mL (CA15-3) or ng/mL (CEA); 1 decimal.", "number", "0", "",
     "", "", "", "TumorMarkerTest.valueQuantity"),
    ("tumour_marker_unit", "diagnosis_treatment", "", "text", "Tumour Marker Unit (UCUM)",
     "", "U/mL or ng/mL.", "", "", "", "", "", "", ""),
    ("vital_status", "diagnosis_treatment", "Outcomes", "radio", "Vital Status at Extract Date",
     "1, Alive | 2, Deceased", "", "", "", "", "", "", "y", "Patient.deceased"),
    ("death_date_shifted", "diagnosis_treatment", "", "text", "Date of Death (Date-Shifted)",
     "", "Blank if alive; same shift offset as diagnosis_date.", "date_ymd", "", "",
     "", "[vital_status] = '2'", "", "Patient.deceasedDateTime"),
    ("n_drugs", "diagnosis_treatment", "Treatment", "text", "Number of Distinct Systemic Agents",
     "", "Count of distinct drugs in MedicationRequest.", "integer", "1", "",
     "", "", "", ""),
    ("drug_list", "diagnosis_treatment", "", "notes", "Systemic Treatment Agents",
     "", "Pipe-separated; RxNorm coded in source.", "", "", "", "", "", "",
     "CancerRelatedMedicationRequest"),
    ("treatment_classes", "diagnosis_treatment", "", "notes", "Treatment Classes Received",
     "", "Chemotherapy | Targeted | Immunotherapy | Endocrine.", "", "", "",
     "", "", "", ""),
    ("first_treatment_date_shifted", "diagnosis_treatment", "", "text",
     "First Treatment Date (Date-Shifted)", "",
     "Same per-patient shift offset as diagnosis_date.", "date_ymd", "", "",
     "", "", "", ""),
    ("days_dx_to_first_tx", "diagnosis_treatment", "", "text",
     "Days: Diagnosis to First Treatment", "",
     "Key care-pathway timeliness metric.", "integer", "0", "",
     "", "", "", ""),
]


def _make_handover_note(df, cfg, today, cohort_start, cohort_end) -> str:
    n = len(df)
    n_b = int((df.cancer_type == "breast").sum())
    n_l = int((df.cancer_type == "lung").sum())
    n_dec = int((df.vital_status == "Deceased").sum())
    med_d = df.days_dx_to_first_tx.median()
    s4 = int((df.cancer_stage == "Stage IV").sum())
    r = cfg["request"]
    c = cfg["cohort"]
    return f"""# Data Extract Handover Note

**Request ID:** {r['id']}
**Extract Date:** {today}
**Prepared by:** Research Data Analytics Unit
**Recipient:** {r['requestor']}
**HREC Approval:** {r['hrec_ref']} ({r['consent_basis']})
**Classification:** {r['classification']}

> ⚠️ Synthetic data only. No real patient records. HREC ref and requestor are fictional.

## Cohort Summary

| Metric | Value |
|--------|-------|
| Total patients | {n} |
| Breast cancer | {n_b} ({100 * n_b // n}%) |
| Lung cancer | {n_l} ({100 * n_l // n}%) |
| Deceased at extract date | {n_dec} ({100 * n_dec // n}%) |
| Stage IV patients | {s4} |
| Median days diagnosis → first treatment | {med_d:.0f} days |

## Inclusion / Exclusion Criteria

- Cancer type: {', '.join(c['cancer_types'])}
- Diagnosis window: {cohort_start} to {cohort_end} ({c['diagnosis_window_years']} yrs)
- Age at diagnosis: ≥ {c['min_age']} and < {c['max_age']}
- Systemic treatment required: {c['require_systemic_treatment']}

## Data Source & Architecture

Synthetic FHIR R4 bundles staged through an Epic-modelled dual warehouse:

| Layer | Tables | Purpose |
|-------|--------|---------|
| Clarity (transactional) | clarity_patient, clarity_condition, clarity_observation, clarity_medication_request | Normalised source-of-truth |
| Caboodle (analytics) | caboodle_dim_cancer_patient, caboodle_fact_treatment | Denormalised, analytics-ready |

## De-identification

SHA-256 salted ID hashing · {cfg['deidentification']['age_band_years']}-year age bands ·
consistent per-patient date shift ±{cfg['deidentification']['date_shift_max_days']} d ·
state→region generalisation · identifiers removed pre-export.

## Files Delivered

- `redcap_extract_{r['id'].replace('-', '_')}.csv` — REDCap import-ready cohort
- `redcap_data_dictionary.csv` — 21-field REDCap data dictionary
- `cohort_definition.sql` — reproducible SQL definition
- `qa_report.json` — auditable data-quality report
- `cohort_summary.png` — cohort overview figure
- `handover_note.md` — this document

## Conditions of Use

Approved solely under {r['hrec_ref']}. Re-identification, onward sharing, and use
beyond the approved research question are prohibited. Destroy/archive per the
approved data management plan on study completion.
"""


def _make_summary_figure(df: pd.DataFrame, path: Path) -> None:
    if not _HAS_MPL:
        print("  ⚠ matplotlib not installed — skipping figure")
        return
    fig, axes = plt.subplots(2, 2, figsize=(12, 9))
    fig.suptitle("OncoExtract — Cohort Summary (synthetic data)",
                 fontsize=14, fontweight="bold")

    df.cancer_type.value_counts().plot.bar(
        ax=axes[0, 0], color=["#c44", "#48a"], rot=0)
    axes[0, 0].set_title("Patients by Cancer Type")
    axes[0, 0].set_ylabel("Patients")

    band_order = ["<30", "30-39", "40-49", "50-59", "60-69", "70-79", "80+"]
    df.age_band_dx.value_counts().reindex(band_order).fillna(0).plot.bar(
        ax=axes[0, 1], color="#6a8", rot=45)
    axes[0, 1].set_title("Age Band at Diagnosis")

    pd.crosstab(df.cancer_stage, df.cancer_type).plot.bar(
        ax=axes[1, 0], stacked=True, rot=45)
    axes[1, 0].set_title("Stage Distribution by Cancer Type")

    df.days_dx_to_first_tx.dropna().plot.hist(
        ax=axes[1, 1], bins=20, color="#a86", edgecolor="white")
    axes[1, 1].set_title("Days: Diagnosis → First Treatment")
    axes[1, 1].set_xlabel("Days")

    fig.tight_layout(rect=[0, 0, 1, 0.96])
    fig.savefig(path, dpi=120)
    plt.close(fig)


def deliver(df, cfg, today, cohort_start, cohort_end) -> None:
    print("\n[LAYER 4] Generating delivery outputs...")
    req_slug = cfg["request"]["id"].replace("-", "_")

    ep = EXTRACT_DIR / f"redcap_extract_{req_slug}.csv"
    df.to_csv(ep, index=False)
    print(f"  ✓ REDCap extract     → {ep}  ({len(df)} rows, {len(df.columns)} fields)")

    dd_df = pd.DataFrame(_DD_ROWS, columns=_DD_COLS)
    dp = EXTRACT_DIR / "redcap_data_dictionary.csv"
    dd_df.to_csv(dp, index=False)
    print(f"  ✓ Data dictionary    → {dp}  ({len(dd_df)} fields)")

    print(f"  ✓ Cohort SQL         → {EXTRACT_DIR / 'cohort_definition.sql'}")

    fig_path = EXTRACT_DIR / "cohort_summary.png"
    _make_summary_figure(df, fig_path)
    if _HAS_MPL:
        print(f"  ✓ Summary figure     → {fig_path}")

    hp = EXTRACT_DIR / "handover_note.md"
    hp.write_text(_make_handover_note(df, cfg, today, cohort_start, cohort_end))
    print(f"  ✓ Handover note      → {hp}")

    n_b = int((df.cancer_type == "breast").sum())
    n_l = int((df.cancer_type == "lung").sum())
    print(f"""
╔════════════════════════════════════════════════════════╗
║  EXTRACT COMPLETE  │  {cfg['request']['id']:<32}║
╠════════════════════════════════════════════════════════╣
║  Total patients   {len(df):>5}                              ║
║  Breast           {n_b:>5}                              ║
║  Lung             {n_l:>5}                              ║
╚════════════════════════════════════════════════════════╝""")


# ══════════════════════════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    ap = argparse.ArgumentParser(description="OncoExtract pipeline")
    ap.add_argument("--config", default=str(BASE_DIR / "config.yaml"))
    args = ap.parse_args()

    cfg = load_config(Path(args.config))
    today = datetime.date.today()
    cohort_start = today - datetime.timedelta(
        days=365 * cfg["cohort"]["diagnosis_window_years"])
    cohort_end = today

    print_intake_banner(cfg)
    bundles = generate_fhir_bundles(cfg, today, cohort_start, cohort_end)
    con = duckdb.connect(str(STAGING_DB))
    stage_fhir(bundles, con)
    cohort = extract_cohort(cfg, con, today, cohort_start, cohort_end)
    run_qa(cohort, cfg, today)          # halts on hard failure
    deid = deidentify(cohort, cfg)
    deliver(deid, cfg, today, cohort_start, cohort_end)
    con.close()
    print("\n✅  OncoExtract pipeline complete.\n")


if __name__ == "__main__":
    main()
