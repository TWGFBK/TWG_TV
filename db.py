import os
import psycopg
from psycopg_pool import ConnectionPool
from contextlib import contextmanager

# Global connection pool
pool = None

def init_db():
    global pool
    database_url = os.getenv('DATABASE_URL', 'postgresql://user:pass@localhost:5432/alarm')
    pool = ConnectionPool(database_url, min_size=1, max_size=10)

def close_db():
    global pool
    if pool:
        pool.close()

@contextmanager
def get_connection():
    if not pool:
        init_db()
    with pool.connection() as conn:
        yield conn

def sql_one(query, *params):
    """Execute query and return single row or None"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchone()

def sql_all(query, *params):
    """Execute query and return all rows"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall()

def sql_exec(query, *params):
    """Execute query without returning results"""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            conn.commit()

