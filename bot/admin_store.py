"""Stockage persistant des documents administratifs, visites et réglages de l'interface."""
import hashlib
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.environ.get("ADMIN_DB_PATH", Path(__file__).parent / "data" / "admin.db"))
DEFAULT_INTERFACE = {
    "title": "Assistant du Code du numérique de la RDC",
    "subtitle": "Obtenez des explications accessibles sur le Code du numérique et les textes de référence liés à la transformation numérique en République démocratique du Congo.",
    "about": "Un outil d’orientation qui facilite la compréhension du Code du numérique et des ressources documentaires nationales relatives au numérique.",
    "disclaimer": "Les réponses sont fournies à titre informatif. Elles ne remplacent ni un avis juridique, ni une décision officielle de l’administration.",
    "primary_color": "#073b83",
    "accent_color": "#f2c230"
}

class AdminStore:
    def __init__(self, path=DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.session() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'documentation',
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS visits (
                    visitor_hash TEXT PRIMARY KEY,
                    first_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS interface_settings (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    settings_json TEXT NOT NULL
                );
            """)
            import json
            db.execute("INSERT OR IGNORE INTO interface_settings(id, settings_json) VALUES(1, ?)",
                       (json.dumps(DEFAULT_INTERFACE, ensure_ascii=False),))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def session(self):
        db = self.connect()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def add_document(self, title, source_type, content):
        with self.session() as db:
            cur = db.execute("INSERT INTO documents(title, source_type, content) VALUES(?,?,?)",
                             (title, source_type, content))
            return cur.lastrowid

    def update_document(self, document_id, title, source_type, content):
        with self.session() as db:
            cur = db.execute("UPDATE documents SET title=?, source_type=?, content=? WHERE id=?",
                             (title, source_type, content, document_id))
            return cur.rowcount > 0

    def get_document(self, document_id):
        with self.session() as db:
            row = db.execute("SELECT id,title,source_type,content FROM documents WHERE id=?",
                             (document_id,)).fetchone()
            return dict(row) if row else None

    def delete_document(self, document_id):
        with self.session() as db:
            cur = db.execute("DELETE FROM documents WHERE id=?", (document_id,))
            return cur.rowcount > 0

    def list_documents(self):
        with self.session() as db:
            return [dict(r) for r in db.execute(
                "SELECT id,title,source_type,created_at,length(content) AS characters FROM documents ORDER BY id DESC"
            )]

    def document_chunks(self):
        with self.session() as db:
            return [dict(r) for r in db.execute(
                "SELECT id,title,source_type,content FROM documents ORDER BY id"
            )]

    def record_visit(self, visitor_hash):
        with self.session() as db:
            db.execute("INSERT OR IGNORE INTO visits(visitor_hash) VALUES(?)", (visitor_hash,))

    def visit_stats(self):
        with self.session() as db:
            total = db.execute("SELECT COUNT(*) FROM visits").fetchone()[0]
            today = db.execute("SELECT COUNT(*) FROM visits WHERE date(first_seen)=date('now')").fetchone()[0]
            return {"unique_visitors": total, "today": today}

    def get_interface(self):
        import json
        with self.session() as db:
            row = db.execute("SELECT settings_json FROM interface_settings WHERE id=1").fetchone()
            return json.loads(row[0]) if row else dict(DEFAULT_INTERFACE)

    def set_interface(self, settings):
        import json
        clean = {k: str(settings.get(k, DEFAULT_INTERFACE[k])).strip()[:2000]
                 for k in DEFAULT_INTERFACE}
        for color_key in ("primary_color", "accent_color"):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", clean[color_key]):
                clean[color_key] = DEFAULT_INTERFACE[color_key]
        with self.session() as db:
            db.execute("UPDATE interface_settings SET settings_json=? WHERE id=1",
                       (json.dumps(clean, ensure_ascii=False),))
        return clean

def visitor_fingerprint(visitor_id):
    salt = os.environ.get("USER_SALT", "")
    return hashlib.sha256((salt + visitor_id).encode()).hexdigest()
