# OncoExtract — Power BI Dashboard Plan

Feeds from `clarity_caboodle.duckdb` (Caboodle tables) or the REDCap extract CSV.
Four pages, one per clinical lens: Cohort · Staging · Treatment · Outcomes.

---

## 1. Features ve Odak Noktaları

### Birincil odak (mutlaka görselleştirilecek)

| Field | Neden öncelikli |
|-------|----------------|
| `cancer_type` | Kohortu ikiye bölen temel dimension; tüm görseller buna göre filtrelenir |
| `cancer_stage` | Klinisyenin ilk baktığı şey; Stage IV oranı ayrıca KPI olarak vurgulanır |
| `days_dx_to_first_tx` | Bakım yolu kalitesinin tek sayısal göstergesi; raporun merkezinde |
| `age_band_dx` | Demografik dağılımın en önemli ekseni; yaş doğrudan yoksa bu kullanılır |
| `vital_status` | Mortality oranı; KPI kart olarak dashboard'un üstünde durur |
| `n_drugs` | Tedavi yoğunluğunun proxy'si; basit ama etkili |

### İkincil odak (varsa gösterilir, yoksa geçilir)

| Field | Neden ikincil |
|-------|--------------|
| `ecog_score` | ~%37 eksik veri var; gösterilirken "baseline ECOG, where recorded" notu eklenir |
| `tumour_marker_value` | Breast ve lung için farklı birimler (U/mL vs ng/mL) — `cancer_type` filtresi olmadan gösterilmez |
| `treatment_classes` | `drug_list` ile örtüşür; sınıf bazında bir özet grafikte kullanılır |
| `region` | Coğrafi dağılım; AU'ya özgü, düz bir bar yeterli |
| `sex` | Breast'te zaten baskın female; sadece lung sayfasında anlamlı |
| `ethnicity` | Küçük kategoriler; "Other/Unknown" domine edebilir, dikkatli kullan |

### Devre dışı bırakılanlar

| Field | Sebep |
|-------|-------|
| `research_id` | Sadece row ID; hiçbir agregasyonda kullanılmaz |
| `icd10_code` / `snomed_code` | Zaten `cancer_type` bunların özeti; tekrar kalabalık yapar |
| `diagnosis_date_shifted` / `first_treatment_date_shifted` | Shifted tarihler trend analizi için yanıltıcı; sadece `days_dx_to_first_tx` türevi kullanılır |
| `death_date_shifted` | Aynı gerekçe; `vital_status` yeterli |
| `tumour_marker_name` / `tumour_marker_unit` | Metadata alanları; grafikte değil tooltip'te gösterilir |

---

## 2. Agregasyon Tercihleri: Average mi, Sum mi?

| Field | Tercih | Gerekçe |
|-------|--------|---------|
| `days_dx_to_first_tx` | **Median** (DAX: `PERCENTILEINC`) | Sağa çarpık dağılım; median daha temsili. Power BI'da default AVG yerine özel measure yaz. |
| `n_drugs` | **AVG** | "Ortalama kaç ilaç aldı?" klinik sorusunu doğrudan yanıtlar |
| `tumour_marker_value` | **AVG** | Cancer type filtresi altında; birimi eşleştirilmiş olan grupta anlamlı |
| `ecog_score` | **AVG** (dağılım bar'ıyla birlikte) | Tek sayı yanıltıcı; 0-4 arası bar dağılımıyla desteklenir |
| `cancer_type` / `cancer_stage` / `vital_status` / `age_band_dx` | **COUNT / COUNT DISTINCT** | Bunlar ölçü değil, kategori; sayım yapılır |
| `n_drugs` toplamı | Sum **kullanılmaz** | Hasta başına ilaç sayısı toplanınca anlamsızlaşır |

> **DAX not:** `Median Days to Tx = CALCULATE(PERCENTILEINC('extract'[days_dx_to_first_tx], 0.5))`

---

## 3. Grafik Çeşitleri ve Eşleşen Feature'lar

### Sayfa 1 — Cohort Overview

| Grafik | Fields | Tip |
|--------|--------|-----|
| KPI kart — toplam hasta | COUNT(`research_id`) | Card |
| KPI kart — Stage IV oranı | `cancer_stage = "Stage IV"` / total | Card |
| KPI kart — mortalite | `vital_status = "Deceased"` / total | Card |
| KPI kart — median gün | `days_dx_to_first_tx` (median) | Card |
| Kohort dağılımı | `cancer_type` × COUNT | Clustered bar |
| Yaş bandı dağılımı | `age_band_dx` × COUNT, `cancer_type` renkle | Stacked bar |
| Cinsiyet split | `sex` × COUNT | Donut (sadece lung sayfasında anlamlı) |

### Sayfa 2 — Staging & Clinical Profile

| Grafik | Fields | Tip |
|--------|--------|-----|
| Stage dağılımı | `cancer_stage` × COUNT, `cancer_type` filtresi | Stacked column |
| ECOG dağılımı | `ecog_score` (0–4) × COUNT | 100% stacked bar |
| Tümör marker ortalaması | AVG(`tumour_marker_value`) × `cancer_type` | Grouped bar (ayrı sayfada veya filtreli) |
| Stage × ECOG matrix | Crosstab | Matrix visual |

### Sayfa 3 — Treatment Profile

| Grafik | Fields | Tip |
|--------|--------|-----|
| Tanıdan tedaviye süre dağılımı | `days_dx_to_first_tx` | Histogram (bin width: 10 gün) |
| Ortalama gün — cancer type bazlı | AVG/median `days_dx_to_first_tx` × `cancer_type` | Grouped bar |
| İlaç sınıfı karışımı | `treatment_classes` (ayrıştırılmış) × COUNT | Stacked bar |
| Ilaç sayısı dağılımı | `n_drugs` × COUNT | Column chart (1, 2, 3 ilaç) |

### Sayfa 4 — Outcomes

| Grafik | Fields | Tip |
|--------|--------|-----|
| Vital status | `vital_status` × `cancer_type` | Clustered bar |
| Stage IV mortalite ilişkisi | `cancer_stage` × `vital_status` | Stacked bar (% normalize) |
| Bölge bazlı vital status | `region` × `vital_status` | Matrix veya heatmap |
| ECOG × vital status | AVG `ecog_score` × `vital_status` | Grouped bar |

---

## Slicer'lar (Tüm Sayfalarda Ortak)

- `cancer_type` — her şeyin üstünde, çift buton
- `cancer_stage` — dropdown
- `age_band_dx` — dropdown
- `vital_status` — toggle

---

## Veri Bağlantısı

```
Power BI Desktop → Get Data → DuckDB ODBC
Tablo: caboodle_dim_cancer_patient (dim)
Tablo: caboodle_fact_treatment (fact, pat_id üzerinden join)
```

Alternatif: `data/extract/redcap_extract_DR_2025_0042.csv` doğrudan import.
CSV, DuckDB kadar güncel; tek tablo olduğu için ilişki yönetimi gerektirmez.
