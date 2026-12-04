"""Serveur : page de chat web, webhook WhatsApp, écran de projection, outils d'administration."""
import base64
import hashlib
import hmac
import json
import os
import time
from pathlib import Path

import httpx
from fastapi import BackgroundTasks, FastAPI, Request, UploadFile, File, Form, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

import handlers
import admin_store
from engine import Bot

HERE = Path(__file__).parent
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.environ.get("PHONE_NUMBER_ID", "")
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "")
APP_SECRET = os.environ.get("APP_SECRET", "")      # facultatif mais recommandé
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v21.0")  # à vérifier dans la console Meta

app = FastAPI(title="Assistant Code du numérique RDC")
store = admin_store.AdminStore()

def load_admin_chunks():
    chunks = []
    for doc in store.document_chunks():
        try:
            pages = json.loads(doc["content"])
        except (TypeError, json.JSONDecodeError):
            pages = [doc["content"]]
        for page_number, page_text in enumerate(pages, 1):
            words = page_text.split()
            for part_number, start in enumerate(range(0, len(words), 300), 1):
                part = " ".join(words[start:start + 300]).strip()
                if part:
                    chunks.append({
                        "id": f"admin-{doc['id']}-{page_number}-{part_number}",
                        "source": "admin", "type_source": doc["source_type"],
                        "document": doc["title"], "article": "",
                        "livre": "", "titre": "", "chapitre": "", "section": "",
                        "page": page_number, "texte": part
                    })
    return chunks

bot = Bot(extra_chunks=load_admin_chunks())  # index partagé par le web et WhatsApp
sessions = handlers.Sessions()
throttle = handlers.Throttle(limit=10, window=60)
dedupe = handlers.Dedupe()


def admin_ok(request: Request) -> bool:
    """Accepte une session à rôle valide ou, temporairement, l'ancienne clé Bearer."""
    user = current_admin(request)
    # Les questions détaillées et l'écran de projection sont réservés au Superadmin.
    if user and user.get("role") == "superadmin":
        return True
    # Compatibilité temporaire avec l'ancienne clé maître ; à retirer après migration.
    if not ADMIN_KEY:
        return False
    authorization = request.headers.get("Authorization", "")
    scheme, _, credential = authorization.partition(" ")
    return (
        scheme.lower() == "bearer"
        and bool(credential)
        and hmac.compare_digest(credential, ADMIN_KEY)
    )


def send_whatsapp(to: str, text: str):
    url = f"https://graph.facebook.com/{GRAPH_VERSION}/{PHONE_NUMBER_ID}/messages"
    headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
    for part in handlers.split_for_whatsapp(text):
        body = {"messaging_product": "whatsapp", "to": to, "type": "text",
                "text": {"body": part, "preview_url": False}}
        try:
            r = httpx.post(url, json=body, headers=headers, timeout=20)
            if r.status_code >= 300:
                print("WhatsApp send error", r.status_code, r.text[:300])
        except Exception as e:
            print("WhatsApp send exception:", e)


def process_whatsapp(mid: str, sender: str, mtype: str, text: str | None):
    if not dedupe.first_time(mid):
        return
    if mtype != "text" or not text:
        send_whatsapp(sender, handlers.UNSUPPORTED)
        return
    send_whatsapp(sender, handlers.respond(bot, sessions, throttle, sender, text, "whatsapp"))


# ------------------------------------------------------------------ WhatsApp
@app.get("/webhook")
def webhook_verify(request: Request):
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and VERIFY_TOKEN and \
            hmac.compare_digest(q.get("hub.verify_token", ""), VERIFY_TOKEN):
        return PlainTextResponse(q.get("hub.challenge", ""))
    return PlainTextResponse("forbidden", status_code=403)


@app.post("/webhook")
async def webhook_receive(request: Request, background: BackgroundTasks):
    body = await request.body()
    if not handlers.verify_signature(body, request.headers.get("X-Hub-Signature-256"), APP_SECRET):
        return PlainTextResponse("bad signature", status_code=403)
    try:
        payload = await request.json()
    except Exception:
        return PlainTextResponse("ok")
    for mid, sender, mtype, text in handlers.extract_messages(payload):
        background.add_task(process_whatsapp, mid, sender, mtype, text)
    return PlainTextResponse("ok")  # répondre vite : Meta réessaie sinon


# ------------------------------------------------------------------ Web
class ChatIn(BaseModel):
    message: str
    session_id: str = "anon"


@app.post("/api/chat")
def api_chat(body: ChatIn):
    text = handlers.respond(bot, sessions, throttle, "web:" + body.session_id[:64], body.message, "web")
    return {"reply": text}


@app.get("/")
def index():
    return FileResponse(HERE / "static" / "index.html")


@app.get("/assets/logo-ministere.svg")
def ministry_logo():
    """Logo officiel du Ministère de l'Économie Numérique."""
    return FileResponse(HERE / "static" / "logo-ministere.svg", media_type="image/svg+xml")


@app.get("/live")
def live_page():
    # La page ne contient aucun secret ; les données restent protégées par /api/live.
    return FileResponse(HERE / "static" / "live.html")


@app.get("/api/live")
def api_live(request: Request, n: int = 6):
    if not admin_ok(request):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    rows = [r for r in handlers.read_log(60) if r.get("kind") in ("answer", "not_found", "out_of_scope")]
    return [{"t": r["t"], "q": r["q"], "a": r["a"], "channel": r["channel"]} for r in rows[-max(1, min(n, 20)):]]


# ------------------------------------------------------------------ Administration
@app.get("/admin/questions")
def admin_questions(request: Request, n: int = 200, only: str = ""):
    """Dernières questions. only=not_found pour voir celles sans réponse (améliorer le corpus)."""
    if not admin_ok(request):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    rows = handlers.read_log(max(1, min(n, 1000)))
    if only:
        rows = [r for r in rows if r.get("kind") == only]
    return rows


@app.get("/health")
def health():
    return {"ok": True, "chunks": len(bot.corpus.chunks)}


# ------------------------------------------------------------------ Accès administratifs à deux rôles
SESSION_SECRET = os.environ.get("SESSION_SECRET", "")
SESSION_COOKIE = "code_numerique_admin"
SESSION_TTL = 8 * 60 * 60
admin_login_throttle = handlers.Throttle(limit=5, window=300)

def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256" or int(iterations) < 300000:
            return False
        salt_bytes = base64.urlsafe_b64decode(salt + "=" * (-len(salt) % 4))
        expected_bytes = base64.urlsafe_b64decode(expected + "=" * (-len(expected) % 4))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt_bytes, int(iterations), dklen=len(expected_bytes))
        return hmac.compare_digest(actual, expected_bytes)
    except (ValueError, TypeError):
        return False

def make_admin_cookie(username: str, role: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(
        {"u": username, "r": role, "exp": int(time.time()) + SESSION_TTL},
        separators=(",", ":")
    ).encode()).decode().rstrip("=")
    signature = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).digest()
    return payload + "." + base64.urlsafe_b64encode(signature).decode().rstrip("=")

def current_admin(request: Request):
    if not SESSION_SECRET:
        return None
    token = request.cookies.get(SESSION_COOKIE, "")
    try:
        payload, supplied = token.split(".", 1)
        expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).digest()
        supplied_bytes = base64.urlsafe_b64decode(supplied + "=" * (-len(supplied) % 4))
        if not hmac.compare_digest(expected, supplied_bytes):
            return None
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        data = json.loads(raw)
        if int(data.get("exp", 0)) < int(time.time()) or data.get("r") not in ("superadmin", "admin"):
            return None
        return {"username": data.get("u", ""), "role": data["r"]}
    except (ValueError, TypeError, json.JSONDecodeError):
        return None

def require_role(request: Request, roles):
    user = current_admin(request)
    if not user or user["role"] not in roles:
        return None
    return user

class AdminLogin(BaseModel):
    username: str
    password: str

@app.get("/admin")
def admin_page():
    return FileResponse(HERE / "static" / "admin.html")

@app.post("/api/admin/login")
def admin_login(body: AdminLogin, request: Request, response: Response):
    if not SESSION_SECRET:
        return JSONResponse({"error": "Authentification non configurée sur le serveur."}, status_code=503)
    remote = request.client.host if request.client else "unknown"
    if not admin_login_throttle.allow(remote):
        return JSONResponse({"error": "Trop de tentatives. Réessayez dans cinq minutes."}, status_code=429)
    accounts = [
        ("superadmin", os.environ.get("SUPERADMIN_USERNAME", ""), os.environ.get("SUPERADMIN_PASSWORD_HASH", "")),
        ("admin", os.environ.get("ADMIN_USERNAME", ""), os.environ.get("ADMIN_PASSWORD_HASH", ""))
    ]
    for role, username, password_hash in accounts:
        if username and password_hash and hmac.compare_digest(body.username, username) and verify_password(body.password, password_hash):
            response.set_cookie(SESSION_COOKIE, make_admin_cookie(username, role),
                httponly=True, secure=(request.url.scheme == "https"), samesite="strict", max_age=SESSION_TTL, path="/")
            return {"ok": True, "role": role, "username": username}
    return JSONResponse({"error": "Identifiants incorrects."}, status_code=401)

@app.post("/api/admin/logout")
def admin_logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=True, samesite="strict")
    return {"ok": True}

@app.get("/api/admin/me")
def admin_me(request: Request):
    user = current_admin(request)
    if not user:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return user

@app.get("/api/admin/stats")
def admin_stats(request: Request):
    if not require_role(request, ("admin", "superadmin")):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    stats = store.visit_stats()
    logs = handlers.read_log(100000)
    stats["questions_total"] = sum(1 for row in logs if row.get("kind") in ("answer", "not_found", "out_of_scope"))
    return stats

@app.post("/api/visit")
def record_public_visit(body: dict):
    visitor_id = str(body.get("visitor_id", ""))[:100]
    if len(visitor_id) < 16:
        return JSONResponse({"error": "invalid visitor id"}, status_code=400)
    store.record_visit(admin_store.visitor_fingerprint(visitor_id))
    return {"ok": True}

@app.get("/api/public/interface")
def public_interface():
    return store.get_interface()

@app.put("/api/admin/interface")
def update_interface(request: Request, body: dict):
    if not require_role(request, ("admin", "superadmin")):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return store.set_interface(body)

@app.get("/api/admin/documents")
def admin_documents(request: Request):
    if not require_role(request, ("superadmin",)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return store.list_documents()

@app.post("/api/admin/documents")
async def add_admin_document(
    request: Request,
    title: str = Form(...),
    source_type: str = Form("documentation"),
    file: UploadFile = File(...)
):
    if not require_role(request, ("superadmin",)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if source_type not in ("loi", "strategie", "documentation"):
        return JSONResponse({"error": "Nature de document invalide."}, status_code=400)
    raw = await file.read()
    if not raw or len(raw) > 15 * 1024 * 1024:
        return JSONResponse({"error": "Fichier vide ou supérieur à 15 Mo."}, status_code=400)
    try:
        if file.filename and file.filename.lower().endswith(".pdf"):
            from pypdf import PdfReader
            import io
            reader = PdfReader(io.BytesIO(raw))
            pages = [(page.extract_text() or "").strip() for page in reader.pages]
        else:
            pages = [raw.decode("utf-8-sig").strip()]
        pages = [p for p in pages if p]
        if not pages:
            return JSONResponse({"error": "Aucun texte exploitable trouvé dans ce fichier."}, status_code=400)
        doc_id = store.add_document(title[:180], source_type, json.dumps(pages, ensure_ascii=False))
        bot.reload_documents(load_admin_chunks())
        return {"ok": True, "id": doc_id, "title": title, "pages": len(pages),
                "message": "Document ajouté. Le chatbot web et WhatsApp utilisent maintenant la documentation actualisée."}
    except Exception as exc:
        print("Document import error:", str(exc)[:300])
        return JSONResponse({"error": "Impossible de lire ce fichier. Pour un PDF scanné, un OCR sera nécessaire."}, status_code=400)

@app.get("/api/admin/documents/{document_id}")
def get_admin_document(document_id: int, request: Request):
    if not require_role(request, ("superadmin",)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    doc = store.get_document(document_id)
    if not doc:
        return JSONResponse({"error": "Document introuvable."}, status_code=404)
    try:
        pages = json.loads(doc["content"])
    except (TypeError, json.JSONDecodeError):
        pages = [doc["content"]]
    return {"id": doc["id"], "title": doc["title"], "source_type": doc["source_type"],
            "content": "\\n\\n".join(pages)}

@app.put("/api/admin/documents/{document_id}")
async def update_admin_document(
    document_id: int,
    request: Request,
    title: str = Form(...),
    source_type: str = Form("documentation"),
    file: UploadFile = File(...)
):
    if not require_role(request, ("superadmin",)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if source_type not in ("loi", "strategie", "documentation"):
        return JSONResponse({"error": "Nature de document invalide."}, status_code=400)
    raw = await file.read()
    if not raw or len(raw) > 15 * 1024 * 1024:
        return JSONResponse({"error": "Fichier vide ou supérieur à 15 Mo."}, status_code=400)
    try:
        if file.filename and file.filename.lower().endswith(".pdf"):
            from pypdf import PdfReader
            import io
            pages = [(page.extract_text() or "").strip() for page in PdfReader(io.BytesIO(raw)).pages]
        else:
            pages = [raw.decode("utf-8-sig").strip()]
        pages = [p for p in pages if p]
        if not pages:
            return JSONResponse({"error": "Aucun texte exploitable trouvé dans ce fichier."}, status_code=400)
        if not store.update_document(document_id, title[:180], source_type, json.dumps(pages, ensure_ascii=False)):
            return JSONResponse({"error": "Document introuvable."}, status_code=404)
        bot.reload_documents(load_admin_chunks())
        return {"ok": True, "message": "Document remplacé et chatbot actualisé sur le web et WhatsApp."}
    except Exception as exc:
        print("Document update error:", str(exc)[:300])
        return JSONResponse({"error": "Impossible de lire ce fichier. Pour un PDF scanné, un OCR sera nécessaire."}, status_code=400)

@app.delete("/api/admin/documents/{document_id}")
def delete_admin_document(document_id: int, request: Request):
    if not require_role(request, ("superadmin",)):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if not store.delete_document(document_id):
        return JSONResponse({"error": "Document introuvable."}, status_code=404)
    bot.reload_documents(load_admin_chunks())
    return {"ok": True, "message": "Document supprimé et index du chatbot actualisé."}
