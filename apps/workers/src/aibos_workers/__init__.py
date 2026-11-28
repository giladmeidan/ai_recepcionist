"""AI Business OS job-queue worker (ADR-001, ADR-016).

`sample` holds the sample job and `worker` the handler table, `run` and the process
(`python -m aibos_workers`). The job queue itself (port, fake, adapter) is
`aibos_api.core.jobs`.
"""

__version__ = "0.0.0"
