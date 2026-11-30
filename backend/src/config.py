import os

from sqlalchemy import URL


PROJECT = os.environ["COMPOSE_PROJECT_NAME"]
JWT_SECRET = os.environ["JWT_SECRET"]
REDIS_URL = os.environ["REDIS_URL"]
SEED_DEMO = os.getenv("SEED_DEMO", "true").lower() == "true"
DEMO_PASSWORD = os.environ["DEMO_PASSWORD"]
# Receipts younger than this stay on file; the month-end cleanup only touches
# batches whose original receipts have reached the retention horizon.
RECEIPT_RETENTION_MS = int(os.getenv("RECEIPT_RETENTION_MS", str(30 * 24 * 60 * 60 * 1000)))
if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET must contain at least 32 characters")

DATABASE = URL.create(
    os.environ["DB_DRIVER"],
    username=os.environ["DB_USER"],
    password=os.environ["DB_PASSWORD"],
    host=os.getenv("DB_HOST", "db"),
    port=int(os.getenv("DB_PORT", "3306")),
    database=os.environ["DB_NAME"],
)
