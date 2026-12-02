# ruff: noqa  (verifier scratch tool, kept as evidence of how the checks were driven)
import sys, time, re

RUN = sys.argv[1]
sys.argv = ["x", "--run", RUN, "--web", "127.0.0.1:3092"]
sys.path.insert(
    0,
    sys.argv
    and "/private/tmp/claude-501/-Users-giladmeidan-ai-recepcionist/18ad9c8f-9f7e-4c1a-a6af-e03adc0c16f0/scratchpad",
)
import real_stack_v as rs

email = f"{rs.PREFIX}five@example.com"
pw = "Pw-" + "x1y2z3w4v5u6t7s8"
rs.make_user(email, pw)
try:
    b = rs.Browser()
    rs.ask_for_link(b, email, "he")
    t0 = time.time()
    print("asked at", time.strftime("%H:%M:%S"), flush=True)
    msgs = rs.wait_mail(email, 1)
    link = rs.link_of(msgs[0]["ID"])
    while time.time() - t0 < 310:
        time.sleep(2)
    print(
        "opening after %.0f s at %s" % (time.time() - t0, time.strftime("%H:%M:%S")),
        flush=True,
    )
    (r, _, cookies), location = rs.open_link(b, link)
    print("auth verify redirect (masked):", rs.mask(location))
    print("callback status", r.status, "location", r.getheader("location"))
    for c in rs.cookie_attrs(cookies):
        print("Set-Cookie:", c)
    sess = [c for c in cookies if re.match(r"sb-\w+-auth-token(\.\d+)?=", c)]
    print("session cookies set or removed:", len(sess))
    print("jar after:", rs.session_cookie_names(b), "verifiers:", rs.verifier_names(b))
finally:
    rs.cleanup({"five": email})
