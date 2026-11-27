# Olist Decision Portfolio

Which delivery lanes should operations investigate first, and where do low ratings suggest a product or delivery problem? This portfolio uses public Brazilian e-commerce data to turn those questions into a shortlist and recommendations.

## Explore the results

- [Executive deck (PDF)](deck/olist_executive_deck.pdf) · [Editable PowerPoint](deck/olist_executive_deck.pptx)
- [Excel dashboard](excel/olist_dashboard.xlsx) · [Dashboard preview](excel/preview_executive.png)
- [Analysis notebook](notebooks/analysis.ipynb) · [Data model](outputs/model_diagram.png)

## How the analysis works

Python and DuckDB SQL build an order-level reporting model from nine source tables. The analysis compares delivery lanes, review themes and product categories. Reviews and recorded delivery delays provide signals for investigation. The [KPI definitions](docs/kpi_definitions.md) document which orders enter each denominator, and the [verification log](docs/verification_log.md) explains the checks behind the published figures.

To reproduce the analysis, download the public Olist dataset and follow the [rebuild instructions](docs/README.md).
