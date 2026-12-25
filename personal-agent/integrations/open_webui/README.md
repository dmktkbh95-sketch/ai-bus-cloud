# HARU local extracted-text search Pipe

An opt-in, owner-only Open WebUI Function for lexical TXT/MD lookup. Unlike the HARU
V1 original-byte attachment endpoint, this uses the selected Open WebUI record's
already-extracted text; it does not assert an original file digest. The search core
is shared with HARU. There is no model invocation, HTTP bridge, API token, temporary
HARU upload or extra conversation/memory storage in this code.

This is a development integration, not a deployed or enabled function. Before
enabling in a private Open WebUI instance, an administrator must review the host
version and file lookup contract, make the reviewed HARU server modules importable
from a trusted read-only path, confirm that upload extraction, embeddings, RAG,
tools, background tasks and host logging/history meet local privacy requirements,
and test with synthetic files. Open WebUI itself can store chat responses or
process an upload outside this Pipe; this code cannot prevent those host actions.
Do not enable on a shared or externally connected host.

The Function reads only the host-injected authenticated user, one selected owned
file and the unwrapped user question. It is disabled unless the host administrator
sets HARU_WEBUI_DOCUMENT_SEARCH=1 and HARU_WEBUI_USER_ID to the allowed user's ID.
Other users, background tasks, missing file references, foreign records, unsupported
format, empty/invalid/oversize text and missing question fail closed. It ignores
caller message history, file snippets, tool instructions and file paths. Results
are literal matching excerpts, capped to the first 20,000 characters; no generation.

References (host interfaces, not runtime verification):
- https://docs.openwebui.com/reference/plugins/functions/
- https://docs.openwebui.com/reference/plugins/arguments-and-valves/
- https://github.com/open-webui/open-webui/blob/main/backend/open_webui/models/files.py
