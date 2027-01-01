"""What an uploaded document may be, and the codes it is refused with (T206, KA-3).

`message` is English text for developers and logs; the web app translates the `code`.
Nothing here carries a file's name or text."""

from enum import StrEnum

MAX_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 30
MAX_CHARACTERS = 60_000
MAX_NAME_CHARACTERS = 200
MAX_DOCX_UNPACKED_BYTES = 50 * 1024 * 1024
MAX_DOCX_PARTS = 1_000
PARSE_TIMEOUT_SECONDS = 20.0
# Parser threads in the process; a third parse at once is refused at once (503).
PARSE_WORKERS = 2
# What Storage is told each type is (the bucket's own list in migration
# `documents_storage`
# holds exactly these four; a test reads the migration's row and sends one of each).
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
    "csv": "text/csv",
}
# After an upload is said to be finished the worker reads the bytes and decides the type
# by them; before, the name's extension (any case) decides only the type the upload is
# signed with.
EXTENSION_TYPES = {".pdf": "pdf", ".docx": "docx", ".txt": "txt", ".csv": "csv"}
# One upload in flight per business, and this many new ones a day (business time zone).
DAILY_UPLOAD_CAP = 50
# A PDF page with fewer letters than this has no text layer worth reading (a scan).
MIN_LETTERS_PER_PAGE = 20


class Refusal(StrEnum):
    FILE_EMPTY = "file_empty"
    FILE_TOO_LARGE = "file_too_large"
    FILE_TOO_LONG = "file_too_long"
    FILE_IS_IMAGE = "file_is_image"
    FILE_NO_TEXT = "file_no_text"
    FILE_ENCRYPTED = "file_encrypted"
    FILE_TYPE_UNSUPPORTED = "file_type_unsupported"
    FILE_UNREADABLE = "file_unreadable"


def refuse_before_upload(name: str, size: int) -> str:
    """The type an upload of `name` and `size` bytes is signed for. Raises
    `DocumentRefused` for a type we do not read, no bytes, or over `MAX_BYTES`."""
    _, dot, extension = name.rpartition(".")
    file_type = EXTENSION_TYPES.get(f"{dot}{extension}".lower())
    if file_type is None:
        raise DocumentRefused(Refusal.FILE_TYPE_UNSUPPORTED)
    if size == 0:
        raise DocumentRefused(Refusal.FILE_EMPTY)
    if size > MAX_BYTES:
        raise DocumentRefused(Refusal.FILE_TOO_LARGE)
    return file_type


_MESSAGES = {
    Refusal.FILE_EMPTY: "The file holds no text.",
    Refusal.FILE_TOO_LARGE: "The file is larger than 10 MB.",
    Refusal.FILE_TOO_LONG: "The file has more than 30 pages or 60,000 characters.",
    Refusal.FILE_IS_IMAGE: "The file is a picture; only text is read.",
    Refusal.FILE_NO_TEXT: "The PDF has no text layer (it is a scan or pictures).",
    Refusal.FILE_ENCRYPTED: "The file is protected by a password.",
    Refusal.FILE_TYPE_UNSUPPORTED: "The type of the file is not supported.",
    Refusal.FILE_UNREADABLE: "The file could not be read.",
}


class DocumentRefused(Exception):
    """The file is refused, with a stable code. Nothing is stored."""

    def __init__(self, code: Refusal) -> None:
        super().__init__(code.value)
        self.code = code
        self.message = _MESSAGES[code]
