"""The tables. `Library.init` runs this on every start: it creates whatever is missing."""

# Ids are random text (app/core/ids.py), never counted, so they say nothing about how many there are and can't be guessed.
# Every column that holds one is TEXT: with INTEGER affinity, an id made only of digits would be stored as a number.
# Block ids ("pdf:page:index"), file names, citations and the client's state all hold these ids.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,  -- what they sign in with, or their email
  email TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password TEXT NOT NULL,  -- app/features/accounts/security.py: scrypt$N$r$p$salt$key
  admin INTEGER NOT NULL DEFAULT 0,  -- can add and remove people, and see the pipeline's status
  created TEXT NOT NULL,  -- UTC
  suspended TEXT,  -- since when they may not use the app, UTC; NULL: they may. Their library is kept
  seen TEXT,  -- last here, UTC, to five minutes
  page_limit INTEGER,  -- pages they may have processed a month (app/limits.py); NULL: no limit
  storage_limit INTEGER,  -- MB their files may take (app/limits.py); NULL: no limit
  guest_until TEXT  -- a guest's account and library are deleted then, UTC (accounts/guests.py); NULL: not a guest
);
CREATE TABLE IF NOT EXISTS settings (  -- what an admin turns on and off: guests_open
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS visits (  -- where each user was here from in the last 30 days (accounts/activity.py)
  user_id TEXT NOT NULL REFERENCES users(id),
  ip TEXT NOT NULL,  -- an IPv4 address, an IPv6 /64, or 'local'
  first TEXT NOT NULL,  -- UTC
  last TEXT NOT NULL,
  PRIMARY KEY (user_id, ip)
);
CREATE TABLE IF NOT EXISTS usage (  -- work each user asked of the GPU
  user_id TEXT NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL,  -- parse | reparse | extraction | reset
  pages INTEGER NOT NULL,  -- a reset's are negative: what it gave back
  pdf_id TEXT NOT NULL,  -- not a reference: the count stays when the document is deleted
  created TEXT NOT NULL  -- UTC
);
CREATE INDEX IF NOT EXISTS usage_user ON usage(user_id, created);
CREATE TABLE IF NOT EXISTS tokens (  -- sign-in sessions (a cookie) and access tokens (agents, scripts)
  id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL,  -- session | api
  name TEXT NOT NULL DEFAULT '',  -- an access token's label, e.g. "Claude Code on my laptop"
  hash TEXT NOT NULL UNIQUE,  -- SHA-256 of the secret; the secret itself is never stored
  created TEXT NOT NULL,  -- UTC
  used TEXT,  -- last use, to the hour
  expires TEXT  -- sessions only, UTC; pushed back as they are used
);
CREATE INDEX IF NOT EXISTS tokens_user ON tokens(user_id, kind);
CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  user_id TEXT REFERENCES users(id),  -- the owner; NULL only for a library from before accounts, until its admin exists
  name TEXT NOT NULL,
  created TEXT  -- UTC 'YYYY-MM-DD HH:MM:SS'
);
CREATE TABLE IF NOT EXISTS pdfs (
  id TEXT PRIMARY KEY,
  project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  pages INTEGER NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,  -- segmented pages 1..done
  error TEXT,
  created TEXT,  -- when it was uploaded, UTC
  schema_id TEXT  -- the schema Extract shows for it at first: a guest's sample has one that fits; NULL: the project's last
);
CREATE TABLE IF NOT EXISTS samples (  -- documents every new guest gets a copy of: only those put here by hand (accounts/cli.py)
  pdf_id TEXT PRIMARY KEY REFERENCES pdfs(id),
  project TEXT NOT NULL DEFAULT 'Samples',  -- the name of the guest's project its copy goes in
  example TEXT  -- the example schema that fits it (features/extract/examples), which the project then has; NULL: none
);
CREATE TABLE IF NOT EXISTS blocks (
  id TEXT PRIMARY KEY,  -- "pdf:page:index", index = reading order within the page
  pdf_id TEXT NOT NULL REFERENCES pdfs(id),
  page INTEGER NOT NULL,
  label TEXT NOT NULL,
  text TEXT NOT NULL,
  box TEXT NOT NULL,  -- JSON [x0, y0, x1, y1], page fractions, top-left origin
  cells TEXT,  -- tables only: JSON [{row, col, col_end, text, header, box}], docling's cells; text is docling's Markdown
  lines TEXT  -- a block of several text cells (lines, OCR'd words): JSON [{text, box}], to point at part of it
);
CREATE INDEX IF NOT EXISTS blocks_pdf ON blocks(pdf_id, page);
CREATE TABLE IF NOT EXISTS annotations (
  id TEXT PRIMARY KEY,
  pdf_id TEXT NOT NULL REFERENCES pdfs(id),
  kind TEXT NOT NULL,  -- highlight | underline
  color TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  quote TEXT NOT NULL DEFAULT '',  -- the selected text, empty for figures and regions
  anchors TEXT NOT NULL,  -- JSON [{page, block_id, rects: [[x0, y0, x1, y1], ...]}], page fractions
  page INTEGER NOT NULL,  -- where it starts (first page, topmost rect), for reading order
  top REAL NOT NULL,
  created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS annotations_pdf ON annotations(pdf_id, page, top);
CREATE TABLE IF NOT EXISTS chunks (
  id INTEGER PRIMARY KEY,  -- internal only: the keyword index's rowid
  pdf_id TEXT NOT NULL REFERENCES pdfs(id),
  page INTEGER NOT NULL,  -- where it starts, for reading order
  top REAL NOT NULL,
  block_ids TEXT NOT NULL,  -- JSON, in reading order: what a search result cites
  text TEXT NOT NULL,
  hash TEXT NOT NULL,  -- of the text: unchanged text keeps its vector when a document is indexed again
  model TEXT NOT NULL,  -- retrieval.INDEX: embedding model + chunker version; a different one means re-indexing
  vec BLOB NOT NULL  -- float32 embedding, unit length
);
CREATE INDEX IF NOT EXISTS chunks_pdf ON chunks(pdf_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id', tokenize='porter unicode61');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS sessions (  -- the Ask panel's chats: each a thread of questions, and later the agent's context
  id TEXT PRIMARY KEY,  -- random UUID
  project_id TEXT NOT NULL REFERENCES projects(id),
  title TEXT NOT NULL,  -- the first question, until renamed
  created TEXT NOT NULL,  -- UTC
  active TEXT NOT NULL  -- the latest question or search in it, UTC: the chat list's order
);
CREATE INDEX IF NOT EXISTS sessions_project ON sessions(project_id, active);
CREATE TABLE IF NOT EXISTS asks (  -- questions asked in the Ask panel, with what search found
  id TEXT PRIMARY KEY,  -- random UUID
  project_id TEXT NOT NULL REFERENCES projects(id),
  session_id TEXT REFERENCES sessions(id),  -- set for every question; nullable only because older libraries added it
  pdf_id TEXT REFERENCES pdfs(id),  -- asked of this document only; NULL: of the whole project
  q TEXT NOT NULL,
  result TEXT NOT NULL,  -- JSON: the search response as it was, so an old answer stays put after a re-index
  created TEXT NOT NULL,  -- when it was asked, UTC: the thread's order
  searched TEXT NOT NULL  -- when `result` was found; searching again changes this, not `created`
);
CREATE INDEX IF NOT EXISTS asks_project ON asks(project_id, created);
CREATE TABLE IF NOT EXISTS schemas (  -- what to extract from a project's documents: a JSON Schema object
  id TEXT PRIMARY KEY,  -- random UUID
  project_id TEXT NOT NULL REFERENCES projects(id),
  name TEXT NOT NULL,
  json TEXT NOT NULL,  -- {"type": "object", "properties": {...}}; see app/features/extract/rules.py for what's allowed
  created TEXT NOT NULL,  -- UTC
  updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS schemas_project ON schemas(project_id, created);
CREATE TABLE IF NOT EXISTS extractions (  -- one document read with one schema: the latest run, and the user's edits
  id TEXT PRIMARY KEY,  -- random UUID
  pdf_id TEXT NOT NULL REFERENCES pdfs(id),
  schema_id TEXT NOT NULL REFERENCES schemas(id),
  run INTEGER NOT NULL,  -- bumped by every run; a result from an older run is dropped when it arrives
  schema_hash TEXT NOT NULL,  -- of the schema the latest run used: differs from the schema's now if it was edited
  status TEXT NOT NULL,  -- queued | done | failed
  result TEXT,  -- JSON: the schema's shape, each value {text, confidence, source: [{block, cell}]} or null
  stats TEXT,  -- JSON: seconds, words, each array's source
  model TEXT,
  error TEXT,
  edits TEXT NOT NULL,  -- JSON {path: {text, source}}: values the user set, kept across runs ("total", "items.2.price")
  created TEXT NOT NULL,  -- when the latest run was asked for, UTC
  finished TEXT,
  UNIQUE (pdf_id, schema_id)
);
CREATE INDEX IF NOT EXISTS extractions_schema ON extractions(schema_id);
"""
