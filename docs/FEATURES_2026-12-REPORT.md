# Features report, December 2026

15 features, each on its own branch and pull request. Nothing is merged. The bot was not
restarted. Each PR was tested on its own branch: the full test suite (`pytest -q`) and the chat
simulator with the real local model (`tools/chat_sim.py --file tests/chat_scenarios.txt`).

## What you need to do (Monday)

1. **Merge ONE pull request: #114** ("All December features together"). It holds all 15 PRs
   below, with the conflicts between them already fixed and tested. Then close #99 to #113
   (their code is inside #114).
   - Why not one by one: each PR merges cleanly on its own, but after #105 is merged, 7 others
     (#106 to #112) conflict on GitHub (they add lines at the same places). If you still want
     to merge them one by one, tell me after each conflict and I will rebase the next one.
2. **Restart the bot from the tray** (right-click the tray icon, Restart). The bot only loads new
   code after a restart.
3. Paste `botfather-commands.txt` into BotFather (`/setcommands`) so `/review`, `/habit`, `/quiz`
   and `/triage` show in the menu. They work without this too.
4. Do the Telegram tests: each feature section below has numbered steps. Only you can do these
   (they need the real bot, your real notes and Telegram).
5. Tell me which commands to hide (see `/usage`, feature 3) and anything that looked wrong.

## Test status (re-run 2026-12-20/21, after you came back)

Everything I can test without you, re-run on every PR branch as it is on GitHub now:

| PR | Feature | Full test suite | Chat simulator (real local AI) | Live check (real local AI) |
|---|---|---|---|---|
| #99 | Examples shown line | ✅ 1048 passed | ✅ 25/25 | ✅ 3 on-screen prompts went to Examples shown, not key points |
| #100 | Remove "Focus next week" | ✅ 1043 passed (3 old tests removed) | ✅ 25/25 | — |
| #101 | `/usage` never-used list | ✅ 1047 passed | ✅ 25/25 | — |
| #102 | Notes read in a thread (audit #3) | ✅ 1047 passed | ✅ 25/25 | — |
| #103 | `open_actions` one pass (audit #6) | ✅ 1047 passed | ✅ 25/25 | — |
| #104 | Remove 4 unused functions (audit #7) | ✅ 1046 passed | ✅ 25/25 (first re-run showed 24 PASS, 0 FAIL; full output not kept; second re-run 25/25) | — |
| #105 | `/review` | ✅ 1050 passed | ✅ 25/25 | — |
| #106 | `/habit` (with one habit at a time) | ✅ 1050 passed | ✅ 25/25 | — |
| #107 | Web article → note | ✅ 1055 passed | ✅ 25/25 | ✅ a Wikipedia article became a note (3 key points, 1 to-do) |
| #108 | `/quiz` | ✅ 1050 passed | ✅ 25/25 | ✅ "How long should your first break be?" 20 / 10 / 5 minutes, right = 5 |
| #109 | `/triage` | ✅ 1048 passed | ✅ 25/25 | — |
| #110 | One normal to-do per reel | ✅ 1046 passed | ✅ 25/25 | ✅ a reel with 3 ideas gave 1 normal to-do + 1 other idea |
| #111 | Time for picks | ✅ 1048 passed | ✅ 25/25 | — |
| #112 | Auto lookups | ✅ 1060 passed | ✅ 25/25 | ✅ the Strix README became 5 clear lines |
| #113 | This report (docs only) | ✅ 1046 passed | not needed (no code) | — |
| #114 | **All of the above together** | ✅ 1078 passed | ✅ 25/25 | ✅ all 4 live checks above, on the combined code |

**Failed:** nothing.

**Found and fixed while re-testing:**
- The merge conflicts between the PRs (see step 1 above). While joining them I also fixed 4
  spots where a simple "keep both" would have been wrong: the `/start` help text (3 copies of
  the same lines), the list of scheduled jobs, the `/week` row in the README, and one test.
  No test caught the help-text one, so I checked the combined code by hand for repeated
  commands, handlers and functions: none left.
- PR #102's own text says 1046 tests; the right number is 1047.

**Not tested by me (needs you):** anything in real Telegram (buttons, messages, the menu), your
real notes folder (I never open it), the evening habit message at 20:00 and the picks reminder at
the time you choose (they need the real bot running), and Google Drive being slow (#102).

## Summary

| # | Feature | PR |
|---|---|---|
| 1 | Examples shown line | #99 |
| 2 | Remove "Focus next week" | #100 |
| 3 | `/usage` lists never-used commands | #101 |
| 4 | Notes read in a thread (audit #3) | #102 |
| 5 | `open_actions` one pass (audit #6) | #103 |
| 6 | Remove 4 unused functions (audit #7) | #104 |
| 7 | `/review` old notes, Keep or Drop | #105 |
| 8 + 14 | `/habit`: one habit, 7-day check | #106 |
| 9 | Web article link → note | #107 |
| 10 | `/quiz` from saved notes | #108 |
| 11 | Auto lookups for 🔗 actions | #112 |
| 12 | `/triage` 10 at a time | #109 |
| 13 | One normal to-do per new reel | #110 |
| 15 | Time for picks (`/week`) | #111 |
| all | All of the above together | #114 |

The test counts differ because each branch adds its own tests to the same base of 1046.

---

## 1. Examples shown (PR #99)

**What it does:** Text that is only shown on screen and never spoken (sample prompts, tool
names flashed on screen) no longer becomes key points. It goes on one line under a new
`## Examples shown` heading: `a; b; c`. The Telegram reply shows `🖼 Examples shown: ...`.
An item the speaker does say stays out of the examples. A key point made mostly of examples is
removed.

**Tests:** 2 new tests. Full suite 1048 passed. Simulator 25/25. Live check with qwen3:8b: three
sample prompts on screen went to Examples shown, not key points.

**Risks:** The AI decides what is "only on screen". On a non-English reel the transcript words do
not match the English examples, so the check that drops spoken items does less there.

**Telegram test:**
1. Restart the bot from the tray.
2. Send a reel that shows example prompts or a list on screen that the speaker does not read out.
3. The reply has a `🖼 Examples shown:` line, and Key points do not repeat those items.
4. `/note 1` (after `/notes`) shows the Examples shown line.

---

## 2. Remove "Focus next week" (PR #100)

**What it does:** The weekly review no longer has the "🎯 Focus next week" list. The
"⭐ Pick 3 for this week" buttons right after the review replace it, so there is one plan.

**Tests:** 3 old focus tests removed with the code; the review test now checks there is no
focus list and that the Pick 3 message follows. 1043 passed. Simulator 25/25.

**Risks:** None known.

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/weekly`.
3. The review shows stats, done this week, due soon and old actions to skip, but no
   "🎯 Focus next week".
4. A second message "⭐ Pick 3 for this week" with buttons follows.

---

## 3. Hide unused commands: `/usage` (PR #101)

**What it does:** `/usage` now ends with "😴 Never used (N), candidates to hide:" and the list
of commands you never used since counting started.

**Why not hidden yet:** the counts are in the private state file, which I must not read. You can
now see the list and tell me which commands to remove from the help text and BotFather list.

**Tests:** 1 new, 1 extended. 1047 passed. Simulator 25/25.

**Risks:** None. Nothing is removed.

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/usage`. Below the counts is the never-used list.
3. Send one of them (for example `/tags`), then `/usage` again. It moves into the counts.
4. Tell me which ones to hide.

---

## 4. Audit #3: notes read in a thread (PR #102)

**What it does:** Commands that read every note (`/todo`, `/nudge`, Done / Another one, `/week`,
`/reminders`, `/stats`, reminders, button presses) now read them in a background thread. While
Google Drive syncs, the bot keeps answering other messages.

**Tests:** 1 new test (the nudge reads notes off the main thread). 1046 passed. Simulator 25/25.

**Risks:** Low; no logic changed. Not changed: the weekly review text, because PR #100 edits that
same line. It runs once a week. It can move to a thread after both are merged.

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/todo`, `/nudge`, tap ✅ Done or 🔁 Another one, `/week`, `/reminders`, `/stats`.
   All answer as before.
3. Optional: while Drive is syncing, send `/todo` and quickly `/usage`. `/usage` answers at once.

---

## 5. Audit #6: `open_actions` in one pass (PR #103)

**What it does:** Counting repeated action texts was O(n²) (work grows with the square of the
number of actions). It is now one pass. Action ids stay exactly the same.

**Tests:** 1 new test pins the ids of a repeated action. 1047 passed. Simulator 25/25.

**Risks:** None known. Not done: passing one list through the daily brief instead of reading the
notes about 5 times (the bigger half of the audit item).

**Telegram test:**
1. Restart the bot from the tray.
2. `/todo`: same list and numbers as before. `/done N` ticks the right item.

---

## 6. Audit #7: remove 4 unused functions (PR #104)

**What it does:** Deletes `limit_actions`, `github_get`, `meaning_search` and `note_actions`
(no callers outside tests). Their tests now call the real functions, so nothing lost coverage.

**Tests:** 1046 passed. Simulator 25/25.

**Risks:** None.

**Telegram test:** nothing changes. After a restart, `/search strix`, `/todo` and a reel work as before.

---

## 7. `/review` old notes (PR #105)

**What it does:** `/review` shows your oldest notes that still have open actions, one at a time,
5 per round. Each card: title, how old, summary, open actions, and three buttons:
- ✅ Keep: the actions stay; the note comes back for review after 30 days.
- 🗑 Drop: all its open actions are skipped (`/undocleanup` puts them back).
- ⏹ Stop.
After the 5th: "🏁 Round done. Send /review for 5 more old notes."

**Tests:** 4 new tests. 1050 passed. Simulator 25/25 PASS.

**Risks:** Several Drops in a row add to one undo list, so `/undocleanup` puts them all back
(this is how the other Drop buttons work too). After a bot restart, the buttons of an old
`/review` message say "This review is old".

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/review`. You see "🗂 Review 1/5" with your oldest note that has open actions.
3. Tap ✅ Keep. The next note comes.
4. Tap 🗑 Drop on one. It says how many actions were dropped. `/todo` no longer has them.
5. Send `/undocleanup`. They are back.
6. Send `/review` again: the kept note is not shown again.

---

## 8 + 14. `/habit`: one habit at a time, 7-day check (PR #106)

**What it does:** Feature 14 is folded in here: only one habit is active at a time.
- `/habit` with no habit: buttons with your open 🧠 habit actions (top 6). Tap ONE.
- Each evening at 20:00 (`HABIT_TIME` in `.env`, or `off`) the bot asks "Did you do it today?":
  ✅ Did it today / ❌ Not today / 🔁 Change habit. It asks once a day, and only if you did not
  answer yet.
- After 7 days: "You did it N of 7 days. What now?" ✅ It's a habit now (ticks it done),
  🔁 One more week, or 🗑 Drop it (`/undocleanup` puts it back). Then it offers the next habit.
- Picking another habit replaces the current one.

**Tests:** 4 new tests, 1 updated. 1050 passed. Simulator 25/25 PASS.

**Risks:** The evening check uses the PC clock's date (like the rest of the to-do code). If the PC
is off at 20:00, the check is sent when it is back on that same day; never for an old day.

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/habit`. Tap one habit. It shows "🧠 Your habit, day 1/7".
3. Tap ✅ Did it today. It shows "💪 Done ... Day 1/7, done 1 of 1 days."
4. Send `/habit` again: the Yes / Not today buttons are gone for today.
5. At 20:00 on another day you get the evening question.
6. Optional: 🔁 Change habit shows the list again.

---

## 9. Web article links → notes (PR #107)

**What it does:** A message that is **only a link** to any other web page (blog, docs, news)
becomes a note. The bot reads the page once (no login, no cookies). It keeps the article text
without menus and scripts, and the local AI makes a normal note. The page text is kept in the
note, so `/redo fast` works. A link inside a sentence stays a chat message. If the page can't be
read (error, login wall, a file, or text only shown by JavaScript), the bot says why and saves
nothing.

**Tests:** 7 new tests (page text, 3 error cases, saved note, routing). 1055 passed. Simulator
25/25 PASS. Live check: a public Wikipedia article became a note with 3 clear key points and one action.

**Risks:** Pages that build their text with JavaScript give "almost no text". Many news sites
need a login. Every plain non-video link you paste now makes a note (before, it went to chat).

**Telegram test:**
1. Restart the bot from the tray.
2. Send only this: `https://en.wikipedia.org/wiki/Pomodoro_Technique`
3. You see "Reading the page ⏳ Making the note...", then a normal note reply.
4. Send `what does https://example.com say?` → it is a chat answer, not a note.
5. Send a link to a page that needs a login → "❌ ... so I made no note".

---

## 10. `/quiz` from saved notes (PR #108)

**What it does:** `/quiz` picks a random note saved 3 or more days ago that has 2 or more key
points. The local AI writes one multiple-choice question (A / B / C). Tap an answer: ✅ or ❌,
the right answer, one line why, and the note it came from (`/note 1` opens it). 🧩 Next question
asks another. The options are shuffled in code, so the right answer is not always A.

**Tests:** 4 new tests (note choice, shuffle keeps the answer, 5 bad AI answers rejected, full
flow). 1050 passed. Simulator 25/25 PASS. Live check with qwen3:8b: the first prompt sometimes
gave three true options, so the prompt now asks for one fact with two false options. After
that: "How long is the break after four rounds of work?" with 20 to 30 minutes / 5 / 15.

**Risks:** A question takes the AI some seconds. If the AI gives a broken answer the bot says
"Try /quiz again".

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/quiz`. Wait for "🧩 ..." with A, B, C.
3. Tap an answer. You see ✅ Right! or ❌ Not quite, the answer, why, and "📝 From: ...".
4. Send `/note 1`: it opens that note.
5. Tap 🧩 Next question.

---

## 11. Auto lookups for 🔗 actions (PR #112, built on #107)

**What it does:** When the nudge (`/nudge`, the morning nudge, or 🔁 Another one) shows a 🔗
"look up / set up" action whose note has a page link for that tool, the bot reads the page. For
a GitHub repo it reads the README. The local qwen3:8b sums it up in about 5 lines, then asks
✅ Try it / 🗑 Drop it.
- Try it: the action becomes 🔥 high priority, with a ✅ Done button for when you tried it.
- Drop it: skipped (`/undocleanup` puts it back).
- Nothing is marked done without your tap.
- No page link (only the reel): no lookup message. A page that can't be read: it says so.

**Privacy:** only the page address leaves the PC (one request). The summary is made locally.

**Tests:** 5 new tests. 1060 passed. Simulator 25/25 PASS. Live check: the Strix repo README became
5 clear lines (what it is, what it does, install command, free, needs an API key and Docker).

**Risks:** The lookup adds some seconds after the nudge (the nudge itself is sent first). It
uses the Resources line whose name is in the action; if that line has no link, there is no lookup.

**Telegram test:**
1. Merge #107 first, then #112. Restart the bot from the tray.
2. Send `/nudge` until a 🔗 action shows (or 🔁 Another one).
3. If its note has a link for that tool, a second message "🔎 I looked it up: ..." follows with
   up to 5 lines and the link.
4. Tap ✅ Try it: "🔥 Good. It is now high priority" with a ✅ Done button. `/todo` shows it with 🔥.
5. On another one, tap 🗑 Drop it, then `/undocleanup` to put it back.

---

## 12. `/triage` (PR #109)

**What it does:** `/triage` shows your 10 oldest open actions (with their age in days). Each has
three buttons:
- ✅ Do: 🔥 high priority, so the nudge and `/todo` put it first.
- ⏳ Later: stays on the list, not shown in `/triage` for 30 days.
- 🗑 Drop: skipped (`/undocleanup` puts it back).
The list updates in place (`→ 🔥 Do soon`, `→ ⏳ Later`, `→ 🗑 Dropped`). ➡️ Next 10 shows
the next ones.

**My reading of "Do":** I made Do = "do it soon" (high priority), not "done". Done stays a
separate tap (`/done`, or Done on the nudge), so nothing is ticked by mistake.

**Tests:** 2 new tests. 1048 passed. Simulator 25/25 PASS.

**Risks:** After a restart, buttons of an old `/triage` message say "This list is old".

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/triage`. You see 10 actions, oldest first, each with ✅ Do / ⏳ Later / 🗑 Drop.
3. Tap Do on 1, Later on 2, Drop on 3. The lines show what you chose; their buttons go away.
4. `/todo`: item 1 is now 🔥; item 3 is gone. `/undocleanup` brings 3 back.
5. Tap ➡️ Next 10. The next 10 come, without the ones already shown.

---

## 13. Stop the pile growing (PR #110)

**What it does:** Each new reel adds **at most one** to-do, at **normal** priority.
- A motivation reel: the habit is that one to-do; its other action goes to Other ideas.
- A communication reel: one Practice item (was two); the second goes to Other ideas.
- The reply has a **⬆️ Make it high** button that makes the new to-do 🔥 high.
- Extra ideas stay in "Other ideas (not on your to-do list)"; `/note` still has ➕ To-do buttons.

**Tests:** 3 tests updated to the new rule, 1 extended with the button. 1046 passed. Simulator 25/25 PASS.

**Risks:** `/redo` and `/redo fast` also follow the new rule. Remaking an old note that had 2 open
actions keeps one; the other moves to Other ideas. Old notes are not changed unless you redo them.
To-do after merge: `docs/HANDOVER.md` section 5 still says "max 2 Practice actions" (left out to
avoid a conflict with #99).

**Telegram test:**
1. Restart the bot from the tray.
2. Send a new reel. The reply has one action (no 🔥) and "💭 Other ideas" if there were more.
3. Tap ⬆️ Make it high. A short pop-up says "🔥 Now high priority". `/todo` shows it with 🔥.

---

## 15. Time for picks (PR #111)

**What it does:** The `/week` Pick 3 message has a new last row: 📅 day and 🕙 time (default
**Saturday 10:00**, in the `TIMEZONE` from `.env`). Each tap moves to the next day or time
(07:00, 08:00, 10:00, 12:00, 14:00, 17:00, 19:00, 21:00). At that time the bot sends
"⏰ Time for your picks this week:" with your open picks, each with a ✅ Done button. No
calendar is used.

**Tests:** 2 new tests, 2 updated. 1048 passed. Simulator 25/25 PASS.

**Risks:** A new time is checked every 5 minutes, so the message can come up to 5 minutes late
when you change the time after the bot started. Changing to a time already passed this week does
not send it late; it waits for next week. The time zone comes from `TIMEZONE` in `.env` (no city
is written in the code, as the repo is public).

**Telegram test:**
1. Restart the bot from the tray.
2. Send `/week`. The text says "⏰ Time for your picks: Saturday at 10:00".
3. Tap 📅 Sat ▸ → it becomes Sun. Tap 🕙 10:00 ▸ → 12:00.
4. To see it now: set the day to today and a time a few minutes ahead (for example 14:00 if it is
   13:55). At that time you get "⏰ Time for your picks this week" with ✅ Done buttons.
5. Set it back to Saturday 10:00 when done.

---

## Not done / open questions

- **Hiding commands (3):** waiting for your choice from the `/usage` list.
- **Audit #6, second half:** pass one action list through the daily brief (fewer note reads).
- **Weekly review text in a thread (audit #3 leftover):** after #100 and #102 are merged.
- **HANDOVER "max 2 Practice actions":** update after #99 and #110 are merged.
- **claude-mem:** active and used for the to-do list. Its setup page is still waiting for your
  choices (I did not choose for you): open the claude-mem setup link from the session start.
