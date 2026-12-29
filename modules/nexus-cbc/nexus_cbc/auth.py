"""Independent authentication + signed single sign-on so the module can be embedded in NEXUS."""
import base64, hashlib, hmac, json, os, time
from . import db

SECRET = os.environ.get("NEXUS_CBC_SECRET") or "dev-secret-change-me"
SSO_SECRET = os.environ.get("NEXUS_SSO_SECRET") or ""        # shared with NEXUS; empty = SSO disabled
TOKEN_TTL = int(os.environ.get("NEXUS_CBC_TOKEN_TTL", 8 * 3600))
ROLES = ("teacher", "admin", "curriculum_admin")


def _b64(b): return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def _unb64(s): return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(payload, secret):
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    return body + "." + _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())


def verify(token, secret):
    try:
        body, sig = token.split(".")
        good = _b64(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good): return None
        p = json.loads(_unb64(body))
        if p.get("exp", 0) < time.time(): return None
        return p
    except Exception:
        return None


def hash_pw(pw, salt=None):
    salt = salt or os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return _b64(salt) + "$" + _b64(h)


def check_pw(pw, stored):
    try:
        s, h = stored.split("$")
        return hmac.compare_digest(hash_pw(pw, _unb64(s)).split("$")[1], h)
    except Exception:
        return False


def create_user(con, school_id, user_id, name, role, password=None, school_name=None):
    assert role in ROLES
    if not con.execute("SELECT 1 FROM school WHERE id=?", (school_id,)).fetchone():
        con.execute("INSERT INTO school(id,name,settings) VALUES(?,?,?)", (school_id, school_name or school_id, "{}"))
    con.execute("INSERT OR REPLACE INTO app_user(id,school_id,name,role,pw_hash,active) VALUES(?,?,?,?,?,1)",
                (user_id, school_id, name, role, hash_pw(password) if password else None))
    con.commit()


def login(con, school_id, user_id, password):
    r = con.execute("SELECT * FROM app_user WHERE school_id=? AND id=? AND active=1", (school_id, user_id)).fetchone()
    if not r or not r["pw_hash"] or not check_pw(password, r["pw_hash"]): return None
    return issue(r["school_id"], r["id"], r["name"], r["role"])


def issue(school_id, user_id, name, role):
    return sign({"s": school_id, "u": user_id, "n": name, "r": role, "exp": int(time.time()) + TOKEN_TTL}, SECRET)


def sso_login(con, token):
    """NEXUS signs {school_id, school_name, user_id, name, role, exp} with the shared secret; users are provisioned on first visit."""
    if not SSO_SECRET: return None
    p = verify(token, SSO_SECRET)
    if not p or p.get("role") not in ROLES or not p.get("school_id") or not p.get("user_id"): return None
    if not con.execute("SELECT 1 FROM school WHERE id=?", (p["school_id"],)).fetchone():
        con.execute("INSERT INTO school(id,name,settings) VALUES(?,?,?)", (p["school_id"], p.get("school_name") or p["school_id"], "{}"))
    con.execute("INSERT INTO app_user(id,school_id,name,role,pw_hash,active) VALUES(?,?,?,?,NULL,1) ON CONFLICT(school_id,id) DO UPDATE SET name=excluded.name, role=excluded.role",
                (p["user_id"], p["school_id"], p.get("name") or p["user_id"], p["role"]))
    con.commit()
    return issue(p["school_id"], p["user_id"], p.get("name") or p["user_id"], p["role"])


# ----------------------------------------------------------------------------------------------------------------------
# Host (NEXUS AI) identity - the module has NO sign-in screen of its own. Whoever is logged in to NEXUS is who uses it.
# Accepted, in order:  1) a session token this module issued   2) a signed host token (X-Nexus-Token header or ?sso=)
#                      3) identity headers / URL parameters (only when NEXUS_TRUST_HEADERS=1, or in open mode)
#                      4) open mode - nothing configured: a default NEXUS user (NEXUS_OPEN_* variables)
# ----------------------------------------------------------------------------------------------------------------------
TRUST_HEADERS = os.environ.get("NEXUS_TRUST_HEADERS", "") == "1"
_ADMIN = {"admin", "school_admin", "schooladmin", "administrator", "principal", "headteacher", "head_teacher", "deputy", "owner", "superadmin", "super_admin", "director"}
_CURR = {"curriculum_admin", "curriculum", "curriculumadmin", "curriculum_manager"}


def open_mode():
    """Open mode = no host secret and header trust not requested (NEXUS_CBC_OPEN=0 turns it off, NEXUS_CBC_OPEN=1 forces it on)."""
    f = os.environ.get("NEXUS_CBC_OPEN", "")
    if f == "0": return False
    if f == "1": return True
    return not SSO_SECRET and not TRUST_HEADERS


def norm_role(r):
    r = (r or "").strip().lower().replace(" ", "_").replace("-", "_")
    return "curriculum_admin" if r in _CURR else "admin" if r in _ADMIN else "teacher"


def _slug(x, default):
    import re
    x = re.sub(r"[^A-Za-z0-9_.@-]", "_", (x or "").strip())[:64]
    return x or default


def provision(con, school_id, school_name, user_id, name, role):
    """Make sure the school and the user exist (created on first visit, name/role kept in step with NEXUS)."""
    school_id, user_id, role = _slug(school_id, "nexus"), _slug(user_id, "nexus-user"), norm_role(role)
    name = (name or user_id).strip()[:120]
    if not con.execute("SELECT 1 FROM school WHERE id=?", (school_id,)).fetchone():
        con.execute("INSERT INTO school(id,name,settings) VALUES(?,?,?)", (school_id, (school_name or school_id)[:120], "{}"))
    con.execute("INSERT INTO app_user(id,school_id,name,role,pw_hash,active) VALUES(?,?,?,?,NULL,1) ON CONFLICT(school_id,id) DO UPDATE SET name=excluded.name, role=excluded.role, active=1",
                (user_id, school_id, name, role))
    con.commit()
    return school_id, user_id, name, role


def host_identity(con, headers, args):
    """-> (school_id, user_id, name, role) or None. Never reads a password."""
    from urllib.parse import unquote
    tok = headers.get("X-Nexus-Token") or args.get("sso") or ""
    if tok and SSO_SECRET:
        p = verify(tok, SSO_SECRET)
        if p and p.get("user_id"):
            return provision(con, p.get("school_id") or "nexus", p.get("school_name"), p["user_id"], p.get("name"), p.get("role"))
    if TRUST_HEADERS or open_mode():
        g_ = lambda k, q: unquote(headers.get("X-Nexus-" + k) or args.get(q) or "")
        uid, nm, sc, rl = g_("User-Id", "nx_user"), g_("User-Name", "nx_name"), g_("School-Id", "nx_school"), g_("Role", "nx_role")
        if uid or nm:
            return provision(con, sc or os.environ.get("NEXUS_OPEN_SCHOOL", "nexus"), g_("School-Name", "nx_school_name"), uid or nm, nm or uid, rl or "teacher")
    if open_mode():
        return provision(con, os.environ.get("NEXUS_OPEN_SCHOOL", "nexus"), os.environ.get("NEXUS_OPEN_SCHOOL_NAME", "NEXUS School"),
                         os.environ.get("NEXUS_OPEN_USER", "nexus-user"), os.environ.get("NEXUS_OPEN_NAME", "NEXUS User"), os.environ.get("NEXUS_OPEN_ROLE", "curriculum_admin"))
    return None
