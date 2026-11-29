// The shortest password the sign-up form accepts. It must match `auth.minimum_password_length` in
// `supabase/config.jsonc`: Auth checks the length only when a password is set, and both the form
// (`minLength`, the hint) and the sign-up action (before any call to Auth) use this number.
// `.length` counts UTF-16 code units, the same unit the browser's `minLength` counts.
//
// Its own file, not `actions.ts`: a `"use server"` file may export only async functions, and the
// client form needs the number too.
export const MIN_PASSWORD_LENGTH = 8;
