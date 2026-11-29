"""Create a password hash for AUTH_PASSWORD_HASH:  python -m app.passwd"""
import getpass
import sys

from .auth import hash_password


def main() -> int:
    pw = sys.argv[1] if len(sys.argv) > 1 else None
    if pw is None:
        pw = getpass.getpass("Password: ")
        if pw != getpass.getpass("Repeat it: "):
            print("The two passwords are not the same.", file=sys.stderr)
            return 1
    if len(pw) < 8:
        print("Use at least 8 characters.", file=sys.stderr)
        return 1
    print("\nAdd this line to your .env file (no quotes):\n")
    print("AUTH_PASSWORD_HASH=" + hash_password(pw))
    return 0


if __name__ == "__main__":
    sys.exit(main())
