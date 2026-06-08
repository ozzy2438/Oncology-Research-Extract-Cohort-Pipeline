"""
OncoExtract — pytest test suite

Covers:
  - De-identification: identifiers removed, research_id unique and deterministic
  - Age banding: valid bands, raw age absent from output
  - Date shifting: per-patient consistency preserves interval arithmetic
  - QA rules: clean data passes; duplicate IDs and negative intervals halt pipeline
"""

import datetime
import pandas as pd
import pytest

import oncoextract_pipeline as oep


# ── Helpers ───────────────────────────────────────────────────────────────────

def _row(**overrides):
    base = {
        "pat_id": "PT00001",
        "sex": "female",
        "age_at_diagnosis": 55,
        "age_at_extract": 57,
        "state": "VIC",
        "ethnicity": "Asian",
        "vital_status": "Alive",
        "death_date": None,
        "cancer_type": "breast",
        "icd10_code": "C50.9",
        "snomed_code": "254837009",
        "cancer_stage": "Stage IIA",
        "diagnosis_date": "2024-01-10",
        "ecog_score": 1,
        "tumour_marker_name": "CA 15-3",
        "tumour_marker_value": 32.4,
        "tumour_marker_unit": "U/mL",
        "n_drugs": 2,
        "drug_list": "paclitaxel | trastuzumab",
        "treatment_classes": "Chemotherapy | Targeted Therapy",
        "first_treatment_date": "2024-02-14",
        "days_dx_to_first_tx": 35,
    }
    base.update(overrides)
    return base


@pytest.fixture(scope="module")
def cfg():
    return oep.load_config(oep.BASE_DIR / "config.yaml")


@pytest.fixture()
def clean_df():
    return pd.DataFrame([
        _row(pat_id="PT00001"),
        _row(pat_id="PT00002", cancer_type="lung", icd10_code="C34.9",
             sex="male", diagnosis_date="2024-03-01",
             first_treatment_date="2024-04-15", days_dx_to_first_tx=45),
        _row(pat_id="PT00003", age_at_diagnosis=42,
             diagnosis_date="2023-08-20", days_dx_to_first_tx=28),
    ])


# ── De-identification ─────────────────────────────────────────────────────────

def test_raw_identifiers_removed(clean_df, cfg):
    result = oep.deidentify(clean_df, cfg)
    for col in ("pat_id", "birth_date", "age_at_diagnosis", "age_at_extract",
                "state", "diagnosis_date", "first_treatment_date", "death_date"):
        assert col not in result.columns, f"Column '{col}' must be absent after de-identification"


def test_research_id_present_and_unique(clean_df, cfg):
    result = oep.deidentify(clean_df, cfg)
    assert "research_id" in result.columns
    assert result["research_id"].nunique() == len(result), \
        "research_id must be unique for every patient"


def test_research_id_deterministic(clean_df, cfg):
    r1 = oep.deidentify(clean_df.copy(), cfg)
    r2 = oep.deidentify(clean_df.copy(), cfg)
    assert list(r1["research_id"]) == list(r2["research_id"]), \
        "Same salt + same input must produce identical research_ids"


def test_age_band_replaces_raw_age(clean_df, cfg):
    result = oep.deidentify(clean_df, cfg)
    assert "age_band_dx" in result.columns
    assert "age_at_diagnosis" not in result.columns
    valid_bands = {"<30", "30-39", "40-49", "50-59", "60-69", "70-79", "80+", "Unknown"}
    for band in result["age_band_dx"]:
        assert band in valid_bands, f"Unexpected age band: '{band}'"


def test_date_shift_preserves_treatment_interval(clean_df, cfg):
    """Per-patient shifts are consistent, so days_dx_to_first_tx is invariant."""
    result = oep.deidentify(clean_df, cfg)
    assert list(clean_df["days_dx_to_first_tx"]) == list(result["days_dx_to_first_tx"]), \
        "days_dx_to_first_tx must be unchanged after date shifting"


def test_region_replaces_state(clean_df, cfg):
    result = oep.deidentify(clean_df, cfg)
    assert "region" in result.columns
    assert "state" not in result.columns


# ── QA rules ─────────────────────────────────────────────────────────────────

def test_qa_passes_clean_cohort(clean_df, cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(oep, "EXTRACT_DIR", tmp_path)
    report = oep.run_qa(clean_df, cfg, datetime.date.today())
    assert report["overall_status"] == "PASS"
    assert report["hard_failures"] == 0


def test_qa_halts_on_duplicate_patient_ids(clean_df, cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(oep, "EXTRACT_DIR", tmp_path)
    dup_df = pd.concat([clean_df, clean_df], ignore_index=True)
    with pytest.raises(SystemExit):
        oep.run_qa(dup_df, cfg, datetime.date.today())


def test_qa_halts_on_negative_treatment_interval(clean_df, cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(oep, "EXTRACT_DIR", tmp_path)
    bad_df = clean_df.copy()
    bad_df.loc[0, "days_dx_to_first_tx"] = -3
    with pytest.raises(SystemExit):
        oep.run_qa(bad_df, cfg, datetime.date.today())


def test_qa_halts_on_underage_patient(clean_df, cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(oep, "EXTRACT_DIR", tmp_path)
    bad_df = clean_df.copy()
    bad_df.loc[1, "age_at_diagnosis"] = 16
    with pytest.raises(SystemExit):
        oep.run_qa(bad_df, cfg, datetime.date.today())
