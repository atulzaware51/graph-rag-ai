# GraphSheet AI — Local End-to-End QA

## Scope and setup

- Tested the eight datasets available on the local instance.
- Used one selected sheet per request in the dedicated conversation `Final per-sheet end-to-end QA` (`33d1d17e99e94ed09315ba7a811d256a`).
- Exercised Ask, Analyze SQL, and Generate SQL. Also clicked all three actions in the browser UI with `Air Conditioners.csv` selected.
- Aggregate-only prompts were used for sheet analysis; no row-level values or generated query results are reproduced in this report.
- Local services: frontend on port 5173 and API on port 8001.

## Results

| Dataset | Ask | Analyze SQL | Generate SQL |
|---|---|---|---|
| `Sales_Report.xlsx` | Pass — deterministic, structured | Pass — 1 query, 1 result row | HTTP 502 |
| `Market_Report.xlsx` | Pass — deterministic, structured | Pass — 1 query, 4 result rows | HTTP 502 |
| `smart_class_energy_data.xlsx` | Pass — deterministic, structured | Pass — 1 query, 3 result rows | Pass — SQL returned, not executed |
| `school_students_roster.xlsx` | Pass — LLM text response; no structured result | Pass — 1 query, 4 result rows | Pass — SQL returned, not executed |
| `school_academic_performance.xlsx` | Pass — deterministic, structured | Pass — 1 query, 1 result row | HTTP 502 |
| `insurance.csv` | Pass — deterministic, structured | HTTP 502 | HTTP 502 |
| `sample-employees.csv` | Pass — deterministic, structured | Pass — 1 query, 7 result rows | Pass — SQL returned, not executed |
| `Air Conditioners.csv` | Pass — SQL-assisted, structured | Pass — 1 query, 1 result row | Pass — SQL returned, not executed |

### Totals

- **Ask:** 8/8 requests succeeded; 7 returned structured results and 1 returned readable plain text.
- **Analyze SQL:** 7/8 requests succeeded. Each successful query executed against only its selected sheet.
- **Generate SQL:** 4/8 requests succeeded. Successful outputs were marked `not_executed`, as intended; generated code is not executed by this feature.
- **Browser UI smoke test:** Ask returned a readable answer; Analyze SQL displayed a successful result table; Generate SQL displayed code and explicitly stated that it was not executed.

## Failures and service health

Five requests returned **HTTP 502 Bad Gateway**: Generate SQL for `Sales_Report.xlsx`, `Market_Report.xlsx`, and `school_academic_performance.xlsx`; both SQL actions for `insurance.csv`. These are recorded as failures. The client response did not establish the underlying cause, and these requests were not retried.

The API liveness check returned **200** and reported SQLite available. `/ready/neo4j` returned **503 `NEO4J_UNAVAILABLE`**; graph-backed readiness is degraded on this local instance.

## Notes and next actions

- The roster Ask used the LLM path and returned no structured table. Treat this as a weaker result than the deterministic aggregate answers; use synthetic or anonymized school data for demos.
- The QA conversation and its test answers remain saved in the app. Review or delete that conversation when it is no longer needed.
- Earlier focused validation for the UI/answer changes reported 37 backend tests passing, with frontend lint and production build passing. This report adds no executable code, so those checks were not rerun.
- Re-run the five 502 cases after confirming the configured LLM provider is available and within quota. Keep failures visible rather than presenting them as successful SQL generation.

## Safe résumé demo

The app currently has **no built-in authentication, authorization, or multi-user isolation**. Do not expose the development servers or a public unauthenticated instance.

For a quick, temporary walkthrough, run the containerized app on a private machine with demo-only data and put the single app endpoint behind an access-controlled tunnel (for example, Cloudflare Access restricted to named viewers). Do not publish ports 5173 or 8001 directly.

For a persistent public résumé link, use the repository's ECS Fargate setup with its Cognito-protected Application Load Balancer and HTTPS. Store provider keys in AWS Secrets Manager, retain persistent storage and backups, and monitor/stop the AWS resources when the demo is not needed. See [README.md](README.md#security-notes) and [aws/README.md](aws/README.md).
