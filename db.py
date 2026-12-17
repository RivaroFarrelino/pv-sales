import logging
import os
import time
from contextlib import contextmanager

import pymysql
from flask import g
from pymysql.cursors import DictCursor

from config import Config

log = logging.getLogger("pvs.db")


def connect():
    last = None
    for attempt in range(3):
        try:
            return pymysql.connect(
                host=Config.DB_HOST,
                port=Config.DB_PORT,
                user=Config.DB_USER,
                password=Config.DB_PASSWORD,
                database=Config.DB_NAME,
                charset="utf8mb4",
                cursorclass=DictCursor,
                autocommit=True,
                connect_timeout=5,
                read_timeout=60,
                write_timeout=60,
                init_command="SET time_zone='+07:00'",
            )
        except pymysql.err.OperationalError as e:
            last = e
            log.warning("db connect attempt %s failed: %s", attempt + 1, e)
            time.sleep(0.5 * (attempt + 1))
    raise last


class Db:
    def __init__(self, conn):
        self.conn = conn

    def all(self, sql, args=None):
        with self.conn.cursor() as c:
            c.execute(sql, args)
            return list(c.fetchall())

    def one(self, sql, args=None):
        with self.conn.cursor() as c:
            c.execute(sql, args)
            return c.fetchone()

    def run(self, sql, args=None):
        with self.conn.cursor() as c:
            c.execute(sql, args)
            return c.rowcount

    def insert(self, sql, args=None):
        with self.conn.cursor() as c:
            c.execute(sql, args)
            return c.lastrowid

    def many(self, sql, rows):
        if not rows:
            return 0
        with self.conn.cursor() as c:
            c.executemany(sql, rows)
            return c.rowcount

    @contextmanager
    def tx(self):
        self.conn.begin()
        try:
            yield self
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise

    @contextmanager
    def lock(self, name, timeout=15):
        r = self.one("SELECT GET_LOCK(%s, %s) AS l", (name, timeout))
        if not r or r["l"] != 1:
            raise TimeoutError(f"lock {name} busy")
        try:
            yield
        finally:
            try:
                self.one("SELECT RELEASE_LOCK(%s) AS l", (name,))
            except Exception:
                log.exception("release lock %s", name)


def db():
    d = g.get("_db")
    if d is None:
        d = Db(connect())
        g._db = d
    return d


@contextmanager
def standalone():
    d = Db(connect())
    try:
        yield d
    finally:
        try:
            d.conn.close()
        except Exception:
            pass


def close(_=None):
    d = g.pop("_db", None)
    if d is not None:
        try:
            d.conn.close()
        except Exception:
            pass


def ensure_schema():
    path = os.path.join(os.path.dirname(__file__), "sql", "schema.sql")
    with open(path, encoding="utf-8") as f:
        statements = [s.strip() for s in f.read().split(";\n") if s.strip()]
    with standalone() as d:
        with d.lock("pvs_schema", 30):
            for s in statements:
                d.run(s)
            from auth import seed_admin
            seed_admin(d)
    log.info("schema ready (%s statements)", len(statements))