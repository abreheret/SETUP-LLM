// Ajoute une entree "Documentation" sous "Settings" dans le menu de l'interface web de llama-server,
// et affiche la doc clients en plein ecran par-dessus le chat.
// Injecte dans webui/index.html par tools/build-webui.py, precede de window.__SETUP_LLM_DOCS
// ({ css, pages: [{ id, title, html }] }). La doc est dans index.html parce que llama-server ne sert
// sans mot de passe que les fichiers de son interface integree : un fichier docs/*.html demanderait la cle.
// Le bouton Settings est clone (sans ses gestionnaires d'evenements) ; un MutationObserver le remet en
// place quand l'interface redessine le menu. Lien direct : http://<ip>:8080/?docs ou /?docs=opencode.
// Entree "Fichiers" : liste les fichiers crees par le modele avec les outils serveur (volume /work du
// conteneur setup-llm-tools) et les telecharge via POST /tools (read_file en base64), avec la cle deja
// enregistree par l'interface. Lien direct : /?docs=files.
// Dans les reponses du chat, chaque chemin /work/... ecrit en code recoit un bouton "Telecharger".
// Chaque conversation a son dossier /work/<id> : dossier courant des outils, indique au modele, efface
// avec la conversation. /work n'est pas listable : le menu Fichiers ne montre que les dossiers des
// conversations de ce navigateur, regroupes par conversation, et permet de les supprimer.
// Voix : bouton micro a cote du bouton d'envoi (dictee transcrite par whisper-server via
// https://<ip>/whisper/, voir voice/) et bouton "Lire a voix haute" sous chaque reponse (voix du
// systeme, francais ou anglais selon le texte). Le micro n'est autorise par les navigateurs qu'en HTTPS.
// Entree "Images et video" : bascule le Mac en mode diffusion (mode.sh, tools/mode-server.py), puis
// redirige vers la page de generation (port 7860). En mode diffusion, l'interface mise en cache par le
// service worker (localhost, HTTPS) s'afficherait sans serveur : un ecran explique la situation.
// Fenetre "Models" : section "Modeles du serveur" avec les profils de models.conf et un bouton
// "Charger" (switch.sh, via tools/mode-server.py). Aussi en page "Modeles du serveur" de l'outil (entree
// de menu, lien direct /?docs=models) : en profil a un seul modele, llama.cpp-new n'a pas de menu de
// selection du modele, donc pas d'endroit ou accrocher la section.
(function () {
  const DATA = window.__SETUP_LLM_DOCS;
  const ROOT_ID = "setup-llm-docs";
  const FILES_PAGE = "files";
  const PROFILES_PAGE = "models";
  const FILES_DIR = "/work";
  const ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="h-4 w-4">' +
    '<path d="M2 4h6a4 4 0 0 1 4 4v12a3 3 0 0 0-3-3H2z"/><path d="M22 4h-6a4 4 0 0 0-4 4v12a3 3 0 0 1 3-3h7z"/></svg>';
  const FILES_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="h-4 w-4">' +
    '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>' +
    '<path d="M12 10v6"/><path d="m9 13 3 3 3-3"/></svg>';
  const MODELS_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="h-4 w-4">' +
    '<path d="m12 2 9 5-9 5-9-5z"/><path d="m3 12 9 5 9-5"/><path d="m3 17 9 5 9-5"/></svg>';

  // --- Fichiers generes ---------------------------------------------------------------------------

  // Cle API saisie dans l'interface (Settings), enregistree par elle dans localStorage.
  function apiKey() {
    try {
      return JSON.parse(localStorage.getItem("LlamaUi.config") || "{}").apiKey?.toString().trim() || "";
    } catch {
      return "";
    }
  }

  async function runTool(tool, params, respType) {
    const headers = { "Content-Type": "application/json" };
    const key = apiKey();
    if (key) headers.Authorization = "Bearer " + key;
    if (respType) headers["x-resp-type"] = respType;
    const r = await origFetch("./tools", { method: "POST", headers, body: JSON.stringify({ tool, params }) });
    if (r.status === 401) throw new Error("clé API absente ou invalide : saisissez-la dans Settings");
    if (r.status === 404) throw new Error("outils désactivés sur le serveur (conteneur setup-llm-tools arrêté ?)");
    const data = await r.json();
    if (data.error) throw new Error(data.error);
    return data;
  }

  // --- Dossier par conversation ------------------------------------------------------------------
  // Les outils du serveur prennent leur dossier courant dans l'en-tete x-tool-cwd, que l'interface
  // n'envoie que si l'utilisateur a choisi un dossier (commande /cwd). Sinon fetch est intercepte :
  // - requete au modele : le message systeme recoit le dossier /work/<id> de la conversation affichee
  //   (#/chat/<id>) ;
  // - appel d'outil : il s'execute dans le dossier de la conversation de la derniere requete au
  //   modele (ses appels d'outils la suivent), cree au besoin.
  // Conversation supprimee (base IndexedDB LlamaUi de l'interface) : son dossier est efface.
  const origFetch = window.fetch.bind(window);
  const CONV_RE = /^#\/chat\/([A-Za-z0-9_-]{1,100})/;
  const SAFE_ID = /^[A-Za-z0-9_-]{1,100}$/;
  let lastConv = null;
  const madeDirs = new Set();

  // Argument shell entre apostrophes.
  const sq = (t) => "'" + String(t).replace(/'/g, "'\\''") + "'";
  const convDir = (id) => FILES_DIR + "/" + id;

  async function ensureDir(id) {
    if (madeDirs.has(id)) return;
    await runTool("exec_shell_command", { command: "mkdir -p -- " + sq(convDir(id)) });
    madeDirs.add(id);
  }

  function removeConvDir(id) {
    madeDirs.delete(id);
    runTool("exec_shell_command", { command: "rm -rf -- " + sq(convDir(id)) }).catch((e) =>
      console.warn("[setup-llm] dossier de conversation non efface :", e.message)
    );
  }

  function withConvNote(body, id) {
    const data = JSON.parse(body);
    if (!Array.isArray(data.messages)) return body;
    const dir = convDir(id);
    const note =
      `Dossier de travail de cette conversation : ${dir} (dossier courant des outils). Enregistre-y les ` +
      `fichiers que tu produis et cite leur chemin complet entre backticks, par exemple \`${dir}/rapport.docx\`.`;
    const sys = data.messages[0]?.role === "system" ? data.messages[0] : null;
    if (sys && typeof sys.content === "string") sys.content += "\n\n" + note;
    else if (sys && Array.isArray(sys.content)) sys.content.push({ type: "text", text: note });
    else data.messages.unshift({ role: "system", content: note });
    return JSON.stringify(data);
  }

  window.fetch = async function (input, init) {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input?.url || "";
    if ((init?.method || "GET").toUpperCase() === "POST" && typeof init?.body === "string") {
      try {
        if (/\/chat\/completions(\?|$)/.test(url)) {
          lastConv = location.hash.match(CONV_RE)?.[1] || null;
          if (lastConv) init = { ...init, body: withConvNote(init.body, lastConv) };
        } else if (/\/tools(\?|$)/.test(url) && lastConv) {
          const headers = new Headers(init.headers);
          if (!headers.has("x-tool-cwd")) {
            await ensureDir(lastConv);
            headers.set("x-tool-cwd", convDir(lastConv));
            init = { ...init, headers };
          }
        }
      } catch (e) {
        console.warn("[setup-llm] dossier de conversation :", e.message);
      }
    }
    if ((init?.method || "GET").toUpperCase() === "GET" && /\/(v1\/)?models(\?|$)/.test(url)) {
      return preferModels(await origFetch(input, init));
    }
    return origFetch(input, init);
  };

  // Profil duo : le serveur liste les modeles par ordre alphabetique (inkling-2-mini avant
  // qwen4-35b-a3b) et l'interface preselectionne le premier modele charge pour une nouvelle
  // conversation. Les modeles de PREFERRED_MODELS passent en tete de la liste vue par l'interface ;
  // une conversation existante garde le modele de sa derniere reponse.
  const PREFERRED_MODELS = ["qwen4-35b-a3b"];
  async function preferModels(res) {
    if (!res.ok) return res;
    try {
      const body = await res.clone().json();
      const rank = (m) => {
        const i = PREFERRED_MODELS.indexOf(m?.id ?? m?.model ?? m?.name);
        return i < 0 ? PREFERRED_MODELS.length : i;
      };
      for (const key of ["data", "models"]) {
        if (Array.isArray(body[key])) body[key] = body[key].map((m, i) => [m, i])
          .sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([m]) => m);
      }
      const headers = new Headers(res.headers);
      headers.delete("content-length");
      headers.delete("content-encoding");
      return new Response(JSON.stringify(body), { status: res.status, statusText: res.statusText, headers });
    } catch {
      return res;
    }
  }

  // Dexie (base de l'interface) efface une conversation avec delete(id), une a une.
  const idbDelete = IDBObjectStore.prototype.delete;
  IDBObjectStore.prototype.delete = function (key) {
    const req = idbDelete.apply(this, arguments);
    if (this.name === "conversations" && this.transaction.db.name === "LlamaUi" &&
        typeof key === "string" && SAFE_ID.test(key)) {
      this.transaction.addEventListener("complete", () => removeConvDir(key));
    }
    return req;
  };

  // Noms des conversations de ce navigateur, par id (base IndexedDB de l'interface, sans la creer).
  function convNames() {
    return new Promise((resolve) => {
      const req = indexedDB.open("LlamaUi");
      req.onupgradeneeded = () => req.transaction.abort();
      req.onerror = () => resolve({});
      req.onsuccess = () => {
        const db = req.result;
        const done = (names) => {
          db.close();
          resolve(names);
        };
        try {
          const all = db.transaction("conversations").objectStore("conversations").getAll();
          all.onsuccess = () => done(Object.fromEntries(all.result.map((c) => [c.id, c.name])));
          all.onerror = () => done({});
        } catch {
          done({});
        }
      };
    });
  }

  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  function formatSize(n) {
    if (n < 1024) return n + " o";
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " Ko";
    return (n / 1024 / 1024).toFixed(1) + " Mo";
  }

  // Fichiers des dossiers /work/<id> donnes (/work n'est pas listable). find -printf : date, chemin
  // sous /work, taille ; les plus recents en premier.
  async function listFiles(ids) {
    ids = ids.filter((id) => SAFE_ID.test(id));
    if (!ids.length) return [];
    const dirs = ids.map((id) => sq(convDir(id))).join(" ");
    const cmd = `find ${dirs} -type f -not -path '*/.*' -printf '%T@\\t%p\\t%s\\n' 2>/dev/null | sort -rn | head -500`;
    const out = (await runTool("exec_shell_command", { command: cmd })).plain_text_response || "";
    return out
      .split("\n")
      .map((l) => l.split("\t"))
      .filter((f) => f.length === 3 && f[1].startsWith(FILES_DIR + "/"))
      .map(([time, path, size]) => ({
        path: path.slice(FILES_DIR.length + 1),
        size: Number(size),
        // Le conteneur est en UTC : date formatee dans le fuseau du navigateur.
        date: new Date(Number(time) * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }),
      }));
  }

  async function download(path, btn) {
    btn.disabled = true;
    btn.textContent = "…";
    try {
      const data = await runTool("read_file", { path: FILES_DIR + "/" + path }, "base64");
      const bytes = Uint8Array.from(atob(data.base64 || ""), (c) => c.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = path.split("/").pop();
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
      btn.textContent = "Télécharger";
    } catch (e) {
      btn.textContent = "Erreur";
      btn.title = e.message;
    } finally {
      btn.disabled = false;
    }
  }

  // Bouton de telechargement a cote de chaque chemin /work/<fichier> en code dans le chat. Le chemin est
  // relu au clic : pendant le streaming, le texte du code peut encore etre incomplet.
  const PATH_RE = new RegExp("^" + FILES_DIR + "/[^\\s]+\\.[A-Za-z0-9]{1,8}$");
  function addDownloadButtons() {
    for (const code of document.querySelectorAll("code:not([data-setup-llm-dl])")) {
      if (code.closest("pre, #" + ROOT_ID + ", textarea, [contenteditable]")) continue;
      if (!PATH_RE.test(code.textContent.trim())) continue;
      code.dataset.setupLlmDl = "1";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "setup-llm-dl";
      btn.textContent = "Télécharger";
      btn.title = "Télécharger ce fichier depuis le serveur";
      btn.style.cssText =
        "margin-left:.4rem;padding:.05rem .5rem;border-radius:.4rem;border:1px solid rgba(127,127,127,.4);" +
        "background:transparent;color:inherit;font-size:.8em;cursor:pointer;vertical-align:baseline";
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        download(code.textContent.trim().slice(FILES_DIR.length + 1), btn);
      });
      code.insertAdjacentElement("afterend", btn);
    }
  }

  // Bouton en deux temps : premier clic "Confirmer ?", second clic dans les 3 s pour agir.
  function confirmClick(btn, action) {
    if (btn.dataset.armed) {
      btn.disabled = true;
      action();
      return;
    }
    const label = btn.textContent;
    btn.dataset.armed = "1";
    btn.textContent = "Confirmer ?";
    setTimeout(() => {
      delete btn.dataset.armed;
      if (!btn.disabled) btn.textContent = label;
    }, 3000);
  }

  async function removePath(path, main) {
    if (!path || path.split("/").includes("..")) return;
    let error = "";
    try {
      await runTool("exec_shell_command", { command: "rm -rf -- " + sq(FILES_DIR + "/" + path) });
      madeDirs.delete(path);
    } catch (e) {
      error = "Suppression impossible : " + e.message;
    }
    renderFiles(main, error);
  }

  async function renderFiles(main, error) {
    main.innerHTML =
      "<h1>Fichiers</h1>" +
      "<p>Fichiers créés par le modèle avec les outils de l'interface (Shell, Write file), pour les conversations " +
      "de ce navigateur. Chaque conversation a son dossier sur le serveur, effacé avec elle ; les autres " +
      "utilisateurs ne le voient pas.</p>" +
      '<p><button type="button" class="files-refresh">Actualiser</button></p>' +
      (error ? `<p class="files-error">${esc(error)}</p>` : "") +
      '<div class="files-list">Chargement…</div>';
    main.querySelector(".files-refresh").addEventListener("click", () => renderFiles(main));
    const list = main.querySelector(".files-list");
    try {
      const names = await convNames();
      const files = await listFiles(Object.keys(names));
      if (!files.length) {
        list.innerHTML = "<p>Aucun fichier pour le moment.</p>";
        return;
      }
      // Regroupement par premier dossier (une conversation), les plus recents en premier.
      const groups = new Map();
      for (const f of files) {
        const dir = f.path.slice(0, f.path.indexOf("/"));
        if (!groups.has(dir)) groups.set(dir, []);
        groups.get(dir).push(f);
      }
      list.innerHTML = [...groups]
        .map(([dir, items]) => {
          return (
            `<div class="files-group"><h3>Conversation « ${esc(names[dir])} »</h3>` +
            `<button type="button" class="files-del" data-path="${esc(dir)}">Supprimer le dossier</button></div>` +
            "<table><thead><tr><th>Nom</th><th>Taille</th><th>Modifié</th><th></th></tr></thead><tbody>" +
            items
              .map(
                (f) =>
                  `<tr><td><code>${esc(f.path.slice(dir.length + 1))}</code></td>` +
                  `<td>${formatSize(f.size)}</td><td>${esc(f.date)}</td><td class="files-actions">` +
                  `<button type="button" class="files-dl" data-path="${esc(f.path)}">Télécharger</button>` +
                  `<button type="button" class="files-del" data-path="${esc(f.path)}">Supprimer</button></td></tr>`
              )
              .join("") +
            "</tbody></table>"
          );
        })
        .join("");
      for (const btn of list.querySelectorAll(".files-dl")) {
        btn.addEventListener("click", () => download(btn.dataset.path, btn));
      }
      for (const btn of list.querySelectorAll(".files-del")) {
        btn.addEventListener("click", () => confirmClick(btn, () => removePath(btn.dataset.path, main)));
      }
    } catch (e) {
      list.innerHTML = `<p>Impossible de lister les fichiers : ${esc(e.message)}</p>`;
    }
  }

  // --- Vue documentation -------------------------------------------------------------------------

  function addCopyButtons(container) {
    for (const pre of container.querySelectorAll("pre")) {
      const btn = document.createElement("button");
      btn.className = "copy";
      btn.type = "button";
      btn.textContent = "Copier";
      btn.addEventListener("click", async () => {
        const text = pre.querySelector("code")?.innerText ?? pre.innerText;
        try {
          await navigator.clipboard.writeText(text);
        } catch {
          // Page en HTTP simple sur le reseau : l'API presse-papiers est refusee, repli sur execCommand.
          const area = document.createElement("textarea");
          area.value = text;
          document.body.appendChild(area);
          area.select();
          document.execCommand("copy");
          area.remove();
        }
        btn.textContent = "Copié";
        setTimeout(() => (btn.textContent = "Copier"), 1500);
      });
      pre.appendChild(btn);
    }
  }

  function showPage(root, id, anchor) {
    const main = root.querySelector("main");
    if (id === PROFILES_PAGE) {
      for (const a of root.querySelectorAll("nav a[data-page]")) {
        a.classList.toggle("active", a.dataset.page === PROFILES_PAGE);
      }
      main.scrollTop = 0;
      main.innerHTML = "<h1>Modèles du serveur</h1>";
      main.append(makeProfilesSection());
      return;
    }
    if (id === FILES_PAGE) {
      for (const a of root.querySelectorAll("nav a[data-page]")) {
        a.classList.toggle("active", a.dataset.page === FILES_PAGE);
      }
      main.scrollTop = 0;
      renderFiles(main);
      return;
    }
    const page = DATA.pages.find((p) => p.id === id) || DATA.pages[0];
    main.innerHTML = page.html;
    addCopyButtons(main);
    for (const a of root.querySelectorAll("nav a[data-page]")) {
      a.classList.toggle("active", a.dataset.page === page.id);
    }
    const target = anchor && main.querySelector("#" + CSS.escape(anchor));
    if (target) target.scrollIntoView();
    else main.scrollTop = 0;
  }

  function openDocs(id) {
    let root = document.getElementById(ROOT_ID);
    if (!root) {
      root = document.createElement("div");
      root.id = ROOT_ID;
      const nav = DATA.pages
        .map((p) => `<a href="#" data-page="${p.id}">${p.title}</a>`)
        .join("");
      root.innerHTML =
        `<style>${DATA.css}</style>` +
        `<nav><a href="#" class="back">← Retour au chat</a><div class="label">Documentation</div>${nav}` +
        `<div class="label">Outils</div><a href="#" data-page="${FILES_PAGE}">Fichiers</a>` +
        `<a href="#" data-page="${PROFILES_PAGE}">Modèles du serveur</a></nav>` +
        `<main></main>`;
      root.addEventListener("click", (e) => {
        const a = e.target.closest("a");
        if (!a) return;
        const href = a.getAttribute("href") || "";
        if (a.classList.contains("back")) {
          e.preventDefault();
          closeDocs();
        } else if (a.dataset.page) {
          e.preventDefault();
          showPage(root, a.dataset.page);
        } else if (href.startsWith("doc:")) {
          // Lien vers une autre page de doc : doc:<id> ou doc:<id>#<ancre>.
          e.preventDefault();
          const [page, anchor] = href.slice(4).split("#");
          showPage(root, page, anchor);
        } else if (href.startsWith("#")) {
          e.preventDefault();
          root.querySelector("main #" + CSS.escape(decodeURIComponent(href.slice(1))))?.scrollIntoView();
        } else {
          a.target = "_blank";
          a.rel = "noopener";
        }
      });
      document.body.appendChild(root);
    }
    root.hidden = false;
    showPage(root, id);
  }

  function closeDocs() {
    const root = document.getElementById(ROOT_ID);
    if (root) root.hidden = true;
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDocs();
  });

  // --- Voix : dictee et lecture a voix haute -----------------------------------------------------

  const MIC_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="width:18px;height:18px">' +
    '<path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/>' +
    '<line x1="12" x2="12" y1="19" y2="22"/></svg>';
  const SPEAK_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="h-3 w-3">' +
    '<path d="M11 5 6 9H2v6h4l5 4V5Z"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>';
  const STOP_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="currentColor" ' +
    'stroke="none" class="h-3 w-3"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>';

  function showNotice(anchor, html) {
    document.getElementById("setup-llm-notice")?.remove();
    const box = document.createElement("div");
    box.id = "setup-llm-notice";
    box.innerHTML =
      html + '<div style="text-align:right;margin-top:.5rem"><button type="button" class="setup-llm-notice-ok">OK</button></div>';
    box.style.cssText =
      "position:fixed;z-index:2147482500;max-width:24rem;padding:.8rem 1rem;border-radius:.6rem;font-size:.85rem;" +
      "line-height:1.45;background:#1f1f22;color:#ececee;border:1px solid #3a3a40;box-shadow:0 8px 24px rgba(0,0,0,.35)";
    box.querySelector("a")?.setAttribute("style", "color:#7aa7ff;text-decoration:underline");
    box.querySelector(".setup-llm-notice-ok").style.cssText =
      "padding:.2rem .8rem;border-radius:.4rem;border:1px solid #3a3a40;background:#2a2a2e;color:inherit;cursor:pointer";
    box.querySelector(".setup-llm-notice-ok").addEventListener("click", () => box.remove());
    document.body.appendChild(box);
    const r = anchor.getBoundingClientRect();
    box.style.left = Math.max(8, Math.min(r.right - box.offsetWidth, innerWidth - box.offsetWidth - 8)) + "px";
    box.style.top = Math.max(8, r.top - box.offsetHeight - 10) + "px";
  }

  // Champ de saisie du chat : <textarea> (llama.cpp Homebrew 0.7.0) ou editeur CodeMirror
  // (div.cm-content editable, llama.cpp-new des profils qwen4, inkling et duo).
  function promptField() {
    return document.querySelector("form textarea") || document.querySelector('form .cm-content[contenteditable="true"]');
  }

  // Valeur du champ de saisie : passe par le setter natif puis un evenement input, pour que
  // l'interface (Svelte) prenne le texte en compte. CodeMirror : transaction sur l'EditorView, atteint
  // par la propriete cmTile (ou cmView, versions plus anciennes) de div.cm-content ; une insertion dans
  // le DOM (execCommand) atterrit dans le texte indicatif et n'est pas vue par l'editeur.
  function insertPrompt(text) {
    const ta = promptField();
    if (!ta || !text) return;
    if (ta.tagName !== "TEXTAREA") {
      const view = ta.cmTile?.view || ta.cmView?.view;
      if (!view) return;
      const doc = view.state.doc.toString();
      const insert = doc && !/\s$/.test(doc) ? " " + text : text;
      view.dispatch({ changes: { from: doc.length, insert }, selection: { anchor: doc.length + insert.length } });
      view.focus();
      return;
    }
    const current = ta.value;
    const value = current && !/\s$/.test(current) ? current + " " + text : current + text;
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, value);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    ta.focus();
  }

  // Audio enregistre (webm/opus, mp4...) converti en WAV 16 kHz mono : le format lu par whisper-server
  // sans ffmpeg.
  async function toWav16k(blob) {
    const ctx = new AudioContext();
    const decoded = await ctx.decodeAudioData(await blob.arrayBuffer());
    ctx.close();
    const off = new OfflineAudioContext(1, Math.ceil(decoded.duration * 16000), 16000);
    const src = off.createBufferSource();
    src.buffer = decoded;
    src.connect(off.destination);
    src.start();
    const pcm = (await off.startRendering()).getChannelData(0);
    const buf = new DataView(new ArrayBuffer(44 + pcm.length * 2));
    const str = (o, t) => [...t].forEach((c, i) => buf.setUint8(o + i, c.charCodeAt(0)));
    str(0, "RIFF");
    buf.setUint32(4, 36 + pcm.length * 2, true);
    str(8, "WAVEfmt ");
    buf.setUint32(16, 16, true);
    buf.setUint16(20, 1, true);
    buf.setUint16(22, 1, true);
    buf.setUint32(24, 16000, true);
    buf.setUint32(28, 32000, true);
    buf.setUint16(32, 2, true);
    buf.setUint16(34, 16, true);
    str(36, "data");
    buf.setUint32(40, pcm.length * 2, true);
    for (let i = 0; i < pcm.length; i++) {
      buf.setInt16(44 + i * 2, Math.max(-1, Math.min(1, pcm[i])) * 0x7fff, true);
    }
    return new Blob([buf], { type: "audio/wav" });
  }

  async function transcribe(blob) {
    const form = new FormData();
    form.append("file", await toWav16k(blob), "audio.wav");
    form.append("response_format", "json");
    form.append("temperature", "0");
    const headers = {};
    const key = apiKey();
    if (key) headers.Authorization = "Bearer " + key;
    const r = await fetch("./whisper/inference", { method: "POST", headers, body: form });
    if (r.status === 401) throw new Error("clé API absente ou invalide : saisissez-la dans Settings");
    if (!r.ok) {
      // Seul le port HTTPS (Caddy) sert /whisper/ : ailleurs (http://localhost:8080 sur le Mac...), 404.
      throw new Error(
        `transcription indisponible (HTTP ${r.status}) : utilisez https://${location.hostname}/`
      );
    }
    return ((await r.json()).text || "").trim();
  }

  let recording = null;
  async function toggleMic(btn) {
    if (!window.isSecureContext || !navigator.mediaDevices) {
      const url = `https://${location.hostname}/`;
      showNotice(
        btn,
        "<b>Le micro demande une connexion HTTPS.</b><br>Ouvrez " +
          `<a href="${url}">${url}</a>. Au premier accès, le navigateur affiche une alerte de sécurité ` +
          "(certificat du Mac) : <i>Paramètres avancés</i>, puis <i>Continuer</i>. Saisissez ensuite le mot de passe " +
          "une fois : les conversations de l'adresse en HTTP n'y sont pas reprises."
      );
      return;
    }
    if (recording) {
      recording.recorder.stop();
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
    } catch (e) {
      showNotice(btn, "Micro inaccessible : " + esc(e.message) + "<br>Autorisez le micro pour ce site dans le navigateur.");
      return;
    }
    const recorder = new MediaRecorder(stream);
    const chunks = [];
    recorder.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    recorder.onstop = async () => {
      clearTimeout(recording?.timer);
      recording = null;
      stream.getTracks().forEach((t) => t.stop());
      setMicState(btn, "busy");
      try {
        insertPrompt(await transcribe(new Blob(chunks, { type: recorder.mimeType })));
      } catch (e) {
        showNotice(btn, "Transcription impossible : " + esc(e.message));
      } finally {
        setMicState(btn, "idle");
      }
    };
    recorder.start();
    // Dictee limitee a 5 minutes.
    recording = { recorder, timer: setTimeout(() => recorder.state === "recording" && recorder.stop(), 300000) };
    setMicState(btn, "rec");
  }

  function setMicState(btn, state) {
    btn.dataset.state = state;
    btn.style.color = state === "rec" ? "#ef4444" : "";
    btn.style.animation = state === "rec" ? "setup-llm-pulse 1.2s ease-in-out infinite" : "";
    btn.style.opacity = state === "busy" ? ".5" : "";
    btn.disabled = state === "busy";
    btn.title = state === "rec" ? "Arrêter et transcrire" : state === "busy" ? "Transcription…" : "Dicter (micro)";
    btn.setAttribute("aria-label", btn.title);
  }

  function addMicButton() {
    const form = promptField()?.closest("form");
    if (!form || form.querySelector(".setup-llm-mic")) return;
    const submit = form.querySelector('button[type="submit"]');
    if (!submit) return;
    if (!document.getElementById("setup-llm-voice-style")) {
      const st = document.createElement("style");
      st.id = "setup-llm-voice-style";
      st.textContent =
        "@keyframes setup-llm-pulse{0%,100%{opacity:1}50%{opacity:.4}}" +
        ".setup-llm-mic{display:inline-flex;align-items:center;justify-content:center;width:2rem;height:2rem;" +
        "border-radius:9999px;border:0;background:transparent;color:inherit;cursor:pointer;opacity:.75}" +
        ".setup-llm-mic:hover{opacity:1;background:rgba(127,127,127,.15)}";
      document.head.appendChild(st);
    }
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "setup-llm-mic";
    btn.innerHTML = MIC_ICON;
    setMicState(btn, recording ? "rec" : "idle");
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      toggleMic(btn);
    });
    submit.insertAdjacentElement("beforebegin", btn);
  }

  // Texte lisible d'une reponse : sans la reflexion, les blocs de code ni les adresses web.
  function speakableText(group) {
    const parts = [];
    for (const md of group.querySelectorAll(".agentic-text .markdown-content")) {
      const c = md.cloneNode(true);
      c.querySelectorAll("pre, .code-block-wrapper, button, svg").forEach((el) => el.replaceWith(" "));
      for (const el of c.querySelectorAll("p, li, h1, h2, h3, h4, tr, br, div")) el.append(". ");
      parts.push(c.textContent);
    }
    return parts
      .join(". ")
      .replace(/https?:\/\/\S+/g, " ")
      .replace(/[*_#`>|]+/g, " ")
      .replace(/(\s*\.\s*){2,}/g, ". ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function detectLang(text) {
    const t = " " + text.toLowerCase() + " ";
    const count = (words) => words.reduce((n, w) => n + t.split(" " + w + " ").length - 1, 0);
    const fr = count(["le", "la", "les", "des", "est", "et", "une", "pour", "dans", "que", "vous", "pas"]) + (t.match(/[éèêàçù]/g) || []).length / 3;
    const en = count(["the", "and", "is", "of", "to", "in", "that", "for", "you", "with", "are", "this"]);
    return fr >= en ? "fr" : "en";
  }

  // Meilleure voix du systeme pour la langue : voix "naturelles" ou "premium" d'abord (Edge, macOS).
  function pickVoice(lang) {
    const voices = speechSynthesis.getVoices().filter((v) => v.lang.toLowerCase().startsWith(lang));
    const score = (v) =>
      (/natural|neural|premium|enhanced|online/i.test(v.name) ? 4 : 0) +
      (/google/i.test(v.name) ? 2 : 0) +
      (v.lang.toLowerCase() === (lang === "fr" ? "fr-fr" : "en-us") ? 1 : 0) +
      (v.localService ? 0 : 1);
    return voices.sort((a, b) => score(b) - score(a))[0] || null;
  }

  let speakingBtn = null;
  function stopSpeaking() {
    speechSynthesis.cancel();
    if (speakingBtn) setSpeakState(speakingBtn, false);
    speakingBtn = null;
  }

  function setSpeakState(btn, on) {
    const svg = btn.querySelector("svg");
    const cls = svg?.getAttribute("class");
    if (svg) svg.outerHTML = on ? STOP_ICON : SPEAK_ICON;
    if (cls) btn.querySelector("svg").setAttribute("class", cls);
    btn.title = on ? "Arrêter la lecture" : "Lire à voix haute";
    btn.setAttribute("aria-label", btn.title);
  }

  function speak(group, btn) {
    const wasMine = speakingBtn === btn;
    stopSpeaking();
    if (wasMine) return;
    const text = speakableText(group);
    if (!text) return;
    const lang = detectLang(text);
    const voice = pickVoice(lang);
    // Phrases lues une a une : Chrome coupe les longues lectures d'un seul bloc.
    const sentences = text.split(/(?<=[.!?;:])\s+/);
    const chunks = [];
    for (const s of sentences) {
      if (chunks.length && (chunks[chunks.length - 1] + s).length < 220) chunks[chunks.length - 1] += " " + s;
      else chunks.push(s);
    }
    speakingBtn = btn;
    setSpeakState(btn, true);
    chunks.forEach((chunk, i) => {
      const u = new SpeechSynthesisUtterance(chunk.trim());
      u.lang = voice?.lang || (lang === "fr" ? "fr-FR" : "en-US");
      if (voice) u.voice = voice;
      if (i === chunks.length - 1) u.onend = () => speakingBtn === btn && stopSpeaking();
      speechSynthesis.speak(u);
    });
  }

  function addSpeakButtons() {
    if (!("speechSynthesis" in window)) return;
    for (const group of document.querySelectorAll('[aria-label="Assistant message with actions"]')) {
      const copy = group.querySelector('button[aria-label="Copy"]');
      if (!copy || copy.parentElement.querySelector(".setup-llm-speak")) continue;
      const btn = copy.cloneNode(true);
      btn.classList.add("setup-llm-speak");
      btn.removeAttribute("data-slot");
      btn.removeAttribute("data-state");
      setSpeakState(btn, false);
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        speak(group, btn);
      });
      copy.insertAdjacentElement("afterend", btn);
    }
  }

  // Chrome charge la liste des voix apres coup.
  if ("speechSynthesis" in window) speechSynthesis.getVoices();

  // --- Bascule vers la diffusion -----------------------------------------------------------------
  // En mode LLM, tools/mode-server.py occupe le port de la diffusion : POST /mode y lance mode.sh.
  // Page en HTTPS (port 443 ou 8443, Caddy) : meme adresse, chemin /setup-llm-mode, sinon contenu mixte bloque.

  const DIFFUSION_PORT = "7860";
  const IMAGE_ICON =
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" ' +
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" class="h-4 w-4">' +
    '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/>' +
    '<path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21"/></svg>';

  async function switchToDiffusion(box) {
    const msg = box.querySelector(".setup-llm-mode-msg");
    const diffusionUrl = `http://${location.hostname}:${DIFFUSION_PORT}/`;
    const modeUrl = location.protocol === "https:" ? "./setup-llm-mode" : diffusionUrl + "mode";
    const headers = { "Content-Type": "application/json" };
    if (apiKey()) headers.Authorization = "Bearer " + apiKey();
    try {
      const r = await origFetch(modeUrl, { method: "POST", headers, body: JSON.stringify({ mode: "diffusion" }) });
      if (r.status === 401) throw new Error("clé API absente ou invalide : saisissez-la dans Settings");
      if (!r.ok && r.status !== 409) throw new Error("HTTP " + r.status);
    } catch (e) {
      msg.textContent = "Bascule impossible : " + e.message + ". Sur le Mac : mode.sh diffusion.";
      return false;
    }
    // Attente de la page de diffusion. En HTTPS, la meme route mene a Gradio une fois la bascule
    // faite (reponse sans l'en-tete X-Setup-Llm-Mode) ; en HTTP, requete sans CORS (reponse opaque) :
    // la page d'attente libere le port des le debut de la bascule, toute reponse vient donc de Gradio.
    const t0 = Date.now();
    await new Promise((r) => setTimeout(r, 3000));
    while (Date.now() - t0 < 600000) {
      msg.textContent = `Chargement de la diffusion… (${Math.round((Date.now() - t0) / 1000)} s)`;
      try {
        if (location.protocol === "https:") {
          const r = await origFetch(modeUrl, { cache: "no-store" });
          if (!r.headers.get("X-Setup-Llm-Mode")) break;
        } else {
          await origFetch(diffusionUrl, { mode: "no-cors", cache: "no-store" });
          break;
        }
      } catch {}
      await new Promise((r) => setTimeout(r, 2000));
    }
    location.href = diffusionUrl;
    return true;
  }

  // Mode diffusion : ./mode est servi par tools/mode-server.py (en-tete X-Setup-Llm-Mode). En mode LLM,
  // llama-server repond 404 sans cet en-tete.
  async function checkMode() {
    let r;
    try {
      r = await origFetch("./mode", { cache: "no-store" });
    } catch {
      return;
    }
    if (r.headers.get("X-Setup-Llm-Mode") !== "diffusion" || document.getElementById("setup-llm-mode-screen")) return;
    const screen = document.createElement("div");
    screen.id = "setup-llm-mode-screen";
    screen.style.cssText =
      "position:fixed;inset:0;z-index:2147482400;display:flex;align-items:center;justify-content:center;padding:16px;" +
      "background:rgba(10,10,12,.92);color:#ececee;font:16px/1.5 -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";
    const url = `http://${location.hostname}:${DIFFUSION_PORT}/`;
    screen.innerHTML =
      '<div style="max-width:30rem;background:#18181a;border:1px solid #2a2a2e;border-radius:12px;padding:1.5rem">' +
      '<h2 style="margin:0 0 .75rem;font-size:1.25rem">Serveur en mode diffusion</h2>' +
      "<p>Le modèle de langage est déchargé : le Mac génère des images et des vidéos. Le chat revient " +
      "quand quelqu'un repasse en mode LLM.</p>" +
      `<p>Page de génération : <a href="${url}" style="color:#7aa7ff">${url}</a></p>` +
      '<p><button type="button" style="padding:.5rem .9rem;border-radius:8px;border:1px solid #2563eb;' +
      'background:#2563eb;color:#fff;cursor:pointer">Repasser en mode LLM</button></p>' +
      '<p class="msg" style="color:#9a9aa0;font-size:.9rem;min-height:1.4rem"></p></div>';
    const btn = screen.querySelector("button");
    const msg = screen.querySelector(".msg");
    btn.addEventListener("click", async () => {
      if (!btn.dataset.armed) {
        btn.dataset.armed = "1";
        btn.textContent = "Confirmer : décharger la diffusion";
        return;
      }
      btn.disabled = true;
      const headers = { "Content-Type": "application/json" };
      if (apiKey()) headers.Authorization = "Bearer " + apiKey();
      try {
        const r2 = await origFetch("./mode", { method: "POST", headers, body: JSON.stringify({ mode: "llm" }) });
        if (r2.status === 401) throw new Error("clé API absente ou invalide : saisissez-la dans Settings");
        if (!r2.ok && r2.status !== 409) throw new Error("HTTP " + r2.status);
      } catch (e) {
        msg.textContent = "Bascule impossible : " + e.message + ". Sur le Mac : mode.sh llm.";
        btn.disabled = false;
        return;
      }
      const t0 = Date.now();
      while (Date.now() - t0 < 600000) {
        await new Promise((res) => setTimeout(res, 2000));
        msg.textContent = `Chargement du LLM… (${Math.round((Date.now() - t0) / 1000)} s)`;
        try {
          if ((await (await origFetch("./health", { cache: "no-store" })).json()).status === "ok") break;
        } catch {}
      }
      location.reload();
    });
    document.body.appendChild(screen);
  }

  function openDiffusion(anchor) {
    showNotice(
      anchor,
      "<b>Images et vidéo</b><br>Le Mac ne garde qu'un modèle en mémoire : passer en mode diffusion " +
        "<b>décharge le LLM</b>. Le chat et les clients de code (OpenCode, Qwen Code…) sont coupés pour tous " +
        "les utilisateurs jusqu'au retour en mode LLM, depuis la page de diffusion." +
        '<div style="margin-top:.6rem"><button type="button" class="setup-llm-mode-go">Passer en mode diffusion</button></div>' +
        '<div class="setup-llm-mode-msg" style="margin-top:.4rem;opacity:.8"></div>'
    );
    const box = document.getElementById("setup-llm-notice");
    const go = box.querySelector(".setup-llm-mode-go");
    go.style.cssText =
      "padding:.3rem .8rem;border-radius:.4rem;border:1px solid #ef4444;background:transparent;color:#ef4444;cursor:pointer";
    go.addEventListener("click", async () => {
      // Second clic pour confirmer, comme la suppression des fichiers.
      if (!go.dataset.armed) {
        go.dataset.armed = "1";
        go.textContent = "Confirmer : décharger le LLM";
        return;
      }
      go.disabled = true;
      go.textContent = "Bascule en cours…";
      if (!(await switchToDiffusion(box))) {
        go.disabled = false;
        delete go.dataset.armed;
        go.textContent = "Passer en mode diffusion";
      }
    });
  }

  // --- Modeles du serveur ------------------------------------------------------------------------
  // La fenetre "Models" de l'interface ne montre que le modele charge : on y ajoute les profils de
  // models.conf (GET /profiles de tools/mode-server.py, port 7860 ou /setup-llm-profiles en HTTPS)
  // avec un bouton "Charger" (POST /profiles, qui lance switch.sh).

  const PROFILES_URL =
    location.protocol === "https:" ? "./setup-llm-profiles" : `http://${location.hostname}:${DIFFUSION_PORT}/profiles`;
  const ENGINES = { llama: "llama.cpp", router: "llama.cpp, Qwen4 et Inkling ensemble, choix par le sélecteur de modèle", dspark: "MLX + DFlash, plus rapide pour une personne seule" };

  async function fetchProfiles() {
    const r = await origFetch(PROFILES_URL, { cache: "no-store" });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }

  function renderProfiles(sec, st) {
    const list = sec.querySelector(".setup-llm-plist");
    list.textContent = "";
    // Profil charge en tete, puis les plus recents de models.conf : le menu du selecteur de modele est
    // court et n'en montre que le debut sans defilement.
    const ordered = [...st.profiles].reverse().sort((a, b) => (b.name === st.active) - (a.name === st.active));
    for (const p of ordered) {
      const row = document.createElement("div");
      const pad = sec.classList.contains("setup-llm-compact") ? ".35rem .7rem" : ".6rem .9rem";
      row.style.cssText =
        "display:flex;gap:.75rem;align-items:center;justify-content:space-between;padding:" + pad + ";" +
        "border-top:1px solid rgba(127,127,127,.2)";
      const info = document.createElement("div");
      const name = document.createElement("div");
      name.style.fontWeight = "500";
      name.textContent = p.alias;
      const detail = document.createElement("div");
      detail.style.cssText = "opacity:.65;font-size:.85rem";
      detail.textContent = `profil ${p.name} · ${ENGINES[p.engine] || p.engine}`;
      info.append(name, detail);
      const side = document.createElement("div");
      side.style.cssText = "flex-shrink:0;font-size:.85rem";
      if (st.active === p.name) {
        side.style.opacity = ".65";
        side.textContent = st.ready ? "chargé" : st.switching ? "chargement…" : "ne répond pas";
      } else if (!p.available) {
        side.style.opacity = ".65";
        side.textContent = "fichiers absents";
      } else {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = "Charger";
        b.disabled = !!st.switching;
        b.style.cssText =
          "padding:.3rem .8rem;border-radius:.4rem;border:1px solid rgba(127,127,127,.4);background:transparent;" +
          "color:inherit;cursor:pointer";
        b.addEventListener("click", () => loadProfile(sec, p, b));
        side.append(b);
      }
      row.append(info, side);
      list.append(row);
    }
  }

  async function refreshProfiles(sec) {
    const msg = sec.querySelector(".setup-llm-pmsg");
    try {
      renderProfiles(sec, await fetchProfiles());
    } catch (e) {
      msg.textContent = "Liste des modèles indisponible (" + e.message + "). Sur le Mac : switch.sh <profil>.";
    }
  }

  async function loadProfile(sec, p, b) {
    const msg = sec.querySelector(".setup-llm-pmsg");
    // Second clic pour confirmer : le changement coupe le LLM pour tous les utilisateurs.
    if (!b.dataset.armed) {
      b.dataset.armed = "1";
      b.textContent = "Confirmer : recharger le LLM";
      b.style.borderColor = b.style.color = "#ef4444";
      return;
    }
    b.disabled = true;
    const headers = { "Content-Type": "application/json" };
    if (apiKey()) headers.Authorization = "Bearer " + apiKey();
    try {
      const r = await origFetch(PROFILES_URL, { method: "POST", headers, body: JSON.stringify({ profile: p.name }) });
      if (r.status === 401) throw new Error("clé API absente ou invalide : saisissez-la dans Settings");
      if (!r.ok && r.status !== 409) throw new Error((await r.json().catch(() => ({}))).error || "HTTP " + r.status);
    } catch (e) {
      msg.textContent = "Changement impossible : " + e.message + ". Sur le Mac : switch.sh " + p.name + ".";
      b.disabled = false;
      return;
    }
    const t0 = Date.now();
    let st = null;
    while (Date.now() - t0 < 600000) {
      await new Promise((res) => setTimeout(res, 2000));
      msg.textContent = `Chargement de ${p.alias}… (${Math.round((Date.now() - t0) / 1000)} s)`;
      try {
        st = await fetchProfiles();
        renderProfiles(sec, st);
        if (!st.switching) break;
      } catch {}
    }
    if (!st?.ready) {
      msg.textContent = "Le modèle ne répond pas : voir logs/llm-server.log sur le Mac.";
      return;
    }
    location.reload();
  }

  function makeProfilesSection() {
    const sec = document.createElement("section");
    sec.id = "setup-llm-profiles";
    sec.style.cssText = "margin-top:1rem;border:1px solid rgba(127,127,127,.25);border-radius:.6rem;font-size:.95rem";
    sec.innerHTML =
      '<div style="padding:.7rem .9rem"><div style="font-weight:600">Modèles du serveur</div>' +
      '<div style="opacity:.65;font-size:.85rem">Un seul profil tient en mémoire : en charger un autre coupe le ' +
      "chat et les clients de code pour tous les utilisateurs pendant le chargement (30 s à 2 min).</div></div>" +
      '<div class="setup-llm-plist"></div>' +
      '<div class="setup-llm-pmsg" style="padding:0 .9rem;opacity:.8;font-size:.85rem;min-height:.5rem"></div>';
    refreshProfiles(sec);
    return sec;
  }

  // Fenetre "Models" (llama.cpp Homebrew 0.7.0) ou menu du selecteur de modele du formulaire
  // (llama.cpp-new : plus de fenetre Models, champ "Search models...").
  function addProfilesSection() {
    const search =
      document.querySelector('[role="dialog"] input[placeholder="Search your models"]') ||
      document.querySelector('[role="menu"] input[placeholder="Search models..."]');
    const box = search?.closest('[role="dialog"], [role="menu"]');
    if (!box || box.querySelector("#setup-llm-profiles")) return;
    const sec = makeProfilesSection();
    if (box.getAttribute("role") === "menu") {
      sec.style.margin = ".5rem";
      sec.style.fontSize = ".85rem";
      sec.classList.add("setup-llm-compact");
      // Hauteur du menu limitee a l'espace sous le bouton, en overflow hidden : sans defilement, les
      // derniers profils (qwen4, inkling, duo) etaient coupes.
      box.style.overflowY = "auto";
      // Le menu est une colonne flex de hauteur fixe : son premier bloc (recherche et liste "Loaded
      // models", flex 1 1 0%) etait ecrase a 0 px par la section, plus moyen de choisir le modele. Les
      // blocs d'origine gardent leur taille, la section vient en dessous, atteinte en faisant defiler.
      for (const child of box.children) child.style.flex = "0 0 auto";
      // Le menu se ferme ou deplace le focus sur les touches et clics qu'il recoit : la section les garde.
      for (const ev of ["pointerdown", "keydown"]) sec.addEventListener(ev, (e) => e.stopPropagation());
    }
    box.appendChild(sec);
  }

  // Profil a un seul modele (llama.cpp-new hors mode routeur) : le nom du modele dans le formulaire est
  // un simple bouton a infobulle, sans menu. Un clic dessus ouvre la page "Modeles du serveur". En mode
  // routeur, le bouton ouvre le menu de l'interface (aria-haspopup / aria-expanded) : on n'y touche pas.
  function addModelChipLink() {
    for (const b of document.querySelectorAll('form button[data-slot="tooltip-trigger"]')) {
      if (b.dataset.setupLlmModels || b.hasAttribute("aria-haspopup") || b.hasAttribute("aria-expanded")) continue;
      if (!b.querySelector("span.truncate.font-medium")) continue;
      b.dataset.setupLlmModels = "1";
      b.style.cursor = "pointer";
      b.tabIndex = 0;
      b.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        openDocs(PROFILES_PAGE);
      });
    }
  }

  // Page restauree par le bouton Retour (cache du navigateur) : etat perime, on la recharge.
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) location.reload();
  });

  // --- Entree de menu ----------------------------------------------------------------------------

  // Menu deplie : bouton avec le texte "Settings". Menu replie : icone seule, aria-label="Settings".
  // llama.cpp-new : raccourci clavier dans un <kbd> du bouton ("Settings ⌘ ,"), ignore ici.
  function findSettings() {
    for (const el of document.querySelectorAll("a, button")) {
      if (el.id.startsWith("setup-llm-") || !el.querySelector("svg")) continue;
      const copy = el.cloneNode(true);
      for (const k of copy.querySelectorAll("kbd")) k.remove();
      const text = copy.textContent.trim();
      if (text === "Settings" || (text === "" && el.getAttribute("aria-label") === "Settings")) return el;
    }
    return null;
  }

  function relabel(node, label) {
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      if (walker.currentNode.nodeValue.trim() === "Settings") {
        walker.currentNode.nodeValue = walker.currentNode.nodeValue.replace("Settings", label);
      }
    }
    for (const el of [node, ...node.querySelectorAll("[title], [aria-label]")]) {
      if (el.getAttribute("title") === "Settings") el.setAttribute("title", label);
      if (el.getAttribute("aria-label") === "Settings") el.setAttribute("aria-label", label);
    }
  }

  // Entrees ajoutees sous Settings, dans cet ordre.
  const ENTRIES = [
    { id: "setup-llm-docs-link", label: "Documentation", icon: ICON, open: () => openDocs() },
    { id: "setup-llm-files-link", label: "Fichiers", icon: FILES_ICON, open: () => openDocs(FILES_PAGE) },
    { id: "setup-llm-models-link", label: "Modèles du serveur", icon: MODELS_ICON, open: () => openDocs(PROFILES_PAGE) },
    { id: "setup-llm-diffusion-link", label: "Images et vidéo", icon: IMAGE_ICON, open: (link) => openDiffusion(link) },
  ];

  // Ecran "Access denied / Enter API Key" (pas encore de mot de passe) : pas de menu, donc un bouton
  // flottant, pour que la doc reste accessible avant la premiere connexion.
  function syncFloatingButton(hasMenu) {
    const ID = "setup-llm-docs-float";
    let btn = document.getElementById(ID);
    const show = !hasMenu && /Enter API Key|Server Connection Error/.test(document.body?.innerText || "");
    if (show && !btn) {
      btn = document.createElement("button");
      btn.id = ID;
      btn.type = "button";
      btn.innerHTML = ICON + "<span>Documentation</span>";
      btn.style.cssText =
        "position:fixed;right:1rem;bottom:1rem;z-index:2147482000;display:flex;gap:.5rem;align-items:center;" +
        "padding:.55rem .9rem;border-radius:.6rem;border:1px solid rgba(127,127,127,.35);cursor:pointer;" +
        "background:inherit;color:inherit;font:inherit;font-size:.9rem";
      btn.addEventListener("click", () => openDocs());
      document.body.appendChild(btn);
    } else if (!show && btn) {
      btn.remove();
    }
  }

  function addLink() {
    const settings = findSettings();
    syncFloatingButton(!!settings);
    // Le bouton est parfois seul dans une enveloppe (infobulle) : c'est elle qui porte l'espacement du
    // menu, on la clone avec lui.
    let anchor = settings;
    const parent = settings?.parentElement;
    if (parent && [...parent.children].filter((c) => !c.id.startsWith("setup-llm-")).length === 1) {
      anchor = parent;
    }
    let prev = anchor;
    for (const entry of ENTRIES) {
      const existing = document.getElementById(entry.id + "-wrap") || document.getElementById(entry.id);
      // Menu replie ou deplie : l'interface remplace le bouton Settings, les clones doivent suivre.
      if (existing && prev && existing.previousElementSibling === prev) {
        prev = existing;
        continue;
      }
      existing?.remove();
      if (!settings) continue;
      const clone = anchor.cloneNode(true);
      const link = anchor === settings ? clone : clone.querySelector("a, button");
      if (clone !== link) clone.id = entry.id + "-wrap";
      link.id = entry.id;
      for (const attr of ["data-active", "aria-current", "href"]) link.removeAttribute(attr);
      for (const k of clone.querySelectorAll("kbd")) k.remove();
      const svg = link.querySelector("svg");
      if (svg) {
        const cls = svg.getAttribute("class");
        svg.outerHTML = entry.icon;
        if (cls) link.querySelector("svg").setAttribute("class", cls);
      }
      relabel(link, entry.label);
      link.addEventListener("click", (e) => {
        e.preventDefault();
        e.stopPropagation();
        entry.open(link);
      });
      prev.insertAdjacentElement("afterend", clone);
      prev = clone;
    }
  }

  if (!DATA) return;
  new MutationObserver(() => {
    addLink();
    addDownloadButtons();
    addMicButton();
    addSpeakButtons();
    addProfilesSection();
    addModelChipLink();
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
  addLink();
  addDownloadButtons();
  addMicButton();
  addSpeakButtons();
  checkMode();

  const wanted = new URLSearchParams(location.search).get("docs");
  if (wanted !== null) {
    const start = () => openDocs(wanted);
    if (document.body) start();
    else document.addEventListener("DOMContentLoaded", start);
  }
})();
