# WhatsApp text review in Inbox

This is a receive-only development path. Keep it off in production pending approval of the business and sender, privacy and retention rules, and end-to-end validation. No sending token is required. The INBOX-03 transcript stays separate.

## Controlled setup

1. Use an isolated CRM environment with migration 037 and two fictional businesses. Only enable CORE for the approved test businesses. Use controlled senders and synthetic texts. The receiver admits every supported inbound text on each configured number.
2. In the server secret manager set WA_INBOX_APP_SECRET and a different, random WA_INBOX_VERIFY_TOKEN, each at least 24 characters. Suppress webhook query strings at the proxy and scrub access logs before any handshake. Keep credentials, real IDs, bodies and phone numbers out of support tickets.
3. Set WA_INBOX_BINDINGS to a JSON array of objects with only tenant_id (positive integer), waba_id and phone_id (digit strings). Verify the exact pair with the owning business. One number per business, one business per number. Do not reuse an active INBOX-03 number. Invalid settings disable this receiver. Set WA_INBOX_ENABLED=true only in an authorized environment.
4. Configure a separate Meta callback at /api/inbox/whatsapp/webhook and subscribe to messages. Do not replace an existing pilot callback. Verification uses the challenge token. POST requests require the Meta signature over the original payload. The size cap is 1 MiB. Only text is imported. Media, status events and unrelated senders are ignored. A successful webhook response does not prove delivery to a customer.
5. An OWNER_ADMIN with CORE sees the pending count in Inbox. The count refreshes every 20 seconds while the tab is visible. Refresh the open list explicitly. Each page shows up to 20 entries. Review the message, choose an active record by name, code or phone, and check the name and code before confirming. Leave ambiguous entries pending. The final confirmation makes the text visible to the existing Inbox team. Each subsequent message needs separate review, including messages from the same account.

## Data and tests

- A business-scoped sender ID can identify the source even without a visible phone. Only its suffix is shown. Phone matches never merge records or imply consent. Provider retries are deduplicated by account, receiving number and message ID, including after a configuration change. Do not reassign a number between businesses without draining deliveries and validating ownership.
- Confirmation locks the event and contact, records the original message time, sets the linked thread to pending and audits the reviewer. The original provider event retains sender metadata and a reference to the Inbox entry. Its copy of the text is cleared in the same transaction. The link operation never grants permission to send.
- Disable WA_INBOX_ENABLED and unsubscribe the separate callback to stop reception and review. Existing linked history stays available. Disabling does not delete data. Revision 037 adds one table. A downgrade drops the queue, deduplication keys and source references. Check the startup revision guard and recovery plan before any rollback.
- Run `python -m pytest -q tests/test_wa_inbox.py tests/test_wa_pilot.py tests/test_inbox.py` with Chrome. The disposable PostgreSQL job in tests/test_commerce_concurrency.py checks two simultaneous deliveries and confirmations. Never aim tests at a live database. Follow [operations](OPERATIONS.md) for any later release.
- Outside this scope are multi-number onboarding, attachments, automatic routing, a discard or reassignment flow, responses, opt-in and withdrawal tracking, approved template synchronization and live receipts. Review these separately before opening a number to normal traffic.

[Meta text webhook](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/text) · [Webhook setup](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint) · [WhatsApp messaging policy](https://business.whatsapp.com/policy)
