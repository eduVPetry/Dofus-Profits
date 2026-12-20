"""Start Dofus Profits (``app/views/startup.py``)."""

import sys

from app.services.package_environment import restore_environment
from app.views.startup import main

if __name__ == "__main__":
    restore_environment()  # before Qt starts, and any other program
    sys.exit(main())
