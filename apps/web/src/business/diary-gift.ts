// What the gift's page works out by itself (T373). The API alone counts and suggests; this checks a form before it is
// sent and puts two of the API's numbers into words.

export const VISITS = [3, 4, 5, 6, 7, 8, 9, 10] as const;
// As the API: one line of at most 60 characters.
export const GIFT_LENGTH = 60;

export const visitsOf = (value: string): number | null =>
  VISITS.find((n) => `${n}` === value) ?? null;

// The fields a save would be refused for.
export function giftProblems(visits: string, gift: string): ("visits" | "gift")[] {
  const words = gift.trim();
  const bad: ("visits" | "gift")[] = [];
  if (visitsOf(visits) === null) bad.push("visits");
  // By code points, as the API counts them.
  if (words === "" || [...words].length > GIFT_LENGTH || /[\r\n]/.test(words)) bad.push("gift");
  return bad;
}

// The three settings of a rule as one string: what a page started from, and what is stored when it saves. The customers
// in the middle are no setting.
export const ruleKey = (rule: {
  visits: number | null;
  gift: string | null;
  on: boolean;
}): string => JSON.stringify([rule.visits, rule.gift, rule.on]);

// The median gap in the words a person would use: weeks when it is about whole ones.
export function gapOf(days: number): { unit: "weeks" | "days"; count: number } {
  const weeks = Math.round(days / 7);
  return weeks > 0 && Math.abs(days - weeks * 7) <= 1
    ? { unit: "weeks", count: weeks }
    : { unit: "days", count: days };
}

// About how many months a returning customer takes to reach `visits`; null when it is under one.
export function monthsUntil(visits: number, gapDays: number): number | null {
  const months = Math.round((visits * gapDays) / 30.4);
  return months >= 1 ? months : null;
}
