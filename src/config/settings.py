import os
import tempfile

from dotenv import load_dotenv

# Load .env file if present
load_dotenv()

# Demo mode: True if MONEYTRACKER_MODE=demo, else False
DEMO_MODE = os.getenv("MONEYTRACKER_MODE", "prod") == "demo"

SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(SRC_DIR, "config")

# Demo mode only: where each visitor's copy of the demo data is kept, deleted
# after a day. Never inside PERSONAL_DIR.
SANDBOX_DIR = os.path.abspath(os.getenv("MONEYTRACKER_SANDBOX_DIR") or
                              os.path.join(tempfile.gettempdir(), "moneytracker-demo"))
MAX_SANDBOXES = int(os.getenv("MONEYTRACKER_MAX_SANDBOXES") or 200)

# Your own data: the database, its backups, and the old root.csv.
# Set MONEYTRACKER_DATA_DIR to keep it somewhere else, e.g. a synced folder.
PERSONAL_DIR = os.path.abspath(os.getenv("MONEYTRACKER_DATA_DIR") or os.path.join(SRC_DIR, "data", "personal"))
DB_PATH = os.path.join(PERSONAL_DIR, "moneytracker.db")
BACKUP_DIR = os.path.join(PERSONAL_DIR, "backups")
