# Model verification

- Order-level review link: 99,441 rows and distinct orders; 0 conflicting scores or text flags.
- Portuguese NLP: 100 unique held-out rows, 01 Jun–01 Sep 2018; precision and recall reconcile.
- Attribution independently recounted on reporting low-star orders by label in SQL.
- Cluster population and low-rating denominator reproduced by DuckDB, using order assignments and canonical ratings.
- Rolling forecast MAEs reconciled by independent SQL over absolute daily forecast errors.
- Top-50 checkout yield and alerts replicated in SQL by rank and observed outcome. Seller history is strictly past-only.
- The nine SQL model metric and diagnostic statements executed independently. Five published summary tables reconcile on all shared fields.
