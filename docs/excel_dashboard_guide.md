# Olist Excel dashboard guide

Open `excel/olist_dashboard.xlsx` and start on **Dashboard_Executive**. Set **Purchase period**, **Customer state** and **Order category** using the rose dropdowns on row 5. The delivery and customer tabs carry these selections. `All` in Purchase period covers the reporting window from January 2017 to August 2018. The list also supports whole years and individual months. Period always refers to when the order was placed.

## Trace the calculations

| Metric | Excel mechanism | Cohort and denominator |
|---|---|---|
| Order count | `COUNTIFS` on the order table rows | Orders in the date window and matching state/category |
| Merchandise value | `SUMIFS` on the matching Calc_Scope key | Placed order item prices in BRL, excluding freight |
| Average delivery days | `AVERAGEIFS` on nonblank, valid actual days | Delivered orders with valid nonnegative purchase-to-delivery time |
| Late rate | `SUMIFS` late orders ÷ `SUMIFS` eligible orders | Delivered orders with usable actual and promised dates. Delivery after promised calendar date counts late |
| 1–2 star rate | `SUMIFS` low ratings ÷ `SUMIFS` rated orders | Canonical valid rating, at most one per order |
| Stage P50/P90 | `INDEX/MATCH` against exact SQL percentiles | Each stage uses its own valid elapsed time and has its own n |
| State and lane table | `INDEX/MATCH` against the scope key plus rank | Single-seller lanes alone can be assigned sender and destination states. Days late sums positive promise misses |
| Theme shares | Theme orders ÷ written-review orders | One canonical comment pair per order, multiple themes allowed |
| Attribution shares | Orders in signal group ÷ 1–2-star orders | Delivery, product, both and unknown evidence groups |
| Category rates | `INDEX/MATCH` reads SQL cohorts | Rated single-item, on-time first, then the comparable delivered cohort including late. Counts under 100 are exploratory |

The selected dates come from the named `SelectedStart` and `SelectedEnd` formulas. They use an exact `MATCH` into the period list. The end date is exclusive, so a purchase on the first day of the next month belongs to the next period. `ScopeKey` combines period, state and category. A cell like Executive R10 divides the matching `late_orders` by `late_n`. `IFERROR` displays an empty rate if the denominator has no eligible records. The denominator remains visible. The low-rated text flags are screening criteria for review. The sample and tags support triage while an audit establishes causes.

## Refresh and export

Rebuild the canonical DuckDB using the project pipeline, then rerun `python excel/build_dashboard.py` from the project directory with the project's Python dependencies available. Close the workbook first. The rebuild replaces the snapshot and resets dropdowns to All. Once the workbook opens, change filters and save your view as needed.

The workbook uses native Excel charts and data-validation dropdowns. It contains no pivot tables or slicers. To use the optional VBA module, save a copy as **Excel Macro-Enabled Workbook (.xlsm)**, open **Alt+F11**, choose **File > Import File**, and import `excel/refresh_macros.bas`. VBA is **not embedded** in the .xlsx. Run **RefreshAll** or assign **ExportDashboardsPDF** to a shape. These macros log to a worksheet named Log. RefreshAll recalculates the snapshot and refreshes any existing connections. The Python pipeline refreshes the DuckDB snapshot. ExportDashboardsPDF writes one timestamped PDF per dashboard alongside your macro-enabled workbook.

## Break and fix

- **Blank or broken lookup.** Restore the original helper sheet names and named ranges. Compare Executive filters with Lists and inspect ScopeKey. A valid but empty filter combination shows zero orders and blank rates. Recover missing worksheet objects by rebuilding.
- **Stale numbers.** Formula recalculation updates filters for the in-file snapshot. Check the DuckDB file and pipeline output timestamp to establish whether underlying data changed, then rebuild.
- **Slow recalc.** Leave the three dropdowns on the Executive page and avoid adding whole-column formulas to the 99k-row order sheet. The percentile, ranking and theme calculations are already held in pre-aggregated ranges. Rebuild ranges when extra source cohorts are added.
- **Updated schema or category mapping.** The script expects reporting_orders and ml_review_orders, with identical canonical reviews and at most one ML row per order. A change to column names or duplicate order IDs will fail the build. Reconcile the tables before distributing a new workbook.
- **Chart or export layout breaks.** Restore the Excel print areas, check that the landscape print scale is set to one page, then export using the dashboard sheet’s current filters. Open the PDFs before sharing.
