import os
import psycopg
from psycopg.rows import DictRow, dict_row
from pgvector.psycopg import register_vector
from dotenv import load_dotenv

DB = psycopg.Cursor[DictRow]

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

def get_db():
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL is missing in .env file")

    with psycopg.connect(DATABASE_URL) as conn:
        register_vector(conn)
        with conn.cursor(row_factory=dict_row) as cur:
            yield cur