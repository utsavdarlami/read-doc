# Ideas

A document reader and writer that runs in the browser, with an agent. Research papers first; receipts, invoices and other financial documents later, with extraction and analysis.

## Reader
- Docling splits each page into blocks: headings, paragraphs, tables, figures, equations.
- Annotations: highlights, underlines, sticky notes.
- Notes in the margin, joined to their text by a line.
- Quick AI actions on a selection: Explain, Why, Define.

## Projects
- A project is a collection of PDFs, created by uploading them.
- A sidebar lists the PDFs in the current project.
- Each PDF is segmented once, when it's uploaded, and the result is stored.

## Writer
- A notes or draft panel next to the PDF.
- Typing `@` references a block or text in any PDF in the project.
- Clicking a reference jumps to that spot in the PDF.

## Agent
- Chat with a single paper or with the whole project.
- Tools: search blocks, read a block or page, cite a block.
- Answers come with clickable block citations.
- Table content and figure images can be used as context.

## Search and Ask: notes and extracted values (later)
Ask is embedding and keyword search, so notes and extracted values should be found by it too. Discussed 2026-12-02;
parked for later.
- Each note, and each extracted value, becomes its own entry in the search index beside the document's chunks (not
  text appended to a chunk: a note edit would then re-embed the passage, and a match wouldn't show why).
- A note is indexed with the passage it marks (`note: key result | passage: "…"`); the note alone means little.
- A value is indexed as its key and value together, with the schema (`Receipt · Tax: $2.17`), edits applied, "not
  found" skipped, one entry per table row. The key carries the meaning; a bare number doesn't embed well.
- Results show a tag ("Your note", "Receipt · Tax") above the passage and jump to the block; a note and its passage
  show once, together.
- Kept current on note save/edit/delete and extraction finish/edit/revert. Embedded on the query worker (CPU): short
  texts, and on the GPU queue they'd wait behind parses.
- Notes help most (your words aren't in the document). Values help most for edited values and forms whose labels sit
  far from their values (the W-2).

## Decisions
- Browser only for now. It may be wrapped in Tauri or Electron later.
- Storage: SQLite plus a folder of PDFs on the backend.

## Build order
1. Projects: upload, sidebar, stored segmentation.
2. Annotations.
3. Notes and writer with `@` references.
4. Agent chat with block citations.
