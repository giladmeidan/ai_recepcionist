// The playground of a business, with no locale (`getPathname` adds it). `businessId` is a checked id; a
// chat's id goes in the query, so a reload shows the same chat.
export function playgroundPath(businessId: string): string {
  return `/businesses/${businessId}/playground`;
}

// The address of the relay that takes a message (`app/[locale]/businesses/[id]/playground/conversations/...`).
export function sendPath(businessId: string, conversationId: string): string {
  return `${playgroundPath(businessId)}/conversations/${conversationId}/messages`;
}

export const CHAT_PARAM = "chat";
