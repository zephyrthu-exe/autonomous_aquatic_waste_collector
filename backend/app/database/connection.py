
from pathlib import Path
import sqlite3


# Find backend root directory
BASE_DIR = Path(__file__).resolve().parents[2]

# Database storage location
DATABASE_DIR = BASE_DIR / "storage"
DATABASE_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = DATABASE_DIR / "aquatic_waste.db"


def get_connection():

    connection = sqlite3.connect(
        DATABASE_PATH,
        timeout=10
    )

    connection.row_factory = sqlite3.Row

    return connection
