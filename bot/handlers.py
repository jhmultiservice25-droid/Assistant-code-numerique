"""Logique du canal WhatsApp et du journal, sans dépendance au serveur web (donc testable)."""
import hashlib
import hmac
import json
import os
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

LOG_PATH = Path(os.environ.get("LOG_PATH", "logs/questions.jsonl"))
SALT = os.environ.get("USER_SALT", "changez-moi")
_lock = threading.Lock()

UNSUPPORTED = ("Je ne traite pour l'instant que les messages écrits. "
               "Écrivez votre question en français, par exemple : « Que dit le Code sur les données personnelles ? »")
TOO_FAST = "Vous écrivez très vite 🙂 Patientez quelques secondes puis renvoyez votre question."


# ---------------------------------------------------------------- sécurité / robustesse
def verify_signature(body: bytes, header: str | None, app_secret: str | None) -> bool:
    """Vérifie la signature X-Hub-Signature-256 envoyée par Meta.

    Refuse par défaut si APP_SECRET est absent : un webhook non authentifié
    ne doit jamais être accepté en production.
    """
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    supplied = header.split("=", 1)[1]
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, supplied)


def user_key(identifier: str) -> str:
    """Pseudonyme irréversible : on ne stocke jamais le numéro de téléphone en clair."""
    return hashlib.sha256((SALT + identifier).encode()).hexdigest()[:12]


class Dedupe:
    """Meta peut renvoyer deux fois le même message : on ne répond qu'une fois."""
    def __init__(self, size=3000):
        self.seen, self.size = OrderedDict(), size

    def first_time(self, mid: str) -> bool:
        with _lock:
            if mid in self.seen:
                return False
            self.seen[mid] = 1
            while len(self.seen) > self.size:
                self.seen.popitem(last=False)
            return True


class Throttle:
    """Limite par utilisateur : `limit` messages par `window` secondes."""
    def __init__(self, limit=10, window=60):
        self.limit, self.window, self.hits = limit, window, {}

    def allow(self, key: str) -> bool:
        now = time.time()
        with _lock:
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(now)
            if len(self.hits) > 5000:  # nettoyage grossier
                self.hits = {k: v for k, v in self.hits.items() if v}
            return True


class Sessions:
    """Garde les 2 derniers échanges par utilisateur (pour « et pour les sanctions ? »)."""
    def __init__(self, ttl=900, size=5000):
        self.data, self.ttl, self.size = OrderedDict(), ttl, size

    def get(self, key):
        with _lock:
            item = self.data.get(key)
            if not item or time.time() - item[0] > self.ttl:
                return []
            return list(item[1])

    def add(self, key, q, a):
        with _lock:
            hist = (self.data.get(key) or (0, []))[1][-1:] + [(q, a)]
            self.data[key] = (time.time(), hist)
            self.data.move_to_end(key)
            while len(self.data) > self.size:
                self.data.popitem(last=False)


# ---------------------------------------------------------------- WhatsApp
def extract_messages(payload: dict):
    """Retourne [(message_id, expéditeur, type, texte|None)] depuis le JSON envoyé par Meta.
    Les accusés de lecture/livraison (`statuses`) sont ignorés."""
    out = []
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            for m in value.get("messages", []) or []:
                mtype = m.get("type", "")
                text = (m.get("text") or {}).get("body") if mtype == "text" else None
                out.append((m.get("id", ""), m.get("from", ""), mtype, text))
    return out


def split_for_whatsapp(text: str, limit=3800):
    text = text.strip()
    return [text] if len(text) <= limit else [text[:limit].rsplit(" ", 1)[0] + " …"]


# ---------------------------------------------------------------- journal
def log_event(user: str, question: str, result: dict, channel: str):
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        rec = dict(t=int(time.time()), channel=channel, user=user, q=question[:600],
                   a=result.get("text", ""), kind=result.get("kind"), sources=result.get("sources", [])[:6])
        with _lock, open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:  # le journal ne doit jamais bloquer une réponse
        print("log error:", e)


def read_log(n=200):
    try:
        with open(LOG_PATH, encoding="utf-8") as f:
            lines = f.readlines()[-n:]
        return [json.loads(l) for l in lines if l.strip()]
    except FileNotFoundError:
        return []


# ---------------------------------------------------------------- traitement d'un message
def respond(bot, sessions: Sessions, throttle: Throttle, sender: str, text: str, channel: str) -> str:
    """Texte reçu -> texte de réponse (accueil, limite de débit, réponse du bot)."""
    key = user_key(sender)
    if not throttle.allow(key):
        return TOO_FAST
    result = bot.answer(text, history=sessions.get(key))
    if result["kind"] in ("answer", "not_found", "out_of_scope"):
        sessions.add(key, text, result["text"])
    log_event(key, text, result, channel)
    return result["text"]
