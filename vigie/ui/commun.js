// Fonctions partagées par la fenêtre principale et le widget.
const $ = (s, r = document) => r.querySelector(s);
const nf = (d) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: d });
const nombre = (v, d = 0) => nf(d).format(v);
const pluriel = (n, un, plusieurs) => (n > 1 ? `${nombre(n)} ${plusieurs}` : un);
const pct = (v) => `${nombre(v)}\u202f%`;

// Le stockage se compte en milliers (comme le Finder), la mémoire en 1024.
function octets(v, base = 1000) {
  const unites = ["octets", "Ko", "Mo", "Go", "To"];
  let i = 0;
  while (v >= base && i < unites.length - 1) { v /= base; i++; }
  return `${nombre(v, i >= 3 && v < 100 ? 1 : 0)} ${unites[i]}`;
}
const memoire = (v) => octets(v, 1024);
const debit = (v) => (v < 1000 ? "0 Ko/s" : `${octets(v)}/s`);

function duree(s) {
  const j = Math.floor(s / 86400), h = Math.floor(s / 3600) % 24, m = Math.floor(s / 60) % 60;
  if (j) return `${j} j ${h} h`;
  return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`;
}

const formatHeure = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit" });
const heure = (s) => formatHeure.format(new Date(s * 1000));

function el(nom, attrs = {}, ...enfants) {
  const n = document.createElement(nom);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v === true) n.setAttribute(k, "");
    else if (v !== false && v != null) n.setAttribute(k, v);
  }
  n.append(...enfants);  // toujours du texte : un nom de fichier ne peut pas injecter de HTML
  return n;
}

const SIGNES = { bon: "M5.5 9.3l2.4 2.4 4.6-5", attention: "M9 6.2v4M9 12.9v.1", critique: "M6.3 6.3l5.4 5.4M11.7 6.3l-5.4 5.4" };
const FORMES = { bon: "M9 1a8 8 0 1 0 0 16A8 8 0 0 0 9 1z", attention: "M9 1.2L17.4 16.4H.6z", critique: "M5.7 1h6.6L17 5.7v6.6L12.3 17H5.7L1 12.3V5.7z" };
function voyant(svg, niveau) {
  if (svg.dataset.niveau === niveau) return;
  svg.dataset.niveau = niveau;
  svg.innerHTML = `<path d="${FORMES[niveau]}"/><path class="signe" d="${SIGNES[niveau]}"/>`;
}

const LIBELLES_PRESSION = { normale: "Pression normale", elevee: "Pression élevée", critique: "Pression critique" };

function etatBatterie(b) {
  if (b.secteur) return b.pourcentage >= 100 ? "Chargée" : "Sur secteur";
  return b.minutes ? `Encore ${duree(b.minutes * 60)}` : "Sur batterie";
}

// La cloche : « préviens-moi quand cette application aura fini ».
function cloche(action) {
  const b = el("button", { class: "cloche", onclick: action });
  b.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2a3.8 3.8 0 0 0-3.800 3.800c0 3.300-1.400 4.300-1.400 5.300h10.400c0-1-1.400-2-1.400-5.300A3.800 3.800 0 0 0 8 2.200z"/><path d="M6.500 13.400a1.600 1.600 0 0 0 3 0"/></svg>';
  return b;
}
const estSuivie = (suivi, nom) => !!suivi?.apps.some((a) => a.nom === nom);
function regleCloche(b, suivi, nom) {
  const oui = estSuivie(suivi, nom), titre = oui ? `Ne plus surveiller ${nom}` : `Me prévenir quand ${nom} aura fini`;
  b.hidden = !suivi || suivi.exclues.includes(nom);
  b.setAttribute("aria-pressed", oui);
  if (b.title !== titre) { b.title = titre; b.setAttribute("aria-label", titre); }
}

// Appelle `dessiner` chaque seconde, seulement quand la fenêtre est visible.
function suivre(dessiner) {
  const api = () => window.pywebview.api;
  let occupe = false;
  async function tic() {
    if (document.hidden || occupe) return;
    occupe = true;
    try {
      const m = await api().mesures();
      if (m) dessiner(m);
    } finally { occupe = false; }
  }
  const lancer = () => { tic(); setInterval(tic, 1000); };
  document.addEventListener("visibilitychange", tic);
  // Pas avant que tous les scripts de la page soient lus.
  const pret = () => (window.pywebview?.api?.mesures ? lancer() : window.addEventListener("pywebviewready", lancer, { once: true }));
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", pret, { once: true }); else pret();
}
