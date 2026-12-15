# Frappe AI Assistant

A permission-aware chat assistant for Frappe v16, ERPNext and HRMS. It runs **inside** your Frappe
bench: no separate server, no API key/secret for users, no nginx rules.

- Reads records and reports with the **signed-in user's own permissions** (Role Permissions,
  User Permissions, permlevel) because every read goes through `frappe.get_list` / `frappe.get_doc` as that user.
- Changes (create, update, submit, cancel, delete) are proposed first; the user must click **Confirm**.
  Frappe still checks permission when the change is applied.
- Answers HR policy questions from documents you place on the site.
- Works on any Frappe site. HR tools only return data if HRMS/Employee records exist.

## Install

```bash
cd ~/frappe-bench
bench get-app https://github.com/abu-ferdous-shawon/AI_HR --branch <branch>   # or: bench get-app /path/to/frappe_ai_assistant
bench --site your.site install-app frappe_ai_assistant
bench --site your.site migrate
bench build --app frappe_ai_assistant     # only needed if assets are not picked up
bench restart
```

If the app lives in a subfolder of a repository, point `bench get-app` at a repository that has
`pyproject.toml` at its root (this folder, `frappe_ai_assistant/`).

## Configure (once per site)

1. Open **AI Assistant Settings** (search the awesomebar). Add the **Gemini API key**
   (the key is stored encrypted as a Password field).
2. If HRMS is not installed, remove `hrms_core` from **Knowledge packs**.
3. Click **Index > Build / refresh index**. This reads DocType and report *metadata* (never record data)
   as Administrator in a background job and builds the search index. Refresh is scheduled daily or weekly,
   or after you install another app.
4. For policy answers, a System Manager can open **HR Policy Documents** in **AI Assistant Settings**
   and upload a PDF, DOCX, TXT, or Markdown file. The assistant searches these documents on this site
   and picks up changes on the next policy search. The site stores the files in `private/ai_assistant/policies/`.
5. Reload Desk. The chat button appears bottom-right for every signed-in user.

Make sure the background workers are running (`bench start` in development, supervisor in production);
index builds use the `long` queue.

On an existing site, run `bench --site your.site migrate` after updating to create the chat history table.
Desk shows a welcome message at sign-in. Open the assistant to resume the latest chat or select **History**
to open earlier chats. The transcript stores conversation text, uploaded image counts, and generated
report names for the account that sent them. Full transcripts are available for chats saved after the update.

## What runs where

| Piece | Location |
|---|---|
| Chat widget JS | `public/js/` (loaded by `hooks.py`, calls `/api/method/frappe_ai_assistant.api.*`) |
| Endpoints | `api.py` (`chat`, `confirm`, `record_form_*`, `propose_record`, `download_report`, `picture`, `sync_index`) |
| Settings | DocType **AI Assistant Settings** |
| Engine (agent, retrieval, tools, masking, mutations) | `engine/` |
| Frappe access layer | `engine/frappe_client/client.py` (in-process, permission checked) |
| Chat history | Site database, available to the signed-in account that owns the conversation |
| Guided forms, pending confirmations, exports | Redis cache (all workers share it) |
| Index, policies, report files | `sites/<site>/private/ai_assistant/` |
| Audit log | `logs/ai_assistant_audit.log` |

## Security model

- Frappe authenticates and CSRF-protects every call; all endpoints refuse Guest.
- No global admin key is used for user questions. The only elevated access is the "service" client,
  restricted to declared purposes (identity lookup, roles, team lookup, metadata indexing).
- Confirmation tokens are single-use, expire in 5 minutes and are bound to site, user, conversation
  and the browser session id.
- Field values listed as confidential by the profile or knowledge packs are masked before reaching the model.
- Chat text and tool results are sent to the configured model provider (Gemini/Groq). Check that this
  is acceptable for your data before enabling it.

## Voice input

In **AI Assistant Settings → Voice input**, enable the microphone and choose **Auto** or **Banglish**.
Leave **Speech model** blank to use the chat model, or select a Gemini model that accepts audio
and is available on your existing project's [free tier](https://aistudio.google.com/docs/pricing).
Use an unbilled Gemini project to stay on the free tier. Google's
[rate limits](https://aistudio.google.com/docs/rate-limits) apply in addition to your site limit.

Desk needs HTTPS or localhost for microphone access. Recordings are limited to 60 seconds and 4 MB.
The assistant sends the audio to Google for transcription. Check the
[Gemini API data terms](https://aistudio.google.com/docs/terms#data-use-unpaid) before enabling
this feature, and avoid dictating sensitive, confidential, or personal information on the free tier.
The app processes audio in memory and puts the transcript in the composer for review before you send it.

## Status

Written against Frappe v16 APIs and exercised with a stand-in `frappe` module (reads, permission errors,
confirmation tokens, conversation memory, report/picture storage, a full chat turn with a fake model).
It has **not** yet been run on a live bench: do a pass on a staging site first (see the checklist below).

### First-run checklist

1. `bench --site X migrate` creates **AI Assistant Settings** without errors.
2. As a normal user, ask "what is my leave balance?" and a question about a DocType they cannot read:
   the second must be refused by Frappe, not by the assistant.
3. Ask for a small change (for example update your phone number), check the confirmation card, confirm,
   then verify the Version log shows your user.
4. Run **Build / refresh index** and check **Error Log** and `logs/worker.error.log` for tracebacks.
# Frappe_ai_chatbot
