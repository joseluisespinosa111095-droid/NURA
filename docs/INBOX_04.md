# WhatsApp text review in Inbox

This receiver is off by default. [INBOX-05](INBOX_05.md) documents separate reply controls for the restricted pilot and isolated development environments. No sending token is required. The INBOX-03 transcript stays separate.

With chat enabled for the designated pilot operator, **Por vincular** groups private texts by business line and exact sender identity. The count represents conversations. Answering leaves registration pending. Confirming a link shares the reviewed history, including replies. Saving a link for future messages remains optional.

## Single-sender test on Render

Only use a dedicated test number with an authorized business and participant. For the original receive-only mode, WA_INBOX_BINDINGS must contain exactly one row with the three identifiers described below and a fourth field, `test_from`. Set it to the complete international digits of the authorized participant as a string, without a plus sign. Keep the row private. Leave WA_PILOT_ENABLED, WA_PILOT_SEND, WA_INBOX_SEND and WA_INBOX_REMINDERS false. A missing filter, a second route or an incompatible flag disables the receiver.

Use steps 2, 4 and 5 below. Confirm with one synthetic reply and verify that the owner sees one pending item before linking. Only matching individual texts enter the private queue. Hidden phone numbers, other participants and delivery receipts are ignored. The sender filter does not grant consent to reply. Turn off WA_INBOX_ENABLED and unsubscribe the test callback when finished. Remove the test credentials before reusing this environment.

For the alternative one- or two-participant configuration on Render, use the [restricted pilot](INBOX_05.md#restricted-pilot-on-render). Both modes require an explicit filter and exactly one business. A phone outside the filter is discarded before storage and must send a new text after enrollment.

## Isolated development setup

1. Use an isolated CRM environment with migrations through the current head and two fictional businesses. Only enable CORE for the approved test businesses. Use controlled senders and synthetic texts. The receiver admits every supported inbound text on each configured number.
2. In the server secret manager set WA_INBOX_APP_SECRET and a different, random WA_INBOX_VERIFY_TOKEN, each at least 24 characters. Suppress webhook query strings at the proxy and scrub access logs before any handshake. Keep credentials, real IDs, bodies and phone numbers out of support tickets.
3. Set WA_INBOX_BINDINGS to a JSON array of objects with only tenant_id (positive integer), waba_id and phone_id (digit strings). Verify the exact pair with the owning business. One number per business, one business per number. Do not reuse an active INBOX-03 number. Invalid settings disable this receiver. Set WA_INBOX_ENABLED=true only in an authorized environment.
4. Configure a separate Meta callback at /api/inbox/whatsapp/webhook and subscribe to messages. Do not replace an existing pilot callback. Verification uses the challenge token. POST requests require the Meta signature over the original payload. The size cap is 1 MiB. Only text is imported. Media and unrelated business numbers are ignored. Only the separate response path reconciles delivery events. A successful webhook response does not prove delivery to a customer.
5. An OWNER_ADMIN with CORE sees the pending count in Inbox. The count refreshes every 20 seconds while the tab is visible. Refresh the open list explicitly. Each page shows up to 20 entries. Review the message, choose an active record by name, code or phone, and check the name and code before confirming. Leave ambiguous entries pending. For a withdrawal, choose **Registrar baja** on the pending item and confirm. This records a block without linking the message, removing it from the private queue or making a provider request. The owner can do this while outbound access is disabled. The final confirmation makes the text visible to the existing Inbox team. Choose **Vincular solo este mensaje** for one review, or **Vincular y recordar** for future routing as described below.

## Remembering a contact (041)

Only the business owner can release private messages. Existing history never opts a contact into routing. On the next pending message, choose a verified existing contact or **Crear cliente**. The phone comes from the signed event. Enter first and last name and optionally email. **¿Te faltan datos?** copies a prompt locally, without sending anything. Creation, message linking and the audit records share a transaction.

An explicit remembered link routes future texts using the tenant, receiving account and line, exact international sender number and the same provider sender ID when present. Without an ID, an unchanged reassigned number cannot be distinguished from its previous holder. Only remember a verified personal line. Ambiguity, sender changes, blocks or an inactive owner or contact stop routing. Existing pending items remain private. **Dejar de recordar** in the chat stops future routing while retaining history. This is not messaging consent. The single-sender filter and all outbound gates remain unchanged.

Test with disposable fixtures in tests/test_wa_contacts.py, tests/test_wa_inbox.py and tests/test_commerce_concurrency.py. Deploy the notice with the code and migration. Revoke remembered links before a downgrade.

## Data and tests

- A business-scoped sender ID can identify the source even without a visible phone. Only its suffix is shown. Phone matches never merge records or imply consent. Provider retries are deduplicated by account, receiving number and message ID, including after a configuration change. Do not reassign a number between businesses without draining deliveries and validating ownership.
- Confirmation locks the event and contact, records the original message time, sets the linked thread to pending and audits the reviewer. The original provider event retains sender metadata and a reference to the Inbox entry. Its copy of the text is cleared in the same transaction. The link operation never grants permission to send.
- Disable WA_INBOX_ENABLED and unsubscribe the separate callback to stop reception and review. Existing linked history stays available. Disabling does not delete data. Revision 037 adds one table. A downgrade drops the queue, deduplication keys and source references. Check the startup revision guard and recovery plan before any rollback.
- Run `python -m pytest -q tests/test_wa_inbox.py tests/test_wa_pilot.py tests/test_inbox.py` with Chrome. The disposable PostgreSQL job in tests/test_commerce_concurrency.py checks two simultaneous deliveries and confirmations. Never aim tests at a live database. Follow [operations](OPERATIONS.md) for any later release.
- Outside this scope are multi-number onboarding, attachments, automatic routing, a discard or reassignment flow, responses, opt-in and withdrawal tracking, approved template synchronization and live receipts. Review these separately before opening a number to normal traffic.

[Meta text webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/text) · [Webhook setup](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint) · [WhatsApp messaging policy](https://business.whatsapp.com/policy)
