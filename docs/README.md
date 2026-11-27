# Olist customer experience decision portfolio

Start with `deck/olist_executive_deck.pptx` for the decision story and `excel/olist_dashboard.xlsx` for live exploration. The rebuild writes the canonical computed tables to `outputs/olist.duckdb`. The original dataset comes from Olist’s public 2016–2018 archive.

- `data/` is the input directory for the nine downloaded CSVs.
- `sql/queries.sql` defines the star schema and descriptive metrics.
- `notebooks/` contains the reproducible analysis, verification and workflow entrypoints.
- `outputs/` contains published model outputs and graphics. The rebuild generates the local DuckDB database here.
- `excel/` contains the workbook, previews and optional VBA source.
- `deck/` contains the deck, speaker notes and reproducible slide builder.
- `docs/` records KPI definitions, limitations, verification and practical refresh.

Dataset and provenance are documented in the [Olist data card](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) and [Olist contributor’s sampling discussion](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce/discussion/66466).

## Reproduce the project

Use Python with the packages in `docs/requirements.txt`. From the project root:

```powershell
python -m pip install -r docs/requirements.txt
python notebooks/run_project.py --analysis-only --archive "C:\path\to\archive.zip"
```

The example uses the original dataset ZIP. If you already placed the nine CSVs in `data/`, omit `--archive`. Close the Excel workbook and PowerPoint deck before rebuilding. Full native publishing uses PowerShell 7 and desktop Excel and PowerPoint for Windows. Use `--analysis-only` to rebuild the database and model outputs without Office. Use `--release-only` to publish the current database without refitting models.

The notebook reads the existing model outputs and walks through their decisions. The labeling sample and its manually assigned labels are saved under `notebooks/`, so the rerun uses unchanged labels. The `outputs/slide_metric_trace.json` file records each slide source query and the exact inputs. Post-model SQL in `sql/model_metric_checks.sql` independently verifies output metrics.

Use the Excel selectors for a live walkthrough. Enabling VBA is optional. The dashboard uses a recorded-lateness-or-text evidence definition for low-rated orders, as do the executive bars. The deck separately reports a text-only sensitivity and a low-rated written-comment slice, each with its own denominator.
