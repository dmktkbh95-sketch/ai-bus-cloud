# UX-07-1 versions

Immutable digest and approval; latest approved not latest uploaded.

Synthetic acceptance: unapproved newer ignored; revoked blocked.

Implementation and independent review pending. No personal data, paid calls, email or deployment.

## Optional offline file check
A local operator may compare an explicitly selected file against a **trusted current approval snapshot** (the existing array of version records). Example with synthetic paths:

```sh
python personal-agent/server/artifact_versions.py --artifact-id fixture --version 2 --file fixture.txt < fixture-snapshot.json
```

The command rehashes actual file bytes and emits an advisory match, stale, or unknown result without exposing content, path, identifier, or digest. A match is not authorization, not evidence that the snapshot was authentic, and not a guarantee the file remains unchanged. Recheck current authorization and the actual bytes at the time of any handoff. No external transfer occurs. Snapshot size is bounded to 1 MiB and 1,000 records; file size to 32 MiB. Unsupported or ambiguous input fails closed. 
