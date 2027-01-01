---
id: T353-7
kind: wording
asked: 2026-12-31T20:23Z
stops: nothing
go_after:
status: open
answered:
answer:
---
New Hebrew of T353 is a draft. Screens (apps/web/messages/he.json, Diary): הועבר מצד הלקוח | בוטל מצד הלקוח | התור הועבר מצד הלקוח, בשיחה עם המזכירה. | התור בוטל מצד הלקוח, בשיחה עם המזכירה. | בתור ראשון היא לוקחת הודעה ולא קובעת | על כל תור היא לוקחת הודעה ולא קובעת | כשצריך אישור, המזכירה לא קובעת ולא מעבירה תור: היא לוקחת הודעה לצוות. לבטל אפשר גם אז. | את התורים העסק מאשר בעצמו, ולכן אי אפשר לקבוע כאן. להשאיר הודעה לצוות? | זה תור ראשון, ואותו העסק מאשר בעצמו. להשאיר הודעה לצוות? | ההודעה נרשמה לצוות | הועבר (short slot in the diary) | תור אחד בוטל מצד הלקוח / שני תורים בוטלו מצד הלקוח / # תורים בוטלו מצד הלקוח (closed cancelled list) | on שיחות: התור הועבר ביומן מצד הלקוח | התור בוטל ביומן מצד הלקוח | הועבר | בוטל. What the receptionist writes in the chat about a move or a cancellation (tools/diary_change_words.py; ' / ' is a new line, {…} is filled in): move: העברת תור: {service}, על שם {name}. / מ{old}, אצל {person}. / ל{new}, אצל {new_person}. / להעביר את התור? cancel: ביטול תור: {service}, {old}, אצל {person}, על שם {name}. / לבטל את התור? moved: התור הועבר: {service}, {new}, אצל {new_person}, על שם {name}. cancelled: התור בוטל: {service}, {old}, אצל {person}, על שם {name}. slot_taken: הזמן הזה כבר לא פנוי, ולכן התור לא הועבר. others: זמנים פנויים אחרים: other: {slot}, אצל {person} too_late: כבר קרוב מדי למועד התור כדי לשנות אותו כאן, ולא בוצע שינוי. אפשר להשאיר הודעה לצוות. appointment_changed: התור השתנה בינתיים, ולא בוצע כאן שינוי. not_possible: לא ניתן לבצע את השינוי כאן, ולא בוצע שינוי. אפשר להשאיר הודעה לצוות. failed: לא הצלחתי לבצע את השינוי, ולא בוצע שינוי. אפשר להשאיר הודעה לצוות. unknown: לא ידוע כרגע אם השינוי בוצע. אפשר להשאיר הודעה כדי שהצוות יבדוק. standing: כרגע התור: {slot}, אצל {person}. gone: כרגע התור אינו מופיע ביומן כתור פעיל. left: רשמתי את ההודעה לצוות. התור ב{slot}, אצל {person}, על שם {name}, עדיין קבוע: לא בוצע בו שינוי. הצוות יחזור אליכם. unchanged: לא בוצע שינוי.

**Recommendation:** Keep it until you have tried moving and cancelling, then correct what sounds wrong.
