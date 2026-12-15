"""Server-side account tools (run on the server itself, not through the browser).

    python -m web.admin list-users
    python -m web.admin reset-password <username>         # prompts for the new password
    python -m web.admin create-admin <username> "<Full Name>"

In Docker:  docker compose exec docgen python -m web.admin reset-password bharat
"""
import getpass
import sys

from docgen import db as D

from . import auth


def main(argv):
    if not argv or argv[0] not in ("list-users", "reset-password", "create-admin"):
        print(__doc__)
        return 1
    D.set_user("server-admin")
    db = D.Database()
    auth.init(db)
    cmd = argv[0]
    if cmd == "list-users":
        for u in auth.users(db):
            print(f"{u['username']:<20} {u['role']:<6} {'active' if u['active'] else 'disabled':<9} {u['full_name'] or ''}")
        return 0
    if len(argv) < 2:
        print(__doc__)
        return 1
    pw = getpass.getpass("New password: ")
    if pw != getpass.getpass("Repeat password: "):
        print("Passwords do not match.")
        return 1
    try:
        if cmd == "reset-password":
            u = db.one("SELECT id FROM users WHERE username=?", (argv[1],))
            if not u:
                print("No such user.")
                return 1
            auth.update_user(db, u["id"], password=pw, active=True)
            db.exec("UPDATE users SET failed_attempts=0, locked_until=NULL WHERE id=?", (u["id"],))
            print(f"Password reset for {argv[1]}; account unlocked.")
        else:
            auth.create_user(db, argv[1], argv[2] if len(argv) > 2 else argv[1], pw, "admin")
            auth.clear_setup_code()
            print(f"Partner/admin account {argv[1]} created.")
    except ValueError as e:
        print(e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
