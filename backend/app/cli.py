"""Command line administration: `python -m app.cli create-admin --email you@example.com --name You`."""

import argparse
import getpass
import sys

from app.auth import service
from app.db.session import session_scope
from app.errors import AppError


def create_admin(email: str, name: str) -> None:
    """Creates an administrator, or promotes an existing account."""
    with session_scope() as db:
        user = service.find_user(db, email)
        if user:
            user.role = "admin"
            service.revoke_all_sessions(db, user)
        else:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Repeat password: "):
                raise AppError(422, "mismatch", "The passwords do not match.")
            user = service.create_user(db, email, password, name, role="admin")
            user.email_verified = True
        service.audit(db, "account.admin_granted", user.id, None, by="cli")
    print(f"{email} is now an administrator.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help=create_admin.__doc__)
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", default="Administrator")
    arguments = parser.parse_args()
    try:
        create_admin(arguments.email, arguments.name)
    except AppError as exc:
        sys.exit(exc.message)


if __name__ == "__main__":
    main()
