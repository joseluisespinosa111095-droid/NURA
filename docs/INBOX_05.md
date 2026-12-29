# INBOX-05 · Confirmed WhatsApp replies

Disabled by default. The shared Inbox can reply once to the latest reviewed inbound text from a controlled participant. This change has no jobs, automatic sends, production credentials, client onboarding, marketing, media or approved-template management. Keep the integration disabled outside an explicitly authorized test. Receiving or linking a message never grants permission to contact a person.

## Controlled environment

1. Use an isolated test organization with CORE and [INBOX-04](INBOX_04.md) configured. Migrate a disposable database to 038. Confirm the sender and participating operators independently. Use synthetic text and controlled destinations only. Never copy private communications to tests.
2. For an authorized connected test, use a scoped server token and a supported WA_INBOX_GRAPH_VERSION such as v27.0. Keep WA_INBOX_SENDERS in the secret manager as an array of objects. Each row contains tenant_id, waba_id and phone_id matching the receiving configuration, token, operators (an explicit array of positive internal user IDs), and consenting_peers (an explicit array of string identifiers). Obtain and document permission outside this pilot before adding an address. Remove permission on withdrawal. A business-scoped user ID takes precedence if present. Otherwise use international phone digits without a plus. There is no wildcard or fallback to the CRM phone.
3. Enable WA_INBOX_SEND=true only for the controlled exercise. Removing this flag stops new replies. Keep the receiver on to reconcile late receipts while the test remains authorized. Unsubscribe the callback, revoke credentials and disable the receiver when finished. Do not log tokens, recipient identifiers or message bodies.

## Behavior

- An owner reviews incoming texts individually. For eligible Inbox team members the reply opens a separate draft showing the inbound message and masked source. Review, edit or cancel before the final confirmation. Internal notes and the existing manual composer remain separate. Refresh the thread for delivery updates.
- The server checks the actor, tenant, channel, current reviewed sender, contact status, unchanged thread, opt-out list and the 24-hour window measured from the original provider timestamp. Any unreviewed text from that source or a source shared across multiple contact threads suspends the action. Linking older messages from the exact same sender after newer ones preserves the newest provider timestamp. Manual entries never open a new window.
- A database constraint reserves one attempt per inbound text before the HTTP call. A timeout or an interrupted reservation stays unconfirmed. There are no automatic retries. An HTTP acceptance does not establish delivery. Signed receipts with a matching sender and provider message or callback key can advance the state. Late events do not close a newer pending conversation.
- Registrar baja blocks the source for this business number. Incoming standalone keywords including STOP and BAJA also create persistent blocks before review. Operators must handle other withdrawal requests, including those received outside WhatsApp. The provider path enforces blocks and the linked thread hides its manual shortcut for known blocks. The CRM cannot control independent external apps. A number and scoped ID observed together on the same business connection are checked for withdrawals and conflicting records even if only one identifier appears later. This check never grants permission or chooses a destination. A later inbound does not revoke the block. No automatic reactivation or full consent register is included.
- Migration 038 adds reply tracking, opt-outs and sender indexes. Do not downgrade an active integration. Dropping these tables loses opt-outs, status history and duplicate protection. Disable sending first and reconcile any in-flight delivery independently. Follow [operations](OPERATIONS.md) for any future release.

## Validation

Run `python -m pytest -q tests/test_wa_replies.py tests/test_wa_inbox.py tests/test_inbox.py tests/test_wa_pilot.py` with Chrome. The PostgreSQL job races two approved operators against one reservation on a disposable database. All provider requests in these tests are simulated.

[Text messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages) · [Status webhooks](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status) · [Messaging policy](https://business.whatsapp.com/policy)
