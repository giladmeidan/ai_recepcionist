import type { Role } from "../api/businesses";

// A category or a role is shown by its label from the catalogue, looked up by code in a fixed map:
// never the raw code as text. `Record<Role, ...>` makes `tsc` fail when the contract gains a role
// that has no label here. (Categories use the code itself as the key under `Categories.*`.)
export const ROLE_LABEL_KEY = {
  owner: "roleOwner",
  administrator: "roleAdministrator",
  operator: "roleOperator",
  viewer: "roleViewer",
} as const satisfies Record<Role, `role${string}`>;

// Which controls a page draws for a role (ADR-022). It decides nothing: the API checks the role again on
// every call, and a role that changed since the page was drawn gets its 403.
export const canEdit = (role: Role) => role === "owner" || role === "administrator";
// Who books by hand in our diary (T349): everyone but a viewer.
export const canBook = (role: Role) => role !== "viewer";
export const canPublish = (role: Role) => role === "owner";
