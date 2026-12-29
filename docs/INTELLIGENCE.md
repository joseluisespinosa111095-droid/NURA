# My business · owner pilot

The assistant tab has a separate read-only section called **Mi negocio** or **My business**. The CRM calculates all metrics locally. Only an explicit next-step request can ask Gemini to prioritize actions. Suggestions never execute business actions. The chat can show a temporary directory count to the same authorized owners.

## Activation

The feature is off by default. The server reads `NURA_INTELLIGENCE_TENANTS`, a comma-separated list of numeric tenant IDs. Missing or empty values grant no access. There is no wildcard. Set this only for approved pilot organizations. Removing a tenant from the list and restarting the service disables new queries for it. Refresh the session to update the navigation. No migration or API key is required.

The current session must identify an active commercial account with the OWNER_ADMIN role and both CORE and COMMERCE enabled. Multiple owner accounts within an enabled company qualify. Enabling this feature does not change the existing permissions for the commerce summary, daily queue or sales details.

## Query contract

`POST /api/intelligence/ask` uses the CRM session cookie and the existing CSRF header. The request accepts a catalog intent and an optional locale (`es` or `en`, default `es`). The server resolves the company and clock. Example request body

```json
{"intent":"receipts_mtd","locale":"es"}
```

| Intent | Scope and units | Detail |
| --- | --- | --- |
| sales_mtd | Sales since local month start, including direct sales. Round the average to the nearest cent, half up. For zero sales the average is null. | Monthly sales |
| receipts_mtd | Commercial receipts since local month start, including deposits. The subset paid toward earlier sales is included in the total. | Monthly receipts |
| accepted_unconverted | Current accepted quotes with eligible contacts and no linked sale, regardless of creation month. Return at most five folios while counting all eligible rows. | My Day filtered to accepted quotes |
| total_customers | All records shown by the unfiltered customer directory. Include unconverted contacts once and count converted contacts only through their customer record. | Customer directory |
| recent_customers | Count registrations from midnight six local dates ago through now, including today. Also count how many of those customers are active. | Customer directory |

Exact shortcut text in the assistant tab opens the corresponding local answer for eligible owners. The recent customer summary returns counts only. It does not list individual people or send the question to the general chat.

All amounts are integer MXN cents. Monthly ranges include the cutoff instant. Quote values are potential business. The outstanding balance requires allocation by sale and cannot be inferred by subtracting monthly receipts from monthly sales. Opening a detail fetches fresh records, which may have changed since the answer.

Exact results stay outside the conversation tables, persistent client storage and the external provider. An audit entry records the actor, tenant, catalog intent and outcome. A read failure returns 503. The UI clears results on navigation, sign-out and backgrounding. A new session, question or language invalidates earlier responses.

## Commercial review

- `overview`, `compare_sales` and `compare_receipts` compare month to date with the same local day and time of the prior month, capped at month end. Percent changes use basis points, with null for missing baselines. `today_sales`, `today_receipts`, `previous_sales` and `previous_receipts` cover today to date or the full previous calendar month. Short chat follow-ups can use a sales or receipts topic held in memory for five minutes in the same conversation.
- `balances` uses actual payments through the cutoff and the installment schedule. The remaining balance of this month's sales is a subset of all outstanding balances.
- `conversion` counts quotes created this month, their current accepted status and those linked to a sale through the cutoff. Conversion divides the linked count by all quotes created in the period.
- `products` ranks up to five descriptions by line revenue, excluding sales with unverifiable breakdowns. `team` shows up to ten groups by recorded sales amount using the operator who logged the activity. Missing or ambiguous attribution stays unassigned.
- `next_steps` chooses among actions supported by the same figures. For multiple candidates, a configured Gemini client receives only direction labels and allowed action keys. No questions, history, names, identifiers, figures or item text are passed to this selector. The server accepts one exact candidate key and supplies all wording and evidence locally. Missing configuration, invalid replies, timeouts or an exhausted allowance retain a local suggestion.
- Each provider attempt, including failures, consumes one of 20 daily slots shared by all eligible owners in the company. Reservations use a conditional atomic upsert in rate_limits keyed by company and local date. The slot is committed before the call, and permission is checked again before returning the answer. Advice outcomes are audited without payloads. General chat has a separate path and does not use this allowance.

## Daily executive briefing (INT-15)

On Home, the owner pilot requests `daily_brief` through the same authenticated, CSRF-protected endpoint in place of the ordinary short queue read. “¿Qué tengo pendiente hoy?” and “What are my priorities today?” also return the briefing as a transient chat reply. The standard queue remains available for everyone with its existing permissions.

For pilot owners the first card below the sale and quote shortcuts is always today's agenda. My Day shows up to three actions or a short empty state. One sales overview switches between today and month to date. Current balances and open quotes stay independent of that switch. Overdue money is a subset of the outstanding balance, and a prior-month comparison requires a positive baseline. The expandable breakdown keeps accepted quotes lacking a sale separate from quotes accepted this month. The ordinary commercial view remains available on brief failure and for other users.

The CRM calculates sales and commercial receipts today and month to date, compares sales with the matching local cutoff last month, and shows total outstanding and its overdue subset. Accepted quotes without linked sales are shown as potential revenue. Appointments and follow-ups count queue items, which can group several interactions.

Up to three priorities follow the existing My Day order. The first item in each category determines its action and reason. Accepted and open quotes share one priority slot. A reason count covers only tasks matching that reason. A button opens the corresponding live filter. Collection tasks can include enabled lending accounts, while the MXN totals cover commercial sales only.

No daily job, new configuration or model call is needed. Opening or refreshing Home, returning from the background and crossing local midnight while visible request fresh data. Navigation, sign-out and backgrounding remove the private panel. A failed calculation offers a retry instead of showing zeros.

## Personalized follow-up (INT-16)

Use “¿A quién doy seguimiento hoy?” or “Who should I follow up with today?” in the owner pilot. The `contact_plan` intent returns up to five active contacts in My Day priority order, one per customer or unconverted lead. It considers CRM and commerce tasks, including scheduled calls, appointments, open and accepted quotes, due commercial installments and reactivation opportunities. A recent active customer with no linked lead, interaction, quote or sale may appear last during the existing seven-day registration window.

Only this intent accepts an optional `contact` object containing `kind` (customer or lead) and a positive integer `id`. “Cómo abordarlo” on the profile requests that contact alone, even outside the shortlist. Conversion links identify customers. Shared numbers or matching names never merge people. A missing, inactive, foreign or ineligible record yields no suggestion.

Evidence is internal. An optional editable draft uses local templates, a first name when available and, for an expiring quote, its validity date. It excludes free-form notes, phone numbers, amounts and reference codes. An expired offer or unconfirmed past appointment requires internal review before outreach. The draft control only copies text on request. These reads do not call Gemini, use the advice quota, send messages, mutate commercial records or save chat turns.

## General chat

The server recognizes common Spanish and English requests for help, total customers and recent registrations before reading conversation history or calling Gemini. The count uses the same server-side authorization and audit path as the panel. Unsupported filters on recognized count questions receive a clarification. Temporary replies are marked transient, use no-store and are never saved as chat turns. They disappear on the next question, navigation, backgrounding or session change.

The general assistant receives a maximum of ten prior messages. It tries gemini-3.5-flash-lite first and gemini-3.8-flash with low thinking as an alternate. Explicit GEMINI_MODEL and GEMINI_FALLBACK_MODELS settings still take precedence. At most two distinct models share a 12-second budget, reserving time after the first attempt for a missing model, timeout, 503 or 504. Authentication errors, rate limits and empty responses do not trigger a second request. The browser abandons a pending request after 18 seconds. It renders the POST reply directly. It does not auto-resend a message after a lost connection because the server may already have saved the turn.

## Verification

Run `python -m pytest -q tests/test_business_insights.py tests/test_business_insights_ui.py tests/test_assistant_response.py tests/test_assistant_directory.py tests/test_commercial_review.py tests/test_daily_brief.py tests/test_contact_guidance.py` in the project's test environment. These tests use migrated SQLite fixtures and headless Chrome with synthetic HTTP responses. The PostgreSQL check is part of `tests/test_commerce_concurrency.py` and runs only on the disposable local CI database described in the [operations guide](OPERATIONS.md).
