"""Accounts from the server's command line: the first admin, and a way back in if an admin's password is lost.

    python -m app.features.accounts.cli add NAME EMAIL --admin   # asks for the password (or reads one line from stdin)
    python -m app.features.accounts.cli password NAME            # sets a new one, and signs them out everywhere
    python -m app.features.accounts.cli list
    python -m app.features.accounts.cli samples                  # the documents new guests get copies of
    python -m app.features.accounts.cli samples PROJECT ID ...   # sets the ones in that project of theirs; ID=receipt: with
                                                                 # an example schema for Extract (features/extract/examples)

With Docker: `docker compose exec backend python -m app.features.accounts.cli ...`. The first admin also takes every project that
has no owner yet, i.e. a library from before accounts existed. Everyone else is best added on the admin site.
"""

import argparse
import getpass
import re
import sys
from contextlib import closing

from app import state
from app.features.accounts.guests import GuestRepo
from app.features.accounts.repo import TokenRepo, UserRepo
from app.features.accounts.routes import EMAIL_RE, NAME_RE
from app.features.accounts.security import PASSWORD_MAX, PASSWORD_MIN, hash_password
from app.features.documents.repo import PdfRepo
from app.features.extract.examples import EXAMPLES


def read_password() -> str:
    if not sys.stdin.isatty():
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Again: ") != password:
            sys.exit("The passwords don't match.")
    if not PASSWORD_MIN <= len(password) <= PASSWORD_MAX:
        sys.exit(f"A password needs {PASSWORD_MIN} to {PASSWORD_MAX} characters.")
    return password


def add(name: str, email: str, admin: bool) -> None:
    if not re.match(NAME_RE, name):
        sys.exit("A name is 2-40 letters, digits, '.', '_' or '-', starting with a letter or digit.")
    if not EMAIL_RE.match(email):
        sys.exit("That email address doesn't look right.")
    with closing(state.library.connect()) as con:
        if taken := UserRepo(con).taken(name, email):
            sys.exit(f"Someone already has that {taken}.")
        password = hash_password(read_password())
        with con:
            unowned = con.execute("SELECT COUNT(*) FROM projects WHERE user_id IS NULL").fetchone()[0]
            user = UserRepo(con).create(name, email, password, admin)
    print(f"Added {user['name']} ({user['email']}){' as an admin' if admin else ''}.")
    if admin and unowned:
        print(f"{user['name']} now owns the {unowned} project(s) that had no owner.")


def set_password(name: str) -> None:
    with closing(state.library.connect()) as con:
        user, _ = UserRepo(con).password_of(name)
        if user is None:
            sys.exit(f"Nobody is called {name}.")
        password = hash_password(read_password())
        with con:
            UserRepo(con).set_password(user["id"], password)
            TokenRepo(con).end_sessions(user["id"])
    print(f"Set a new password for {user['name']}; they are signed out everywhere.")


def show() -> None:
    with closing(state.library.connect()) as con:
        for u in UserRepo(con).list():
            role = "admin" if u["admin"] else "user"
            print(f"{u['name']}\t{u['email']}\t{role}\t{u['projects']} projects, {u['documents']} documents")


def samples(project: str | None, docs: list[str]) -> None:
    """Make exactly these documents (an id, or id=example schema) the samples in `project`; none takes it away. Without a project, only show them all.
    Anyone who becomes a guest can read them, so look at each one first."""
    chosen = [(pdf_id, example or None) for pdf_id, _, example in (d.partition("=") for d in docs)]
    with closing(state.library.connect()) as con:
        for pdf_id, example in chosen:
            if example and example not in EXAMPLES:
                sys.exit(f"There is no example schema {example}; there are {', '.join(EXAMPLES)}.")
            pdf = PdfRepo(con).get(pdf_id)
            if pdf is None:
                sys.exit(f"There is no document {pdf_id}.")
            if pdf["error"] or pdf["done"] < pdf["pages"]:
                sys.exit(f"{pdf['name']} isn't parsed yet.")
        if project:
            with con:
                GuestRepo(con).set_samples(project, chosen)
        for pdf in GuestRepo(con).samples():
            print(
                f"{pdf['sample_project']}\t{pdf['id']}\t{pdf['name']}\t{pdf['pages']} pages\t{pdf['example'] or 'no schema'}"
            )


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m app.features.accounts.cli", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    a = sub.add_parser("add", help="add someone")
    a.add_argument("name")
    a.add_argument("email")
    a.add_argument("--admin", action="store_true", help="can add and remove people; the first one owns old projects")
    sub.add_parser("password", help="set someone's password").add_argument("name")
    m = sub.add_parser("samples", help="the documents new guests get copies of")
    m.add_argument("project", nargs="?")
    m.add_argument("id", nargs="*")
    sub.add_parser("list", help="everyone who can sign in")
    args = ap.parse_args()
    state.library.init()  # brings an older library up to date first, as the server would
    if args.command == "add":
        add(args.name, args.email, args.admin)
    elif args.command == "password":
        set_password(args.name)
    elif args.command == "samples":
        samples(args.project, args.id)
    else:
        show()


if __name__ == "__main__":
    main()
