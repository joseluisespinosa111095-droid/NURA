# INBOX-05 · Confirmed WhatsApp replies

Disabled by default. The restricted pilot provides a continuous manual chat for consenting participants. This change has no jobs, automatic sends, production credentials, client onboarding, marketing or approved-template management. Keep the integration disabled outside an explicitly authorized test. Receiving or linking a message never grants permission to contact a person.

## Private media

Migration 043 stores bytes in PostgreSQL and ties each file to an inbound event by business and line. Linking preserves the same attachment. Access requires the active pilot operator and an allowed number. Turning off pilot sending also closes file access. Monitor database and backup growth. Archived builds cannot downgrade while media rows exist.

The signed webhook commits metadata before attempting a background download. Opening an uncached attachment retries retrieval while Meta still provides the file. The server checks the origin and digest. Never log the temporary download URL. Sending requires explicit confirmation, the current transcript, and the same consent and 24-hour checks as text. A stale upload can leave an unused media object with Meta. A failed or ambiguous message is never automatically resubmitted.

Test with synthetic files first. Check microphone permission over HTTPS, cancel and stop recording, then review playback on physical Safari and desktop before expanding the pilot. The server normalizes supported images to JPEG or PNG up to 5 MiB, video to MP4, general audio to M4A and voice to mono Ogg Opus. FFmpeg runs from the pinned Linux wheel with a processing timeout. Large or complex files may need a shorter clip. PDF rendering uses browser support. Word and Excel display a limited plain text excerpt where available. Encrypted or unsupported files can fail validation. Keep downloads private and treat them as untrusted.

## Rejected messages

Revision 044 keeps the numeric Meta error code for a failed send or a verified failure receipt when available. A confirmed delivery supersedes a failure and clears its code. An upload rejected before a message exists reports the code in the attachment dialog only. Logs contain the rejection stage, HTTP status if applicable and numeric code. Never log provider bodies. There is no automatic resend. Earlier failures cannot be reconstructed from this field.

## Restricted pilot on Render

Use the signed webhook in [INBOX-04](INBOX_04.md) with migration 046 and the updated public notice. Deploy the code before replacing the original receive-only binding. No testing against live contacts.

1. Verify the owning tenant, dedicated Meta account and business line. Keep exactly one private WA_INBOX_BINDINGS row with the existing tenant_id, waba_id and phone_id. Replace test_from with test_senders (one or two unique full international digit strings), reply_operator (exact unique account email of one active OWNER_ADMIN) and reply_to (a separate array of consenting numbers drawn from test_senders, empty for no replies). Verify consent to storage and replies separately. Never put production values into source or logs.
2. Keep WA_PILOT_ENABLED, WA_PILOT_SEND and WA_INBOX_REMINDERS false. Begin with WA_INBOX_SEND=false. For authorized manual replies, set a dedicated WA_INBOX_REPLY_TOKEN in private service variables and WA_INBOX_GRAPH_VERSION to a supported version. Enable WA_INBOX_SEND only for that test. Development WA_INBOX_SENDERS entries do not grant pilot access. A temporary token needs renewal before expiry. Disable sending and revoke it at the end of the test.
3. A signed inbound phone must be present in both lists to reply. The provider request uses the original sender phone and a unique callback key. Conflicting senders in one thread block sending. Linked CRM numbers, notes, and external logs cannot select a destination. Only matching signed receipts can update an attempt. Each send reserves the current conversation position before contacting Meta. An uncertain result blocks further sends on the same inbound until reconciled.
4. In the pilot **Enviar** submits the text directly. Desktop Enter sends and Shift+Enter inserts a new line. Sending never extends the 24-hour window. In **Por vincular**, **Pedir nombre** only fills an empty draft. Each number stays **Sin registrar** until an owner confirms sharing the reviewed history with a new or existing contact. An intervening change requires review. **Nota interna o registro manual** never sends anything. The options menu contains opt-out and forget-link controls when available. The visible chat automatically checks receipts. Manual refresh remains available.
5. To stop new sends set WA_INBOX_SEND=false. Retain revision 046 and the receiving configuration for late receipts. Downgrade is blocked once new chat records exist. Preserve the history and reservation keys.

## Live updates for the restricted operator

Only the grouped pilot summary includes an opaque cursor. While Inbox is visible, the operator can wait up to 20 seconds per request on GET /api/inbox/whatsapp/changes. After a signed incoming text or a matching delivery change commits, the server updates the cursor for that tenant and binding. The browser re-reads the list, unread count and visible chat using their normal access checks. The signal contains no phone, message, credentials or contact ID. It never initiates a send or approves a link.

The fast path runs in one application process. Regular refresh timers cover restarts, network interruptions and changes handled by a different worker. Use a shared notification channel before relying on immediate updates across replicas. No schema migration is required. Test with signed synthetic events in tests/test_wa_replies.py.

For the monitored pilot, use a dedicated Meta system user with whatsapp_business_messaging and whatsapp_business_management limited to the intended app and test accounts. Replace only WA_INBOX_REPLY_TOKEN in the service secret settings. Keep the sender restrictions, webhook secrets and 24-hour window unchanged. Never store the token in the repository. Verify a manual reply with a consenting tester and its delivery status before retiring the prior credential.

## Isolated development environment

1. Use an isolated test organization with CORE and [INBOX-04](INBOX_04.md) configured. Migrate a disposable database to 038. Confirm the sender and participating operators independently. Use synthetic text and controlled destinations only. Never copy private communications to tests.
2. For an authorized connected test, use a scoped server token and a supported WA_INBOX_GRAPH_VERSION such as v27.0. Keep WA_INBOX_SENDERS in the secret manager as an array of objects. Each row contains tenant_id, waba_id and phone_id matching the receiving configuration, token, operators (an explicit array of positive internal user IDs), and consenting_peers (an explicit array of string identifiers). Obtain and document permission outside this pilot before adding an address. Remove permission on withdrawal. A business-scoped user ID takes precedence if present. Otherwise use international phone digits without a plus. There is no wildcard or fallback to the CRM phone.
3. Enable WA_INBOX_SEND=true only for the controlled exercise. Removing this flag stops new replies. Keep the receiver on to reconcile late receipts while the test remains authorized. Unsubscribe the callback, revoke credentials and disable the receiver when finished. Do not log tokens, recipient identifiers or message bodies.

## Behavior

- Outside the continuous pilot, an owner reviews incoming texts individually. For eligible Inbox team members the reply opens a separate draft showing the inbound message and masked source. Review, edit or cancel before the final confirmation. Internal notes and the existing manual composer remain separate. Refresh the thread for delivery updates.
- The server checks the actor, tenant, channel, current reviewed sender, contact status, unchanged thread, opt-out list and the 24-hour window measured from the original provider timestamp. Any unreviewed text from that source or a source shared across multiple contact threads suspends the action. Linking older messages from the exact same sender after newer ones preserves the newest provider timestamp. Manual entries never open a new window.
- Legacy requests reserve one attempt per inbound text. Chat requests use the last visible message or the reviewed private history to prevent duplicate submissions. A timeout or an interrupted reservation stays unconfirmed. There are no automatic retries. An HTTP acceptance does not establish delivery. Signed receipts with a matching sender and provider message or callback key can advance the state. Late events do not close a newer pending conversation.
- Registrar baja blocks the source for this business number. Incoming standalone keywords including STOP and BAJA also create persistent blocks before review. Operators must handle other withdrawal requests, including those received outside WhatsApp. The provider path enforces blocks and the linked thread hides its manual shortcut for known blocks. The CRM cannot control independent external apps. A number and scoped ID observed together on the same business connection are checked for withdrawals and conflicting records even if only one identifier appears later. This check never grants permission or chooses a destination. A later inbound does not revoke the block. No automatic reactivation or full consent register is included.
- Migration 038 adds reply tracking, opt-outs and sender indexes. Do not downgrade an active integration. Dropping these tables loses opt-outs, status history and duplicate protection. Disable sending first and reconcile any in-flight delivery independently. Follow [operations](OPERATIONS.md) for any future release.

## Validation

Run `python -m pytest -q tests/test_wa_replies.py tests/test_wa_inbox.py tests/test_inbox.py tests/test_wa_pilot.py` with Chrome. The PostgreSQL job races two approved operators against one reservation on a disposable database. All provider requests in these tests are simulated.

[Text messages](https://developers.facebook.com/documentation/business-messaging/whatsapp/messages/text-messages) · [Status webhooks](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status) · [Messaging policy](https://business.whatsapp.com/policy)

## Inbox 2.0

The authorized pilot operator sees private WhatsApp previews alongside shared threads. **Sin registrar** filters private conversations. The team unread count and assignment filters still apply only to shared messages. If an exact sender has unlinked texts, **Revisar y responder** opens the private chat. The operator may reply there, or explicitly confirm the proposed contact after checking identity. Both paths retain the server-side opt-out, sender, tenant, and time checks. Other operators cannot see private previews.

Tap the name for a profile summary or **+** for available actions. Follow-up schedules a call. Notes remain separate from WhatsApp. Assignment, refresh, and resolve are in the options menu.


## Monitoring the restricted pilot

Revision 045 adds only wa_health_checks. The worker reads line health, the authenticated user's permissions and the matching Messaging account assignment. The last check uses only IDs and tasks in memory. It compares the assignment with the tested configuration (MANAGE). A change is a reason to review access, never an instruction to expand privileges. Incomplete responses and unrecognized identities cannot prove loss of access. The worker neither contacts recipients nor changes provider settings.

The key is the tenant, hashed binding and UTC quarter-hour. Only the latest observation per slot is kept. Each write prunes older slots for the same tenant. Inactive tenants may retain earlier rows until the next write, but reports always filter to the current 192 slots and authorized binding. There is no historical backfill. No provider bodies, phone numbers, user identifiers, or tokens are stored in this table. The operator sees in-app alerts while the Inbox is visible. These alerts cannot notify anyone during a full application outage.

After release check that observations continue after 15 minutes and after a restart. Compare the latest actual delivery separately. Never run a synthetic send against a live contact. Downgrading to 044 drops the monitor history and requires coordinating the application version with the schema guard. It leaves messages, attachments and delivery reservations intact.
