import en from "../../messages/en.json";
import he from "../../messages/he.json";
import type { AppLocale } from "./locale";

// The catalogues imported directly, for the files that render outside the next-intl provider
// (global-not-found and global-error).
export const catalogues: Record<AppLocale, typeof he> = { he, en };
