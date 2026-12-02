# Coursework submission kit (temporary)

Material for the "Vibe Coding Project: Build an AI-Powered Web Application" submission (solo project), using Document Reader as the
**Document Q&A Assistant**. Delete this folder after the course is graded (planned: mid/late December 2026).

| File | What it is | Becomes |
| --- | --- | --- |
| [report.md](report.md) | Outline of the submission README (section 9A), with what to write in each part | The README you hand in |
| [reflection.md](reflection.md) | Template for your 3 AI interactions (section 4), with candidate stories from this repo's history | Vibe Coding Reflection (9C) |
| [figures.md](figures.md) | Every figure and screenshot to make: what it shows, how to capture it, file name | Images in `figures/` |
| [video.md](video.md) | ~5 min demo script | Demonstration Video (9D) |
| `figures/` | Where the images go | |

## Rubric → evidence

| Rubric item (points) | Where it's shown | Status |
| --- | --- | --- |
| Vibe coding process and reflection (30) | reflection.md, git history (29 commits, 11–30 Nov), F15 timeline | Candidate stories listed; pick 3 and write them up |
| Working app and integration (30) | F2 workflow, F3 database, F9 persistence proof, video part 2 | Works today |
| Useful AI functionality + grad enhancement (15) | F6 layout blocks, F7 Ask panel, F11 Claude with citations, F12 retrieval pipeline | See open question 2 |
| Individual understanding and participation (15) | Contribution statement, you in the video explaining the 6 points in §5 of the brief | Contribution statement to write |
| Usability and demonstration (10) | F4–F8, F10 screenshots, video | Works today |

Requirement checklist (section 3):

- [x] Frontend: enter/select information (upload PDFs, type questions), trigger AI (upload starts segmentation, Ask runs search), view results, view saved information (chats, notes)
- [x] Database: SQLite `backend/data/library.db`; survives refresh and restart
- [x] AI feature: docling layout segmentation, EmbeddingGemma embeddings, gte reranker
- [x] Full workflow: question → embed + hybrid search + rerank → saved in `asks`/`sessions` → listed in the Ask panel, reopened later
- [ ] Graduate enhancement named and demonstrated in the README (see report.md §8)
- [ ] Your name, contribution statement, reflections
- [ ] Sample data instructions (the repo's `demo/` folder is gitignored; see report.md §5)
- [ ] No secrets in the submission: `.env` is gitignored; `.env.example` has placeholders. Check again before zipping.

## Open questions to settle early

1. **Does the app "answer" questions?** The Ask panel returns the passages that answer a question, ranked and saved,
   but writes no answer itself. Written answers with citations come from Claude through the MCP server, outside the
   web page. That is defensible (retrieval with a reranker is a Q&A feature, and the agent with tools is a strong
   enhancement), but the sample project says "answer questions" and the first graduate example is "answering
   questions using uploaded documents and showing supporting sources". Generating a short answer in the Ask panel
   from the top passages, citing block ids, would match both exactly. It's already the next step in NOTES.md and
   needs a decision on credentials (API key or the Claude Code login).
2. **How the grader runs it.** The full stack needs Docker, three workers and ~2 GB of models; a GPU is optional (the
   workers fall back to the CPU, about 10× slower). Decide: repo link plus the video as the main evidence, or also a
   CPU-only quick start in the submission README.
3. **Repo visibility.** If you submit a link, the grader needs access to `github.com/utsavdarlami/read-doc`.
