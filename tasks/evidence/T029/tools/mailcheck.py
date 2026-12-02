#!/usr/bin/env python3
"""Print the (token-masked) messages in Mailpit for a recipient prefix.

usage: mailcheck.py <prefix> [--wait S]
"""

import json
import re
import sys
import time
import urllib.parse
import urllib.request

prefix = sys.argv[1]
wait = float(sys.argv[sys.argv.index("--wait") + 1]) if "--wait" in sys.argv else 0
base = "http://127.0.0.1:54324/api/v1"


def get(p):
    return json.load(urllib.request.urlopen(base + p))


t0 = time.time()
while True:
    d = get("/search?query=" + urllib.parse.quote(f'to:"{prefix}"'))
    if d["messages_count"] or time.time() - t0 > wait:
        break
    time.sleep(0.2)
found = f"{d['messages_count']} (found after {time.time() - t0:.1f}s)"
print(f'messages for to:"{prefix}": {found}')


def mask(text):
    return re.sub(r"token=pkce_[^&\"\s]+", "token=pkce_<token>", text)


for m in d["messages"]:
    full = get("/message/" + m["ID"])
    print("SUBJECT:", full["Subject"], "| TO:", [t["Address"] for t in full["To"]])
    print("TEXT:\n" + mask(full["Text"]).strip())
    for u in dict.fromkeys(re.findall(r"https?://[^\"\s<>)]+", full["HTML"])):
        u = mask(u.replace("&amp;", "&"))
        if "/verify" in u:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)
            print("LINK:", u)
            print("DECODED redirect_to:", q.get("redirect_to", [None])[0])
