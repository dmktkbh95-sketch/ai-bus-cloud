# Gmail history read adapter (P0 foundation)

This module connects the existing metadata-only history planner to a bounded,
caller-supplied read adapter. It does not establish an account or OAuth session,
send email, read message bodies, or advance the persisted cursor.

The trusted caller must bind its existing personal-mailbox client to the
authenticated owner and enforce a transport timeout. The optional
`google_history_reader(service)` adapts an already authenticated Google API
client, invokes only history.list with num_retries=0, and returns a tuple of
HTTP status and parsed JSON. No Google library is imported or installed here.
The poller passes a fixed `users.history.list` query
(`userId=me`, `startHistoryId`, `maxResults=100`, metadata-only field mask,
and the validated next-page token). Callers must not log the query or payload.
There is no paid/provider invocation at import or test time. For a future
explicitly authorized personal connection, prefer the least-privilege
`gmail.metadata` OAuth scope (no message body access).

On 404, return full-sync-required without resetting. On authorization, rate
limit, transport or schema failure, stop without retry or cursor advancement.
Partial pages never propose a candidate. Owner mismatch prevents any call.
The poller reports a candidate only; a downstream durable consumer must
durably process the changes before committing the returned validated
`candidate_pages` with the existing cursor receipt/CAS contract. This is not a complete Gmail OAuth/UI integration.

Official API reference:
https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.history/list
