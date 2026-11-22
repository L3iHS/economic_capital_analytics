"""Supply the Compose database URL to the unmodified team 2 commands."""
import os
import sys
from urllib.parse import quote


password = quote(os.environ["POSTGRES_PASSWORD"], safe="")
os.environ["DATABASE_URL"] = f"postgresql+psycopg://yield_curves:{password}@db:5432/yield_curves"
os.execvp(sys.argv[1], sys.argv[1:])
