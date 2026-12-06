"""One upload in flight per business (T206 review S1). An upload reads up to 10 MB,
parses
it and sends it to Storage before its transaction opens, so a business may hold only one
of those at a time: the second gets 429 `upload_in_progress` at once. The set lives in
the process (a second API process has its own; the daily cap and the parse pool bound
the
rest)."""

import uuid

from aibos_api.core.errors import AppError, ErrorCode

RETRY_AFTER_SECONDS = "5"


class UploadGate:
    def __init__(self) -> None:
        self._busy: set[uuid.UUID] = set()

    def enter(self, business_id: uuid.UUID) -> None:
        if business_id in self._busy:
            raise AppError(
                ErrorCode.UPLOAD_IN_PROGRESS,
                429,
                "Another upload of this business is still being read.",
                headers={"Retry-After": RETRY_AFTER_SECONDS},
            )
        self._busy.add(business_id)

    def leave(self, business_id: uuid.UUID) -> None:
        self._busy.discard(business_id)

    def held(self, business_id: uuid.UUID) -> bool:
        return business_id in self._busy
