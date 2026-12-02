"""Ids for things people link to: projects, documents, annotations, users and access tokens.

Random, not counted: a counted id (1, 2, 3...) tells anyone how many there are and what the next one will be. Short,
because a document's id leads every block id ("k3x9p2qa7m:5:3"), and those are cited in notes and by agents.
"""

import secrets

# Lowercase letters and digits without the look-alikes (l, 1, o, 0), so an id read aloud or copied by hand survives.
ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
LENGTH = 10  # 32**10 = 2**50 ids: collisions are out of reach for one library, and the primary key would catch one


def new_id() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))
