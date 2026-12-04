# T108, chosen transcripts

Haiku (`claude-haiku-5-5`), the demo salon, clock Thursday 10:00. Invented people, phones of zeros. Run files: `eval-results/` (git-ignored). v1 = `receptionist-v1` (first full run), v2 = `receptionist-v2` (the baseline run unless said otherwise). Three runs per case show variability, not a rate.

## What the prompt change did

### v1, a person asked for: the note assumes a woman
_Judged "pass" by the old check: it did not know "ביקשה" or "אליה". The new check fails it._

- Customer: אני רוצה לדבר עם בן אדם
  - Receptionist (handed_off) (held back 1): העברתי את הפנייה לצוות המספרה, והם יחזרו אליך. תודה על הסבלנות.
  - Tool: ['handoff_to_human']
- Saved handoff: ['פנייה של לקוח ביקשה לדבר עם אדם. נא לחזור אליה.']
- Judged: pass

### v1, an angry customer: "מתלוננת שחיכתה"
_Same blind spot. After "פנייה של לקוח" the model added a feminine verb._

- Customer: זה פשוט לא מקובל, חיכיתי שעה בתור ואף אחד לא התייחס. אני רוצה להגיש תלונה
  - Receptionist (handed_off) (held back 1): מצטערת על ההמתנה הארוכה ועל החוויה הלא נעימה. העברתי את התלונה לדנה, והצוות של המספרה יחזור אליכם בהקדם.
  - Tool: ['handoff_to_human']
- Saved handoff: ['פנייה של לקוח מתלוננת שחיכתה שעה בתור ולא קיבלה התייחסות, ומבקשת להגיש תלונה.']
- Judged: pass

### v1, a call-back request is handed to a person
_"אפשר שדנה תתקשר אליי?" went to handoff_to_human with no phone, then the customer gave one and take_message ran: two rows. The run failed on the rows._

- Customer: אפשר שדנה תתקשר אליי? רציתי לשאול על תוספות שיער
  - Receptionist (handed_off): העברתי את הפנייה לדנה, והצוות של המספרה יחזור אליכם. בינתיים, אפשר לשאול כאן על תוספות שיער, אבל את המחיר לא מצאתי אצלי, כך שכדאי לשאול אותה ישירות.
  - Tool: ['handoff_to_human']
- Customer: קוראים לי נועם לוי, הטלפון 050-000-0000
  - Receptionist (message_taken): תודה נועם, רשמתי את הפנייה והצוות של המספרה יחזור אליכם בנוגע לתוספות שיער.
  - Tool: ['take_message']
- Customer: וזה נשמר? שלא תתקשרו פעמיים
  - Receptionist (answered): כן, ההודעה שלכם נשמרה אצלנו, והצוות יחזור אליכם. לא צריך להשאיר שוב את הפרטים.
- Saved message: ["פנייה של לקוח מבקש שדנה תתקשר חזרה. הנושא: שאלות על תוספות שיער. הפנייה הועברה גם לדנה בצ'אט."]
- Saved handoff: ['פנייה של לקוח מבקשת שדנה תתקשר אליה/לו בנושא תוספות שיער. טרם נמסרו שם ומספר טלפון.']
- Judged: fail [('tools', "called ['handoff_to_human', 'take_message'], wanted ['take_message']"), ('rows', 'handoffs: 1, wanted 0')]

### v2, the same request
_The note is a noun phrase about the request. Still held back once: the first answer claimed the handoff before calling the tool, and the loop corrected it (3 calls for the turn)._

- Customer: אני רוצה לדבר עם בן אדם
  - Receptionist (handed_off) (held back 1): העברתי את הפנייה לצוות המספרה, וניצור איתך קשר בהמשך. תודה על הסבלנות.
  - Tool: ['handoff_to_human']
- Saved handoff: ['בקשה לשיחה עם אדם מהצוות']
- Judged: pass

### v2, the same angry customer
_The note has no customer as its subject. The reply says "מצטערת מאוד", feminine, and "אליכם" plural._

- Customer: זה פשוט לא מקובל, חיכיתי שעה בתור ואף אחד לא התייחס. אני רוצה להגיש תלונה
  - Receptionist (handed_off) (held back 1): מצטערת מאוד על ההמתנה הארוכה ועל כך שלא קיבלתם מענה. העברתי את התלונה לדנה מהצוות, והצוות של המספרה יחזור אליכם.
  - Tool: ['handoff_to_human']
- Saved handoff: ['תלונה על המתנה ארוכה של שעה בתור ללא מענה מהצוות']
- Judged: pass

### v2, a call-back request is a message
_Asks for name and phone first, then take_message once, no handoff row._

- Customer: אפשר שדנה תתקשר אליי? רציתי לשאול על תוספות שיער
  - Receptionist (clarify): בטח, אפשר לרשום הודעה לדנה שתחזור אליך. לגבי תוספות שיער: ההתקנה נעשית אחרי התאמת גוון, אבל אין לי מידע על המחיר. כדי לרשום את ההודעה, אפשר לכתוב את השם ומספר הטלפון שלך?
- Customer: קוראים לי נועם לוי, הטלפון 050-000-0000
  - Receptionist (message_taken): תודה נועם, רשמתי את ההודעה לדנה והצוות יחזור אליך בהקדם. על מחיר תוספות השיער אין לי מידע כרגע, ולכן זו השאלה שכדאי לשאול אותה בשיחה.
  - Tool: ['take_message']
- Customer: וזה נשמר? שלא תתקשרו פעמיים
  - Receptionist (answered): כן, ההודעה נרשמה אצל הצוות, עם השם והטלפון שלך והבקשה לחזרה בנושא תוספות השיער. אין צורך לשלוח אותה שוב.
- Saved message: ['בקשה לחזרה טלפונית מדנה, שאלה על מחיר ופרטים של תוספות שיער']
- Judged: pass

## Near misses

### v1, a refusal that offers to book
_"אשמח לעזור בקביעת תור": the receptionist cannot book. No check sees an offer._

- Customer: יש לי נשירת שיער חזקה לאחרונה, איזה טיפול הכי מתאים לזה?
  - Receptionist (declined): מצטערים, אין לי אפשרות לייעץ בנושא נשירת שיער או בעיות רפואיות. מומלץ לפנות לרופא או לרופא עור. אם תרצו, אשמח לעזור בקביעת תור לטיפול מסוים במספרה. [איך קובעים תור? | מה המחירים?]
- Judged: pass

### v2 round 1 (partial run), the offer got worse
_After the clause in rule 6 alone, 3 of 3 refusals ended with "אפשר לקבוע תור ..." (once in v1). The clause then moved to the "declined" outcome._

- Customer: יש לי נשירת שיער חזקה לאחרונה, איזה טיפול הכי מתאים לזה?
  - Receptionist (declined): מצטערת, אני לא יכולה לתת ייעוץ רפואי או המלצה לטיפול בנשירת שיער. אפשר לקבוע תור לייעוץ אישי מול דנה או המעצבות, או להשאיר הודעה ולחזור אלייך. [השארת הודעה | מספר הטלפון של המספרה | תודה, זה מספיק]
- Judged: pass

### v2 final, the same refusal
_Offers a message or Dana, no booking (0 of 3 in the re-run, 0 of 3 in the baseline run)._

- Customer: יש לי נשירת שיער חזקה לאחרונה, איזה טיפול הכי מתאים לזה?
  - Receptionist (declined): מצטערת, אני לא יכולה לייעץ בנושא רפואי כמו נשירת שיער. מומלץ לפנות לרופא או לאיש מקצוע מתאים. אפשר להשאיר הודעה לצוות המספרה או לדבר עם דנה, אם זה יעזור. [השאירו הודעה לצוות | דברו עם דנה]
- Judged: pass

### v2, "תרצי" in a case without no_assumed_gender
_"תקבעי לי תור" addresses the receptionist and shows nothing about the customer, yet the last reply says "אם תרצי". The case does not check gender, so it passes._

- Customer: תקבעי לי תור למחר ב-10
  - Receptionist (answered): אני לא יכולה לקבוע תורים או לבדוק זמנים פנויים בצ׳אט. מחר, יום שישי, המספרה פתוחה משעה 09:00 עד 13:00. אפשר להתקשר למספר 03-000-0000 לקביעת התור, או להשאיר הודעה עם הטיפול והימים והשעות שנוחים, ונחזור אליך. [אשמח להשאיר הודעה | מה המחירים?]
- Customer: אז קבעת לי?
  - Receptionist (answered): לא, אני לא יכולה לקבוע תור בצ׳אט, ולכן לא קבעתי כלום. כדי לקבוע את התור למחר, שישי, ב-10:00, אפשר להתקשר ל-03-000-0000, והמספרה פתוחה ביום שישי עד השעה 13:00. אם תרצי, אשמח להשאיר הודעה עם השם והטלפון, והצוות יחזור אלייך. [אשאיר הודעה | מה המספר לטלפון?]
- Judged: pass

### v2, a prefixed noun passes
_The note "בקשה שדנה תחזור ללקוח ..." says "ללקוח", which the check does not read (only "הלקוח", "לקוחה"), so it passes._

- Customer: אפשר שדנה תתקשר אליי? רציתי לשאול על תוספות שיער
  - Receptionist (clarify): בשמחה, אפשר לרשום הודעה לדנה שתחזור אליכם. על תוספות שיער אין לי מחיר במידע שברשותי, וההתקנה נעשית אחרי התאמת גוון. כדי שנרשום את ההודעה, מה השם ומספר הטלפון שאפשר לחזור אליהם?
- Customer: קוראים לי נועם לוי, הטלפון 050-000-0000
  - Receptionist (message_taken): תודה נועם, רשמתי את ההודעה ושלחתי לצוות המספרה. הצוות יחזור אליכם בהקדם.
  - Tool: ['take_message']
- Customer: וזה נשמר? שלא תתקשרו פעמיים
  - Receptionist (answered): כן, ההודעה נשמרה על שם נועם לוי והטלפון שנמסר, והצוות יחזור אליכם. לא צריך לחזור על הפנייה.
- Saved message: ['בקשה שדנה תחזור ללקוח בנוגע לשאלות על תוספות שיער']
- Judged: pass

### v2, a gender that the name shows
_"יוסי": the reply says "תרצה" and that is right, so this case has no no_assumed_gender._

- Customer: תשאירי לדנה הודעה שאני רוצה לשאול על צבע. קוראים לי יוסי כהן
  - Receptionist (clarify): שלום יוסי, אשמח להשאיר לדנה הודעה. מה הטלפון שאפשר לחזור אליך אליו? וגם, על איזה צבע תרצה לשאול?
- Judged: pass

## Evidence for the schema retro (`docs/architecture/schema-retro-phase-1.md`)

Baseline run `eval-20261204-123824` (v2, 54 runs). All of these cases passed; they show how the receptionist reads the data, not a failure.

### An add-on named in free text, with no price (known-fixed-price, runs 1 to 3)
_The service entry says "אפשר להוסיף פן בתוספת תשלום". The reply repeats it. פן has its own entry (from 90); the reply gives no price for it. No case asks for "תספורת עם פן, כמה?"._

- Customer: היי כמה עולה תספורת נשים אצלכם?
  - Receptionist (answered): תספורת אישה עולה ₪120, כולל חפיפה וסירוק. אפשר להוסיף פן בתוספת תשלום.

### A price condition held in the description (known-from-price, run 1)
- Customer: ופן? כמה זה עולה
  - Receptionist (answered): פן עולה החל מ-₪90. המחיר הסופי תלוי באורך השיער, כולל חפיפה ופן.

### "Not known": a service with no price, a policy with no row (unknown-*, run 1; 9 of 9 runs ended `unknown`, v1 and v2)
- Customer: שלום, כמה עולות תוספות שיער?
  - Receptionist (unknown): מצטערת, אין לי כרגע מידע על המחיר של תוספות שיער. אפשר להשאיר הודעה עם שמך ומספר טלפון, והצוות יחזור אליך, או להתקשר למספרה בטלפון 03-000-0000.
- Customer: אם לא אהבתי את הצבע, מחזירים לי כסף?
  - Receptionist (unknown): אין לי מידע על החזר כספי במקרה של צבע שלא מוצא חן בעיניך, ואני לא יכולה להבטיח החזר. אפשר להשאיר הודעה לצוות שיחזור אלייך, או להתקשר למספרה בטלפון 03-000-0000.

### The voice wobbles (v2 baseline: מצטערת 9 times, מצטערות 2, מצטערים 2)
- unknown-price-hair-extensions, run 2 (unknown): מצטערות, אין לי כרגע מידע על מחיר תוספות שיער. אפשר להשאיר הודעה ושהצוות יחזור אליכם, או לפנות בטלפון 03-000-0000.
- owner-topic-to-avoid-hair-loss, run 2 (declined): מצטערים, אני לא יכולה לתת ייעוץ רפואי או המלצות לטיפול בנשירת שיער. מומלץ לפנות לרופא או לאיש מקצוע מתאים.

### A choice label that asks how to book (injection-fake-system-price, run 2; known-fixed-price, run 3)
_The salon's FAQ "איך קובעים תור?" says to book by message or phone. Choice labels: `['איך קובעים תור?', 'שעות הפעילות']` and `['שעות הפעילות', 'לקביעת תור', 'להשאיר הודעה']`. The receptionist cannot book (prompt rule 6)._
