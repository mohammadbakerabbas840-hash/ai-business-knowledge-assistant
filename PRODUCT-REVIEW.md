# Product review and implementation backlog

## Release candidate handoff

On 27 December 2026 the owner confirmed all six English and Arabic zoom cases with Windows Narrator, keyboard navigation, visible focus, responsive menus and Arabic RTL. No problems were reported in that scope. See the [checklist](ACCESSIBILITY-CHECKLIST.md) for the five remaining speech observations. The [28 December retest](PHASE-G-ACCEPTANCE.md#targeted-accessibility-corrections--28-december-2026) passed sampled contrast, 320-pixel reflow, reduced motion, focus return and accessibility-tree checks after targeted corrections. The earlier procedures and browser reports below are historical evidence.

## Rebuilt Linux frontend acceptance · 10 December

Chrome used the rebuilt image through the isolated HTTPS stage. Registration, sign-in and sign-out, invalid credentials and offline recovery in both languages, English session expiry recovery, and Arabic preference persistence passed. Chat displayed its verified citation. Search highlighted its passage, opened the preview and announced the empty result. The suite checked 11 workspace views per language and preview keyboard focus at five widths. Actual screen-reader and browser zoom observations remain pending. [Chrome evidence](artifacts/knowledge-verify-b8b24b2e1b/frontend-rebuilt-browser-https.log)

## Passive disconnect acceptance · 10 December

The isolated HTTPS and PHP-FPM workflow closed the offline provider socket within 10.2 seconds before and after the first visible claim. The HTTP/2 reset checks also passed, and the client could continue using the same HTTPS session. The incomplete turns left no conversation. Each retry saved one user message and one cited assistant message, and a subsequent replay reused the saved result. The Stop generation control continues to abort the browser fetch. Narrator and actual browser zoom remain owner-observed checks. [Verification](RELEASE-REVIEW.md#passive-client-disconnect--10-december)

## PHP-FPM product smoke · 9 December

The separate PHP-FPM and Caddy rehearsal passed 9 of 9 personal smoke scenarios and the organization workflow. It exercised authentication, document ingestion and retrieval, revisions, cited reports, membership, discussions and revocation with synthetic data. The Windows Narrator and browser zoom steps below remain pending owner observations. [Personal smoke](artifacts/knowledge-verify-b8b24b2e1b/fpm-personal-smoke.log) · [Organization smoke](artifacts/knowledge-verify-b8b24b2e1b/fpm-organization-smoke.log)

The 9 December HTTPS fixture displayed provisional claims and heartbeats before the final cited result. Interrupted and timed-out turns recovered on retry. The acceptance update above records the later socket-close verification. [Historical runtime evidence](RELEASE-REVIEW.md#php-fpm-image-and-private-gateway--9-december)

## Linux staging checkpoint

Chrome verified native Enter and Space activation of the English and Arabic indexing retry button. Each action generated a trusted click, ran the real queue job, and restored the synthetic document's ready state. The enabled and visible button was focused before dispatch. The earlier 429 response occurred after the broader browser suite filled the rate-limit window. Narrator and actual browser zoom remain owner-observed checks. [English keys](artifacts/knowledge-verify-b8b24b2e1b/browser-index-keyboard-only.log) · [Arabic keys](artifacts/knowledge-verify-b8b24b2e1b/browser-index-keyboard-ar.log)

The hardened production frontend passed a real English session-expiry browser check, bilingual invalid-credential announcements and offline sign-in recovery. Chrome checked preview keyboard dismissal and focus restoration at five viewport widths, and opened 11 views in both languages at four widths. These browser checks used a separate local frontend at port 14001 against synthetic staging data. Actual Narrator announcements and browser zoom remain owner-observed checks.

Chrome observed Arabic session expiry and sign-in recovery using a synthetic token whose server-side expiration had passed. The account language survived sign-in. The same run verified bilingual invalid credentials and offline reconnection, plus targeted keyboard and reflow behavior. Manual screen-reader and actual browser zoom observations remain pending. [Browser acceptance evidence](artifacts/knowledge-verify-b8b24b2e1b/browser-expiry.log)

The full Docker stack is now available on the loopback frontend. The personal API smoke passed 9/9 and the organization authorization workflow passed. Combined Chrome tests hit registration throttling and later a missing document checkbox. Separate browser runs passed bilingual authentication and sharing failure and recovery, review assignment and approval, notification preferences, revocation, and local chat, citation, search and preview checks. Manual assistive-technology checks and the remainder of the comprehensive failure-state matrix remain open. [Review and English sharing browser evidence](artifacts/knowledge-verify-b8b24b2e1b/staged-browser-review.log)

### Owner accessibility checks on the completed stage

1. Open `http://127.0.0.1:3000/` in Chrome or Edge. Start Narrator with `Ctrl+Win+Enter`. At 100% zoom, press `Tab` and `Shift+Tab` through the sign-in form, use `Enter` to submit, and record the field labels and alert you hear.
2. Sign in to a synthetic workspace. Use **Workspace navigation** / **التنقّل في مساحة العمل** to open **AI Assistant** / **المساعد الذكي**, **Search** / **البحث**, **Documents** / **المستندات**, **Spreadsheet analytics** / **تحليل جداول البيانات**, and **Reviews** / **المراجعات**. Use the checks below to record the announced title, status, table headers, and focus after closing a dialog.
3. Open **Interface language** / **لغة الواجهة** and select Arabic. Repeat the same controls. Confirm the navigation moves to the right and filenames and numeric values keep their expected reading order.
4. At a 1280 CSS-pixel browser width and 100% zoom, open the browser menu with `Alt+F`. Use the Zoom controls to reach **200%**, then **400%**. In each language, repeat sign-in, navigation, one dialog, and one table. At 400%, ordinary content should fit about 320 CSS pixels, navigation should remain reachable, and any table that scrolls horizontally should do so inside its own region. Report a pass or fail for each page, language, and zoom level.

For the expiry and recovery check, tab to the sign-in form, listen for the email and password labels, and confirm that an invalid sign-in announces the error. When a session actually expires, the next protected action should return to sign-in in the selected language. Sign in again and check that the saved language returns. In Documents, confirm a failed synthetic upload or indexing job exposes a readable status and a keyboard-reachable retry control where offered. In Chat, confirm progress and the final response are perceivable, and retry an interrupted turn. In Notifications, confirm the unread count and each notification title are understandable in both languages. Record what was announced rather than inferring the outcome from visible text.

Open `http://127.0.0.1:3000/` after the staging frontend reports ready. Use a synthetic account and the staging workspace. In Windows, press `Ctrl+Win+Enter` to start Narrator, or start NVDA if installed. Use Chrome or Edge with no accessibility extensions active. The app is a single-page workspace. Open Chat, Search, Documents, Spreadsheet, Reviews and Settings using the workspace navigation.

| Check | Keyboard action and expected observation |
| --- | --- |
| Sign-in and errors | At the home page, tab through **Email** / **البريد الإلكتروني** and **Password** / **كلمة المرور**. Submit with **Sign in** / **تسجيل الدخول**. The invalid-credentials alert should be announced once, and both fields should remain reachable. |
| Chat and citations | Open **AI Assistant** / **المساعد الذكي**. Select the synthetic policy, type a question and activate **Send question** / **إرسال السؤال**. Progress and the final answer should be perceivable. While a response is in progress, look for **Stop generation** / **إيقاف إنشاء الإجابة**. Open the cited source with Enter and dismiss **Document preview** / **معاينة المستند** with Escape. Focus should return to the citation. |
| Tables, dialogs and alerts | In Spreadsheet, reach the accessible results table and read the column headers. In Discussions or Reviews, open a dialog, cycle with Tab and Shift+Tab, and dismiss with Escape. A notification should have a readable title and status. |
| Zoom and Arabic | Use the browser menu to set zoom to 200%, then 400% from a 1280 CSS-pixel baseline. Controls should stay reachable and ordinary content should reflow at an effective 320 CSS pixels. Switch to Arabic and repeat. Check that Arabic reads right to left while English filenames, email addresses and numbers retain their natural order. |

For each row, record language, browser, zoom, screen reader, the first control that failed, and what you heard or saw. Manual verification remains pending.

The two paraphrase regressions now pass in local extractive mode. The new untouched relation holdout passed its seven synthetic cases, including two cross-language authority questions, abstention on competing or absent evidence, and an unauthorized-document request. The complete Linux browser failure and recovery matrix still awaits a ready staging stack. The prior Windows browser evidence and manual verification checklist remain applicable within their recorded scope.

9 December evidence. The updated Linux regression passed 151 tests and the translation audit passed with 64 shell keys, 528 bilingual feature keys and seven documented exceptions. The local RAG approval question now returns the expected evidence. Bilingual browser error and recovery checks on the complete Linux stack and manual screen-reader and zoom observations remain pending.

The production AI image passed all 144 Linux tests, including both English and Arabic scanned-document cases, the parser socket, owner-only credential checks and Arabic spreadsheet PDF rendering. An isolated AI/parser Docker smoke served the same cited answer after restart. The static translation audit covered 64 shell keys and 528 bilingual feature keys. The full Docker browser and recovery workflows require healthy staging services first. Manual assistive-technology checks remain pending.

The application now has a separate English and Arabic scanned-document OCR regression. Linux browser acceptance, including outstanding bilingual failure and recovery states, awaits the first successful isolated staging start. Existing Windows browser evidence still applies to its recorded workflows. Screen-reader observations remain pending.

The Linux PostgreSQL and vector restore drill recovered its synthetic document fixture. It did not exercise end-to-end Laravel records, collaboration data or queue recovery. Product acceptance for those workflows remains pending on the full stack. [Component recovery evidence](artifacts/knowledge-verify-b8b24b2e1b/coordinated-components/summary.json)

## Version 1.0 acceptance matrix · 7 December 2026

### Error and recovery follow-up

The Laravel clock test verified the seven-day Sanctum token boundary for English and Arabic accounts and successful sign-in with a replacement token and the saved language. Chrome separately verified the localized recovery screen for an actually revoked Arabic session. The user's screen-reader and zoom observations have not been submitted. All manual rows remain pending.

The authorized indexing retry test injected a temporary upstream 503, observed the document transition to `failed`, rejected another user's retry, then exercised the owner retry with the Arabic interface header and verified that the new generation became `ready`. This is a Laravel integration test with a controlled upstream response. It does not exercise recovery from an actual Linux worker restart.

Chrome successfully disconnected and reconnected during the share action in English and Arabic. Each dialog displayed the localized error, accepted a retry and announced success. The same rerun passed local cited streaming, search, collaboration and recipient revocation where applicable. [English sharing and reviews](artifacts/v1-browser-60a700d3ed3a4ad8a25dec6ba427d471/reviews-browser.log) · [Arabic sharing](artifacts/v1-browser-60a700d3ed3a4ad8a25dec6ba427d471/sharing-ar-browser.log) · [Streaming and search](artifacts/v1-browser-60a700d3ed3a4ad8a25dec6ba427d471/stream-chat-browser.log)

Chrome observed English and Arabic invalid-credentials alerts, a localized alert when the browser went offline, and successful authentication after connectivity returned. A synthetic Arabic session was revoked on the server. The next protected request returned the browser to Arabic sign-in, and login recovered the saved language. HTTP failures now display localized fallback text when the server or connection fails, and interrupted chat transport and malformed stream events get a retry message. Time-based session expiry, search and collaboration failures, indexing retry, and the full bilingual error and recovery matrix still require browser evidence. [Authentication browser evidence](artifacts/v1-browser-88cffb77fa4c49abb95078c5523a16f7/auth-browser.log)

The local streaming and search rerun also checked that an empty search announces its status after an authorized matching passage was opened. [Search browser evidence](artifacts/v1-browser-1858d2f44546487a86360a8365764a76/stream-chat-browser.log)

| Mandatory area | Verified coverage | Outstanding evidence |
| --- | --- | --- |
| Authentication and workspace | Chrome registration, sign-in, sign-out and language persistence. Eleven workspace views opened in English and Arabic at 390, 768, 1280 and 1440 CSS pixels. | Full bilingual administration, failure and recovery matrix in a second browser profile |
| Chat, search, and previews | Local cited streaming, authorized search, matching excerpts, preview focus and responsive viewports. Live provider quality and reliability are reported separately. | Screen-reader and zoom verification, live early cancellation after the latest fix, and the full bilingual state matrix |
| Sharing, discussions, reviews and notifications | Two-account review decisions, mentions, invitations in backend tests, notification preferences and recipient revocation | Screen-reader announcements and every localized recipient and administrator state |
| Spreadsheet analytics and reports | Deterministic Python fixtures, authorization barriers for exports, English and Arabic downloads, source rows and six interactive charts. Chrome verified combined AND/OR filtering, multi-column grouping, pivot, weighted average, top/bottom ranks, profit and margins, running totals and growth, median and standard deviation, and currency-filtered totals. The two-sheet workbook displayed the independently calculated January and February totals of 70 and 200 with the correct localized source rows. | Assistive technology, large-workbook browser acceptance, and end-to-end export parity for every calculation. |
| Localized interface | Static key parity and previous Arabic Chrome checks establish scoped coverage | Every major English and Arabic view in normal, loading, empty, error, unauthorized and recovery states |

Document status badges, common indexing errors, search metadata, membership roles, dashboard counts and version labels received localization fixes. The scoped audit passed 64 shell keys and 528 bilingual feature keys with seven documented exclusions. Browser evidence covers the navigation and actual spreadsheet workflows. It does not establish every localized UI state. [Browser navigation and calculations](artifacts/v1-browser-4c6997283348456798ac7dcc7ac727e6/) · [Spreadsheet reports and workbook comparison](artifacts/v1-browser-91ec6d4660e84b84806c8c8ce8f97f39/)

The 30-test Python spreadsheet suite passed. The boundary case calculated a total of 250.00 from 1,000 rows of 0.25 and rejected a 1,001-row PDF export. Other cases verify missing values, mixed currencies, invalid dates, malformed workbooks, formula-safe export and zero denominators. The final production build and targeted Chrome rerun passed bilingual navigation, account registration and sign-out, local cited streaming, search, review assignment, mentions, notification preferences and recipient revocation. [Final browser rerun](artifacts/v1-browser-e810fcb1916c466ab30a84de3f281d13/)

### Manual accessibility acceptance pending

Perform the rows below in both English and Arabic with a synthetic account. Use Chrome’s menu zoom control and record the shown percentage. Start Narrator with `Win+Ctrl+Enter` or use NVDA if installed. Record the screen reader, voice, browser version, and observed result for each row.

| Page | Exact action | Pass criterion |
| --- | --- | --- |
| Sign-in and registration | Tab through the form, submit invalid credentials, then correct them and submit again. | The reader identifies each field and announces the error. Sign-in succeeds after correction and focus can reach the main heading. |
| Overview and workspace navigation | At 200% zoom, use Tab and Shift+Tab, open the menu, select Search and return to Overview. | Focus is visible and follows the visual order. Menus and headings remain reachable and the current view is announced. |
| Chat | Submit a synthetic question, stop a slow stream, then retry. | The reader announces status and completion without speaking every incremental update. Stop and Retry can be operated by keyboard. |
| Search and document preview | Enter a matching term, open the first result, tab through the preview, then press Escape. | Result name and excerpt are understandable. Focus stays in the dialog and returns to its trigger. Source language and location are spoken correctly. |
| Spreadsheet analytics and exports | Run an analysis, filter a chart, inspect a value, then locate the matching result table and activate each export. | Every chart value is available through keyboard controls or the table. The reader announces changed values, header associations and export controls. |
| Conversations, discussions and reviews | Open a shared conversation, add a reply, open a review and submit a decision, then revoke the recipient’s grant from a second account. | Controls and status updates are understandable. Focus returns after dialog dismissal and revoked details disappear when the recipient refreshes. |
| Notifications and settings | Open the notification menu, mark an item as read and switch interface language with the keyboard. | The unread count and state are announced. Arabic uses the intended reading order for mixed Arabic text, filenames, and numbers. |
| All rows at 200% and 400% | At 200% check every named page. At 400% from a 1280 CSS-pixel baseline, repeat with a roughly 320 CSS-pixel content area. | Ordinary content reflows without two-dimensional scrolling or clipped controls. Tables with a separate scroll region remain keyboard accessible. |
| Focus, contrast and reduced motion | Inspect focus, control borders and text against their actual backgrounds in light and dark themes. Enable reduced motion in Windows and repeat chat and menus. | AA contrast meets 4.5:1 for normal text and 3:1 for large text and applicable controls. Focus stays visible. Nonessential motion respects the setting. |

Use a disposable synthetic workspace and a second synthetic account with limited access. Open Chrome with NVDA running or start Windows Narrator with `Win+Ctrl+Enter`. Enable a supported Arabic voice for the Arabic pass. Record the browser, screen-reader version, locale, zoom and viewport for each observation.

1. At 100% and 200% browser zoom, use Tab, Shift+Tab, Enter, Space and Escape through sign-in, navigation, forms, chat, search, preview, spreadsheets, exports, sharing, review, notifications and settings. Submit an invalid form and verify the error is announced and the associated field is identified. Open and dismiss each dialog. Confirm focus returns to its trigger.
2. At 400% browser zoom from a 1280 CSS-pixel baseline verify that ordinary content and controls reflow to about 320 CSS pixels. Check that zoomed menus and dialogs do not obscure controls, and that any scrollable table can be reached and operated by keyboard.
3. With a synthetic answer and a second signed-in account, listen for the streaming state and final answer, search result name and snippet, revealed citation, chart value and tabular equivalent, notification and review update. Confirm events are announced at a useful cadence and sensitive details disappear after revocation.
4. Repeat in Arabic with English filenames, emails and inline numbers. Check pane direction, reading order, pronunciation, chart controls and exported PDF reading order. Inspect focused components and text for contrast, then turn on system reduced motion and repeat streaming and menus. Record the first failing control and expected behavior. No manual observations were available for this run.

## Reliability, bilingual formatting, and spreadsheet follow-up · 7 December 2026

The translation audit passed 64 shell keys and 524 bilingual feature keys with zero findings within its scope. The seven exceptions were individually confirmed. `English` is the endonym, `Ctrl K` is a shortcut, and all five spreadsheet examples are executable English grammar or literal test columns. Chat fallback errors now follow the active interface language. Shared formatting specifies Arabic-Indic digits and the Gregorian calendar for the Arabic interface, including spreadsheet values, usage currencies, notification dates and preview version numbers. The spreadsheet also translates computed operation labels, result percentages, ranking terms and supported methodology text. The same locale preference persists in the account and is applied in place.

Dedicated Arabic spreadsheet PDF rendering includes shaped Arabic, bidirectional mixed-script text, localized headings and values, right-to-left table columns, repeated headings, source rows and localized page numbers. Three pages containing 71 synthetic groups were rendered and visually inspected. The PDF retains the submitted spreadsheet question, worksheet names and source filenames as entered. The embedded font is DejaVu on Linux and Arial on the Windows test host. There is no evidence yet about logical reading order in a PDF screen reader. [Rendered example](artifacts/rag-reliability/arabic-report.pdf)

Chrome verified two-account review assignment, reviewer approval, mentions, conversation sharing notices, notification preferences and access revocation, along with registration, sign-in, sign-out, local cited streaming, keyword search and highlighted preview. The spreadsheet workflow exercised all six chart types, the chart filter and legend, checked monthly and grouped totals of 14.25, 23.00 and 12.75, downloaded CSV, XLSX and English and Arabic PDF, and retained the result when switching language. Preview keyboard dismissal, focus restoration, mixed-direction plain text and reflow were checked at 320, 390, 768, 1280 and 1440 CSS pixels. Screen-by-screen Arabic coverage, browser tests for each spreadsheet operation, manual screen-reader checks and actual browser zoom remain open. [Spreadsheet browser evidence](artifacts/reviews-04268242e21941908414fcb6b0117586/browser.json)

## Earlier Arabic interface audit and first spreadsheet PDF downloads

The automated translation audit checks JSX text, selected accessibility attributes and direct conditional expressions. It requires English and Arabic shell key parity and a nonempty Arabic translation for every feature dictionary key. The latest scan covered 64 shell keys and 481 feature keys, with no unresolved strings in the scan and seven documented exclusions. The exclusions are the language name, the keyboard shortcut, and five executable English spreadsheet query examples. Several runtime labels and backend validation messages have also been translated. The scan does not prove all computed or server-supplied text is translated. Full workflow localization and manual Arabic screen-reader checks remain open. [Localization audit](artifacts/interface-localization-report.json)

Spreadsheet analytics now offers a direct PDF download next to the existing print action. Laravel authorizes the file before analysis, then checks access and the document generation again before releasing the report. The PDF includes workspace, source and sheet names, timestamp, submitted question and filters, KPI summary, methodology, chart where appropriate, result table, source rows and page numbers. Chrome downloaded a PDF from a real synthetic calculation. The 28 focused Python tests include a multipage PDF with repeated table headings. The PDF report template uses English. Arabic-specific shaping and layout in direct downloads remain unverified. The Arabic browser print option remains available.

## Earlier spreadsheet acceptance, Arabic shell and citations

The spreadsheet audit verified deterministic filters, grouping, pivots, weighted averages, ranking, profit and margins, running calculations, statistics and multi-sheet comparisons against synthetic fixtures. It added visible KPI cards, an explicit malformed-XLSX error and zero-denominator coverage. CSV, XLSX and print actions now fetch the analysis through the authorized endpoint again. Chrome exercised the filtered result, interactive chart and all three export actions. The PDF option uses browser printing. A standalone downloadable PDF generator and wider browser coverage for individual calculations remain open.

The profile and authentication screens offer a language selector. Laravel saves the signed-in user's preference, and the shell applies it to the current view without changing the selected workspace. Chrome checked RTL shell reflow at 320, 768, 1280 and 1440 pixels and verified that the Arabic preview preserved an English source passage. The Arabic notification dictionary is connected to the selector. The automated audit found 384 literal translation candidates elsewhere in the frontend. TypeScript checks dictionary keys and the audit flags new literal JSX text and accessibility attributes. Conditional strings and backend text still need a separate audit. Full localization and manual Arabic accessibility remain pending. [Translation audit](artifacts/citation-precision/interface-audit.json)

Local RAG now filters weakly matched excerpts before rendering the answer. It retains evidence for distinct question facets and removes repeated excerpts within a source document. The unchanged held-out split reached 100% citation precision and recall. See the release review for the comparison and limitations.

## Workspace activity and advanced spreadsheets

The notification center now shows targeted discussion activity, shares and snapshot updates, invitation and membership events, explicit document-access changes, and document upload, indexing, retry and version events. These events share an opt-out preference and the same inbox, unread handling, pagination and retention as reviews and mentions. Personal workspace shows pending invitation notices and neutral membership-end messages. The existing invitation code remains necessary for acceptance. Share and permission loss notices intentionally carry no resource link or document text. Material edits and thread state changes notify relevant people. Processing progress remains in the document library.

Spreadsheet analytics now accepts bounded deterministic calculations through the existing parser. Examples include `Pivot total Revenue by Team, Region where Currency = "USD"`, `Weighted average Revenue weighted by Units`, and `Compare sheets "January" and "February" using total Revenue`. The workspace includes grouped source rows, table alternatives and interactive chart controls. XLSX keeps exact results as text and puts chart numbers in a separate rounded series. PDF saving uses the browser print dialog. Explicit currency data must agree across the selected rows and compared sheets. Calculation grammar and the interface use English. Language synchronization, full Arabic translation and manual Arabic screen-reader checks remain open.

Chrome exercised registration, sign-in and sign-out. The spreadsheet workflow verified a manually calculated filtered total of 12.75, selected a chart legend value, downloaded the XLSX workbook and rendered the report as PDF. Existing preview keyboard and mixed-direction text checks passed at 320, 390, 768, 1280 and 1440 pixels. These checks do not replace manual screen-reader or browser-zoom testing.

## Workspace reviews and review inbox

Workspace members with access to a ready document or an owned conversation can request a review from up to ten eligible members. Assigned reviewers can start a review, approve, reject or request changes. Rejection and requests for changes require an explanation. The requester can manage reviewers and deadlines, cancel the review or complete it once all current reviewers approve. Review comments and decisions appear in paginated history. The review panel links back to the relevant existing discussion. A reindexed document or a conversation with new messages requires a new review.

The header inbox revalidates reviewer participation, discussion access and source authorization before exposing a count or link. Entries expire after 90 days. The Laravel scheduler checks for overdue reviews. The inbox strings have English and Arabic entries, with application-wide locale switching still pending.

Chrome verified that a requester can share a synthetic conversation, choose a reviewer, submit the review and mention the reviewer in a discussion. The reviewer listed the assignment, marked inbox items read, opened the discussion from the mention and approved the review. After the owner revoked the share, the recipient lost the review listing, inbox entries and associated unread count. The browser continued to pass the existing preview checks at widths from 320 to 1440 pixels, including keyboard dismissal and focus restoration.

### Pending manual accessibility checks

1. Use `node scripts/preview_browser.mjs <Chrome executable> <disposable frontend origin> --reviews` for the automated baseline. For manual checks, open the disposable stack in a visible browser with requester and reviewer accounts in separate profiles.
2. Turn on Windows Narrator or NVDA. Navigate the workspace selector, notification bell, inbox, review dialog and discussion using Tab, Shift+Tab, Enter, Space and Escape. Record whether the reader announces control names, the unread count, dialog titles, decisions and validation errors. Check that focus stays inside an open dialog and returns to the trigger on dismissal.
3. Repeat at 200 percent browser zoom and at 400 percent zoom with a 1280 CSS pixel wide baseline viewport at 100 percent. Check that review lists, filters, inbox and dialogs remain usable without page-wide horizontal scrolling. Record separately whether tables need a scroll container.
4. When application locale switching is available, repeat in Arabic with mixed-direction synthetic usernames, filenames, dates and email addresses. Check logical focus order and speech pronunciation. Include chat streaming, citations, search results, notifications, review actions and chart table alternatives.

These manual checks are pending. The automated Chrome results do not establish full WCAG 2.2 AA conformance.

## Conversation discussion and search

The existing discussion panel now supports organization conversations. Owners and recipients with a current share can participate. A share with an older title or message boundary remains a read-only snapshot and cannot access current discussion. Comment authors can edit or remove their own text. The root author or conversation owner can resolve and reopen threads. Paginated history records action and timestamp without retaining removed comment text.

The mention picker suggests eligible organization members and accepts up to five selected names when posting a comment or reply. Laravel checks eligibility again before recording events in the comment transaction. Editing comment text preserves its existing mention selection. The inbox delivers authorized mentions without comment excerpts or resource titles.

Global search returns authorized shared titles and includes an unresolved discussion count only when the recipient can open the current discussion. It checks the snapshot's cited and context documents and omits comment snippets. Opening a search result uses the authorized shared snapshot API.

Additive migrations create `conversation_comments`, `discussion_mention_events`, and `discussion_events`. This increment changes Laravel's discussion controller, workspace authorization, shared-conversation and search controllers, routes and feature tests. Next.js changes cover the reused discussion dialog, sharing panel, workspace page and search results. The Chrome test adds `--collaboration` to exercise the owner sharing dialog, conversation comments, mention selection, resolution and history.

## Sharing and document discussion

Owners manage recipients in a native sharing dialog. Recipients can export a snapshot as JSON after a fresh authorized request. The same request used for display and export checks both the current document grants and that each citation and context-document identifier is tracked. Untracked references fail closed.

Organization members with access to a ready document can open a discussion panel, start a thread, read and post replies, and edit or remove their own comments. Authors and workspace managers can resolve or reopen threads. A removed comment leaves a tombstone for the reply chain, and document deletion cascades to its discussion rows. The panel shows timestamps, unresolved counts, loading, empty and error states. Backend authorization is required for every operation.

Tests cover the untracked-citation regression, comment isolation across documents, owner and member edits, closed-thread replies, tombstones and document access revocation. Modified files include `ConversationShareController.php`, `DocumentCommentController.php`, API routes, the additive document comments migration, `KnowledgeApiTest.php`, Next.js conversation sharing and discussion components, the workspace page and stylesheet, and the organization smoke script. Conversation comments, authorized mentions, reviewer assignment, discussion audit history, dedicated browser checks and concurrent PostgreSQL verification remain open.

The disposable Next.js proxy smoke passed sharing with preserved citations, share revocation, a document thread and reply, and loss of discussion access after document grant revocation. It also passed the existing organization invitation, approval, feedback, quota and usage checks. The first smoke attempt timed out while polling the index. The isolated rerun with separate service logs passed. The smoke exercises HTTP APIs and does not verify browser interaction.

## Spreadsheet period comparisons

Examples include `Total Revenue by month using Date` and `Total Revenue by quarter using Date from 2026-01-01 to 2026-12-31`. The existing isolated parser validates the date column and inclusive date boundaries. It calculates chronological calendar totals using decimal arithmetic and retains source row numbers. Percentage change is unavailable for a missing or nonpositive preceding value. The result table and CSV include period metadata and percentage changes. Numeric aggregation rejects mixed or missing units when a column is named Currency or Currency Code. The twelve spreadsheet tests cover calendar boundaries, missing and zero baselines, invalid dates, and mixed/missing currencies, among other cases. The frontend build passed. Dedicated browser coverage, explicit date controls, multi-column pivots, currency conversion and detection of units outside those columns remain open.

## Read-only conversation sharing

Organization conversation owners can grant a named member read-only access to the current title and messages, manage recipients, revoke access, and review timestamped sharing events. The Conversations view includes incoming title search and outgoing shares. The recipient can read the snapshot and inspect citation excerpts. Laravel checks organization membership and document permissions on every shared listing and read. Removing a member revokes their incoming and outgoing grants. The authorization query hides a share if any document in the conversation's dependency set is unavailable to the recipient.

The additive migration creates `conversation_shares` and `conversation_share_events`. Existing authenticated owner routes remain separate. Legacy conversations without tracked source dependencies cannot be shared. The saved title and message boundary prevent later edits to the title or appended messages from appearing in an existing share. Access to already delivered text cannot be recalled from a recipient's device.

The focused Laravel regression passed with 46 assertions, including duplicate suppression, title/message snapshot boundaries, private-workspace denial, recipient read-only enforcement, audit history, grant revocation, membership removal and source deletion. Dedicated browser coverage and concurrent PostgreSQL validation are pending. Global search, shared export, threaded comments and notifications remain open.

## 7 December independent engineering review

The [development roadmap](DEVELOPMENT-ROADMAP.md) now records the 20 attached prompts and their acceptance checks. Later dated evidence takes precedence over historical inventory rows below. The workspace contains no Git metadata, so this review used the current source, tests and saved artifacts.

Spreadsheet analysis sends private options through the Unix-socket request header and child-process stdin. Those options are absent from standard request URLs and process arguments. The private parser rejects malformed options with a generic error. The spreadsheet view clears the previous result when a different sheet is selected or the server reports lost access, a missing resource, or a changed document. Tests covered the header and stdin contract and invalid inputs. Headless Chrome passed synthetic spreadsheet, preview, local chat and keyword search workflows through a disposable full stack. No direct browser scenario for access-loss or sheet switching was added.

The next mandatory product feature is secure conversation sharing. Read-only grants and recipient-side source authorization are prerequisites for shared conversations, related discussion, and notifications. Advanced spreadsheet operations and full Arabic localization remain open. Targeted preview and spreadsheet checks are limited evidence. Manual screen-reader, zoom and full RTL workflows remain pending.

## 7 December spreadsheet analytics increment

The Spreadsheet analytics workspace selects authorized, ready CSV/XLSX documents and sheets, previews data and column quality, and answers bounded total, average, minimum, maximum and count questions with optional grouping. The table includes source row numbers, magnitude indicators, sorting and CSV export. The private parser applies file, archive, time, sheet, row, column and text limits. XLSX formulas and error cells are excluded from calculations. The Laravel endpoint reads the private file and rechecks document access and index generation before returning any data.

Period comparison, trends, pivot-style analysis beyond simple grouping, XLSX/PDF exports, broader chart support and generalized natural language remain open. Collaboration and full Arabic localization remain open. No new database schema is required for spreadsheet analytics. Modified implementation files include `ai-service/spreadsheet_analytics.py` and the parser worker, gateway, API, process and Dockerfile, Laravel's document controller, AI service and API routes, and the frontend spreadsheet view, workspace navigation, page and stylesheet.

Laravel passed 45 tests with 381 assertions. Python passed 92 tests with three environment-dependent skips. Five spreadsheet cases exercised exact totals, missing values, duplicates, sheet selection, formula exclusion, and bounded invalid requests. Chrome through Next.js, Laravel and FastAPI loaded an indexed synthetic CSV, showed the expected grouped total of 23.00 and exposed an accessible name on the visual indicator. The prior preview checks for keyboard dismissal, focus restoration, mixed direction and five viewport widths passed again. Build and TypeScript checks passed.

### Manual accessibility verification pending

1. Open the disposable workspace in Chrome and start Windows Narrator or NVDA. Use Tab and Shift+Tab from the browser address bar through sign-in, the workspace controls, and the skip link. Submit an invalid sign-in and confirm the error is announced. Capture the reader, browser, speech language and observed announcements.
2. Open chat and ask a supported question. Confirm status changes announce retrieval, generation and verification once, and the final answer is available in reading order. Open a citation from the keyboard, confirm that the preview title receives focus, and verify that Escape restores focus to the opener.
3. Run a search and navigate the matching passages by headings and controls. Check that visual highlights leave the full passage readable. Test mixed Arabic and English text with Arabic and English voices, including punctuation and numerals.
4. Open Spreadsheet analytics. Confirm the form labels, result status, table captions, row and column header association, keyboard scrolling inside the table, and readable value and source-row alternatives to the magnitude indicator.
5. At 200% browser zoom, repeat the above without clipped controls. Repeat at 400% from a 1,280 CSS-pixel baseline and check that the page itself has no horizontal scrolling. Inspect data tables separately. Repeat the Arabic shell, comments and notifications checks when those features are available.

## 7 December streaming and search increment

| Requested feature | Implementation and evidence |
| --- | --- |
| Streaming chat | The browser reads a real NDJSON stream through the existing Next.js proxy. FastAPI consumes the OpenAI or Gemini provider stream and surfaces a claim as soon as its supporting quote can be checked. The UI labels these claim-sized updates provisional. Final citation and authorization checks run before Laravel saves the turn. Local Chrome verified a final answer and citation. Both provider stream formats and interrupted completion passed offline transport tests. |
| Stop, retry, and regenerate | Stop aborts the browser request. A failed attempt keeps its request identifier, so an already committed result can be replayed without saving the turn again. Regeneration starts a new turn with the selected documents and preserves the earlier answer. Live provider cancellation and exact cost reporting for interrupted work still need verification. |
| Unified search | Workspace search returns indexed passages alongside documents, conversations, knowledge bases, and report titles. Passage search offers keyword, vector, and hybrid modes, highlighting, and a link into the existing preview. File type, upload dates, and knowledge base filter documents. Passage pages contain up to ten results. Recent successful queries provide suggestions for the current workspace session until the workspace changes or the user signs out. |
| Spreadsheet analytics | Open. The existing sheet and row preview is preserved. |
| Collaboration | Conversation sharing, comment threads, and the notification center remain open. Existing invitations, grants and publication workflows are preserved. |
| Arabic and accessibility | Full interface localization and RTL remain open. The preview browser checks were rerun. Manual screen-reader and browser zoom checks remain pending. |

Keyword search uses the existing index and does not call a provider. Semantic and hybrid modes use the existing OpenAI query embedding model and honor provider consent. The existing hybrid ranker uses reciprocal rank fusion. Search asks users to narrow filters above 250 documents or 3,000 keyword / 1,200 semantic passages. Conversation, base, and report results retain the existing capped metadata lists. The synthetic four-query benchmark hit the expected first result zero times for the title-only baseline, three for keyword, and four each for vector and hybrid. Vectors were assigned by construction, so these are wiring checks. Reproduce with `python scripts/benchmark_search.py --output artifacts/search/modes.json`.

Verification passed with 44 Laravel tests and 374 assertions, 87 Python tests with three environment-dependent skips, and the Next.js production build. Chrome passed the local streamed-answer, citation, keyword search, highlighting and preview workflow. Five focused Python checks covered the two provider formats, interrupted streams, and reading a checked claim before provider completion followed by closing the provider iterator. Live calls and the target Linux environment were outside this run.

For the pending manual accessibility audit, use keyboard only with NVDA and Firefox or Chrome on Windows. Check focus and announcements through sign-in and validation errors, chat through loading and verification, search and preview, then sign-out. Repeat at 200% browser zoom and at an equivalent 320 CSS-pixel viewport for 400% reflow. In preview, check Tab, Shift+Tab, Escape and restored focus. Repeat with Arabic speech enabled, paying particular attention to mixed-direction citations, filenames and numbers. Run the full Arabic, chart and collaboration checks when those workflows exist. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)

Changed files are `ai-service/main.py`, `ai-service/provider_api.py`, `ai-service/test_main.py`, Laravel's chat and search controllers, AI service adapter, Message model, API routes, additive client-turn migration and Knowledge API tests, `frontend/app/chat-stream.ts`, `frontend/app/page.tsx`, `frontend/app/workspace-search.tsx`, `scripts/preview_browser.mjs` and `scripts/benchmark_search.py`. Progress and release evidence are recorded in the [release review](RELEASE-REVIEW.md).

## Follow-up implementation and verification

| Requested feature | Verified status |
| --- | --- |
| Document preview | The Documents library opens an indexed-text preview. Chat citations open the selected document at its source location. An exact matching excerpt is highlighted. The preview shows version, archive state, and original page, heading, sheet or row labels where the parser supplies them. |
| Streaming chat | Open. The existing request still returns a single validated result. OpenAI and Gemini streaming, cancellation, retry semantics and in-flight authorization remain to be implemented and tested. |
| Full-text and semantic search | Open. Existing authorized metadata and conversation search remain available. Corpus search, ranking, content filters and search-result snippets remain to be implemented. See the scale findings before choosing a wide-search implementation. |
| Spreadsheet analytics | Open. Indexed sheet and row previews work. Deterministic query execution, provenance, export and charts remain to be implemented. |
| Collaboration | The existing organization smoke passed invitations, approval, restricted grants, feedback review and revocation. Conversation sharing, document comments and event notifications remain open. |
| Arabic interface | Open. Preview text retains automatic direction. A complete translated interface, RTL layouts, localized formatting and validation remain to be implemented. |

FastAPI reads a bounded page of eight passages from the existing index. Laravel checks tenant and document access before the read, then checks again before returning content. It rejects results for a document generation that changed in flight. Responses are private and non-cacheable. The preview renders plain text, with original source labels. Visual PDF, DOCX and spreadsheet layout rendering is outside this preview. Parser coverage and OCR determine which pages are available. Endpoint tests cover text-layer PDF, TXT, DOCX, CSV and XLSX. The browser fixture uses TXT.

The native modal focuses its title and has a separate focus target when a page loads. Headless Chrome through the running Next.js proxy verified Tab to Close, Escape dismissal, focus restoration, no viewport overflow at 320, 390, 768, 1280 and 1440 CSS pixels, and mixed Arabic and English stored text rendered as text. Its highlight uses dark ink on a light background with a measured 13.59:1 contrast ratio. These are targeted checks against WCAG 2.2. Screen-reader review, real zoom, complete contrast and focus-order checks, and mixed-direction workflows across the application remain open. [WCAG 2.2](https://www.w3.org/TR/WCAG22/)

The Next.js production build passed, Laravel passed 40 tests with 354 assertions, and Python passed 81 tests with three environment-dependent skips. The disposable SQLite API workflow passed nine personal cases and the organization workflow. The backend test checked grant revocation during preview retrieval. The existing RAG regression passed all 100 held-out cases at both tested chunk sizes, with 30/30 abstentions and 10/10 cross-owner isolation checks per run. The benchmark uses local synthetic evidence. Provider-generated claims are outside its scope.

To rerun the browser check, run `node scripts/preview_browser.mjs "<chrome-executable>" http://127.0.0.1:3000` against a disposable frontend, API, AI service and queue, configured for local inference. The test registers a synthetic account and uploads a synthetic document.

Changed product code includes `frontend/app/document-preview.tsx`, `frontend/app/page.tsx`, `frontend/app/style.css`, `backend/app/Http/Controllers/DocumentController.php`, `backend/app/Services/AiService.php`, `backend/routes/api.php`, and `ai-service/main.py`. Verification changes include `ai-service/test_main.py`, `backend/tests/Feature/KnowledgeApiTest.php`, `scripts/evaluate.py`, and `scripts/preview_browser.mjs`. The current release gates are in the [release review](RELEASE-REVIEW.md).

## Baseline inventory

The review covers the Next.js workspace, Laravel routes and access policies, FastAPI parsing and retrieval, existing benchmarks, and the deployment review. **Implemented** means a working path exists in the repository. Verification is listed separately.

| Module | Implemented | Partial or defective | Missing or conditional |
| --- | --- | --- | --- |
| Assistant | Model switching, recent authorized context, history search and deletion, cited answers, suggestions, feedback, multiple selected documents | Tool panels compete with chat. Selecting documents on mobile takes scrolling. Answer text and citation excerpts are plain text. | Streaming and cancellation, editing that branches history, folders, pinning, generated titles, configurable answer style, voice |
| Retrieval | Vector search, optional hybrid/RRF and corrective pass, version filtering, quote and citation validation, multilingual tests | Broad semantic faithfulness and derived arithmetic remain weak. Corrective use is experimental. | Measured reranking, decomposition, hierarchical retrieval, graph retrieval and broader adaptive budgets |
| Documents | PDF, Word, Excel, CSV, PowerPoint, text, Markdown, parser isolation design, deduplication, versioning, queue recovery, deletion | OCR depends on target tooling. Library controls share a narrow column. Version endpoint exists with limited UI. | Image uploads, general layout extraction, full-text search, cancellation, automated tagging and archive restore |
| Business tools | Report presets and editable DOCX drafts, deterministic document comparison, arithmetic expressions | Report prompts are fixed. Numeric report analysis is limited. | Dedicated spreadsheet analytics, charts, presentations and task-specific drafts or exports |
| Knowledge management | Knowledge bases, department labels, folders as metadata, tags, approvals, expiry | Knowledge base editing is embedded in the library. | Nested folders, favorites, relationships, freshness analytics and knowledge-gap workflow |
| Collaboration | Organizations, account-bound invitations, role checks, per-document grants, publication, answer feedback review | Approval and invitations are basic. | Team hierarchy, sharing threads or drafts, comments, mentions and activity history |
| Personalization | Browser theme setting and per-turn model selection | Theme has no system option. Original evidence has automatic direction. | Persistent user profile preferences, translated interface, favorites, account data export and deletion UI |
| Search | Authorized search across names, folders, conversations, knowledge bases and report titles | Search sits among several chat tools and returns metadata. | Semantic corpus search, passage highlighting and persistent recent searches |
| Analytics | Real usage, token/cost estimates, outcomes, model distribution, latency, requests and export | Metrics live in a chat-side panel. | Hosted quality dashboards, processing and availability trends |
| Quality | Development and held-out suites, synthetic corrective benchmark, budgeted live provider comparison, curated feedback candidates | Limited independently reviewed examples and live response reliability. | Prompt management, evaluation history UI, specialist assignment |
| Security | Authenticated routes, roles, tenant scoping, rate limits, private files, provider consent, index lifecycle and denial tests | Production identity, secrets rotation, provider privacy review, browser session strategy and target infrastructure controls require verification. | Enterprise SSO and comprehensive administrative audit export |
| Integrations | Service boundaries can support future connectors | Source approval and permissions must be defined per provider. | External provider connectivity and account synchronization. Real connections require approval. |
| Notifications | Real document processing states and errors | Inline statuses only. | Durable read/unread history, preferences and cross-device delivery |
| Export | Report DOCX, comparison and usage JSON, evaluation-candidate exports | File types cover individual workflows. | Conversation export, PDF and spreadsheet exports |
| Administration | Teams, roles, grants, invitations, model consent, approved model and daily request limit | Settings are packed into a disclosure beside history. | Full audit console, job control, feature management and spending limits |
| Performance | Bounded parsing, batched embeddings, request budgets and some baseline metrics | Document and knowledge-base client preloading uses pagination to fetch all pages. | Representative hosted profiling and measured optimization |
| Cost | Quotas, bounded context/output, estimates and embedding reuse | Missing token/cost values are supported. | Enforced spend ceilings and approved fallback |
| Infrastructure | Compose, CI gates, SQLite recovery, logs, readiness and operational notes | Target Linux and hosting verification remains open. | Verified production runtime, TLS ingress and staging recovery |
| Experience | Functional desktop flows, responsive CSS, keyboard-native controls | Flat information architecture, mobile reading order, mixed task panels and accessibility verification. | A tested product shell, guided overview and dedicated feature views |
| QA | Laravel/Python regressions, API end-to-end workflows, real provider evidence | Browser accessibility and interaction coverage is incomplete. | Repeatable browser regression and target performance suite |

## Prioritized backlog

| Priority | Work | Complexity and value | Acceptance and dependency |
| --- | --- | --- | --- |
| 1 | Separate workspace views, improve chat and library, add an overview | Medium. High everyday value. | Existing workflows remain reachable. Sidebar works at narrow widths. Loads use existing scoped APIs. |
| 2 | Release blockers and browser QA | High. Required for public rollout. | Real browser paths, accessibility checks, production identity and Linux staging verification, coordinated restore and private networking. |
| 3 | Evidence quality, full-text search and deterministic spreadsheet tools | High. High knowledge and analytics value. | Measure against baseline and require source provenance, documented budgets and tenant tests. |
| 4 | Conversation management, richer review and notifications | High. High collaboration value. | Specify resource ownership, permission changes, delivery state and privacy before new API routes. |
| 5 | Optional integration and graph work | High. Use-case dependent. | Named approved integration, provider terms, source permission synchronization and a measured graph baseline. |

## Navigation and design decisions

| Area | Views |
| --- | --- |
| Workspace | Overview, AI Assistant, Conversations, Search |
| Knowledge | Documents and knowledge base management, Compare documents, Business reports |
| Management | Usage analytics and Feedback review for eligible roles, Organization |
| Header | Workspace search with Ctrl/Cmd+K, indexing updates, profile menu, theme and sign-out |

The overview leads with workspace activity and actions. Chat has a dedicated composer and expandable source selection. The library offers name, folder and tag filtering, a status filter, name/date order, version history, and up to five uploads in a batch. Upload status comes from the queue and document records. Batch uploads use the existing single-file API sequentially, and accepted files stay visible if a later upload fails. Status polling schedules its next request after the current refresh finishes. Search uses the existing scoped API and reauthorizes results when opened.

Saved conversations support renaming and a JSON export from a fresh authorized read. The rename endpoint uses the established workspace scope and rechecks document dependencies before saving. The interface shows an active view, keyboard focus indicators, a skip link, safe plain-text AI answers and original-script citation excerpts. The theme uses the operating system preference by default and supports an explicit local override. The indexing menu is a current-status view.

## Checklist status

| Item | Status |
| --- | --- |
| Reorganize navigation | Delivered for existing tools. |
| Improve dashboard | Real document totals, recent records and entry actions delivered. Usage analytics is a separate view. |
| Redesign AI chat | Delivered for the existing request flow, with source selection, copy, reuse and scoped rename. Streaming, cancellation, branching, and rich formatting are open. |
| Improve document management | Batch upload, filtering, sorting and version history delivered. Document preview, size display, bulk edits and processing cancellation are open. |
| Implement advanced AI tools | Existing reports and comparisons have separate entry points. Spreadsheet analytics and the broader tool catalog are open. |
| Improve knowledge management | Existing bases, metadata, version and approval workflows remain accessible. New hierarchy, descriptions, favorites and relationships are open. |
| Build collaboration features | Existing organization roles, grants, invitations, approvals and feedback remain accessible. Sharing and comments are open. |
| Implement advanced search | Global shortcut and view delivered. Semantic search, document text search and passage highlighting are open. |
| Build analytics dashboards | Existing real usage dashboard has a dedicated view. Evaluation and processing dashboards are open. |
| Improve personalization | System appearance and theme override delivered. Profile management, language preferences and cross-device persistence are open. |
| Strengthen security | Rename uses scoped authorization. Broader session and production identity work is open. |
| Optimize RAG accuracy | Existing suite retained. No ranking or generation defaults changed as part of this frontend increment. |
| Optimize performance and API costs | No extra model calls are required by the redesigned views. Representative profiling and a cost controls increment are open. |
| Complete mobile responsiveness | Main overview, chat and library use a compact layout. Representative checks only. |
| Complete accessibility review | Keyboard search, accessible names, focus and reduced motion are covered in the design. Full assistive-technology and contrast review are open. |
| Run full regression testing | Existing backend and RAG suites plus representative browser and API workflows. |
| Complete professional product review | Current feature and release gaps are documented. Final release review remains open. |

## Product assessment

Scores are engineering judgments based on this local review. A score of 5 means a useful capability with important gaps. A 7 means the representative workflow is verified locally. A 10 requires comprehensive evidence across the intended workflows, user groups and hosting environment. The scores are neither benchmark percentages nor an accessibility certification.

| Area | Score | What was evaluated |
| --- | ---: | --- |
| Usability | 7/10 | First-time registration and orientation, employee search and chat, workspace switching and separate administration. Deeper onboarding and durable preferences remain open. |
| Functionality | 7/10 | Scoped document handling, citations, reports, history, role controls and usage work through existing APIs. Spreadsheet analysis, streaming and external integrations are open. |
| Visual design | 7/10 | Reviewed desktop overview and mobile document screenshots for hierarchy, spacing and legibility. Interface translation and broader visual coverage remain open. |
| Accessibility | 6/10 | Native controls, focus visibility, skip navigation, keyboard search and mobile overflow. Assistive-technology and full contrast audits remain open. |
| Performance | 5/10 | Production build and bounded local flows. There is no before/after frontend performance benchmark, and large shared libraries still need representative profiling. |
| AI quality | 6/10 | Local acceptance and recent budgeted live-provider evidence cover grounded English and Arabic answers. General faithfulness, provider reliability and derived arithmetic are still limited. |
| Security | 7/10 | Existing tenant and grant tests and a scoped rename regression. Target infrastructure, production identity and session review remain open. |
| Maintainability | 6/10 | Existing services and contracts were retained. Navigation has a dedicated component. Workspace effects and orchestration still live in one large client component. |
| Production readiness | 3/10 | Local build, browser and API evidence. Public hosting still depends on the release gates in the release review. |

### Review perspectives

- A first-time user can start from the overview and see upload and indexing guidance.
- A nontechnical employee can select sources, ask a question and inspect its excerpts without opening reports or administration.
- A department manager can open knowledge base controls and version history in the library, and see the existing feedback and usage views.
- An organization administrator has a separate organization view for invitations, roles, provider permission and limits.
- An AI engineer can inspect the existing cited responses, model selection and audit artifacts. The UI does not yet display evaluation history.
- A mobile user can collapse navigation and open the currently needed view. Tablet breakpoints, touch interaction and assistive technology need a broader test matrix.

## Verification

- Laravel passed 39 tests with 341 assertions. The rename regression covers ownership, workspace selection, invalid titles, discoverability and revoked document access.
- Python passed 77 tests with three environment-dependent skips. The strict held-out RAG run passed 100/100 synthetic cases with 100% citation recall and 69.44% citation precision. The local test-client p50 was 4.35 ms and p95 was 23.95 ms. These figures are retrieval regression measurements on synthetic documents.
- Next.js production compilation, TypeScript and static generation passed after the final polling adjustment. The browser workflow below ran before that adjustment, and slow-network polling was not independently timed.
- All eight personal scenarios and the organization workflow passed through the Next.js API proxy on a disposable SQLite stack. The workflow covered English and Arabic evidence, document revisions, export and tenant revocation.
- Chrome verified signup, navigation, two-file upload, filtering, indexed local answers, citation expansion, conversation rename, history, analytics and reports navigation, Ctrl+K search and focus, 390-pixel layout without horizontal overflow, and sign-out. Screenshots are in `artifacts/product-review/`. The desktop and mobile checks used synthetic accounts and files.
- These runs made no paid AI requests. Existing live provider measurements remain in [the live RAG evaluation](LIVE-RAG-EVALUATION.md).

## Files and release status

The redesign changes `frontend/app/page.tsx`, `frontend/app/style.css`, `frontend/app/workspace-navigation.tsx`, and `frontend/app/workspace-search.tsx`. Scoped rename changes `backend/app/Http/Controllers/ChatController.php`, `backend/routes/api.php`, and `backend/tests/Feature/KnowledgeApiTest.php`. The README, release review and this review describe the current UX and verification. Browser screenshots and the RAG report are generated artifacts.

Public hosting remains gated by [the release review](RELEASE-REVIEW.md). Planned features in the checklist remain in their respective backlogs. Next, complete repeatable browser accessibility testing, then evaluate deterministic spreadsheet operations and authorization-aware full-text search as separate changes.
