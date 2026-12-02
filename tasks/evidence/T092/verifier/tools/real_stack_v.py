"""T092 real-stack checks: the recovery callback, the reset page and action.

Runs against a `next start` (default 127.0.0.1:3092), the local Auth and Mailpit.
Plain HTTP with cookie jars that behave like a browser's (Set-Cookie with Max-Age=0
or a past Expires removes the cookie), no browser.

Prints one PASS or FAIL line per check, then a summary, and exits 1 on any FAIL.
Never prints a token, code, flow id, cookie value or key: URLs are masked, cookies
are shown by name and attributes only. Test users are
`t092-<run>-<name>@example.com` and are deleted at the end (by that exact prefix),
with their Mailpit messages (by a search for each address, never DELETE /messages).

usage: real_stack.py [--web 127.0.0.1:3092] [--run <hex>]
"""

import argparse
import base64
import html
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import uuid

ap = argparse.ArgumentParser()
ap.add_argument("--web", default="127.0.0.1:3092")
ap.add_argument("--run", default=uuid.uuid4().hex[:8])
args = ap.parse_args()
WEB = args.web
RUN = args.run
AUTH = "127.0.0.1:54321"
MAILPIT = "http://127.0.0.1:54324"
ORIGIN = f"http://{WEB}"
DB = "supabase_db_ai_recepcionist"
PREFIX = f"t092-v{RUN}-"

results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name))
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f": {detail}" if detail else ""))


def mask(text: str) -> str:
    text = re.sub(
        r"(code|token|sb_flow_id|access_token|refresh_token)=[^&#\s\"]+",
        r"\1=<x>",
        text,
    )
    return re.sub(r"flow-[\w-]+?-code", "flow-<id>-code", text)


class Browser:
    """A cookie jar and a way to send requests without following redirects."""

    def __init__(self) -> None:
        self.jar: dict[str, str] = {}

    def names(self) -> list[str]:
        return sorted(self.jar)

    def request(self, method, path, host=WEB, body=None, headers=None):
        h = {"Host": host}
        if self.jar and host == WEB:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.jar.items())
        h.update(headers or {})
        c = http.client.HTTPConnection(
            host.split(":")[0], int(host.split(":")[1]), timeout=30
        )
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode(errors="replace")
        set_cookies = [v for k, v in r.getheaders() if k.lower() == "set-cookie"]
        if host == WEB:
            for line in set_cookies:
                name, _, rest = line.partition("=")
                value, _, attrs = rest.partition(";")
                if "Max-Age=0" in attrs or re.search(
                    r"Expires=Thu, 01 Jan 1970", attrs
                ):
                    self.jar.pop(name, None)
                else:
                    self.jar[name] = value
        return r, data, set_cookies

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post_form(self, path, fields, page_path=None, extra=None):
        """Posts a form like a browser without JavaScript.

        The page's own hidden fields (the server action's id) plus `fields`, as
        multipart, with the page's `Origin`."""
        _, page, _ = self.get(page_path or path)
        hidden = {
            m.group(1): html.unescape(m.group(2) or "")
            for m in re.finditer(
                r'<input type="hidden" name="([^"]+)"(?: value="([^"]*)")?', page
            )
        }
        return self.post_fields({**hidden, **fields}, path, extra)

    def post_fields(self, fields, path, extra=None):
        boundary = "----t092" + uuid.uuid4().hex
        body = (
            "".join(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                for k, v in fields.items()
            )
            + f"--{boundary}--\r\n"
        )
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Origin": ORIGIN,
        }
        headers.update(extra or {})
        return self.request("POST", path, body=body.encode(), headers=headers)


def sql(statement: str) -> str:
    out = subprocess.run(
        [
            "docker",
            "exec",
            "-i",
            DB,
            "psql",
            "-U",
            "postgres",
            "-d",
            "postgres",
            "-X",
            "-q",
            "-At",
        ],
        input=statement,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout.strip()


def make_user(email: str, password: str) -> None:
    assert re.fullmatch(r"t092-v[0-9a-f]{8}-[a-z]+@example\.com", email), email
    sql(f"""
with u as (
  insert into auth.users (instance_id,id,aud,role,email,encrypted_password,
    email_confirmed_at,
    confirmation_token,recovery_token,email_change_token_new,email_change,email_change_token_current,
    reauthentication_token,phone_change,phone_change_token,
    raw_app_meta_data,raw_user_meta_data,created_at,updated_at)
  values ('00000000-0000-0000-0000-000000000000',gen_random_uuid(),'authenticated',
    'authenticated','{email}',
    extensions.crypt('{password}', extensions.gen_salt('bf')),now(),
    '','','','','','','','',
    '{{"provider":"email","providers":["email"]}}','{{}}',now(),now())
  returning id,email)
insert into auth.identities (provider_id,user_id,identity_data,provider,created_at,
  updated_at,last_sign_in_at)
select id::text,id,
  jsonb_build_object('sub',id::text,'email',email,'email_verified',true),
  'email',now(),now(),now() from u;
""")


def mail_search(address: str) -> list[dict]:
    assert address.startswith(PREFIX), address
    q = urllib.parse.quote(f'to:"{address}"')
    return json.load(urllib.request.urlopen(f"{MAILPIT}/api/v1/search?query={q}"))[
        "messages"
    ]


def wait_mail(address: str, count: int, wait: float = 10) -> list[dict]:
    end = time.time() + wait
    while True:
        found = mail_search(address)
        if len(found) >= count or time.time() > end:
            return found
        time.sleep(0.25)


def link_of(message_id: str) -> str:
    full = json.load(urllib.request.urlopen(f"{MAILPIT}/api/v1/message/{message_id}"))
    m = re.search(r'href="(https?://[^"]*/auth/v1/verify[^"]*)"', full["HTML"])
    assert m, "no verify link in the message"
    return m.group(1).replace("&amp;", "&")


def delete_mail(address: str) -> None:
    assert address.startswith(PREFIX), address
    q = urllib.parse.quote(f'to:"{address}"')
    req = urllib.request.Request(f"{MAILPIT}/api/v1/search?query={q}", method="DELETE")
    urllib.request.urlopen(req).read()


def cookie_attrs(set_cookies: list[str]) -> list[str]:
    out = []
    for line in set_cookies:
        name, _, rest = line.partition("=")
        _, _, attrs = rest.partition(";")
        out.append(f"{mask(name)} ;{re.sub(r'Expires=[^;]+', 'Expires=<date>', attrs)}")
    return sorted(out)


def sign_in(browser: Browser, email: str, password: str, path="/sign-in"):
    return browser.post_form(path, {"email": email, "password": password})


def signs_in(email: str, password: str) -> bool:
    b = Browser()
    r, _, _ = sign_in(b, email, password)
    return r.status in (303, 307) and any(n.startswith("sb-") for n in b.jar)


def ask_for_link(browser: Browser, email: str, locale="he"):
    path = "/forgot-password" if locale == "he" else "/en/forgot-password"
    r, body, cookies = browser.post_form(path, {"email": email})
    assert r.status == 200 and ("שלחנו אליו" in body or "we&#x27;ve sent" in body), (
        r.status,
    )
    return cookies


def auth_verify(link: str):
    """Follows the emailed link at Auth, without following its redirect. Returns it."""
    u = urllib.parse.urlparse(link)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=30)
    c.request("GET", u.path + "?" + u.query, headers={"Host": f"{u.hostname}:{u.port}"})
    r = c.getresponse()
    r.read()
    return r.status, r.getheader("location") or ""


def web_target(location: str) -> str:
    """Auth's redirect as the browser asks the web server for it: path and query."""
    u = urllib.parse.urlparse(location)
    return u.path + (("?" + u.query) if u.query else "")


def open_link(browser: Browser, link: str):
    status, location = auth_verify(link)
    assert status == 303, status
    return browser.get(web_target(location)), location


def b64json(cookie_value: str) -> dict:
    raw = cookie_value[len("base64-") :]
    return json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))


def b64set(obj: dict) -> str:
    return "base64-" + base64.urlsafe_b64encode(
        json.dumps(obj).encode()
    ).decode().rstrip("=")


def session_cookie_names(browser: Browser) -> list[str]:
    return [n for n in browser.names() if re.fullmatch(r"sb-.+-auth-token(\.\d+)?", n)]


def verifier_names(browser: Browser) -> list[str]:
    return [n for n in browser.names() if n.endswith("-code-verifier")]


def page_text(body: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", body))


def reset_form_fields(browser: Browser) -> dict:
    """The hidden fields (the server action's id) of the reset form."""
    r, body, _ = browser.get("/reset-password")
    assert r.status == 200, r.status
    return {
        m.group(1): html.unescape(m.group(2) or "")
        for m in re.finditer(
            r'<input type="hidden" name="([^"]+)"(?: value="([^"]*)")?', body
        )
    }


def main() -> None:
    pw = {n: f"Pw-{uuid.uuid4().hex[:16]}" for n in "abcdef"}
    email = {n: f"{PREFIX}{n}@example.com" for n in "abcdef"}
    for n in "abcdef":
        make_user(email[n], pw[n])
    try:
        scenarios(pw, email)
        two_tabs(pw, email)
        head_does_not_spend_the_code(email)
    finally:
        cleanup(email)
    fails = [n for ok, n in results if not ok]
    print(f"\nSUMMARY: {len(results) - len(fails)} passed, {len(fails)} failed")
    sys.exit(1 if fails else 0)


def scenarios(pw: dict, email: dict) -> None:
    # ---- B1: a good link, in the jar that asked (Hebrew, then English) ----
    for locale, prefix in (("he", ""), ("en", "/en")):
        b = Browser()
        ask_for_link(b, email["a"], locale)
        # Three sign-up leftovers (the legacy slot, the index, an old flow's slot)
        # next to the flow's own verifier cookies.
        b.jar["sb-127-auth-token-code-verifier"] = "leftover"
        b.jar["sb-127-auth-token-flows-code-verifier"] = "leftover"
        b.jar["sb-127-auth-token-flow-abcdefgh-code-verifier"] = "leftover"
        planted = set(verifier_names(b))
        msgs = wait_mail(email["a"], 1)
        link = link_of(msgs[0]["ID"])
        (r, _, cookies), location = open_link(b, link)
        want = f"{prefix}/reset-password"
        loc = r.getheader("location")
        check(
            r.status == 307 and loc == want + "#",
            f"B1 {locale}: callback answers 307 to the relative {want}#",
            f"status {r.status}, location {loc}",
        )
        check(
            "no-store" in (r.getheader("cache-control") or ""),
            f"B1 {locale}: Cache-Control no-store",
        )
        sessions = [
            c
            for c in cookies
            if re.match(r"sb-\w+-auth-token(\.\d+)?=", c) and "Max-Age=0" not in c
        ]
        check(
            bool(sessions)
            and all(
                "HttpOnly" in c and "SameSite=lax" in c and "Path=/" in c
                for c in sessions
            ),
            f"B1 {locale}: session cookie is HttpOnly, SameSite=Lax, Path=/",
            "; ".join(cookie_attrs(sessions)),
        )
        removed = [c for c in cookies if "-code-verifier" in c]
        expired = {
            c.partition("=")[0]
            for c in removed
            if "Max-Age=0" in c or "Expires=Thu, 01 Jan 1970" in c
        }
        check(
            expired == planted,
            f"B1 {locale}: every verifier cookie of the request is expired",
            f"{len(expired)} expired of {len(planted)} verifier cookies sent",
        )
        check(
            verifier_names(b) == [], f"B1 {locale}: no verifier cookie left in the jar"
        )
        r, body, _ = b.get(want)
        check(
            r.status == 200 and email["a"] in body and 'dir="ltr"' in body,
            f"B1 {locale}: the reset page shows the account's email, left to right",
        )
        delete_mail(email["a"])

    # ---- B2: links that cannot be used ----
    b = Browser()
    ask_for_link(b, email["b"])
    link_b1 = link_of(wait_mail(email["b"], 1)[0]["ID"])
    (r, _, _), _ = open_link(b, link_b1)
    check(
        r.getheader("location") == "/reset-password#", "B2 setup: the first use works"
    )
    (r, _, cookies), location = open_link(b, link_b1)
    check(
        r.status == 307 and r.getheader("location") == "/forgot-password?error=link#",
        "B2: the same link a second time gives error=link",
        f"Auth sent the browser to {mask(location)[:90]}",
    )
    check(
        not any(re.match(r"sb-\w+-auth-token", c) for c in cookies),
        "B2: a refused link sets or removes no session cookie",
    )
    r, body, _ = b.get("/forgot-password?error=link")
    check(
        "כבר לא תקף" in re.sub(r"<script.*?</script>", "", body, flags=re.DOTALL),
        "B2: the forgot page shows linkInvalid",
    )
    delete_mail(email["b"])

    first, other = Browser(), Browser()
    ask_for_link(first, email["c"])
    link_c = link_of(wait_mail(email["c"], 1)[0]["ID"])
    (r, _, cookies), _ = open_link(other, link_c)
    check(
        r.getheader("location") == "/forgot-password?error=link#"
        and not session_cookie_names(other),
        "B2: a link opened in a second jar (no verifier) gives error=link, no session",
    )
    (r, _, _), _ = open_link(first, link_c)
    check(
        r.getheader("location") == "/forgot-password?error=link#",
        "B2: the first jar's later attempt gives error=link (the link is used up)",
    )
    delete_mail(email["c"])

    older = Browser()
    ask_for_link(older, email["d"])
    link_old = link_of(wait_mail(email["d"], 1)[0]["ID"])
    time.sleep(1.2)  # Auth allows one recovery email per account per second
    ask_for_link(older, email["d"])
    msgs = wait_mail(email["d"], 2)
    ids = {m["ID"] for m in msgs}
    new_id = next(i for i in ids if link_of(i) != link_old)
    link_new = link_of(new_id)
    (r, _, _), _ = open_link(older, link_old)
    check(
        r.getheader("location") == "/forgot-password?error=link#",
        "B2: an older link after a newer request gives error=link",
    )
    (r, _, _), _ = open_link(older, link_new)
    check(r.getheader("location") == "/reset-password#", "B2: the newer link works")
    delete_mail(email["d"])

    # Direct requests to the callback: no Auth call is needed, and `next` is ignored.
    b = Browser()
    for query, name in (
        ("", "no query"),
        (
            "error=access_denied&error_code=otp_expired&error_description=x",
            "Auth's error redirect",
        ),
        ("code=x", "a code and no flow id"),
        ("sb_flow_id=0123456789abcdef0123456789abcdef", "a flow id and no code"),
        (
            "code=x&sb_flow_id=0123456789abcdef0123456789abcdef",
            "a flow id with no verifier here",
        ),
        (
            "code=a&code=b&sb_flow_id=0123456789abcdef0123456789abcdef",
            "a repeated code",
        ),
        (
            "code=x&sb_flow_id=0123456789abcdef0123456789abcdef&next=//evil.example"
            + "&redirect_to=https://evil.example",
            "next and redirect_to",
        ),
    ):
        r, _, cookies = b.get(f"/auth/recovery?{query}")
        check(
            r.status == 307
            and r.getheader("location") == "/forgot-password?error=link#",
            f"B2: {name} gives /forgot-password?error=link",
            f"{r.status} {r.getheader('location')}",
        )
    r, _, _ = b.get(
        "/en/auth/recovery?code=x&sb_flow_id=0123456789abcdef0123456789abcdef"
    )
    check(
        r.getheader("location") == "/en/forgot-password?error=link#",
        "B2: /en goes to /en/forgot-password",
    )
    r, _, _ = b.post_fields({}, "/auth/recovery")
    check(r.status in (405, 404), "B2: POST to the callback is refused", str(r.status))

    # ---- B4: a normal session gets no form, and the action changes nothing ----
    maker = Browser()  # a recovery session, only to read the form's action id
    ask_for_link(maker, email["e"])
    open_link(maker, link_of(wait_mail(email["e"], 1)[0]["ID"]))
    fields = reset_form_fields(maker)
    delete_mail(email["e"])

    normal = Browser()
    sign_in(normal, email["f"], pw["f"])
    check(
        bool(session_cookie_names(normal)), "B4 setup: a normal sign-in made a session"
    )
    r, _, _ = normal.get("/reset-password")
    check(
        r.status == 307 and r.getheader("location") == "/forgot-password?error=link",
        "B4: a normally signed-in jar gets a 307 on GET /reset-password",
        f"{r.status} {r.getheader('location')}",
    )
    r, _, _ = normal.get("/en/reset-password")
    check(
        r.getheader("location") == "/en/forgot-password?error=link",
        "B4: and in English",
    )
    r, body, _ = normal.post_fields(
        {**fields, "password": "Changed-" + uuid.uuid4().hex[:8], "locale": "he"},
        "/reset-password",
    )
    check(
        r.status in (303, 307) and "forgot-password" in (r.getheader("location") or ""),
        "B4: the action posted with that jar redirects to the forgot page",
        f"{r.status} {r.getheader('location')}",
    )
    check(signs_in(email["f"], pw["f"]), "B4: the old password still signs in")
    anon = Browser()
    r, _, _ = anon.get("/reset-password")
    check(
        r.getheader("location") == "/forgot-password?error=link",
        "B4: no session at all gets a 307 too",
    )

    # ---- B6, B7: the reset itself ----
    other_device = Browser()
    sign_in(other_device, email["b"], pw["b"])
    old_refresh = b64json(other_device.jar[session_cookie_names(other_device)[0]])[
        "refresh_token"
    ]

    b = Browser()
    ask_for_link(b, email["b"])
    open_link(b, link_of(wait_mail(email["b"], 1)[0]["ID"]))
    fields = reset_form_fields(b)
    r, body, _ = b.post_fields(
        {**fields, "password": pw["b"], "locale": "en"}, "/en/reset-password"
    )
    text = page_text(body)
    check(
        "must be different from the old one" in text,
        "B7: the current password shows samePassword",
    )
    r, body, _ = b.post_fields(
        {**fields, "password": "1234567", "locale": "en"}, "/en/reset-password"
    )
    check(
        "at least 8 characters" in page_text(body).lower()
        and "must be at least 8" in page_text(body),
        "B7: 7 characters shows the message naming 8",
    )
    check(
        "Choose a new password" in page_text(body), "B7: the form stays after an error"
    )
    new_b = "New-" + uuid.uuid4().hex[:16]
    r, body, _ = b.post_fields(
        {**fields, "password": new_b, "locale": "en"}, "/en/reset-password"
    )
    check(
        "Your password has been changed." in page_text(body),
        "B6: saving shows the confirmation",
    )
    check(signs_in(email["b"], new_b), "B6: the new password signs in")
    check(not signs_in(email["b"], pw["b"]), "B6: the old password no longer signs in")
    r, _, _ = b.get("/en/businesses")
    check(
        r.status == 200,
        "B6: the person stays signed in (the businesses page answers 200)",
        str(r.status),
    )
    conn = http.client.HTTPConnection("127.0.0.1", 54321, timeout=30)
    conn.request(
        "POST",
        "/auth/v1/token?grant_type=refresh_token",
        body=json.dumps({"refresh_token": old_refresh}),
        headers={"Content-Type": "application/json"},
    )
    answer = conn.getresponse()
    detail = json.loads(answer.read() or b"{}")
    check(
        answer.status == 400 and detail.get("error_code") == "refresh_token_not_found",
        "B6: another session of the same user can no longer refresh "
        "(400 refresh_token_not_found)",
        f"{answer.status} {detail.get('error_code')}",
    )
    delete_mail(email["b"])

    # ---- B8: someone else is already signed in in the browser that asked ----
    for variant in ("A signed in normally", "A expired and refused"):
        shared = Browser()
        sign_in(shared, email["c"], pw["c"])  # A is user c
        a_cookies = session_cookie_names(shared)
        ask_for_link(shared, email["e"])  # the link is user e's (B)
        if variant == "A expired and refused":
            name = a_cookies[0]
            session = b64json(shared.jar[name])
            session["expires_at"] = int(time.time()) - 3600
            session["refresh_token"] = "made-up-" + uuid.uuid4().hex[:10]
            shared.jar[name] = b64set(session)
        link = link_of(wait_mail(email["e"], 1)[0]["ID"])
        (r, _, _), _ = open_link(shared, link)
        check(
            r.getheader("location") == "/reset-password#",
            f"B8 ({variant}): the link lands on /reset-password",
            f"{r.status} {r.getheader('location')}",
        )
        r, body, _ = shared.get("/reset-password")
        check(
            r.status == 200 and email["e"] in body and email["c"] not in body,
            f"B8 ({variant}): the page shows B's email and not A's",
        )
        check(
            len(session_cookie_names(shared)) >= 1 and verifier_names(shared) == [],
            f"B8 ({variant}): one session and no verifier in the jar",
        )
        fields = reset_form_fields(shared)
        new_e = "New-" + uuid.uuid4().hex[:16]
        r, body, _ = shared.post_fields(
            {**fields, "password": new_e, "locale": "en"}, "/en/reset-password"
        )
        check(
            "Your password has been changed." in page_text(body),
            f"B8 ({variant}): saving works",
        )
        check(signs_in(email["e"], new_e), f"B8 ({variant}): B's password changed")
        check(
            signs_in(email["c"], pw["c"]),
            f"B8 ({variant}): A still signs in with A's own password",
        )
        pw["e"] = new_e
        delete_mail(email["e"])


def two_tabs(pw: dict, email: dict) -> None:
    """R1, S2: two accounts' links opened in one browser. Tab 1 shows B's form (for B),
    tab 2 then opens C's link, and the one jar now holds C's session. Saving in
    tab 1 must not change anyone's password."""
    b_user, c_user = "e", "f"
    jar = Browser()
    ask_for_link(jar, email[b_user])
    open_link(jar, link_of(wait_mail(email[b_user], 1)[0]["ID"]))
    r, page, _ = jar.get("/reset-password")
    check(
        email[b_user] in page and 'name="account"' in page,
        "R1: tab 1 shows the form for B, with B's account id in a hidden field",
    )
    tab1 = reset_form_fields(jar)  # what tab 1's form posts, fixed when it was shown
    check(bool(tab1.get("account")), "R1: tab 1's form carries an account id")
    delete_mail(email[b_user])

    ask_for_link(jar, email[c_user])
    open_link(jar, link_of(wait_mail(email[c_user], 1)[0]["ID"]))
    r, page, _ = jar.get("/reset-password")
    check(
        email[c_user] in page and email[b_user] not in page,
        "R1: tab 2 (the same jar) now shows C: the last link wins",
    )
    tab2 = reset_form_fields(jar)
    check(
        tab2["account"] != tab1["account"], "R1: the two forms name different accounts"
    )
    new_pw = "Tabs-" + uuid.uuid4().hex[:16]
    r, _, _ = jar.post_fields(
        {**tab1, "password": new_pw, "locale": "en"}, "/en/reset-password"
    )
    check(
        r.status in (303, 307) and "forgot-password" in (r.getheader("location") or ""),
        "S2: saving in tab 1 (shown for B) while C's session is in the jar is refused",
        f"{r.status} {r.getheader('location')}",
    )
    check(
        not signs_in(email[b_user], new_pw) and not signs_in(email[c_user], new_pw),
        "S2: the new password signs in as neither B nor C",
    )
    check(
        signs_in(email[b_user], pw[b_user]) and signs_in(email[c_user], pw[c_user]),
        "S2: both accounts still sign in with their own passwords",
    )
    delete_mail(email[c_user])


def head_does_not_spend_the_code(email: dict) -> None:
    """R3: a HEAD on the callback answers 405 and leaves the code usable."""
    b = Browser()
    ask_for_link(b, email["a"])
    link = link_of(wait_mail(email["a"], 1)[0]["ID"])
    _, location = auth_verify(link)
    target = web_target(location)
    r, _, _ = b.request("HEAD", target)
    check(r.status == 405, "R3: HEAD on the callback answers 405", str(r.status))
    r, _, _ = b.get(target)
    check(
        r.status == 307 and r.getheader("location") == "/reset-password#",
        "R3: the code was not spent: the GET after the HEAD still works",
        f"{r.status} {r.getheader('location')}",
    )
    delete_mail(email["a"])


def cleanup(email: dict) -> None:
    for address in email.values():
        delete_mail(address)
    sql(f"delete from auth.users where email like '{PREFIX}%';")
    left_users = sql(f"select count(*) from auth.users where email like '{PREFIX}%';")
    left_mail = sum(len(mail_search(a)) for a in email.values())
    print(f"CLEANUP: users left {left_users}, mail left {left_mail}")


if __name__ == "__main__":
    main()
