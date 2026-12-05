#!/usr/bin/env python3
"""Frontal du profil 27b-dspark sur le port 8080 (lance par start.sh) : interface web et outils de
llama-server avec le modele de mlx-dspark.

mlx-dspark ne sert que l'API OpenAI/Anthropic, sans interface web ni outils. start.sh lance donc, sur
127.0.0.1 :
- mlx-dspark (--dspark-port) : le modele ;
- llama-server en mode routeur sans aucun modele (--ui-port, environ 100 Mo) : interface web, /props,
  outils (/tools, conteneur setup-llm-tools, recherche web MCP), /cors-proxy...
Ce frontal ecoute sur le port public et aiguille :
- generation (/v1/chat/completions, /v1/messages, /v1/responses...) et /health : mlx-dspark ;
- /models et /v1/models : liste de mlx-dspark, avec le statut "loaded" attendu par l'interface en mode
  routeur ;
- /props?model=<modele de mlx-dspark>, /slots, /models/load : reponses construites ici (le routeur ne
  connait pas ce modele) ;
- le reste : llama-server (routeur).
Chat : l'interface affiche la vitesse (t/s) a partir du champ "timings" de llama-server, absent chez
mlx-dspark ; il est ajoute a chaque morceau du flux (estimation), puis exact a la fin (bloc x_mlx_dspark).
Silences : mlx-dspark garde un appel d'outil en memoire jusqu'au bout (signe de vie toutes les 15 s
seulement). Or l'interface coupe un flux muet depuis 3 s quand l'onglet redevient visible, puis tente
de le reprendre (/v1/stream, propre a llama-server) et affiche "Cancelled". Le frontal envoie donc un
commentaire SSE chaque seconde de silence.
Niveau de reflexion : mlx-dspark n'a pas de plafond en tokens (thinking_budget_tokens, envoye par le
bouton ampoule de l'interface et par les clients, voir CLIENTS.md) ; il est traduit en reasoning_effort
(2048 : medium, 8192 : high, au-dela : xhigh) quand la requete n'en donne pas.
Chaque requete POST et chaque erreur sont notees sur la sortie d'erreur (logs/llm-server.log).
Les deux serveurs verifient eux-memes le mot de passe : l'en-tete Authorization est transmis tel quel.
Python standard uniquement (/usr/bin/python3).
"""
import argparse
import http.client
import json
import queue
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DSPARK_ROUTES = {
    "/v1/chat/completions", "/chat/completions", "/v1/completions", "/completions",
    "/v1/messages", "/messages", "/v1/messages/count_tokens", "/messages/count_tokens",
    "/v1/responses", "/responses", "/health",
}
# En-tetes propres a une connexion : jamais retransmis.
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-connection",
       "content-length", "host"}

CHAT_ROUTES = {"/v1/chat/completions", "/chat/completions"}

args = None


def log(msg):
    print(time.strftime("%F %T"), "dspark-front", msg, file=sys.stderr, flush=True)


def effort_from_budget(body):
    try:
        req = json.loads(body)
    except ValueError:
        return body
    budget = req.get("thinking_budget_tokens") if isinstance(req, dict) else None
    if not isinstance(budget, int) or budget < 0 or req.get("reasoning_effort"):
        return body
    req["reasoning_effort"] = "medium" if budget <= 2048 else "high" if budget <= 8192 else "xhigh"
    return json.dumps(req, ensure_ascii=False).encode()


class Timings:
    """Champ "timings" de llama-server reconstitue pour un flux de mlx-dspark."""

    def __init__(self):
        self.t0 = time.monotonic()
        self.first = None
        self.chars = 0
        self.n = 0

    def add(self, chunk):
        delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
        text = (delta.get("content") or "") + (delta.get("reasoning_content") or "")
        if text or delta.get("tool_calls"):
            if self.first is None:
                self.first = time.monotonic()
            # DFlash envoie plusieurs tokens par morceau : estimation a 3,8 caracteres par token.
            self.chars += len(text)
            self.n = max(self.n + 1, round(self.chars / 3.8))
        x = chunk.get("x_mlx_dspark")
        if x:
            cached = x.get("cached_tokens") or 0
            chunk["timings"] = {
                "cache_n": cached,
                "prompt_n": max((x.get("prompt_tokens") or 0) - cached, 0),
                "prompt_ms": (x.get("prefill_seconds") or 0) * 1000,
                "predicted_n": x.get("completion_tokens") or self.n,
                "predicted_ms": (x.get("decode_seconds") or 0) * 1000,
            }
        elif self.first is not None:
            now = time.monotonic()
            chunk["timings"] = {
                "cache_n": 0, "prompt_n": 0, "prompt_ms": (self.first - self.t0) * 1000,
                "predicted_n": self.n, "predicted_ms": max((now - self.first) * 1000, 1),
            }
        return chunk


def upstream(port, method, path, headers, body=None, timeout=3600):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request(method, path, body=body, headers=headers)
    return conn, conn.getresponse()


def fetch_json(port, path, auth):
    headers = {"Authorization": auth} if auth else {}
    conn, r = upstream(port, "GET", path, headers, timeout=30)
    try:
        return r.status, json.loads(r.read() or b"null")
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "setup-llm-dspark-front"

    def log_message(self, fmt, *a):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else None

    def proxy(self, port, body):
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        t0 = time.monotonic()
        path = urllib.parse.urlsplit(self.path).path
        try:
            conn, r = upstream(port, self.command, self.path, headers, body)
        except OSError as e:
            log(f"{self.command} {path} : serveur {port} injoignable ({e})")
            return self.send_json(502, {"error": {"code": 502, "type": "unavailable_error",
                                                  "message": f"serveur interne indisponible : {e}"}})
        if self.command == "POST" or r.status >= 400:
            log(f"{self.command} {path} -> {port} : HTTP {r.status} en {time.monotonic() - t0:.1f} s")
        sse = (port == args.dspark_port and path in CHAT_ROUTES
               and "text/event-stream" in (r.getheader("Content-Type") or ""))
        try:
            self.send_response(r.status, r.reason)
            for k, v in r.getheaders():
                if k.lower() not in HOP:
                    self.send_header(k, v)
            length = r.getheader("Content-Length")
            if length is not None:
                self.send_header("Content-Length", length)
            else:
                # Flux (SSE) : transmis au fil de l'eau, connexion fermee a la fin.
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            if self.command == "HEAD":
                return
            if sse:
                return self.relay_sse(r)
            while True:
                chunk = r.read1(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            # Client parti (bouton Stop) : fermer la connexion amont arrete la generation de mlx-dspark.
            self.close_connection = True
        finally:
            conn.close()

    def relay_sse(self, r):
        """Flux du chat, ligne par ligne, avec le champ "timings" ajoute."""
        timings = Timings()
        lines = queue.Queue()

        def read():
            try:
                while True:
                    line = r.readline()
                    lines.put(line)
                    if not line:
                        return
            except OSError:
                lines.put(b"")

        threading.Thread(target=read, daemon=True).start()
        pending = False  # evenement SSE en cours : pas de commentaire au milieu
        while True:
            try:
                line = lines.get(timeout=1)
            except queue.Empty:
                if not pending:
                    self.wfile.write(b": setup-llm ping\n\n")
                    self.wfile.flush()
                continue
            if not line:
                break
            pending = line not in (b"\n", b"\r\n")
            if line.startswith(b"data: {"):
                try:
                    line = b"data: " + json.dumps(timings.add(json.loads(line[6:])), ensure_ascii=False).encode() + b"\n"
                except ValueError:
                    pass
            self.wfile.write(line)
            if line in (b"\n", b"\r\n"):
                self.wfile.flush()
        self.wfile.flush()

    def models(self):
        """Liste de mlx-dspark, au format du routeur (statut "loaded")."""
        code, data = fetch_json(args.dspark_port, "/v1/models", self.headers.get("Authorization"))
        if code != 200 or not isinstance(data, dict):
            return self.send_json(code, data)
        for m in data.get("data", []):
            m.setdefault("status", {"value": "loaded", "args": []})
            m.setdefault("in_cache", True)
        self.send_json(200, data)

    def model_props(self, model):
        """Proprietes d'un modele, comme llama-server les donne : celles du routeur (interface, outils),
        avec le nom et le contexte du modele de mlx-dspark."""
        auth = self.headers.get("Authorization")
        code, props = fetch_json(args.ui_port, "/props", auth)
        if code != 200:
            return self.send_json(code, props)
        props.pop("role", None)
        props.pop("max_instances", None)
        props.pop("models_autoload", None)
        props.update({
            "model_alias": model,
            "model_path": model,
            "total_slots": 1,
            "is_sleeping": False,
            "modalities": {"vision": False, "audio": False},
            "default_generation_settings": {"id": 0, "n_ctx": args.n_ctx, "params": {}},
        })
        self.send_json(200, props)

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path in ("/models", "/v1/models"):
            return self.models()
        if url.path == "/props" and query.get("model"):
            return self.model_props(query["model"][0])
        if url.path == "/slots":
            return self.send_json(200, [])
        port = args.dspark_port if url.path in DSPARK_ROUTES else args.ui_port
        self.proxy(port, None)

    do_HEAD = do_GET

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        body = self.body()
        if path in CHAT_ROUTES and body:
            body = effort_from_budget(body)
        if path in ("/models/load", "/models/unload"):
            # Un seul modele, toujours charge : changer de modele passe par switch.sh (fenetre Models).
            return self.send_json(200, {"success": True})
        self.proxy(args.dspark_port if path in DSPARK_ROUTES else args.ui_port, body)

    def do_OPTIONS(self):
        self.proxy(args.ui_port, None)

    def do_DELETE(self):
        self.proxy(args.ui_port, self.body())

    do_PUT = do_PATCH = do_DELETE


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    global args
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--dspark-port", type=int, required=True)
    p.add_argument("--ui-port", type=int, required=True)
    p.add_argument("--n-ctx", type=int, default=262144)
    args = p.parse_args()
    Server((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
