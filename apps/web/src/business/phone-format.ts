// A WhatsApp number as Meta gives it (`display_phone_number`: digits, with the country code and no "+") written for
// reading: "972501234567" as "+972 50-123-4567". Israeli mobile numbers and North American ones get their usual
// groups; any other number is "+" and its digits. A text that already has more than digits is Meta's own writing and is
// left as it is. Shown inside a left-to-right isolate, so a Hebrew page does not turn it round.
export function formatPhone(display: string): string {
  const text = display.trim();
  if (!/^\d+$/.test(text)) return text;
  if (text.startsWith("972") && text.length === 12) {
    return `+972 ${text.slice(3, 5)}-${text.slice(5, 8)}-${text.slice(8)}`;
  }
  if (text.startsWith("1") && text.length === 11) {
    return `+1 ${text.slice(1, 4)}-${text.slice(4, 7)}-${text.slice(7)}`;
  }
  return `+${text}`;
}
