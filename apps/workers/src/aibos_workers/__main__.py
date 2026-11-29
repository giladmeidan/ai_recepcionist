"""`python -m aibos_workers`: one call into the process in `worker.py`."""

from aibos_workers.worker import main

if __name__ == "__main__":
    raise SystemExit(main())
