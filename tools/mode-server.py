#!/usr/bin/env python3
"""Pages d'attente et bascule LLM <-> diffusion (LaunchAgent fr.local.llm-mode, voir mode.sh).

Un seul moteur tourne a la fois. Ce service occupe le port de celui qui est arrete :
- mode llm : port 7860 (diffusion) : page "mode LLM actif" avec un bouton "Passer en mode diffusion" ;
- mode diffusion : port 8080 (LLM) : page "mode diffusion actif" avec un bouton "Repasser en mode LLM",
  et une erreur 503 en JSON pour l'API (/v1/..., /health...), pour que les clients affichent un
  message clair plutot qu'une erreur de connexion.
Le port est libere des que le fichier mode change (mode.sh l'ecrit avant de charger l'autre moteur),
puis repris des que l'ancien moteur l'a rendu.

API, sur ces memes ports :
- GET /mode : {"mode": "llm"|"diffusion", "switching": bool}, sans mot de passe ;
- POST /mode {"mode": "llm"|"diffusion"} avec "Authorization: Bearer <mot de passe du LLM>" : lance
  mode.sh en arriere-plan et repond 202 (409 si une bascule est deja en cours).
L'interface web du LLM appelle http://<hote>:7860/mode (CORS autorise), ou /mode sur le port HTTPS
8443 (Caddy) ; la page de diffusion appelle http://127.0.0.1:8080/mode.
Toutes les reponses portent l'en-tete X-Setup-Llm-Mode, qui permet a mode.sh et aux pages de savoir
qu'elles ne parlent pas encore au moteur.
Python standard uniquement (/usr/bin/python3).
"""
import hmac
import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODE_FILE = ROOT / "mode"
LOCK = ROOT / "logs" / "mode.lock"
PASSWORD_FILE = ROOT / "password"
LOG = ROOT / "logs" / "mode.log"
LLM_PORT = 8080
DIFFUSION_PORT = 7860


def current_mode():
    try:
        return "diffusion" if MODE_FILE.read_text().strip() == "diffusion" else "llm"
    except OSError:
        return "llm"


def switching():
    return LOCK.is_dir()


def start_switch(target):
    """Lance mode.sh <target> dans sa propre session : il survit a l'arret de ce service."""
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a") as log:
        subprocess.Popen([str(ROOT / "mode.sh"), target], stdout=log, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd=ROOT)
    # mode.sh cree le verrou et ecrit le fichier mode dans la seconde : on l'attend pour que
    # GET /mode et la page refletent tout de suite la bascule.
    for _ in range(20):
        if switching() or current_mode() == target:
            break
        time.sleep(0.1)


PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root {{ color-scheme: light dark; --bg:#fafafa; --fg:#1c1c1e; --muted:#6b6b70; --card:#fff; --border:#e3e3e6; --accent:#2563eb; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#0f0f10; --fg:#ececee; --muted:#9a9aa0; --card:#18181a; --border:#2a2a2e; --accent:#7aa7ff; }} }}
body {{ margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center; background:var(--bg);
  color:var(--fg); font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; padding:16px; box-sizing:border-box; }}
main {{ max-width:30rem; width:100%; background:var(--card); border:1px solid var(--border); border-radius:12px; padding:1.5rem; }}
h1 {{ font-size:1.25rem; margin:0 0 .75rem; }}
p {{ margin:.5rem 0; }} .muted {{ color:var(--muted); font-size:.9rem; }}
a {{ color:var(--accent); }}
input, button {{ font:inherit; padding:.5rem .8rem; border-radius:8px; border:1px solid var(--border); background:var(--bg); color:var(--fg); }}
input {{ width:100%; box-sizing:border-box; margin:.5rem 0; }}
button {{ cursor:pointer; background:var(--accent); color:#fff; border-color:var(--accent); }}
button:disabled {{ opacity:.6; cursor:wait; }}
#msg {{ min-height:1.5rem; }}
</style></head><body><main>
<h1>{title}</h1>
<p>{text}</p>
<div id="form">
  <input id="pw" type="password" placeholder="Mot de passe du serveur" autocomplete="current-password">
  <button id="go" type="button">{button}</button>
</div>
<p id="msg" class="muted"></p>
<p class="muted">Sur le Mac : <code>mode.sh {target}</code>. Un seul moteur tient en mémoire à la fois.</p>
</main>
<script>
const TARGET = "{target}";
const msg = document.getElementById("msg"), pw = document.getElementById("pw"), go = document.getElementById("go");
// Page du port LLM : cle deja enregistree par l'interface web du LLM (meme adresse, meme stockage).
let saved = "";
try {{ saved = JSON.parse(localStorage.getItem("LlamaUi.config") || "{{}}").apiKey || ""; }} catch (e) {{}}
if (saved) pw.style.display = "none";
// Attend que le moteur reponde a la place de cette page, puis recharge.
async function waitEngine() {{
  for (let i = 0; i < 300; i++) {{
    await new Promise(r => setTimeout(r, 2000));
    try {{
      const r = await fetch("/", {{ cache: "no-store" }});
      if (!r.headers.get("X-Setup-Llm-Mode") && r.status < 500) {{ location.reload(); return; }}
    }} catch (e) {{}}
    msg.textContent = "Chargement en cours… (" + (i + 1) * 2 + " s)";
  }}
  msg.textContent = "Le moteur ne répond pas après 10 min : voir logs/ sur le Mac.";
}}
async function state() {{
  try {{ return await (await fetch("/mode", {{ cache: "no-store" }})).json(); }} catch (e) {{ return null; }}
}}
go.addEventListener("click", async () => {{
  const key = saved || pw.value;
  if (!key) {{ msg.textContent = "Saisissez le mot de passe."; return; }}
  go.disabled = true;
  msg.textContent = "Bascule demandée…";
  try {{
    const r = await fetch("/mode", {{ method: "POST", headers: {{ "Content-Type": "application/json",
      Authorization: "Bearer " + key }}, body: JSON.stringify({{ mode: TARGET }}) }});
    if (r.status === 401) {{ msg.textContent = "Mot de passe incorrect."; pw.style.display = ""; saved = ""; go.disabled = false; return; }}
    if (!r.ok && r.status !== 409) {{ msg.textContent = "Erreur " + r.status; go.disabled = false; return; }}
  }} catch (e) {{
    // La page d'attente s'arrete des que la bascule commence : la requete peut etre coupee.
  }}
  waitEngine();
}});
state().then(s => {{ if (s && s.switching) {{ go.disabled = true; msg.textContent = "Bascule en cours…"; waitEngine(); }} }});
</script></body></html>
"""

PAGES = {
    # Port LLM occupe en mode diffusion.
    LLM_PORT: dict(
        title="Serveur en mode diffusion",
        text="Le modèle de langage est déchargé : le Mac génère des images et des vidéos. "
             "Page de génération : <a id=\"diff\" href=\"#\">port {dport}</a>. "
             "Le retour au LLM décharge la diffusion (génération en cours perdue) et prend environ une minute.",
        button="Repasser en mode LLM",
        target="llm",
    ),
    # Port diffusion occupe en mode LLM.
    DIFFUSION_PORT: dict(
        title="Serveur en mode LLM",
        text="Le Mac fait tourner le modèle de langage (chat, clients de code). Passer en mode diffusion "
             "décharge le LLM : le chat et les clients sont indisponibles jusqu'au retour en mode LLM. "
             "Le chargement de la page prend quelques secondes, puis chaque modèle se charge à sa première génération.",
        button="Passer en mode diffusion",
        target="diffusion",
    ),
}


def render(port):
    page = dict(PAGES[port])
    page["text"] = page["text"].format(dport=DIFFUSION_PORT)
    html = PAGE.format(**page)
    if port == LLM_PORT:
        html = html.replace("</script>", 'document.getElementById("diff").href = location.protocol + "//" + '
                            f'location.hostname + ":{DIFFUSION_PORT}/";</script>', 1)
    return html.encode()


class Handler(BaseHTTPRequestHandler):
    server_version = "setup-llm-mode"

    def log_message(self, fmt, *args):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Setup-Llm-Mode", current_mode())
        origin = self.headers.get("Origin")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Expose-Headers", "X-Setup-Llm-Mode")
            self.send_header("Vary", "Origin")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def state(self):
        return {"mode": current_mode(), "switching": switching()}

    def do_OPTIONS(self):
        self.send(204, b"")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/mode":
            return self.send(200, self.state())
        if "text/html" in self.headers.get("Accept", "") and not path.startswith("/v1"):
            return self.send(200, render(self.server.server_port), "text/html; charset=utf-8")
        self.unavailable()

    do_HEAD = do_GET

    def do_POST(self):
        if self.path.split("?")[0] != "/mode":
            return self.unavailable()
        try:
            password = PASSWORD_FILE.read_text().strip()
        except OSError:
            return self.send(500, {"error": "fichier mot de passe illisible"})
        auth = self.headers.get("Authorization", "")
        if not password or not hmac.compare_digest(auth.encode(), f"Bearer {password}".encode()):
            return self.send(401, {"error": "mot de passe absent ou invalide"})
        try:
            length = min(int(self.headers.get("Content-Length") or 0), 10000)
            target = json.loads(self.rfile.read(length) or b"{}").get("mode")
        except (ValueError, AttributeError):
            target = None
        if target not in ("llm", "diffusion"):
            return self.send(400, {"error": 'mode attendu : "llm" ou "diffusion"'})
        if switching():
            return self.send(409, {**self.state(), "error": "bascule deja en cours"})
        if current_mode() == target:
            return self.send(200, self.state())
        start_switch(target)
        self.send(202, self.state())

    def unavailable(self):
        mode = current_mode()
        if mode == "diffusion":
            text = (f"Serveur en mode diffusion (images et video) : le LLM est decharge. Il revient avec le "
                    f"bouton de la page http://<serveur>:{LLM_PORT}/ ou la commande mode.sh llm.")
        else:
            text = (f"Serveur en mode LLM : la diffusion est dechargee. Basculer avec la page "
                    f"http://<serveur>:{DIFFUSION_PORT}/ ou la commande mode.sh diffusion.")
        if switching():
            text = "Bascule en cours entre le LLM et la diffusion, reessayez dans une minute. " + text
        self.send(503, {"error": {"code": 503, "type": "unavailable_error", "message": text}},
                  extra={"Retry-After": "60"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # SO_REUSEADDR : port repris tout de suite malgre les connexions du moteur en TIME_WAIT (sans lui,
    # 8080 restait sans reponse plusieurs secondes). Sous macOS, il ne permet pas de prendre un port
    # qu'un autre processus ecoute encore : le moteur garde la priorite.
    allow_reuse_address = True


def main():
    servers = {}
    while True:
        # Port a occuper : celui du moteur arrete.
        wanted = LLM_PORT if current_mode() == "diffusion" else DIFFUSION_PORT
        for port in list(servers):
            if port != wanted:
                srv = servers.pop(port)
                srv.shutdown()
                srv.server_close()
        if wanted not in servers:
            try:
                srv = Server(("0.0.0.0", wanted), Handler)
            except OSError:
                pass  # moteur encore en train de s'arreter : nouvel essai a la prochaine seconde
            else:
                threading.Thread(target=srv.serve_forever, daemon=True).start()
                servers[wanted] = srv
        time.sleep(0.5)


if __name__ == "__main__":
    main()
