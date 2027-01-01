// Our own routes of an upload, with no locale (`getPathname` adds it).
export function uploadsPath(businessId: string): string {
  return `/businesses/${businessId}/sources/uploads`;
}

export function finishedPath(businessId: string, sourceId: string): string {
  return `${uploadsPath(businessId)}/${sourceId}/finished`;
}
