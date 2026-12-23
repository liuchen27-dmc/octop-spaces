import hashlib, hmac, os, secrets, time, base64, json, re
import bleach

_PLACEHOLDER_SECRETS = {"", "dev-only-change-me", "change-me-to-a-long-random-string"}
_configured_secret = os.environ.get("OCTOP_SPACES_SECRET", "")
if _configured_secret in _PLACEHOLDER_SECRETS:
    # Never sign sessions with a published default. An ephemeral secret keeps
    # local evaluation working; sessions simply reset on restart until the
    # operator configures OCTOP_SPACES_SECRET.
    SECRET = secrets.token_hex(32)
    print("WARNING: OCTOP_SPACES_SECRET unset/placeholder; using ephemeral secret", flush=True)
else:
    SECRET = _configured_secret

def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"

def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt_b64, dk_b64 = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt_b64), 200_000)
        return hmac.compare_digest(dk, base64.b64decode(dk_b64))
    except Exception:
        return False

def make_session(user_id: str, ttl=7*24*3600) -> str:
    payload = {"uid": user_id, "exp": int(time.time()) + ttl}
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"

def parse_session(token: str):
    try:
        body, sig = token.split(".")
        expect = hmac.new(SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expect):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if payload["exp"] < time.time():
            return None
        return payload["uid"]
    except Exception:
        return None

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def new_id(prefix=""):
    return prefix + secrets.token_hex(10)

ALLOWED_TAGS = ["p","br","strong","em","code","pre","ul","ol","li","a","blockquote","h1","h2","h3","h4"]
ALLOWED_ATTRS = {"a": ["href", "title"]}

def sanitize_html(html: str) -> str:
    return bleach.clean(html or "", tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS,
                        protocols=["http", "https", "mailto"], strip=True)

def md_to_html(md: str) -> str:
    """Minimal Markdown subset -> sanitized HTML. Raw HTML never passes through."""
    import html as _html
    lines = (md or "").split("\n")
    out, in_list = [], False
    for line in lines:
        s = line.rstrip()
        if re.match(r"^\s*[-*]\s+", s):
            if not in_list:
                out.append("<ul>"); in_list = True
            item = re.sub(r"^\s*[-*]\s+", "", s)
            out.append(f"<li>{_inline(item)}</li>")
            continue
        if in_list:
            out.append("</ul>"); in_list = False
        if not s.strip():
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            lvl = len(m.group(1))
            out.append(f"<h{lvl}>{_inline(m.group(2))}</h{lvl}>")
        elif s.startswith("> "):
            out.append(f"<blockquote>{_inline(s[2:])}</blockquote>")
        else:
            out.append(f"<p>{_inline(s)}</p>")
    if in_list:
        out.append("</ul>")
    return sanitize_html("\n".join(out))

def _inline(text: str) -> str:
    import html as _html
    t = _html.escape(text)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               r'<a href="\2" rel="noopener noreferrer" target="_blank">\1</a>', t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    return t

def bigrams(text: str) -> str:
    """Chinese-friendly bigram tokenization for FTS5."""
    text = re.sub(r"\s+", " ", (text or "").lower())
    tokens = []
    for word in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text):
        if re.fullmatch(r"[a-z0-9]+", word):
            tokens.append(word)
        elif len(word) == 1:
            tokens.append(word)
        else:
            tokens.extend(word[i:i+2] for i in range(len(word) - 1))
    return " ".join(tokens)

def valid_url(url: str) -> bool:
    return bool(re.match(r"^https?://", url or ""))
