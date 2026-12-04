"""Serveur : page de chat web, webhook WhatsApp, écran de projection, outils d'administration."""
import hmac
import os
from pathlib import Path

import httpx
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel

import handlers
from engine import Bot

HERE = Path(__file__).parent
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN", "")
PHONE_NUMBER_ID = os.environ.get("PHONE_NUMBER_ID", "")
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "")
APP_SECRET = os.environ.get("APP_SECRET", "")      # facultatif mais recommandé
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v21.0")  # à vérifier dans la console Meta

app = FastAPI(title="Assistant Code du numérique RDC")
bot = Bot()                       # charge le corpus et construit l'index au démarrage
sessions = handlers.Sessions()
throttle = handlers.Throttle(limit=10, window=60)
dedupe = handlers.Dedupe()


def admin_ok(request: Request) -> bool:
    """Authentifie les routes d'administration via Authorization: Bearer."""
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
