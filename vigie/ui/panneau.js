// Le panneau de la barre des menus. Cinq reliefs : celui qu'on choisit vient devant, en grand,
// avec sa courbe, ses chiffres et ce qui le remplit.
const CLES = ["cpu", "ram", "disque", "batterie", "net"];
const [CPU, RAM, DISQUE, BATTERIE, NET] = CLES.keys();
const NOMS = { cpu: "Processeur", ram: "Mémoire", disque: "Stockage", batterie: "Batterie", net: "Réseau" };
const api = () => window.pywebview.api;
const scene = $("#scene"), boutons = CLES.map((c) => $("#" + c)), sombre = matchMedia("(prefers-color-scheme: dark)");
const relief = new Relief($("#relief"), { socles: CLES, cote: 18, marge: 14, repos: 40, calme: 24, halo: .7, elevation: .72 });
const habillage = () => { relief.theme = sombre.matches ? "sombre" : "clair"; relief.reveiller(400); tracer(); };
let choix = "cpu", epingle = false, derniere = null, complement = {}, survole = null;

// --- Places ---
const GRAND = { x: 0, y: 0, l: 190, h: 156 }, PETIT = { x: 196, y: 0, l: 58, h: 78 };
const presents = () => CLES.filter((c) => c !== "batterie" || !derniere || derniere.batterie);
const AXES = ["cx", "cy", "cote", "dy"], ressorts = CLES.map(() => Object.fromEntries(AXES.map((a) => [a, { p: 0, v: 0 }])));
const chiffres = CLES.map(() => ({ p: 0, v: 0, cible: null }));
let place = [], pose = false;
function placer() {
  const petits = presents().filter((c) => c !== choix);
  place = CLES.map((c, i) => {
    const n = petits.indexOf(c), p = c === choix ? GRAND : n < 0 ? null : { ...PETIT, x: PETIT.x + (n % 2) * PETIT.l, y: Math.floor(n / 2) * PETIT.h };
    const b = boutons[i];
    b.classList.toggle("grand", p === GRAND);
    if (!p) return { cx: 290, cy: 120, cote: 0, dy: 0 };
    Object.assign(b.style, { left: `${p.x}px`, top: `${p.y}px`, width: `${p.l}px`, height: `${p.h}px` });
    return p === GRAND ? { cx: 105, cy: 101, cote: 108, dy: 0 } : { cx: p.x + p.l / 2, cy: p.y + 23, cote: 34, dy: 0 };
  });
}
relief.avant = (dt) => {
  CLES.forEach((c, i) => {
    const s = relief.socles[i], r = ressorts[i];
    for (const a of AXES) {
      const but = a === "dy" ? (survole === i && c !== choix ? .12 : 0) : place[i][a];
      if (!pose) r[a].p = but;
      ressort(r[a], but, dt, 150, 18);
      s[a] = r[a].p;
    }
    s.cote = Math.max(0, s.cote);
  });
  pose = true;
  chiffres.forEach((n, i) => {
    if (n.cible === null) return;
    ressort(n, n.cible, dt, 60, 15.5);
    const v = Math.abs(n.p - n.cible) < (i === NET ? 500 : .3) ? n.cible : Math.max(0, n.p);
    ecrire($("strong", boutons[i]), i === NET ? debit(v) : pct(Math.min(100, v)));
  });
  if (trace?.court) peindre();
};
// L'unité est plus petite que le nombre ; le texte, lui, reste « 34 % ».
function ecrire(n, t) {
  if (n.dataset.t === t) return;
  n.dataset.t = t;
  const [, valeur, unite] = t.match(/^([\d\s.,]*\d)?(.*)$/);
  n.replaceChildren(valeur ?? "", el("i", {}, unite));
}
relief.apres = () => {
  const g = relief.groupes.find((x) => x.vedette && x.visible && x.socle === CLES.indexOf(choix)), n = $("#nom");
  n.style.opacity = g ? 1 : 0;
  if (!g) return;
  if (n.textContent !== g.infos.nom) n.textContent = g.infos.nom;
  n.style.transform = `translate(${borner(g.x, n.offsetWidth / 2, scene.clientWidth - n.offsetWidth / 2).toFixed(1)}px, ${Math.max(26, g.y - 8).toFixed(1)}px) translate(-50%, -100%)`;
};
// Un groupe de pions et sa ligne dans la liste s'éclairent ensemble.
function viserApp(nom) {
  for (const g of relief.groupes) g.vedette = g.infos.id === nom && g.socle === CLES.indexOf(choix);
  for (const l of lignes.values()) l.classList.toggle("vise", !!nom && l.dataset.app === nom);
  relief.reveiller();
}

// Chaque application occupe autant de pions qu'elle prend de place.
function remplir(m) {
  const n = m.niveaux, h = m.historique, total = m.cpu.coeurs.length, app = (a, part) => ({ id: a.nom, nom: fiches.get(a.nom)?.nom ?? a.nom, part });
  const poser = (i, valeur, niveau, agitation = 0, chaud = false) => {
    chiffres[i].cible = valeur;
    boutons[i].style.setProperty("--niveau", `${niveau}%`);
    boutons[i].dataset.alerte = m.alertes[CLES[i]] ?? "";
    Object.assign(relief.socles[i], { niveau, agitation, chaleur: chaud ? .9 : .34 });
  };
  for (const [i, valeurs, passees] of [[CPU, m.cpu.coeurs, h.cpu.slice(0, -1)], [NET, [niveauDebit(m.reseau.recu), niveauDebit(m.reseau.envoye)], h.recu.slice(0, -1).map((v, k) => [niveauDebit(v), niveauDebit(h.envoye[k])])]]) {
    relief.socles[i].mode = "terrain";
    relief.pousserRangee(i, valeurs, passees);
  }
  poser(CPU, n.cpu, n.cpu);
  poser(RAM, n.ram, n.ram, { elevee: .8, critique: 1.6 }[m.ram.pression]);
  poser(DISQUE, n.disque, n.disque, Math.min(1.2, (m.disque.lecture + m.disque.ecriture) / 1.5e8), n.disque >= 90);
  if (m.batterie) poser(BATTERIE, n.batterie, n.batterie, m.batterie.secteur && n.batterie < 100 ? 1.2 : 0, n.batterie <= 20 && !m.batterie.secteur);
  poser(NET, m.reseau.recu + m.reseau.envoye, n.net);
  relief.definirGroupes(CPU, m.applications.cpu.map((a) => app(a, a.cpu / 100 / total)));
  relief.definirGroupes(RAM, m.applications.memoire.map((a) => app(a, a.memoire / m.ram.total)));
  const conso = (m.batterie?.partage?.apps ?? []).filter((a) => a.watts >= .1), somme = Math.max(1, conso.reduce((t, a) => t + a.watts, 0), m.batterie?.partage?.total ?? 0);
  relief.definirGroupes(BATTERIE, conso.map((a) => app(a, a.watts / somme * n.batterie / 100)));
}
// La même échelle que le repère de la barre des menus : chaque palier est un débit dix fois plus grand.
const niveauDebit = (v) => (v < 1000 ? 0 : Math.min(100, 20 * Math.log10(v / 1000)));

// --- Courbe : les deux dernières minutes, ou l'historique d'une heure ou d'un jour ---
const COURBES = { cpu: ["cpu"], ram: ["ram"], batterie: ["batterie"], disque: ["lecture", "ecriture"], net: ["recu", "envoye"] };
const SIGNES_DEBIT = { recu: "↓", envoye: "↑", lecture: "Lu", ecriture: "Écrit" };
const LARGE = 312, HAUT = 58, courbe = $("#courbe");
let tour = 0, minutes = 2, trace = null, passe = null, passeA = 0, dessineA = 0;
const enDebit = () => COURBES[choix].length === 2;
const duree1 = () => (choix === "batterie" && minutes === 2 ? 60 : minutes);  // la batterie bouge trop lentement

function plafond(max) {
  if (!enDebit()) return max > 50 ? 100 : max > 25 ? 50 : 25;
  const p = 10 ** Math.floor(Math.log10(Math.max(max, 1e4)));
  return [1, 2, 5, 10].map((k) => k * p).find((v) => v >= max);
}
function tracer() {
  if (!derniere) return;
  const champs = COURBES[choix], court = duree1() === 2;
  let series, pas = 1;
  if (court) {
    // Une courbe qui vient de commencer se remplit par la droite.
    series = champs.map((c) => { const v = derniere.historique[c]; return [...Array(Math.max(0, 120 - v.length)).fill(null), ...v]; });
  } else {
    if (!passe || passe.pour !== `${choix} ${duree1()}`) { series = null; } else { series = champs.map((c) => passe.valeurs[c]); pas = passe.pas; }
  }
  const connus = series ? series.flat().filter((v) => v != null) : [], assez = connus.length > champs.length;
  trace = null;
  $("#echelle").textContent = "";
  if (assez) {
    const max = plafond(Math.max(...connus));
    trace = { series, max, pas, champs, court };
    $("#echelle").textContent = enDebit() ? debit(max) : pct(max);
    dessineA = performance.now();
  }
  peindre();
  resumer(series && !assez);
}
// Une colonne de points par tranche de temps. Deux séries se répondent de part et d'autre du milieu.
function peindre() {
  const { c, L, H } = preparer(courbe);
  if (!trace) return;
  const theme = relief.theme, encre = style.getPropertyValue("--encre"), n = trace.series[0].length, nb = Math.floor(L / PAS);
  // Entre deux mesures, la courbe des deux minutes glisse au lieu de sauter. Ses colonnes valent deux
  // secondes : leur rang suit la mesure, sans quoi elles trembleraient.
  const retard = trace.court && !immobile.matches ? 1 - Math.min(1, (performance.now() - dessineA) / 1000) : 0;
  const colonnes = (serie) => {
    if (trace.court) return serie.map((v, i) => [L - 3 - (n - 1 - i - retard) * L / 120, v === null ? null : v / trace.max]).filter((_, i) => (tour + n - i) % 2 === 0);
    return Array.from({ length: nb }, (_, k) => {
      const vus = serie.slice(Math.floor(k * n / nb), Math.max(Math.floor(k * n / nb) + 1, Math.floor((k + 1) * n / nb))).filter((v) => v != null);
      return [(k + .5) * L / nb, vus.length ? Math.max(...vus) / trace.max : null];
    });
  };
  if (trace.series.length === 1) colonnesDePoints(c, colonnes(trace.series[0]), H, H, { couleur: choix === "batterie" ? () => style.getPropertyValue("--c0") : (v) => teinteDe(.18 + .82 * v, theme) });
  else trace.series.forEach((s, i) => colonnesDePoints(c, colonnes(s), H / 2, H / 2, { couleur: () => style.getPropertyValue(`--c${i}`), sens: i ? -1 : 1 }));
  if (visee !== null) repere(c, borner(visee, 1, L - 1), 0, H, encre);
}
const style = getComputedStyle(document.documentElement);
function resumer(vide) {
  let t = "";
  if (visee !== null && trace) {
    const n = trace.series[0].length, i = Math.min(n - 1, Math.max(0, Math.round(visee / LARGE * (n - 1)))), depuis = (n - 1 - i) * trace.pas;
    const quand = trace.pas === 1 ? (depuis ? `Il y a ${depuis >= 60 ? `1 min ${String(depuis % 60).padStart(2, "0")}` : `${depuis} s`}` : "Maintenant")
      : heure(passe.debut + i * passe.pas);
    const v = trace.series.map((s) => s[i]);
    t = `${quand} : ` + (v[0] == null ? "pas de mesure" : enDebit() ? v.map((x, k) => `${SIGNES_DEBIT[trace.champs[k]]} ${debit(x)}`).join("  ") : pct(v[0]));
  } else {
    if (vide) t = "La courbe se remplit au fil des minutes.";
    else if (trace) {
      const s = trace.series[0].filter((x) => x != null), max = Math.max(...s);
      t = enDebit() ? `Pic ${debit(Math.max(...trace.series.flat()))}` : choix === "batterie" ? `Entre ${nombre(Math.min(...s))} et ${pct(max)}` : `Moyenne ${pct(s.reduce((a, b) => a + b, 0) / s.length)}, pic ${pct(max)}`;
      courbe.setAttribute("aria-label", `${NOMS[choix]}, ${{ 2: "2 minutes", 60: "1 heure", 1440: "24 heures" }[duree1()]}. ${t}`);
    }
  }
  $("#direct").classList.toggle("vise", visee !== null && !!trace);
  courbe.classList.toggle("ouvrable", !!applicationsVisees());
  $("#lecture").textContent = t;
}
let visee = null;
// Le point visé d'une courbe d'une heure ou d'un jour, et les applications de ce moment-là.
function applicationsVisees() {
  if (visee === null || !trace || trace.pas === 1 || !passe?.applications) return null;
  const n = passe.applications.length, i = Math.min(n - 1, Math.max(0, Math.round(visee / LARGE * (n - 1))));
  return { instant: passe.debut + i * passe.pas, applications: passe.applications[i] };
}
const survoler = (x) => { visee = x; peindre(); resumer(!trace); if (derniere && ["cpu", "ram", "batterie"].includes(choix)) lister(); };
courbe.addEventListener("pointermove", (e) => survoler(e.clientX - courbe.getBoundingClientRect().left));
courbe.addEventListener("pointerleave", () => survoler(null));
courbe.addEventListener("click", () => { const v = applicationsVisees(); if (!v) return; if (choix === "batterie") api().ouvrir_energie(v.instant); else api().ouvrir_moment(v.instant, passe.pas); });

async function lirePasse(force) {
  const m = duree1(), pour = `${choix} ${m}`;
  if (m === 2 || (!force && passe?.pour === pour && performance.now() - passeA < 20000)) return;
  passeA = performance.now();
  const r = await api().historique(COURBES[choix], m);
  if (pour === `${choix} ${duree1()}`) { passe = { ...r, pour }; tracer(); }
}
function etendre(m) {
  minutes = m;
  cocherEtendue();
  tracer();
  lirePasse(true);
}
const cocherEtendue = () => document.querySelectorAll("#etendues button").forEach((b) => {
  b.setAttribute("aria-pressed", +b.dataset.minutes === duree1());
  b.hidden = b.dataset.minutes === "2" && choix === "batterie";
});
document.querySelectorAll("#etendues button").forEach((b) => (b.onclick = () => etendre(+b.dataset.minutes)));

// --- Chiffres clés ---
const CHALEURS = ["Normale", "Tiède", "Élevée", "Critique"], PRESSIONS = { normale: "Normale", elevee: "Élevée", critique: "Critique" };
function cles(m) {
  const inconnu = "Inconnu", d = m.disque, b = m.batterie, c = complement[choix] ?? {};
  if (choix === "cpu") return [["Graphismes", m.gpu == null ? inconnu : pct(m.gpu)], ["Chaleur", CHALEURS[m.thermique] ?? "Inconnue"],
    ["Cœur le plus actif", pct(Math.max(...m.cpu.coeurs))], ["Allumé depuis", duree(m.allume_depuis)]];
  if (choix === "ram") return [["Utilisée", `${memoire(m.ram.utilisee).replace(/\sGo$/, "")} sur ${memoire(m.ram.total)}`], ["Pression", PRESSIONS[m.ram.pression] ?? "Inconnue"],
    ["Compressée", memoire(m.ram.compressee)], ["Échange disque", memoire(m.ram.echange)]];
  if (choix === "disque") return [["Lecture", debit(d.lecture), 0], ["Écriture", debit(d.ecriture), 1],
    ["Libre", octets(d.disponible)], ["Capacité", octets(d.total)]];
  if (choix === "net") return [["Reçu", debit(m.reseau.recu), 0], ["Envoyé", debit(m.reseau.envoye), 1],
    ["Connexion", c.liaison ?? (complement.net ? "Aucune" : "…")], ["Adresse", c.adresse ?? "…"]];
  return [["Autonomie", b.secteur ? etatBatterie(b) : b.minutes ? duree(b.minutes * 60) : "Calcul en cours"],
    [b.watts > 0 ? "Reçoit" : "Consomme", b.watts == null ? inconnu : `${nombre(Math.abs(b.watts), 1)} W`],
    ["Santé", c.sante ? pct(c.sante) : inconnu], ["Cycles", b.cycles == null ? inconnu : nombre(b.cycles)]];
}
function chiffrer() {
  const dl = $("#chiffres"), liste = cles(derniere);
  if (dl.dataset.pour !== choix) {
    dl.dataset.pour = choix;
    dl.replaceChildren(...liste.map(([, , serie]) => el("div", {}, el("dt", { "data-serie": serie }), el("dd"))));
  }
  liste.forEach(([nom, valeur], i) => {
    const [dt, dd] = dl.children[i].children;
    if (dt.textContent !== nom) dt.textContent = nom;
    if (dd.textContent !== valeur) dd.textContent = valeur;
  });
}

// --- Ce qui remplit le relief choisi ---
const lignes = new Map(), fiches = new Map(), detail = $("#detail");
async function ficheDe(nom) {
  if (fiches.has(nom)) return;
  fiches.set(nom, null);
  fiches.set(nom, await api().icone(nom));
  for (const l of lignes.values()) if (l.dataset.app === nom) habiller(l);
}
function habiller(l) {
  const f = fiches.get(l.dataset.app);
  if (!f) return;
  $("span", l).textContent = f.nom;
  l.classList.toggle("quittable", f.quittable);
  const image = el("img", { alt: "" });
  image.src = f.image;
  $("i", l)?.replaceWith(image);
}
// Quitter demande deux clics. L'application se ferme comme avec Cmd+Q : elle peut proposer d'enregistrer.
async function fermer(l) {
  const b = $(".fermer", l);
  if (!l.classList.contains("sure")) {
    l.classList.add("sure");
    b.textContent = "Quitter ?";
    l.onpointerleave = () => { l.classList.remove("sure"); b.textContent = "Quitter"; };
    return;
  }
  l.onpointerleave = null;
  l.classList.remove("sure", "quittable");
  const fait = await api().quitter_application(l.dataset.app);
  l.dataset.fin = fait ? "Fermeture…" : "Refusé";
  $("b", l).textContent = l.dataset.fin;
  setTimeout(() => { delete l.dataset.fin; fiches.delete(l.dataset.app); ficheDe(l.dataset.app); }, 6000);
}
// Un disque refusé reste en place, avec le nom de ce qui l'utilise. S'il part, sa ligne aussi.
async function ejecter(l, id) {
  l.classList.remove("quittable");
  l.dataset.fin = $("b", l).textContent = "Éjection…";
  const r = await api().ejecter(id);
  l.dataset.fin = $("b", l).textContent = r.court;
  l.title = r.message;
  setTimeout(() => { delete l.dataset.fin; l.title = ""; l.classList.add("quittable"); }, 8000);
}
async function surveiller(l) {
  const demande = !estSuivie(derniere.suivi, l.dataset.app), r = await api().suivre(l.dataset.app, demande);
  derniere.suivi = r.suivi;
  l.dataset.fin = r.fait ? "Vigie vous préviendra" : !demande ? "Plus surveillée" : r.suivi.apps.length >= 5 ? "Cinq au maximum" : "Déjà finie";
  lister();
  setTimeout(() => { delete l.dataset.fin; lister(); }, 2200);
}
async function effacerFin(nom) { derniere.suivi = (await api().suivre(nom, false)).suivi; lister(); }
// `liste` : [{ cle, texte, valeur, app, present, finie, disque, action }]. Une ligne qui change de rang glisse à sa place.
function montrer(titre, liste, vide = "") {
  $("#titre").textContent = titre;
  const vues = new Set(liste.map((x) => x.cle));
  $("p", detail)?.remove();
  if (!liste.length) detail.append(el("p", {}, vide));
  for (const [cle, l] of lignes) if (!vues.has(cle)) { lignes.delete(cle); l.classList.add("partante"); setTimeout(() => l.remove(), 220); }
  liste.forEach((x, rang) => {
    let l = lignes.get(x.cle);
    if (!l) {
      l = el(x.action ? "button" : "div", { class: "ligne naissante", onclick: x.action }, el("i"), el("span", {}, x.texte), el("b"));
      if (x.app) l.append(cloche((e) => { if (e.detail) e.currentTarget.blur(); surveiller(l); }), el("button", { class: "fermer", "aria-label": `Quitter ${x.app}`, onclick: () => fermer(l) }, "Quitter"));
      if (x.finie) { l.append(el("button", { class: "fermer", "aria-label": `Effacer : ${x.texte}`, onclick: () => effacerFin(x.finie) }, "Effacer")); l.classList.add("finie", "quittable"); l.title = x.detail; }
      if (x.disque) { l.append(el("button", { class: "fermer", "aria-label": `Éjecter ${x.texte}`, onclick: () => ejecter(l, x.disque) }, "Éjecter")); l.classList.add("quittable"); }
      l.style.setProperty("--rang", rang);
      lignes.set(x.cle, l);
      detail.append(l);
      l.offsetWidth;
      l.classList.remove("naissante");
      if (x.app) { l.dataset.app = x.app; habiller(l); ficheDe(x.app); }
    }
    l.style.setProperty("--rang", rang);
    if (x.app) { regleCloche($(".cloche", l), x.present && derniere.suivi, x.app); l.classList.toggle("dite", !!l.dataset.fin); }
    const v = l.dataset.fin ?? x.valeur;
    if ($("b", l).textContent !== v) $("b", l).textContent = v;
  });
}
const watts = (v) => `${nombre(v, 1)} W`;
const lignesApps = (apps, valeur, present = true) => apps.map((a) => ({ cle: `${choix} ${a.nom}`, app: a.nom, present, texte: a.nom, valeur: valeur(a) }));
// Ce que Vigie surveille passe devant : d'abord ce qui vient de finir, puis ce qui travaille encore.
function lignesActives(m) {
  const s = m.suivi ?? { apps: [], finies: [] }, autres = m.applications.cpu.filter((a) => !estSuivie(s, a.nom));
  return [...s.finies.slice(0, 1).map((f) => ({ cle: `finie ${f.nom}`, finie: f.nom, texte: f.titre, detail: f.detail, valeur: f.heure })),
    ...lignesApps([...s.apps, ...autres], (a) => pct(a.cpu))].slice(0, 3);
}
function lister() {
  const m = derniere, c = complement[choix], alors = applicationsVisees();
  if (alors) return montrer(`À ${heure(alors.instant)}`, lignesApps((alors.applications ?? []).map(([nom, v]) => ({ nom, v })),
    ({ v }) => (choix === "batterie" ? watts(v) : choix === "cpu" ? pct(v * m.cpu.coeurs.length) : memoire(v * 1e6)), false),
    choix === "batterie" ? "Sur secteur, ou Vigie ne mesurait pas encore." : "Vigie n'a pas retenu les applications de ce moment.");
  if (choix === "ram") return montrer("Applications les plus gourmandes", lignesApps(m.applications.memoire.slice(0, 3), (a) => memoire(a.memoire)));
  if (choix === "disque") return montrer("Libérer de la place", [
    { cle: "voir", texte: "Voir ce qui prend de la place", valeur: "", action: () => api().ouvrir("stockage") },
    { cle: "nettoyer", texte: "Nettoyer les fichiers inutiles", valeur: "", action: () => api().ouvrir("nettoyage") },
    ...(m.externes?.length ? m.externes.slice(0, 1).map((d) => ({ cle: `disque ${d.id}`, disque: d.id, texte: d.nom, valeur: `${octets(d.disponible)} libres` }))
      : [{ cle: "applications", texte: "Désinstaller des applications", valeur: "", action: () => api().ouvrir("applications") }])]);
  if (choix === "net") return montrer("Applications sur le réseau", lignesApps(c?.applications ?? [], (a) => `↓ ${debit(a.recu)}  ↑ ${debit(a.envoye)}`),
    c?.applications ? "Aucun échange notable en ce moment." : "Mesure en cours…");
  if (choix === "batterie") {
    // Débranché, ce qui vide la batterie passe d'abord. L'accessoire le plus faible garde une ligne.
    const acc = [...(c?.accessoires ?? [])].sort((a, b) => a.pourcentage - b.pourcentage).map((a) => ({ cle: `accessoire ${a.nom}`, texte: a.nom, valeur: pct(a.pourcentage) }));
    const apps = lignesApps((m.batterie.partage?.apps ?? []).filter((a) => a.watts >= .1).slice(0, acc.length ? 2 : 3), (a) => watts(a.watts));
    if (apps.length) return montrer(acc.length ? "Ce qui consomme, et vos accessoires" : "Ce qui vide la batterie", [...apps, ...acc.slice(0, 3 - apps.length)]);
    if (acc.length) return montrer("Batterie des accessoires", acc.slice(0, 3));
  }
  montrer("Applications les plus actives", lignesActives(m));
}

// Certaines informations coûtent cher : elles ne sont lues que pour le relief affiché.
let enAttente = false;
async function completer() {
  if (enAttente || document.hidden || !["batterie", "net"].includes(choix)) return;
  enAttente = true;
  try {
    const c = choix, r = await api().details(c);
    if (c === "net") r.applications ??= complement.net?.applications;
    complement[c] = r;
    if (derniere && c === choix) { chiffrer(); lister(); }
  } finally { enAttente = false; }
}

function choisir(c) {
  choix = c;
  visee = null;
  placer();
  CLES.forEach((n, i) => boutons[i].setAttribute("aria-pressed", n === c));
  viserApp(null);
  relief.reveiller(1800);
  cocherEtendue();
  if (!derniere) return;
  tracer(); chiffrer(); lister(); lirePasse(); completer();
}

let completions = 0;
suivre((m) => {
  const neuve = !!m.batterie !== !!derniere?.batterie;
  derniere = m;
  tour++;
  if (neuve) placer();
  if (choix === "batterie" && !m.batterie) choisir("cpu");
  voyant($(".voyant"), m.verdict.niveau);
  if ($("#options").hidden) $("h1").textContent = m.verdict.titre;
  $("h1").title = m.verdict.detail;
  $("#batterie").hidden = !m.batterie;
  annoncer(m.version_prete);
  remplir(m);
  if (!$("#options").hidden) return;
  tracer(); chiffrer(); lister(); lirePasse();
  if (completions++ % 3 === 0) completer();
});

// --- Réglages ---
let reglages = null;
const BASCULES = ["couleur", "raccourci", "demarrage", "versions", "eveil"];
const PASTILLES = [["barre", CLES], ["chiffre", [null, ...CLES]], ["alertes", CLES.filter((c) => c !== "net")]];
function dessinerReglages() {
  if (!reglages) return;
  const utiles = (c) => c !== "batterie" || reglages.batterie;
  for (const [nom, choixPossibles] of PASTILLES) {
    const f = $("#o-" + nom);
    if (!f.children.length) f.append(...choixPossibles.map((c) => el("button", { class: "pastille", "data-cle": c ?? "", onclick: () => cocher(nom, c) }, c ? NOMS[c] : "Aucun")));
    f.querySelectorAll("button").forEach((b) => {
      const c = b.dataset.cle || null;
      b.hidden = !utiles(c);
      b.setAttribute("aria-pressed", nom === "chiffre" ? reglages.chiffre === c : reglages[nom].includes(c));
    });
  }
  for (const n of BASCULES) $("#o-" + n).checked = reglages[n];
  $("#version").textContent = `Vigie ${reglages.version}`;
}
async function regler(nom, valeur) {
  reglages = await api().regler(nom, valeur);
  dessinerReglages();
}
function cocher(nom, c) {
  if (nom === "chiffre") return regler(nom, c);
  const avant = reglages[nom], apres = avant.includes(c) ? avant.filter((x) => x !== c) : [...avant, c];
  $("#mot").textContent = nom === "barre" && !apres.length ? "Gardez au moins un repère : sans lui, l'icône disparaîtrait." : "";
  return regler(nom, apres);
}
for (const n of BASCULES) $("#o-" + n).onchange = async (e) => {
  await regler(n, e.target.checked);
  if (n !== "raccourci" || !reglages.raccourci) return;
  // macOS refuse un raccourci déjà pris : Vigie le remet alors sur arrêt.
  setTimeout(async () => {
    reglages = await api().reglages();
    dessinerReglages();
    if (!reglages.raccourci) $("#mot").textContent = "Une autre application utilise déjà ⌃⌥V.";
  }, 400);
};
function annoncer(version) {
  const b = $("#nouvelle"), titre = version ? `Installer Vigie ${version}` : "";
  if (b.title === titre) return;
  b.hidden = !version;
  b.title = titre; b.setAttribute("aria-label", titre);
  $("#maj").textContent = version ? `Installer la ${version}` : "Mettre à jour";
}
$("#nouvelle").onclick = () => api().ouvrir("version");
$("#maj").onclick = async () => {
  const b = $("#maj");
  b.disabled = true;
  $("#mot").textContent = "Mise à jour en cours. Vigie se relance seule.";
  try { $("#mot").textContent = (await api().mettre_a_jour()).message; } finally { b.disabled = false; }
};
$("#quitter").onclick = () => api().quitter_vigie();

// Appelée aussi par Vigie : un composant, ou « reglages ».
async function montrerVue(vue) {
  const options = vue === "reglages";
  $("#options").hidden = !options;
  $("#direct").hidden = options;
  $(".voyant").toggleAttribute("hidden", options);
  $("#regler").setAttribute("aria-pressed", options);
  $("#mot").textContent = "";
  $("h1").textContent = options ? "Réglages" : derniere?.verdict.titre ?? "Lecture en cours…";
  if (!options) return choisir(CLES.includes(vue) ? vue : choix);
  reglages = await api().reglages();
  dessinerReglages();
}
$("#regler").onclick = () => montrerVue($("#options").hidden ? "reglages" : choix);

// --- Ouverture : les pions montent, les chiffres avec eux ---
function vider() {
  if (epingle) return;
  if (!$("#options").hidden) montrerVue(choix);
  for (const x of relief.socles) x.rangees = [];
  if (immobile.matches) return;
  for (const x of relief.socles) { x.h0.fill(0); x.v0.fill(0); x.l0.fill(0); }
  for (const n of chiffres) { n.p = 0; n.v = 0; }
}
document.addEventListener("visibilitychange", () => (document.hidden ? vider() : relief.reveiller(2600)));

// Appelée par Vigie. Épinglé, le panneau reste longtemps à l'écran : moins d'images, moins de batterie.
function etatEpingle(oui) {
  epingle = oui;
  Object.assign(relief, oui ? { repos: 24, calme: 8 } : { repos: 40, calme: 24 });
  const b = $("#epingler"), titre = oui ? "Ranger dans la barre des menus" : "Garder à l'écran";
  b.setAttribute("aria-pressed", oui); b.title = titre; b.setAttribute("aria-label", titre);
}
const lire = async () => etatEpingle((await api().preferences()).epingle);
if (window.pywebview?.api?.preferences) lire(); else addEventListener("pywebviewready", lire, { once: true });

// --- Souris ---
const position = (e) => { const r = scene.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
document.documentElement.addEventListener("pointerleave", () => { relief.sortir(); survole = null; viserApp(null); });
// Tirer le panneau le détache de la barre des menus : ce n'est un clic que s'il n'a pas bougé.
let depart = null, tire = false;
document.addEventListener("pointerdown", (e) => {
  depart = [e.screenX, e.screenY]; tire = false;
  const p = relief.pionSous(...position(e));
  if (p) relief.onde(p.rang, .8, ...position(e));
});
document.addEventListener("pointermove", (e) => {
  const [x, y] = position(e), dedans = y > 0 && y < scene.clientHeight;
  if (dedans) relief.bouger(x, y); else relief.sortir();
  survole = dedans ? boutons.findIndex((b) => b.contains(e.target)) : null;
  const ligne = e.target.closest?.(".ligne[data-app]"), g = dedans ? relief.groupeSous(x, y) : null;
  viserApp(ligne?.dataset.app ?? (g && CLES[g.socle] === choix ? g.infos.id : null));
  if (e.buttons && depart && Math.hypot(e.screenX - depart[0], e.screenY - depart[1]) > 6) tire = true;
});
document.addEventListener("pointerup", () => { if (tire) api().epingler(true); depart = null; });
document.addEventListener("click", (e) => { if (tire && e.detail) { e.stopPropagation(); e.preventDefault(); } }, true);

CLES.forEach((c, i) => (boutons[i].onclick = () => choisir(c)));
$("#ouvrir").onclick = () => api().ouvrir(choix === "net" ? null : choix);
$("#epingler").onclick = () => api().epingler(!epingle);
sombre.addEventListener("change", habillage);
choisir("cpu");
habillage();
