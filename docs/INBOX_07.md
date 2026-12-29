# INBOX-07 · Controlled WhatsApp appointment reminders

Disabled by default. This feature adds one manually confirmed utility reminder for a future meeting. It does not schedule jobs or run campaigns. Existing manual templates remain separate. The branch is tested with synthetic data and intercepted network requests. Account eligibility, a real template, real opt-in evidence and delivery still need independent validation.

## Owner workflow

1. In a reviewed WhatsApp thread, choose **Recordar cita**. The owner must be an authorized operator and the original sender must already be a controlled participant under [INBOX-05](INBOX_05.md). NURA uses the original sender on the connected business number. The directory phone is never used as a destination.
2. Confirm that the customer gave this business permission for WhatsApp appointment reminders. Record the source, date and a short evidence reference such as `FORM-1234`. Keep the underlying evidence separately. Never enter a customer name, phone number, medical information or the content of a conversation. A staff attestation cannot obtain consent on the customer's behalf.
3. Select an upcoming appointment and a Meta-approved template. The owner sees the contact, masked address, template name, language and actual date and time in the business time zone. Confirm only after reviewing the rendered message. A reminder can be used after the service window closes. The normal free-text reply keeps its own time limit.
4. Check the thread for delivery updates. An acceptance is not proof of delivery. A timeout or unknown outcome consumes the same reservation. There is no automatic retry. A reminder never closes a pending question or counts as a service response.
5. Use **Registrar baja** for withdrawals, including requests made elsewhere. The existing STOP and BAJA handling and the manual block override grants for that source on this business number. This is a full provider opt-out. There is no self-service reactivation.

## Controls

- The server requires the [review queue](INBOX_04.md), the existing outbound controls, CORE, an active owner in the configured operator list, and a matching allowlisted sender. A new grant is bound to the reviewed thread and exact provider identity. A different identity cannot inherit permission. Unreviewed messages, links to another contact using the same address, inactive contacts and withdrawals block the operation.
- A separately authorized connected test would also require `WA_INBOX_REMINDERS=true` and `appointment_templates` on the matching server-side sender entry. This is a list of up to 20 individually vetted Meta template IDs as strings for appointment reminders. Keep the feature off during normal testing. No token or connection is needed for the automated tests.
- On demand, NURA reads up to five pages of the mapped WABA catalog. It accepts only allowlisted, approved UTILITY templates consisting of one BODY with exactly two positional parameters. The first is the ISO calendar date and the second is the local time with zone. The selection is checked against Meta again at confirmation. Template creation, approval and translation remain in WhatsApp Manager.
- The picker includes up to 30 upcoming meeting records on that contact's calendar. It excludes past, cancelled and previously attempted bookings. Confirmation reloads the thread, consent and booking after the provider lookup. A changed template or booking requires review again. Rescheduling to a new calendar record can create a new eligible appointment.
- Migration 040 preserves service reply reservations and adds a separate unique reservation per business and appointment. The consent table holds the reference, source, grant date, record time and owner. Audit details omit evidence references, addresses and message text. Downgrade is blocked when grant records exist.

## Verification

Run `python -m pytest -q tests/test_wa_appointments.py tests/test_wa_replies.py tests/test_wa_inbox.py tests/test_inbox_team.py` with Chrome. The PostgreSQL regression also races two confirmations after a regular reply. Both the catalog and submission are simulated.

[WhatsApp Business Messaging Policy](https://business.whatsapp.com/policy) · [WABA templates](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account/message_templates/) · [Template request example](https://www.postman.com/meta/whatsapp-business-platform/request/o65u5m5/send-message-template-text)
