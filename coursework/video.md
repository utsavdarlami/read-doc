# Demonstration video plan (~5 minutes)

Solo: you narrate throughout; show your face at least at the start (a webcam corner is enough). Brief section 9D asks for: the problem, the full input-to-result workflow, data
saved and retrieved, how AI coding tools helped, one problem and what you learned, and the graduate enhancement.

Record the app part as one take on a prepared project (sample PDFs already processed, plus one fresh upload) so no
time is lost waiting for models. Hide `.env` and terminals with secrets.

| Time | Section | Show | Say |
| --- | --- | --- | --- |
| 0:00–0:30 | Problem | Home page (F4) | Searching a pile of papers by keyword misses passages phrased differently; I built a Document Q&A assistant |
| 0:30–1:15 | Input + AI processing | Drop a PDF; progress; block outlines appear (F5, F6) | docling splits each page into labelled blocks; text is chunked and embedded locally |
| 1:15–2:15 | Ask → results | Type a sample question; ranked passages; click one, document opens selected (F7, F8) | Meaning + keyword search, reranked; relevance bar; every passage cites its block |
| 2:15–2:45 | Saved and retrieved | Restart backend, reload: chats and results still there; `sqlite3` query (F9) | What's stored and where: SQLite tables `sessions` and `asks` |
| 2:45–3:30 | Graduate enhancement | Claude Code with MCP answering with `[doc:page:index]` citations, opening one (F11); flash F12 | An agent with 11 tools reads, searches and quotes the library; answers are grounded and checkable |
| 3:30–4:30 | How AI coding helped + one problem | Commit timeline (F15); one before/after from the reflection (F16 or numbers) | One or two interactions: what I asked, what went wrong, how I checked and fixed it |
| 4:30–5:00 | Lessons + limits | Report §9 list | Two lessons; what's unfinished |

Checks before recording:
- [ ] Sample questions return good results on the demo project
- [ ] Workers running; a search takes about a second
- [ ] Browser zoom so text is readable at 1080p
- [ ] Rehearsed explaining §2 of the report (how frontend, database and AI connect; course §5)
