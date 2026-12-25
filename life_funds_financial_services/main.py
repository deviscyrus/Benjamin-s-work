"""Life Funds Financial Services — Database Management System."""

import sys

import database as db
from gui import launch_gui


def main():
    db.init_database()

    if len(sys.argv) > 1:
        arg = sys.argv[1].lower()
        if arg in ("--test", "-t"):
            import unittest
            from gui import TestLifeFunds
            suite = unittest.TestLoader().loadTestsFromTestCase(TestLifeFunds)
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            sys.exit(0 if result.wasSuccessful() else 1)
        elif arg in ("--help", "-h"):
            print("Life Funds Financial Services DBMS")
            print("Usage:")
            print("  python main.py          Launch GUI (default)")
            print("  python main.py --test   Run unit tests")
            sys.exit(0)
        else:
            print(f"Unknown argument: {sys.argv[1]}")
            sys.exit(1)

    launch_gui()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nProgram interrupted. Goodbye!")
        sys.exit(0)
