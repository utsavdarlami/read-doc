# Using Document Reader

How to do things in the app. For what it is and how it works, see the [README](../README.md).

## Signing in

Everyone has an account and their own library: their projects, documents, notes, chats and extractions, which nobody
else can see or reach, even with a link. Whoever runs the server adds people, and can let visitors in as guests (below).

**Settings** (the round button with your initial, top right) has your account, **Change password**, **Sign out**, and
your **access tokens** for Claude. A sign-in lasts 30 days from when you last used it.

**Delete account** in Settings deletes your account and everything in it (documents, notes, chats, extracted values), right
away and for good. It asks for your password. The account that runs the server can't be deleted there.

Whoever runs the server manages its users on a separate admin site: they add someone, set a forgotten password, sign
someone out everywhere, suspend them (they can't use the app, but their library is kept) or remove them along with their
whole library. There they see when each person was last here, how many pages they used this month, how much space they use,
and the IP addresses they used in the last 30 days, but nobody's documents, notes or questions.

## Adding documents

Drop PDFs anywhere on the page, or use **Add documents** in the sidebar. PNG, JPEG and WebP images (a photographed
receipt, a scan) work too: each becomes a one-page document, and its text is read with OCR. Each document is processed
once, a few pages at a time, and its progress shows in the sidebar. You can start reading straight away: blocks appear
on the pages as they're found. If processing stops partway, **Retry** picks up where it left off. **Re-parse** in a
document's menu processes it again from the start.

A document can have up to 200 pages and 50 MB. Two of yours are read at a time; the rest wait their turn.

**Guests.** When whoever runs the server lets visitors in, the sign-in page has **Continue as guest**: pick a name and a
password, and you have a library of your own, with copies of the sample documents to try. It lasts 7 days, then the account
and everything in it are deleted. Guests can have 20 pages of documents processed in all, and have no access tokens. No other
visitor can see your library.

You have **50 pages a month**, unless whoever runs the server gave you another number. Adding a document, re-parsing it
and extracting from it each use its number of pages; reading, searching, asking and notes are free, and so is trying again
after a failure. The foot of the sidebar shows what's left and when it resets (the first of the month, UTC). Deleting a
document doesn't give its pages back. Something that needs more than you have left is refused, and uses nothing.

Your documents can take **1 GB** in all (a guest's 100 MB), unless whoever runs the server gave you another number.
Settings shows how much you use. Deleting documents makes room again.

## Reading

Every page is split into labelled blocks (title, heading, paragraph, figure, table, equation, reference…), each
outlined in its own colour. **Blocks** in the top bar turns the outlines off when you just want to read. The two themes,
Marginalia (light) and Ink (dark), switch with the sun/moon button.

[<img src="../coursework/figures/f6-blocks.png" alt="Detected document blocks and an open reference card" width="720">](../coursework/figures/f6-blocks.png)

*Detected block types and the permanent reference for a selected block.*

## Highlights and notes

| To | Do this |
| --- | --- |
| Highlight text | Select it, then pick a colour in the toolbar |
| Highlight whole blocks | Click a block; Shift-click to add more, even across pages |
| Highlight part of a figure | Hold Alt and drag a box over it |
| Add a note | Choose **Note** in the toolbar, or click a highlight and write in its card |
| Save a note | Click away, or press ⌘/Ctrl + Enter |
| Go to the next / previous highlight | `]` / `[` |
| Clear the selection | Esc |
| Copy a block's text | Click the block, then **Copy text** or ⌘/Ctrl + C |

Notes line up in the margin beside the passage they belong to. **Notes** in the top bar has three views: **Margin**,
**List** (every highlight in reading order, filtered by colour or to those with notes) and **Outline** (jump between
sections).

Clicking a block opens a card with its text and a reference such as `@[m7c4h2pz9e:5:3]`. **Copy reference** copies it,
to paste into your notes.

[<img src="../coursework/figures/f10-notes.png" alt="Highlights and notes shown in list view" width="720">](../coursework/figures/f10-notes.png)

*Highlights and notes in reading order.*

## Asking questions

**Ask** in the top bar (or `/`) opens a panel beside the document. Type a question and press Enter. The panel lists the
passages that answer it, best first, each with its document, page and section, your question's words marked, and a bar
showing how strongly it matches. Search goes by meaning as well as by keyword, so a passage that says the same thing in
other words is found too.

- With a document open, choose **This document** or **All** under the question box.
- Click a passage to open it: the document scrolls to it and selects its blocks, ready to highlight.
- Questions are kept in **chats**, saved with the project with the passages found. The chat's name at the top of the
  panel opens the list of chats; the pencil starts a **New chat**, and ⋯ renames or deletes one.
- Hover a question and click the circular arrow to search again (for documents added since).
- A note under the results says when search was weaker than usual: by keyword only, not reranked, or documents still
  being processed.

This finds passages; it doesn't write answers. For an answer written with citations, connect Claude (see the README).

| Ranked results | Opened source | Saved chats |
| --- | --- | --- |
| [![Ask results](../coursework/figures/f7-ask.png)](../coursework/figures/f7-ask.png) | [![Opened source passage](../coursework/figures/f8-open-passage.png)](../coursework/figures/f8-open-passage.png) | [![Saved Ask chats](../coursework/figures/f9-persistence.png)](../coursework/figures/f9-persistence.png) |
| Ask across a project. | Inspect the cited block. | Reopen earlier questions. |

## Extracting values

**Extract** in the top bar pulls values out of the open document: a receipt's store, date and total and each item, or a
statement's accounts and balances.

1. Pick a **schema**, or make one: a list of fields, each a single value or a list of rows (like a receipt's items).
   There are examples to start from: a receipt, a utility bill, a W-2 and a brokerage statement.
   A project can have several schemas; the panel remembers which one each document used.
2. Press **Extract**. Each field shows the value found; one the model was less sure of (below 95%) gets a **Check**
   tag.
3. Click a value and the page shows exactly where it is, highlighted, with the block (or table) it came from outlined.
4. Fix a value by typing, or select text in the page and choose **Use as** in the toolbar. Your edits are kept when you
   run it again.

Every value is a piece of the document's own text, never generated, so it always points at where it came from.

| Define the schema | Review the output |
| --- | --- |
| [![Receipt schema fields](../coursework/figures/f18-extraction-schema.png)](../coursework/figures/f18-extraction-schema.png) | [![Extracted receipt values](../coursework/figures/f19-extraction-output.png)](../coursework/figures/f19-extraction-output.png) |
| Describe the fields and table columns to extract. | Review extracted values and anything marked **Check**. |

## Links

The address bar always shows where you are, so refresh, the back button and shared links all work:

| Address | Opens |
| --- | --- |
| `/` | Home: all your projects |
| `/settings` | Your account, access tokens and (admins) people |
| `/projects/k3x9p2qa7m` | A project |
| `/projects/k3x9p2qa7m/documents/m7c4h2pz9e` | A document |
| `/projects/k3x9p2qa7m/documents/m7c4h2pz9e#m7c4h2pz9e:5:3` | A document, scrolled to that passage and selected |

Ids are random, so an address says nothing about how many projects or documents there are, and can't be guessed. A
block's id starts with its document's id. Links only open for the person whose library it is. Selecting a block puts its
id in the address, so copying the address gives a link to that exact passage.
