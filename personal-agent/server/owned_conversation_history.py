"""Read-only authenticated conversation history; never claims legacy rooms."""
import re

OWNER = re.compile(r"token_[0-9a-f]{16}\Z")
ROOM = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")
PAGE = 20
MAX_ID = 9007199254740991


def _owner(owner):
    if type(owner) is not str or not OWNER.fullmatch(owner):
        raise ValueError("authenticated_owner_required")


def list_history(con, owner):
    _owner(owner)
    rows=con.execute("""
      SELECT c.id, substr(c.title,1,80), c.updated_at,
        (SELECT substr(m.content,1,80) FROM messages m
         WHERE m.conversation_id=c.id AND m.role='user' ORDER BY m.id LIMIT 1)
      FROM conversations c WHERE c.owner=?
      ORDER BY c.updated_at DESC,c.id DESC LIMIT 30
    """,(owner,)).fetchall()
    return [{"id":rid,"title":((first or title or "새 대화").strip() or "새 대화")[:80],
             "updatedAt":updated} for rid,title,updated,first in rows
            if type(rid) is str and ROOM.fullmatch(rid)
            and type(updated) is str and 0<len(updated)<=80
            and (title is None or type(title) is str) and (first is None or type(first) is str)]


def read_page(con, owner, payload):
    _owner(owner)
    if type(payload) is not dict or set(payload)!={"conversationId","before"}:
        raise ValueError("invalid_history_request")
    room,before=payload["conversationId"],payload["before"]
    if type(room) is not str or not ROOM.fullmatch(room) or (
       before is not None and (type(before) is not int or not 0<before<=MAX_ID)):
        raise ValueError("invalid_history_request")
    # Caller runs both queries inside one read transaction; exact owner on each.
    if con.execute("SELECT 1 FROM conversations WHERE id=? AND owner=?",(room,owner)).fetchone() is None:
        return None
    rows=con.execute("""
      SELECT m.id,m.role,substr(m.content,1,1000),
             (length(m.content)>1000 OR instr(m.content,char(0))>0),m.created_at
      FROM messages m JOIN conversations c ON c.id=m.conversation_id
      WHERE c.owner=? AND c.id=? AND m.role IN ('user','assistant')
        AND m.id>0 AND m.id<=? AND (? IS NULL OR m.id<?)
      ORDER BY m.id DESC LIMIT ?
    """,(owner,room,MAX_ID,before,before,PAGE+1)).fetchall()
    page=rows[:PAGE]
    if any(type(mid) is not int or type(content) is not str or type(created) is not str
           or not 0<len(created)<=80 for mid,role,content,truncated,created in page):
        raise ValueError("invalid_history_record")
    return {"conversationId":room,"messages":[{"messageId":mid,"role":role,"content":content,
             "truncated":bool(truncated),"createdAt":created} for mid,role,content,truncated,created in reversed(page)],
            "nextBefore":page[-1][0] if len(rows)>PAGE else None}
