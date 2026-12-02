#!/usr/bin/env python3
"""POST the forgot-password form like a browser without JS.

Prints status, time, Set-Cookie names and attributes (values masked), and which
answer the page shows. Never prints a cookie value.

usage: post_forgot.py <email> [--path /en/forgot-password] [--host 127.0.0.1:3029]
       [--origin URL] [--jar FILE] [--connect 127.0.0.1:3029] [--json]
"""

import argparse
import html
import http.client
import json
import re
import time
import uuid

ap = argparse.ArgumentParser()
ap.add_argument("email")
ap.add_argument("--path", default="/en/forgot-password")
ap.add_argument("--host", default="127.0.0.1:3029")
ap.add_argument("--connect", default="127.0.0.1:3029")
ap.add_argument("--origin", default=None)
ap.add_argument("--no-origin", action="store_true")
ap.add_argument("--jar", default=None)
ap.add_argument("--json", action="store_true")
a = ap.parse_args()
chost, cport = a.connect.split(":")
origin = a.origin if a.origin is not None else f"http://{a.host}"


def jar_load():
    if not a.jar:
        return {}
    try:
        with open(a.jar) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


jar = jar_load()


def cookie_header():
    return "; ".join(f"{k}={v}" for k, v in jar.items())


def req(method, path, headers, body=None):
    c = http.client.HTTPConnection(chost, int(cport), timeout=30)
    t = time.time()
    c.request(method, path, body=body, headers=headers)
    r = c.getresponse()
    data = r.read()
    return r, data, time.time() - t


h = {"Host": a.host}
if jar:
    h["Cookie"] = cookie_header()
r, page, _ = req("GET", a.path, h)
text = page.decode()
fields = {}
for m in re.finditer(r'<input type="hidden" name="([^"]+)"(?: value="([^"]*)")?', text):
    fields[m.group(1)] = html.unescape(m.group(2) or "")
fields["email"] = a.email
b = "----t029" + uuid.uuid4().hex
body = (
    "".join(
        f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
        for k, v in fields.items()
    )
    + f"--{b}--\r\n"
)
ph = {"Host": a.host, "Content-Type": f"multipart/form-data; boundary={b}"}
if not a.no_origin:
    ph["Origin"] = origin
if jar:
    ph["Cookie"] = cookie_header()
r, data, took = req("POST", a.path, ph, body.encode())
cookies = []
for k, v in r.getheaders():
    if k.lower() == "set-cookie":
        name, _, rest = v.partition("=")
        val, _, attrs = rest.partition(";")
        attrs = re.sub(r"Expires=[^;]+", "Expires=<date>", attrs.strip())
        cookies.append((re.sub(r"flow-[\w-]+?-code", "flow-<id>-code", name), attrs))
        if a.jar:
            if "Max-Age=0" in attrs:
                jar.pop(name, None)
            else:
                jar[name] = val
if a.jar:
    with open(a.jar, "w") as f:
        json.dump(jar, f)
t = data.decode(errors="replace")
t = html.unescape(t)
answer = "SENT" if "we've sent it a link" in t or "שלחנו אליו קישור" in t else ("none")
alerts = re.findall(r'role="alert"[^>]*>([^<]+)<', t)
out = {
    "status": r.status,
    "seconds": round(took, 3),
    "answer": answer,
    "alert": alerts,
    "set_cookie": sorted(set(cookies)),
}
print(json.dumps(out, ensure_ascii=False, indent=None if a.json else 1))
