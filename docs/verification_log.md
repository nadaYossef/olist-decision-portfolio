# Verification log

The analyses, workbook and slide figures use the shared DuckDB snapshot.

## SQL and independent CSV reconciliation

- The DuckDB build asserts all six order join stages preserve 99,441 rows and distinct order IDs. It checks all six model keys and reconciles item-grain row counts and exact decimal merchandise value across the raw items, enriched item view, and order rollup. Both facts preserve their intended grain.
- The independent standard-library re-read in notebooks/verify_data.py stages the same nine original inputs without relying on the SQL joins. It matched **147,019** descriptive values across executive/month, state/lane and individual stage percentile tables, on-time and late rating cohorts, review coverage, category ranking, and product/seller concentration. The Python percentile calculation explicitly interpolates sorted raw durations.
- Executive denominator and exact value matched: 99,092 placed orders, R$ 13,541,712.78 item value, 96,203 valid actual elapsed durations, 6,531 late among 96,203 eligible orders, and 14,364 low ratings among 98,330 rated orders.
- The observed item/payment fanout example is 03ecec245220b63fd7f68c1737ba99ba. A direct join expands 2 item rows and 2 payment rows into 4 records. The two separate rollups preserve one fact row.
- The independently recalculated text-only coverage exposed 10 whitespace-only reviews that SQL's default trim counted as text. RE2 whitespace plus separator classes now match Python's strip on this archive. Corrected readback found 56,133 orders with a score and no text on any review.
- I rendered and visually inspected outputs/model_diagram.png. The order and item grains, relationships, keys, and label contrast are readable.

## Model verification

- Order-level review link: 99,441 rows and distinct orders; 0 conflicting scores or text flags.
- Portuguese NLP: 100 unique held-out rows, 01 Jun–01 Sep 2018; precision and recall reconcile.
- Attribution independently recounted on reporting low-star orders by label in SQL.
- Cluster population and low-rating denominator reproduced by DuckDB, using order assignments and canonical ratings.
- Rolling forecast MAEs reconciled by independent SQL over absolute daily forecast errors.
- Top-50 checkout yield and alerts replicated in SQL by rank and observed outcome. Seller history is strictly past-only.
- The nine SQL model metric and diagnostic statements executed independently. Five published summary tables reconcile on all shared fields.

## Excel verification

- LibreOffice was absent at the start. Installed it via silent winget and used its console executable in headless mode with an isolated profile to convert a copy through the Calc MS Excel 2007 XML filter. Repeated the run after clearing the copy's 352 formula caches so the comparison required real recalculation. Opened the converted OOXML with a streaming parser and verified 54 default values against DuckDB and zero errors across 4,258,874 saved cells. Kept the native Excel workbook for delivery.
- Built Excel from canonical outputs/olist.duckdb. An order/ML join assertion reconciled all 99,441 rows to 99,441 unique order IDs and verified the canonical scores. Data_Orders includes the full archive. Chart and KPI groups use the 99,092 base-window purchases.
- Recalculated with native Excel and tested 54 values each for All/All/All, August 2018/São Paulo/health_beauty, and 2017/Rio de Janeiro/All. Verified 162 live values in all, restored defaults and saved with zero Excel worksheet errors. Four executive and two customer charts remained native.
- Independently rebuilt 368 default display and chart-source values from DuckDB using direct date predicates, separate order counts, stage percentile queries, state/lane group rankings, theme and evidence counts, and an independent product category query. Compared all against the saved Excel caches and confirmed zero errors across all cells.
- Exported each of the three dashboards with its Excel landscape print area, rendered the one-page PDFs to PNG and visually checked all three. Headings, cards, chart labels, table columns and notes are legible at the supplied resolution.
- VBA is supplied as source for manual import into a separate .xlsm. The .xlsx uses dropdowns and calculations without macros. The Excel “Merchandise value” card measures BRL listed item prices in this sample, a documented proxy for the commercial value of placed orders.

## Executive PowerPoint and cross-deliverable verification

- The final deck has 24 slides with speaker notes on all slides, nine generated analysis charts and three screenshots exported from Excel.
- Re-executed all 24 traced SQL queries and compared 1,085 returned values with the data used by the presentation. Checked each chart image against its exact embedded bytes. Read back the principal executive numbers from the rendered PDF.
- Reconciled 32 shared executive, lane, review and attribution values with workbook QA values. The main attribution uses observed lateness or text cues in both reports. The deck shows the separately labeled text-only sensitivity and low-rated written-review slice.
- Rendered every slide through desktop PowerPoint and rasterized every page. Visually checked the slide contact sheets, corrected the cluster cohort, percentage axes, chart legend and screenshot margins, then checked the affected pages again.
- Native Excel and LibreOffice checked formulas and filters. The workbook stays in .xlsx format. The supplied VBA is a standalone module for manual import. Macro execution after import was outside the workbook checks.

## Build fixes

- The first isolated rerun exposed an absent .study folder in the verifier. The verifier now creates its report folder before writing.
- A deck build hit a Windows console encoding error after saving the presentation. The final builder emits an ASCII status line and the full runner uses UTF-8.

## Clean rebuild

- Ran notebooks/run_project.py from an isolated folder initially containing only project source code, the hand-labeled annotations and an empty data directory. The workflow extracted the original archive, rebuilt the database, refit and validated all models, regenerated the workbook and deck, and passed the final numeric checks.
