# INBOX-06 · Shared Inbox

This part of INBOX-06 covers shared history across existing Inbox channels. The default configuration makes no calls to messaging providers. The WhatsApp pilot and the owner-only queue stay separate. A signed inbound text enters the team Inbox only after the owner links it.

## Working together

- The owner can assign, reassign and clear any conversation. Other CORE team members can claim an unassigned conversation and hand off or release their own. The active assignee must belong to the same business. Deactivated users disappear from the selector and their conversations become available to claim.
- Assignment coordinates work. All existing team members retain their original history access. Provider permissions, consent, contact ownership and the separate review step stay unchanged.
- Each edit carries a revision. A competing change returns HTTP 409. Refresh the thread to see the latest owner. The assignment audit records user IDs and revision without message text.
- The sidebar badge counts incoming entries across the business for the signed-in employee. Existing history starts unread. Opening a visible thread marks the history through the newest loaded message, including older pages. Notes and outgoing entries never add to this count. An internal read does not send a WhatsApp read receipt or resolve the thread.
- While the app is visible it checks every 25 seconds for new unread messages. The notification has no sender or content. Use **Ver nuevos** to update an open conversation without losing a manual draft. There are no background push notifications.

## Response indicators

The wait starts at the earliest incoming timestamp in the current unanswered group. Log order determines which inbound messages an answer covers. A confirmed manual outgoing entry or an integrated reply with a sent, delivered or read status ends the wait. The duration uses the outgoing entry's creation time once it qualifies. Internal notes, acceptance alone, failed and uncertain sends do not count. The resolved view hides the running wait. The last completed duration measures elapsed time, including time outside business hours and time spent awaiting owner review.

## Verification

Use a disposable database at migration 039. Run `python -m pytest tests/test_inbox_team.py tests/test_wa_inbox.py tests/test_wa_replies.py` with Chrome. The PostgreSQL regression job also tests simultaneous claims and read updates in `tests/test_commerce_concurrency.py`. Migration 039 adds two tables and a message index. A downgrade discards team assignments and personal read positions.

Live Meta verification, proactive templates, new network connections and scheduled sends remain outside this change.
