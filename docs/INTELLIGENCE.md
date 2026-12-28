# My business · owner pilot

The assistant tab has a separate read-only section called **Mi negocio** or **My business**. The regular chat keeps its existing access policy and never receives the results of these queries. The new section uses three predefined questions, without a generative model or automatic business actions.

## Activation

The feature is off by default. The server reads `NURA_INTELLIGENCE_TENANTS`, a comma-separated list of numeric tenant IDs. Missing or empty values grant no access. There is no wildcard. Set this only for approved pilot organizations. Removing a tenant from the list and restarting the service disables new queries for it. Refresh the session to update the navigation. No migration or API key is required.

The current session must identify an active commercial account with the OWNER_ADMIN role and both CORE and COMMERCE enabled. Multiple owner accounts within an enabled company qualify. Enabling this feature does not change the existing permissions for the commerce summary, daily queue or sales details.

## Query contract

`POST /api/intelligence/ask` uses the CRM session cookie and the existing CSRF header. The request accepts only a catalog intent and an optional locale (`es` or `en`, default `es`). The server resolves the company and clock. Example request body

```json
{"intent":"receipts_mtd","locale":"es"}
```

| Intent | Scope and units | Detail |
| --- | --- | --- |
| sales_mtd | Sales since local month start, including direct sales. Round the average to the nearest cent, half up. For zero sales the average is null. | Monthly sales |
| receipts_mtd | Commercial receipts since local month start, including deposits. The subset paid toward earlier sales is included in the total. | Monthly receipts |
| accepted_unconverted | Current accepted quotes with eligible contacts and no linked sale, regardless of creation month. Return at most five folios while counting all eligible rows. | My Day filtered to accepted quotes |

All amounts are integer MXN cents. Monthly ranges include the cutoff instant. Quote values are potential business. The outstanding balance requires allocation by sale and cannot be inferred by subtracting monthly receipts from monthly sales. Opening a detail fetches fresh records, which may have changed since the answer.

Results stay outside the conversation tables, client storage and the external provider. An audit entry records the actor, tenant, catalog intent and outcome. A read failure returns 503. The UI clears results on navigation, sign-out and backgrounding. A new session, question or language invalidates earlier responses.

## Verification

Run `python -m pytest -q tests/test_business_insights.py tests/test_business_insights_ui.py` in the project's test environment. These tests use migrated SQLite fixtures and headless Chrome with synthetic HTTP responses. The PostgreSQL check is part of `tests/test_commerce_concurrency.py` and runs only on the disposable local CI database described in the [operations guide](OPERATIONS.md).
