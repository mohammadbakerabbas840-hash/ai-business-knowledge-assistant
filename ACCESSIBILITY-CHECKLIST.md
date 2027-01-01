# Manual accessibility acceptance | Version 1.0

## Owner-confirmed results, 27 December 2026

**Six of six manual language and zoom combinations passed.** The owner reported successful Windows Narrator announcements, keyboard navigation, visible focus indicators, responsive layouts and menu access, including Arabic RTL presentation. No accessibility problems were observed in the reported checks.

| Language | 100% browser zoom | 200% browser zoom | 400% browser zoom |
| --- | --- | --- | --- |
| English | Pass | Pass | Pass |
| Arabic (RTL) | Pass | Pass | Pass |

These are owner observations. The owner did not report exact spoken phrases, browser version, voice, theme or starting viewport width. The 400% observation establishes actual zoom testing. A precise 320 CSS pixel reflow measurement cannot be inferred from the zoom setting alone.

### Remaining evidence for the accessibility gate

This is the final checklist. Only the **spoken experience** remains for these five workflows. The CV retest is complete and separate from these checks. Each row is pending in both languages unless you already heard it and can report it. No repeat of zoom, menus, layout, color measurement, motion settings or keyboard-only navigation is requested. The [acceptance record](PHASE-G-ACCEPTANCE.md) contains the automated results.

**Setup.** On the test PC, use [the local site](http://127.0.0.1:35930/) in Chrome. Refresh an older tab with Ctrl+Shift+R. All views share this address. Press Ctrl+Windows+Enter to start Narrator. Choose the matching voice in Ctrl+Windows+N. Use **Interface language / لغة الواجهة** for Arabic. Use Tab or Shift+Tab to move, Enter or Space to activate, Escape to close and Caps Lock+Tab to repeat the current item. Caps Lock+Space toggles scan mode. Use any comfortable zoom. Never share a password or token.

Use fictional accounts and only [company-policy.txt](samples/company-policy.txt) and [portfolio-revenue.csv](samples/portfolio-revenue.csv). If indexing is unavailable, mark the affected item blocked and request a fresh signed scanner snapshot. Do not bypass scanning. For each row report **English pass/fail/blocked** and **Arabic pass/fail/blocked**. A pass means you could understand the listed information without looking at the screen. Report silent, repeated, misleading or jumbled speech with the step and language. Exact wording may differ.

| # | Page and action | Listen for | EN / AR |
| --- | --- | --- | --- |
| 1 | **Sign in / تسجيل الدخول → Home / الرئيسية**. Enter a fictional invalid login, then sign in with a local synthetic account or create one. Use H in scan mode. | Email and protected password are distinguishable. Password characters stay private. Hear the localized error and then the correct Home heading. | Pending / Pending |
| 2 | **Documents / المستندات → Search / البحث**. Upload the handbook, listen until Ready, preview it, then search for `annual leave` and `xzqmissing`. | The file and its status are understandable together. Hear the preview title, a useful result count, the matched passage when opened and a clear empty result. A fast upload may skip intermediate states. | Pending / Pending |
| 3 | **AI Assistant / المساعد الذكي**. Select the handbook in Sources. Ask “How many days of annual leave?” or “كم يومًا تبلغ الإجازة السنوية؟”. Open the citation. To hear Stop on the local timing fixture, append ` runtime-fixture progress 2c017ffa` to the English question, activate Stop generation and send the retained draft again. | Understand source selection, progress, interruption and the final answer without the whole response being repeatedly read. The handbook says 20 paid days for full-time employees. Hear a meaningful citation and its evidence. | Pending / Pending |
| 4 | **Spreadsheet analytics / تحليل جداول البيانات → Business reports / تقارير الأعمال**. Sum Revenue by Department in the sample CSV. Use Ctrl+Alt+arrow keys in the table. Read the chart controls, then a handbook report, its source and export actions. | Hear the chart purpose or table alternative, headers paired with Sales 23 and Ops 4, the report source and distinct format names. No need to redownload files. | Pending / Pending |
| 5 | **Conversations / المحادثات → Reviews / المراجعات → Notifications / الإشعارات**. Use a second synthetic member in a private window. In the shared organization, share a conversation, mention the member and request review. As recipient open Notifications, mark all read, then open the assigned review and submit a decision. | Hear the recipient and sharing state, mention, review assignment, unread count changing to zero and decision. Names, numbers and Arabic text should make sense in order. | Pending / Pending |

### Reply once with the five results

For each blank use Pass, Fail or Blocked. Add a short description only for a failure or blocker. When speech is too fast to assess or a fixture is unavailable, mark that observation Blocked. Do not include private text, passwords or account details.

```text
1 Sign-in and Home          EN ___   AR ___
2 Documents and search      EN ___   AR ___
3 Chat, Stop and citation   EN ___   AR ___
4 Spreadsheet and report    EN ___   AR ___
5 Sharing and review alerts EN ___   AR ___
```
