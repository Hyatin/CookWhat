"""CookWhat accepts only short-lived, authenticated Mainweb assertions."""
import hashlib
import hmac
import re
import time

from .store import COOKIE, digest

ASSERTION = re.compile(r"([0-9a-f-]{36}):([0-9a-f-]{36}):(\d{10})\.([0-9a-f]{64})")
UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}")


def mac(secret, text):
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def request_account(request):
    state = request.app.state
    if not state.identity:
        return None
    if not state.site_key:
        token = request.cookies.get(COOKIE)
        account = state.identity.current(token)
        return {**account, "csrf": digest("csrf:" + token)} if account else None
    assertion = request.headers.get("x-cookwhat-site-identity", "")
    match = ASSERTION.fullmatch(assertion)
    if not match:
        return None
    subject, session, expiry, signature = match.groups()
    if not (UUID.fullmatch(subject) and UUID.fullmatch(session) and 0 <= int(expiry) - int(time.time()) <= 30):
        return None
    expected = mac(state.site_key, f"cookwhat:v1:{subject}:{session}:{expiry}")
    if not hmac.compare_digest(signature, expected):
        return None
    return {"id": subject, "username": "site_account",
            "csrf": mac(state.site_key, f"cookwhat:csrf:v1:{subject}:{session}")}


def ensure_site_account(state, account_id):
    if state.site_key:
        with state.identity.connect() as db:
            db.execute("INSERT INTO accounts VALUES (?, ?, '') ON CONFLICT(id) DO NOTHING",
                       (account_id, "supabase:" + account_id))
