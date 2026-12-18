from pathlib import Path
import sqlite3


SCHEMA = '''
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS services (
 id INTEGER PRIMARY KEY AUTOINCREMENT, status TEXT NOT NULL DEFAULT 'em_aberto', vehicle_type TEXT,
 entered_at TEXT, due_time TEXT, customer TEXT, phone TEXT, model TEXT, plate TEXT, color TEXT,
 amount_cents INTEGER, completed_at TEXT, canceled_at TEXT, notes TEXT,
 work_json TEXT NOT NULL DEFAULT '[]', damage_json TEXT NOT NULL DEFAULT '[]', belongings_json TEXT NOT NULL DEFAULT '[]',
 other_work TEXT, other_belongings TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS photos (
 id INTEGER PRIMARY KEY AUTOINCREMENT, service_id INTEGER NOT NULL REFERENCES services(id) ON DELETE CASCADE,
 filename TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS closings (
 date TEXT PRIMARY KEY, total_cents INTEGER NOT NULL, completed_count INTEGER NOT NULL,
 canceled_count INTEGER NOT NULL, open_count INTEGER NOT NULL, closed_at TEXT NOT NULL,
 stale INTEGER NOT NULL DEFAULT 0, items_json TEXT NOT NULL
);
'''


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10, factory=ClosingConnection)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(path):
    db = connect(path)
    try:
        db.executescript(SCHEMA)
        db.commit()
    finally:
        db.close()
