// The shortest password the sign-up form accepts. It must match `auth.minimum_password_length` in
// `supabase/config.jsonc`: Auth checks the length only when a password is set, and both the form
// (`minLength`, the hint) and the sign-up action (before any call to Auth) use this number.
// `.length` counts UTF-16 code units, the same unit the browser's `minLength` counts.
//
// Its own file, not `actions.ts`: a `"use server"` file may export only async functions, and the
// client form needs the number too.
export const MIN_PASSWORD_LENGTH = 8;

// The longest password Auth accepts: its bcrypt limit, counted in UTF-8 bytes, not characters (a
// Hebrew letter is 2 bytes, so 36 Hebrew letters is the most). Auth refuses a longer one with a 400
// `validation_failed`; the sign-up action checks first and says so in its own words. Sign-in has no
// maximum, for the same reason it has no minimum. There is no `maxLength` on the field: it counts
// characters, not bytes.
export const MAX_PASSWORD_BYTES = 72;
