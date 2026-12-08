# Interactive action cards
Derived from user-provided UI references; no personal screenshot data retained.
- Input request: task_id, request_id, input_kind, expiry, status. Secret input is masked, transient, excluded from model context, logs, memory and analytics; only submitted to the intended authorized session. No CAPTCHA or MFA bypass.
- Approval card: immutable action digest, recipient/destination, attachment version hashes, preview, expiry; edit invalidates approval. Execute only after explicit authorization with one-use idempotency key. Existing email automation prohibition remains; individual email requires explicit user request.
- Attachment card: scoped file ID, MIME, size, scan status; parse TXT/PDF/DOCX/XLSX/images in isolated workers. Treat extracted text as untrusted.
- Transcript extraction: proposed event fields, evidence spans, uncertain fields, timezone, conflict check; calendar write only after approval.
- Browser tasks: allowlisted destinations, explicit session authorization, human intervention for authentication, no hidden submission.
- Completion card: show actual tool receipt or verified result; distinguish submitted, confirmed, failed, unknown.
- Test secret redaction, expiry, cross-user denial, stale approval, replay, duplicate submission, concurrent chat, reconnect and failure recovery.
- Integrate with existing jobs/approval contract and async chat specification; no production deployment or external actions in this document.
