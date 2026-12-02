"""Validate the existing schema and collect assets without modifying records."""
import os
import subprocess
import sys


def main():
    for args in (
        ["check", "--deploy", "--fail-level", "WARNING"],
        ["migrate", "--check"],
        ["collectstatic", "--noinput"],
    ):
        subprocess.run([sys.executable, "manage.py", *args], check=True)
    os.execvp(sys.argv[1], sys.argv[1:])


if __name__ == "__main__":
    main()
