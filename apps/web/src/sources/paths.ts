// The relay a document is posted to, with no locale (`getPathname` adds it).
export function uploadPath(businessId: string): string {
  return `/businesses/${businessId}/sources/files`;
}
