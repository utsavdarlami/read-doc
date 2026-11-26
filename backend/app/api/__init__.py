"""The HTTP layer: one router per area. Routes validate input, call the repositories and services, and turn missing
things into 404s; the work itself lives in app.db, app.retrieval, app.convert and app.pipeline."""
