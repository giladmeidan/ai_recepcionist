import type { Category, Role } from "../api/businesses";

// A category or a role is shown by its label from the catalogue, looked up by code in a fixed map:
// never the raw code as text. `Record<Role, ...>` makes `tsc` fail when the contract gains a role
// that has no label here. (Categories use the code itself as the key under `Categories.*`.)
export const ROLE_LABEL_KEY = {
  owner: "roleOwner",
  administrator: "roleAdministrator",
  operator: "roleOperator",
  viewer: "roleViewer",
} as const satisfies Record<Role, `role${string}`>;

export type RoleLabelKey = (typeof ROLE_LABEL_KEY)[Role];
export type { Category, Role };
