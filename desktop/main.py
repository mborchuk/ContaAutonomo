"""Entry point of the desktop build (PyInstaller runs this file)."""
import sys

from desktop.launcher import main

if __name__ == '__main__':
    sys.exit(main())
