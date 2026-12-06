# Drafting Evaluation Report

- **Generated at (UTC):** 2026-12-06 05:50:59 UTC
- **Mode:** `llm`
- **Model:** `gemini-3.5-flash-lite`
- **Samples evaluated:** 30
- **Repeated runs:** 3
- **Fallback calls:** 0 / 90

## 1. Tag & `needs_review` Accuracy (Run 1)

### Tag Matching

| Metric | Value |
|---|---:|
| Exact tag-set match | 24/30 (80.0%) |
| Mean Jaccard similarity | 0.917 |
| Micro Precision / Recall / F1 | 0.891 / 0.976 / 0.932 |
| Macro Precision / Recall / F1 (active tags) | 0.913 / 0.976 / 0.942 |

### Per-Tag Breakdown (Run 1)

| Tag | Support | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `woodworking` | 5 | 5 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `electronics` | 6 | 5 | 2 | 1 | 0.714 | 0.833 | 0.769 |
| `3d_printing` | 6 | 6 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `laser_cutting` | 0 | 0 | 0 | 0 | 0.000 | 0.000 | 0.000 |
| `textiles` | 5 | 5 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `metalwork` | 6 | 6 | 1 | 0 | 0.857 | 1.000 | 0.923 |
| `software` | 5 | 5 | 0 | 0 | 1.000 | 1.000 | 1.000 |
| `repair` | 9 | 9 | 2 | 0 | 0.818 | 1.000 | 0.900 |

### `needs_review` ("Needs a Person") Classification (Run 1)

| Metric | Value |
|---|---:|
| Accuracy | 30/30 (100.0%) |
| Precision | 1.000 |
| Recall | 1.000 |
| F1 | 1.000 |
| Confusion Matrix (TP / FP / TN / FN) | 4 / 0 / 26 / 0 |

## 2. Cases That Went Wrong (Run 1)

| Sample | Expected Tags | Predicted Tags | Exp Review | Pred Review | Text Snippet |
|---|---|---|---:|---:|---|
| `S06` | `['software']` | `['electronics', 'software']` | `False` | `False` | I write Python scripts at work. / A sensor dashboard for my building's water tank. |
| `S10` | `['3d_printing']` | `['3d_printing', 'repair']` | `False` | `False` | I design parts in CAD and print them at a friend's place. / Replacement parts for my bi... |
| `S12` | `['electronics', 'metalwork']` | `['electronics', 'metalwork', 'repair']` | `False` | `False` | I repair old radios as a hobby. I worked in a fabrication shop years ago. / A weather s... |
| `S14` | `['software', 'textiles']` | `['electronics', 'software', 'textiles']` | `False` | `False` | I'm a programmer and want to pair my code with hardware. I do embroidery and want to le... |
| `S15` | `['3d_printing', 'textiles']` | `['3d_printing', 'metalwork', 'textiles']` | `False` | `False` | I own a small printer but want to use bigger ones. I do embroidery and want to learn pa... |
| `S30` | `['electronics', 'repair']` | `['repair']` | `True` | `True` | Me encanta reparar radios viejas. / Arreglar la radio de mi abuelo. |

## 3. Cross-Run Consistency

| Metric | Value |
|---|---:|
| Identical tag set across all 3 runs | 27/30 (90.0%) |
| Identical `needs_review` across all 3 runs | 30/30 (100.0%) |
| Exact tag-match range (min–max) | 76.7% – 80.0% |
| Micro-F1 range (min–max) | 0.911 – 0.932 |
| `needs_review` accuracy range (min–max) | 100.0% – 100.0% |

| Sample | Tags Across Runs | `needs_review` Across Runs |
|---|---|---|
| `S10` | `[['3d_printing', 'repair'], ['3d_printing', 'software'], ['3d_printing', 'repair']]` | `[False, False, False]` |
| `S15` | `[['3d_printing', 'metalwork', 'textiles'], ['3d_printing', 'metalwork', 'repair', 'textiles'], ['3d_printing', 'metalwork', 'repair', 'textiles']]` | `[False, False, False]` |
| `S16` | `[['3d_printing', 'electronics'], ['3d_printing', 'electronics', 'woodworking'], ['3d_printing', 'electronics']]` | `[False, False, False]` |

## 4. Draft Latency

| Metric | Value |
|---|---:|
| Total drafts timed | 90 |
| Mean per draft | 3136.7 ms (3.137 s) |
| Median (p50) | 1026.8 ms (1.027 s) |
| p95 | 6635.5 ms (6.636 s) |
| Min / Max | 754.8 ms / 53430.5 ms |
| Total evaluation wall time | 282.31 s |
