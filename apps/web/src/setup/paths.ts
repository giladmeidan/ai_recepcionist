// The setup screen of a business, with no locale (`getPathname` adds it), and the relay its answers go to.
export function setupPath(businessId: string): string {
  return `/businesses/${businessId}/setup`;
}

export function setupSendPath(businessId: string): string {
  return `${setupPath(businessId)}/messages`;
}
