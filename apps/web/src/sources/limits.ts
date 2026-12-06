// What the upload of a document is held to, as the API holds it (`modules/sources/limits.py`): the API decides, and
// these are for the words beside the button and for the check that spares a browser sending what will be refused.
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_FILE_MB = 10;
export const MAX_NAME_CHARS = 1000;
// What the file picker offers. The API reads the type from the bytes, never from the name.
export const ACCEPT = ".pdf,.docx,.txt,.csv";
