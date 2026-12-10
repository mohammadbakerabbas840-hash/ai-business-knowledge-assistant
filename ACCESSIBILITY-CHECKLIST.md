# Manual accessibility acceptance

**Status: pending owner observation.** Use the release-candidate stage at `https://localhost:18457/` with its approved local test CA, synthetic accounts and the [portfolio fixtures](PORTFOLIO-DEMO.md). Use the Chrome or Edge browser Zoom menu. Record the browser and version, screen reader and voice, language, theme, zoom, observed result and pass or fail for each case.

Start Windows Narrator with `Ctrl+Windows+Enter`, or use NVDA. Use `Tab` and `Shift+Tab` for focus, `Enter` or `Space` to activate a control, and `Escape` to dismiss a dialog. Run the first pass at 100% in English. Switch the account language to Arabic, enable an Arabic voice and repeat.

| Workflow | Action | Pass criterion |
| --- | --- | --- |
| Authentication | Read the sign-in controls, submit invalid credentials and retry with the synthetic account. | Field labels and errors are announced, with keyboard focus still usable. Successful sign-in reaches workspace navigation. |
| Navigation | Move between Overview, Documents, Search, Chat, Spreadsheet analytics and Reviews. | Focus is visible and follows reading order. View names and headings are announced. |
| Documents and search | Open a matched passage, move through the preview, then press Escape. If a failed synthetic upload is available, activate its retry control. | Results, source and status are understandable. The dialog keeps keyboard focus until dismissal and returns it to the trigger. |
| Chat | Ask the demo question. In an approved slow synthetic fixture, use Stop generation, then Retry. Open the saved citation. | Changes in status, provisional content and the cited final answer are understandable without repeated announcements. Retry and stop work by keyboard. |
| Spreadsheet analytics | Run the demo analysis, navigate chart controls and result table, then open an export. | Values are available through keyboard controls or the table. Headers and export controls have understandable names. |
| Sharing, discussions and reviews | Open a shared conversation from an authorized second account, post a reply and open an assigned review. | Statuses and actions are understandable. Focus returns after dialog dismissal. A revoked grant removes restricted content on refresh. |
| Notifications | Open the notification menu, mark an item as read and switch the interface language. | The unread count and changed state are announced. Filenames, email addresses and digits read in the expected direction in Arabic. |
| Zoom and reflow | Repeat key workflows at 200% and 400% in both languages. Set a viewport near 1280 CSS pixels at 100% before the 400% check. | At about 320 CSS pixels of effective width, ordinary content and controls remain reachable. Any table scrolling stays within a keyboard-accessible region. |
| Contrast and motion | Check light and dark themes and visible focus. Turn on Windows reduced motion and repeat menus and chat. | Normal text meets 4.5:1 where applicable. Large text and relevant controls meet 3:1. Focus remains visible and nonessential motion respects the system setting. |

Record any skipped case as pending and include the observed reason. The automated browser results are in the [product review](PRODUCT-REVIEW.md).
