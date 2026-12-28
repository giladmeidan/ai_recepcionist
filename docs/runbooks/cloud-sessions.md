# This project on a Claude Code cloud machine

What a cloud session can do, tried on 2026-12-28 (T336) on the "Default" environment: 4 CPU, 15 GB memory, default ("trusted") network access.
The script never runs on the Mac or in CI.

## Use it

At the start of **every** session, from the repository (33 s on a new machine, 2 s when all is there):

```bash
sh scripts/cloud-setup.sh
```

It must end with `CLOUD SETUP: ready`; a `FAIL` line names what is missing. Then:

```bash
make setup && make up
```

- Why every session: files can be kept between sessions, but a running Docker and the reserved ports (54320 to 54329, so that no outgoing connection takes
  a port of the stack, T335) live in memory. Both must be there before `make up`.
- Optional, to have the images ready when a session starts: in the environment's settings, **Setup script**, one line. It runs one folder above the repository:

```bash
if [ -f ai_recepcionist/scripts/cloud-setup.sh ]; then sh ai_recepcionist/scripts/cloud-setup.sh --cloud; fi
```

- The clone is shallow and `make secrets` refuses that: run `git fetch --unshallow origin` once (3 s).
- A new Supabase CLI: `apps/api/tests/test_cloud_setup.py` fails until the script lists the new images, each with its digest on Docker Hub.
- The machine is temporary. Push after every step. Its database is its own and empty: no shared-stack rules, no slot to take.

## The trial

The results are being written: the trial is still running.
