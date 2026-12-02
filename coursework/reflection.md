# Vibe Coding Reflection

Section 4 of the brief: **three meaningful AI interactions per student** (solo project: three in all), each answering
four questions. At least one must be a problem and how you worked through it. Short notes or captioned screenshots are fine; no full chat
logs.

The candidates below come from this repo's history.

The exact prompts are in the Claude Code session logs under
`~/.claude/projects/-home-uduah-Desktop-homeServer-apps-paper-reader/` (JSONL, one file per session). Search them for
a keyword from the story to find the prompt, and quote it verbatim or shorten it with "…".

---

## Template (copy once per interaction)

### N. Title: what it was about, in a few words

- **What I wanted:** the feature or problem, one or two sentences.
- **What I asked:** the prompt, quoted (shortened if long).
- **What happened:** what the AI produced, including what was wrong or missing.
- **What I did next:** what I checked, how, and the follow-up prompt or change. End with the outcome.
- *Optional:* a screenshot or before/after figure, with a caption.

---

## Candidates (pick 3, mix one feature, one problem, one decision)

| # | Story | Kind | Evidence |
| --- | --- | --- | --- |
| A | Keyword search matched ~98% of chunks because every word, stopwords included, was OR-ed. Tried weighting keyword search down (0.5): it removed good keyword-only hits too, so it was rejected. Chosen fix: drop stopwords and keep a keyword hit only if its meaning score is at least the median. Measured on 8 questions. | Problem + iteration | `ac52042`, NOTES.md "Keyword fusion" |
| B | Choosing a reranker: asked for a benchmark of `gte-reranker-modernbert-base` vs `Qwen3-Reranker-0.6B` on a 6 GB GTX 1660. Qwen ranked better but took ~7 s a search; fp16 turned out 3–4× *slower* than fp32 on this card. Chose gte. | Decision, measured | `399bc15`, NOTES.md "Reranker benchmark" |
| C | "What is the cost of the dish rack?" on a receipt returned the whole receipt as one result: the chunker treated every heading on page 1 as front matter. Fixed for one-page documents (chunker v3); the item line came first at relevance 0.91. Then switched to paragraph chunks (v4). | Problem | `a0ede8b`, NOTES.md "Chunker v4", "Rerank 30, chunker v3" |
| D | A renamed PDF kept vectors made with its old name, because the cache key hashed only the text. Found by comparing stored and fresh embeddings (cosine 0.90–0.99, should be 1.0). | Problem, found by checking AI output | `e205b3a`, NOTES.md "Rename bug" |
| E | Uploads broke when the app was opened from another device: `crypto.randomUUID` doesn't exist over plain HTTP on a hostname, only on localhost or HTTPS. | Problem | `79b6e26` |
| F | The first UI used `prompt()` and `alert()`. Asked for themed dialogs instead, then a UI guide pass (spacing, type, empty and loading states) across the app. | Iteration on usability | `0009708`, `9b2a55f`, `d13dc10`, `ui_design_guide.md` |
| G | MCP over HTTP behind the reverse proxy answered 421: the DNS-rebinding check only accepted a Host header with a port. | Problem | `f994b64` |
| H | Deleting a PDF and uploading another could reuse its id, so old citations and links pointed at the wrong document. Fixed with AUTOINCREMENT. | Problem, found in review | `7d293b9`, `3e9a366` |
| I | Asked for the Ask panel to save questions; then grouped them into chats so the future agent has a clear context boundary. | Feature, iterated | `b9f79c3`, `d6a8ea3` |

A, C and either B or D make a strong set: two problems found by testing the AI feature's output, and one measured
decision. They also give the video its "problem I hit" segment.

## My three interactions

### 1. TODO

### 2. TODO

### 3. TODO

## Lessons learned

*3–5 bullets, used in the report's §10 and the video. E.g.: check the AI feature on real questions, not just that the
code runs; measure before choosing a model; small, specific prompts with a clear "done" worked better than broad
ones; the AI's first version often worked on localhost and failed elsewhere.*
