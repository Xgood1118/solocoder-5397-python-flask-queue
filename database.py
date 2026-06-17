import sqlite3
from flask import g, current_app
import threading

_db_lock = threading.Lock()

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(current_app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
        g.db.execute('PRAGMA journal_mode=WAL')
        g.db.execute('PRAGMA foreign_keys=ON')
    return g.db

def close_db(e=None):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db(app):
    with app.app_context():
        db = get_db()
        db.executescript('''
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_number TEXT UNIQUE NOT NULL,
                table_type TEXT NOT NULL,
                people_count INTEGER NOT NULL,
                phone TEXT,
                status TEXT NOT NULL DEFAULT 'waiting',
                table_id TEXT,
                accept_upgrade INTEGER DEFAULT 0,
                queue_position INTEGER,
                called_at TIMESTAMP,
                seated_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT (datetime('now','localtime')),
                updated_at TIMESTAMP DEFAULT (datetime('now','localtime'))
            );

            CREATE TABLE IF NOT EXISTS tables (
                id TEXT PRIMARY KEY,
                table_type TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'free',
                current_ticket_id INTEGER,
                capacity INTEGER NOT NULL,
                FOREIGN KEY (current_ticket_id) REFERENCES tickets(id)
            );

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER,
                table_id TEXT,
                event_type TEXT NOT NULL,
                from_status TEXT,
                to_status TEXT,
                note TEXT,
                created_at TIMESTAMP DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (ticket_id) REFERENCES tickets(id),
                FOREIGN KEY (table_id) REFERENCES tables(id)
            );

            CREATE TABLE IF NOT EXISTS sms_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                ticket_id INTEGER,
                message TEXT NOT NULL,
                provider TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP DEFAULT (datetime('now','localtime')),
                FOREIGN KEY (ticket_id) REFERENCES tickets(id)
            );

            CREATE INDEX IF NOT EXISTS idx_tickets_type_status ON tickets(table_type, status);
            CREATE INDEX IF NOT EXISTS idx_events_ticket ON events(ticket_id);
            CREATE INDEX IF NOT EXISTS idx_tables_status ON tables(status);
        ''')

        _init_tables(db)
        db.commit()

def _init_tables(db):
    table_types = current_app.config['TABLE_TYPES']
    for type_code, type_info in table_types.items():
        capacity = type_info['capacity']
        for table_id in type_info['tables']:
            db.execute(
                'INSERT OR IGNORE INTO tables (id, table_type, status, capacity) VALUES (?, ?, ?, ?)',
                (table_id, type_code, 'free', capacity)
            )

def get_db_lock():
    return _db_lock
