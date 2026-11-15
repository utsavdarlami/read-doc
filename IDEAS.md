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

## Decisions
- Browser only for now. It may be wrapped in Tauri or Electron later.
- Storage: SQLite plus a folder of PDFs on the backend.

## Build order
1. Projects: upload, sidebar, stored segmentation.
2. Annotations.
3. Notes and writer with `@` references.
4. Agent chat with block citations.
