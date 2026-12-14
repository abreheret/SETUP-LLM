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
  mode.sh en arriere-plan et repond 202 (409 si une bascule est deja en cours) ;
- GET /profiles : profils LLM de models.conf ({"active", "ready", "switching", "mode", "profiles":
  [{"name", "engine", "alias", "available"}]}), sans mot de passe ; "ready" : /health du port 8080
  a "ok" ;
- POST /profiles {"profile": "<nom>"} avec le mot de passe : lance switch.sh <nom> en arriere-plan
  (202 ; 409 si une bascule est en cours). En mode diffusion, switch.sh ramene le LLM avec ce profil.
L'interface web du LLM appelle http://<hote>:7860/mode et /profiles (CORS autorise), ou
/setup-llm-mode et /setup-llm-profiles sur le port HTTPS 443 ou 8443 (Caddy) ; la page de diffusion appelle
http://127.0.0.1:8080/mode. Les pages d'attente listent aussi les profils (page du port 7860 en mode
LLM, du port 8080 en mode diffusion).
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
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODE_FILE = ROOT / "mode"
LOCK = ROOT / "logs" / "mode.lock"
PASSWORD_FILE = ROOT / "password"
LOG = ROOT / "logs" / "mode.log"
CONF = ROOT / "models.conf"
LLM_PORT = 8080
DIFFUSION_PORT = 7860
# Lit models.conf (fichier zsh) : une ligne par profil, puis le profil par defaut.
PROFILES_SCRIPT = (
    'source "$1"; for p in $PROFILES; do profile_$p; '
    'print -r -- "$p\t$ENGINE\t$ALIAS\t$MODEL\t$DSPARK_BIN"; done; print -r -- "@default\t$DEFAULT_PROFILE"'
)


def current_mode():
    try:
        return "diffusion" if MODE_FILE.read_text().strip() == "diffusion" else "llm"
    except OSError:
        return "llm"


def switching():
    return LOCK.is_dir()


def run_script(name, arg):
    """Lance mode.sh ou switch.sh dans sa propre session : il survit a l'arret de ce service."""
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, "a") as log:
        subprocess.Popen([str(ROOT / name), arg], stdout=log, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd=ROOT)
    # Le script cree le verrou dans la seconde : on l'attend pour que GET /mode, GET /profiles et
    # la page refletent tout de suite la bascule.
    for _ in range(20):
        if switching():
            break
        time.sleep(0.1)


def start_switch(target):
    run_script("mode.sh", target)


def profiles():
    """Profils de models.conf ; "available" : fichiers du modele (et mlx-dspark) presents."""
    try:
        out = subprocess.run(["/bin/zsh", "-c", PROFILES_SCRIPT, "zsh", str(CONF)], capture_output=True,
                             text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return [], None
    items, default = [], None
    for line in out.splitlines():
        cols = line.split("\t")
        if cols[0] == "@default" and len(cols) == 2:
            default = cols[1]
        elif len(cols) == 5:
            name, engine, alias, model, dspark = cols
            ok = Path(model).exists() and (engine != "dspark" or Path(dspark).exists())
            items.append({"name": name, "engine": engine, "alias": alias, "available": ok})
    return items, default


def llm_ready():
    """Moteur LLM charge : /health du port 8080 a "ok" (llama-server et mlx-dspark)."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{LLM_PORT}/health", timeout=2) as r:
            if r.headers.get("X-Setup-Llm-Mode"):
                return False
            return json.loads(r.read(100000)).get("status") == "ok"
    except (OSError, ValueError):
        return False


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

# Liste des profils LLM, ajoutee aux deux pages (variables saved, pw et waitEngine de PAGE).
PROFILES_HTML = """<section id="profiles" hidden>
<h2 style="font-size:1rem;margin:1.25rem 0 .25rem">Modèles du LLM</h2>
<p class="muted" style="margin-top:0">Un seul tient en mémoire : en charger un autre coupe le chat et les
clients de code pour tous pendant le chargement (30 s à 2 min).</p>
<ul id="plist" style="list-style:none;padding:0;margin:.5rem 0"></ul>
<p id="pmsg" class="muted"></p>
</section>
"""

PROFILES_JS = """
const pbox = document.getElementById("profiles"), plist = document.getElementById("plist"),
  pmsg = document.getElementById("pmsg");
const ENGINES = { llama: "llama.cpp", router: "llama.cpp, Qwen4 et Inkling ensemble, choix par /model", dspark: "MLX + DFlash, plus rapide pour une personne seule" };
async function profiles() {
  try { return await (await fetch("/profiles", { cache: "no-store" })).json(); } catch (e) { return null; }
}
function renderProfiles(st) {
  if (!st || !st.profiles || !st.profiles.length) return;
  pbox.hidden = false;
  plist.textContent = "";
  for (const p of st.profiles) {
    const li = document.createElement("li");
    li.style.cssText = "display:flex;gap:.75rem;align-items:center;justify-content:space-between;" +
      "padding:.5rem 0;border-top:1px solid var(--border)";
    const info = document.createElement("div");
    const name = document.createElement("b");
    name.textContent = p.name;
    const detail = document.createElement("div");
    detail.className = "muted";
    detail.textContent = p.alias + " · " + (ENGINES[p.engine] || p.engine);
    info.append(name, detail);
    const side = document.createElement("div");
    side.style.flexShrink = "0";
    const current = st.active === p.name;
    if (current && st.mode === "llm") {
      side.className = "muted";
      side.textContent = st.ready ? "actif" : (st.switching ? "chargement…" : "ne répond pas");
    } else if (!p.available) {
      side.className = "muted";
      side.textContent = "fichiers absents";
    } else {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = "Charger";
      b.disabled = !!st.switching;
      b.addEventListener("click", () => loadProfile(p.name, b));
      side.append(b);
    }
    li.append(info, side);
    plist.append(li);
  }
}
async function loadProfile(name, b) {
  // Second clic pour confirmer : le changement coupe le LLM pour tous les utilisateurs.
  if (!b.dataset.armed) { b.dataset.armed = "1"; b.textContent = "Confirmer"; return; }
  const key = saved || pw.value;
  if (!key) { pmsg.textContent = "Saisissez le mot de passe ci-dessus."; pw.style.display = ""; pw.focus(); return; }
  b.disabled = true;
  pmsg.textContent = "Changement demandé…";
  let r;
  try {
    r = await fetch("/profiles", { method: "POST", headers: { "Content-Type": "application/json",
      Authorization: "Bearer " + key }, body: JSON.stringify({ profile: name }) });
  } catch (e) {
    // En mode diffusion, cette page s'arrete des que le LLM revient : la requete peut etre coupee.
    if (ON_LLM_PORT) return waitEngine();
    pmsg.textContent = "Erreur : " + e.message; b.disabled = false; return;
  }
  if (r.status === 401) { pmsg.textContent = "Mot de passe incorrect."; pw.style.display = ""; saved = ""; b.disabled = false; return; }
  if (!r.ok && r.status !== 409) {
    let err = "Erreur " + r.status;
    try { err = (await r.json()).error || err; } catch (e) {}
    pmsg.textContent = err; b.disabled = false; return;
  }
  if (ON_LLM_PORT) return waitEngine();
  const t0 = Date.now();
  for (;;) {
    await new Promise(res => setTimeout(res, 2000));
    const st = await profiles();
    if (st) renderProfiles(st);
    if (st && !st.switching) {
      pmsg.textContent = st.ready ? "Profil " + st.active + " chargé." : "Le modèle ne répond pas : voir logs/ sur le Mac.";
      return;
    }
    pmsg.textContent = "Chargement de " + name + "… (" + Math.round((Date.now() - t0) / 1000) + " s)";
  }
}
profiles().then(renderProfiles);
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
    html = PAGE.format(**page).replace("</main>", PROFILES_HTML + "</main>", 1)
    # ON_LLM_PORT : page du port 8080 (mode diffusion), aussi servie par Caddy sur 443 et 8443.
    js = f"const ON_LLM_PORT = {'true' if port == LLM_PORT else 'false'};" + PROFILES_JS
    html = html.replace("</script>", js + "</script>", 1)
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
        if path == "/profiles":
            return self.send(200, self.profiles_state())
        if "text/html" in self.headers.get("Accept", "") and not path.startswith("/v1"):
            return self.send(200, render(self.server.server_port), "text/html; charset=utf-8")
        self.unavailable()

    do_HEAD = do_GET

    def profiles_state(self):
        items, default = profiles()
        return {**self.state(), "active": default, "ready": current_mode() == "llm" and llm_ready(),
                "profiles": items}

    def do_POST(self):
        path = self.path.split("?")[0]
        if path not in ("/mode", "/profiles"):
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
            body = json.loads(self.rfile.read(length) or b"{}")
            target = body.get("profile" if path == "/profiles" else "mode")
        except (ValueError, AttributeError):
            target = None
        if path == "/profiles":
            return self.switch_profile(target)
        if target not in ("llm", "diffusion"):
            return self.send(400, {"error": 'mode attendu : "llm" ou "diffusion"'})
        if switching():
            return self.send(409, {**self.state(), "error": "bascule deja en cours"})
        if current_mode() == target:
            return self.send(200, self.state())
        start_switch(target)
        self.send(202, self.state())

    def switch_profile(self, name):
        state = self.profiles_state()
        found = next((p for p in state["profiles"] if p["name"] == name), None)
        if not found:
            return self.send(400, {"error": "profil inconnu", "profiles": [p["name"] for p in state["profiles"]]})
        if not found["available"]:
            return self.send(400, {"error": f"fichiers du profil {name} absents (voir README.md)"})
        if state["switching"]:
            return self.send(409, {**state, "error": "bascule deja en cours"})
        if state["active"] == name and state["ready"]:
            return self.send(200, state)
        run_script("switch.sh", name)
        self.send(202, self.profiles_state())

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
