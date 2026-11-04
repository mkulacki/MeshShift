"""PyInstaller entry point (a script, not ``-m meshshift``). The guard
matters: CAD jobs spawn child processes that start this script again."""

import sys

from meshshift.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
