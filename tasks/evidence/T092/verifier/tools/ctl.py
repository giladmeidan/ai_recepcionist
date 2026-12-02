# ruff: noqa  (verifier scratch tool, kept as evidence of how the checks were driven)
"""verifier helper: test users, link redirector (token never shown), session-cookie editor, password checks."""

import sys, json, os, re, base64, time, http.server, urllib.parse

RUN = "c0ffee12"
SD = "/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist/18ad9c8f-9f7e-4c1a-a6af-e03adc0c16f0/scratchpad"
cmd = sys.argv[1]
sys.argv_orig = list(sys.argv)
sys.argv = ["x", "--run", RUN, "--web", "127.0.0.1:3092"]
sys.path.insert(0, SD)
import real_stack_v as rs

NAMES = "abcdefgh"
STATE = f"{SD}/users.json"
email = {n: f"{rs.PREFIX}{n}@example.com" for n in NAMES}


def load():
    return json.load(open(STATE))


if cmd == "setup":
    pw = {n: f"Old-{n}-Pw-{RUN}" for n in NAMES}
    for n in NAMES:
        rs.make_user(email[n], pw[n])
    json.dump(pw, open(STATE, "w"))
    print("created", len(NAMES), "users with prefix", rs.PREFIX)
elif cmd == "emails":
    for n in NAMES:
        print(n, email[n])
elif cmd == "check":  # check <name> <old|new>  (new = New-<name>-Pw-9)
    n, which = sys.argv_orig[2], sys.argv_orig[3]
    pw = load()[n] if which == "old" else f"New-{n}-Pw-{RUN}9"
    print(n, which, "SIGNS IN" if rs.signs_in(email[n], pw) else "refused")
elif cmd == "mail":  # mail <name>: count messages
    print(len(rs.mail_search(email[sys.argv_orig[2]])))
elif cmd == "cleanup":
    rs.cleanup(email)
elif cmd == "serve":

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path.startswith("/go/"):
                n = u.path[4:]
                msgs = rs.mail_search(email[n])
                msgs.sort(key=lambda m: m["Created"])
                link = rs.link_of(msgs[-1]["ID"])
                self.send_response(302)
                self.send_header("Location", link)
                self.end_headers()
                return
            if u.path == "/expire":
                ck = {}
                for part in (self.headers.get("Cookie") or "").split("; "):
                    k, _, v = part.partition("=")
                    ck[k] = v
                name = "sb-127-auth-token"
                v = ck.get(name)
                if not v or not v.startswith("base64-"):
                    body = f"no unsplit session cookie; names={sorted(k for k in ck if k.startswith('sb-'))}"
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(body.encode())
                    return
                obj = rs.b64json(v)
                obj["expires_at"] = int(time.time()) - 3600
                obj["refresh_token"] = "madeup" + "x" * 6
                nv = rs.b64set(obj)
                self.send_response(200)
                self.send_header(
                    "Set-Cookie",
                    f"{name}={nv}; Path=/; Max-Age=34560000; HttpOnly; SameSite=Lax",
                )
                self.end_headers()
                self.wfile.write(
                    b"session cookie edited: expires_at in the past, refresh_token made up"
                )
                return
            if u.path == "/names":
                ck = [
                    p.split("=")[0]
                    for p in (self.headers.get("Cookie") or "").split("; ")
                    if p.startswith("sb-")
                ]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(("\n".join(sorted(ck)) or "none").encode())
                return
            self.send_response(404)
            self.end_headers()

    http.server.ThreadingHTTPServer(("127.0.0.1", 3093), H).serve_forever()
