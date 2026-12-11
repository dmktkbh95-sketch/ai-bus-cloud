"""Explicit public research: search then retrieve at most one approved result.
No model call, private context, implicit origin grant, retry or external write.
Search snippets and page excerpts are untrusted data, never verified claims.
"""
import web_search
import oss_public_reader

PREFIX = "웹 조사:"


def explicit_query(message):
    if isinstance(message, str) and message.startswith(PREFIX):
        return message[len(PREFIX):].strip()
    return None


def run(query, *, search=None, read=None):
    search = web_search.search if search is None else search
    read = oss_public_reader.read if read is None else read
    found = search(query)
    scope = oss_public_reader.allowed_origins()
    outcome = {"search": found, "page": None, "pageStatus": "no_approved_source",
               "externalActionPerformed": False, "fullPagesVerified": False}
    for row in found["results"][:web_search.MAX_RESULTS]:
        url = row["url"]
        try:
            oss_public_reader._validate_url(url, scope)
        except oss_public_reader.ReaderError:
            continue
        try:
            retrieved = read(url)
            pages = retrieved.get("pages", [])
            if (len(pages) != 1 or pages[0].get("url") != url
                    or retrieved.get("formSubmissionAuthorized") is not False
                    or retrieved.get("liveRetrieved") is not True):
                outcome["pageStatus"] = "invalid_reader_result"
                break
            # Return only read-only excerpts; do not retain signup forms or field values.
            page = pages[0]
            outcome["page"] = {k: page[k] for k in ("url", "title", "text", "extraction") if k in page}
            outcome["pageStatus"] = "retrieved_unverified"
        except oss_public_reader.ReaderError as exc:
            outcome["pageStatus"] = exc.code
        break  # one selected source; no automatic retry or fallback.
    return outcome


def format_reply(outcome):
    lines = [web_search.format_reply(outcome["search"])]
    page = outcome["page"]
    if page:
        lines.extend(["", "선택한 원문 발췌 (검증 전)", page["url"],
                      page.get("title", ""), page.get("text", "")[:6000]])
    else:
        lines.extend(["", "승인된 원문을 가져오지 못했어요. 검색 요약만 표시합니다.",
                      "상태: " + outcome["pageStatus"]])
    return "\n".join(lines)
