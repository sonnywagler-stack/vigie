// Le panneau de la barre des menus. Les capsules sont celles de l'icône, en grand :
// celle qu'on touche s'élargit et montre sa courbe, ses chiffres et ce qui la remplit.
const CLES = ["cpu", "ram", "disque", "batterie", "net"], VIDE = 8, TUBE = 112;
const NOMS = { cpu: "Processeur", ram: "Mémoire", disque: "Stockage", batterie: "Batterie", net: "Réseau" };
const api = () => window.pywebview.api;
LIQUIDES.net = ["#2f3aa8", "#5a6bff", "#9dbcff"];
const scene = $("#scene"), boutons = CLES.map((c) => $("#" + c));
const eau = new Liquide($("#eau"), { bacs: CLES, zone: .01, marge: 8, nettete: 2, repos: 40, calme: 24, arrondi: 23, vide: .2 });
let choix = "cpu", epingle = false, derniere = null, complement = {};

// --- Capsules ---
const largeurs = CLES.map(() => ({ p: 46, v: 0 })), chiffres = CLES.map(() => ({ p: 0, v: 0, cible: null }));
const presents = () => CLES.filter((c) => c !== "batterie" || !derniere || derniere.batterie);
eau.avant = (dt) => {
  const vues = presents(), libre = scene.clientWidth - VIDE * (vues.length - 1), etroit = vues.length > 4 ? 46 : 58;
  CLES.forEach((c, i) => ressort(largeurs[i], !vues.includes(c) ? 0 : c === choix ? libre - etroit * (vues.length - 1) : etroit, dt || .016, 170, 20));
  // Le rebond ne doit pas faire dépasser l'ensemble du panneau.
  const k = libre / vues.reduce((s, c) => s + largeurs[CLES.indexOf(c)].p, 0);
  let x = 0;
  eau.bacs.forEach((b, i) => {
    const vue = vues.includes(CLES[i]);
    Object.assign(b, { x, l: vue ? largeurs[i].p * k : 0, h: TUBE, opacite: vue ? 1 : 0 });
    boutons[i].style.left = `${x}px`; boutons[i].style.width = `${b.l}px`;
    if (vue) x += b.l + VIDE;
  });
  chiffres.forEach((n, i) => {
    if (n.cible === null) return;
    ressort(n, n.cible, dt, 60, 15.5);
    const v = Math.abs(n.p - n.cible) < (CLES[i] === "net" ? 500 : .3) ? n.cible : Math.max(0, n.p);
    const t = CLES[i] === "net" ? debit(v) : pct(Math.min(100, v)), f = $("strong", boutons[i]);
    if (f.textContent !== t) f.textContent = t;
  });
  defiler();
};
CLES.forEach((c, i) => { boutons[i].style.setProperty("--l1", LIQUIDES[c][1]); boutons[i].style.setProperty("--l2", LIQUIDES[c][2]); });

function remplir(i, valeur, niveau, agitation, profil) {
  chiffres[i].cible = valeur;
  boutons[i].style.setProperty("--niveau", `${niveau}%`);
  boutons[i].dataset.alerte = derniere.alertes[CLES[i]] ?? "";
  Object.assign(eau.bacs[i], { profil: profil ?? plat(niveau), agitation });
}

// --- Courbe : les deux dernières minutes, ou l'historique d'une heure ou d'un jour ---
const COURBES = { cpu: ["cpu"], ram: ["ram"], batterie: ["batterie"], disque: ["lecture", "ecriture"], net: ["recu", "envoye"] };
const SIGNES_DEBIT = { recu: "↓", envoye: "↑", lecture: "Lu", ecriture: "Écrit" };
const LARGE = 312, HAUT = 58, courbe = $("#courbe");
let minutes = 2, trace = null, passe = null, passeA = 0, dessineA = 0;
const enDebit = () => COURBES[choix].length === 2;
const duree1 = () => (choix === "batterie" && minutes === 2 ? 60 : minutes);  // la batterie bouge trop lentement

function plafond(max) {
  if (!enDebit()) return max > 50 ? 100 : max > 25 ? 50 : 25;
  const p = 10 ** Math.floor(Math.log10(Math.max(max, 1e4)));
  return [1, 2, 5, 10].map((k) => k * p).find((v) => v >= max);
}
function chemin(valeurs, max, aire) {
  const pas = LARGE / (valeurs.length - 1), y = (v) => (HAUT - 1.5 - v / max * (HAUT - 5)).toFixed(1);
  let d = "", debut = null;
  valeurs.forEach((v, i) => {
    const x = (i * pas).toFixed(1);
    if (v == null) { if (aire && debut !== null) d += `V${HAUT}H${debut}Z`; debut = null; return; }
    d += debut === null ? (aire ? `M${x} ${HAUT}V${y(v)}` : `M${x} ${y(v)}h.01`) : `L${x} ${y(v)}`;
    debut ??= x;
    if (aire && i === valeurs.length - 1) d += `V${HAUT}H${debut}Z`;
  });
  return d;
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
  const connus = series ? series.flat().filter((v) => v != null) : [];
  const assez = connus.length > champs.length;
  for (const id of ["aire", "trace0", "trace1"]) $("#" + id).setAttribute("d", "");
  $("#echelle").textContent = "";
  trace = null;
  if (assez) {
    const max = plafond(Math.max(...connus));
    trace = { series, max, pas, champs };
    $("#aire").setAttribute("d", chemin(series[0], max, true));
    series.forEach((s, i) => $("#trace" + i).setAttribute("d", chemin(s, max)));
    $("#echelle").textContent = enDebit() ? debit(max) : pct(max);
    dessineA = performance.now();
  }
  resumer(series && !assez);
}
// Entre deux mesures, la courbe des deux minutes glisse au lieu de sauter.
function defiler() {
  const k = trace && duree1() === 2 && !immobile.matches ? Math.max(0, 1 - (performance.now() - dessineA) / 1000) : 0;
  $("#traces").setAttribute("transform", `translate(${(k * LARGE / 119).toFixed(2)} 0)`);
}
function resumer(vide) {
  let t = "";
  if (visee !== null && trace) {
    const n = trace.series[0].length, i = Math.min(n - 1, Math.max(0, Math.round(visee / LARGE * (n - 1)))), depuis = (n - 1 - i) * trace.pas;
    const quand = trace.pas === 1 ? (depuis ? `Il y a ${depuis >= 60 ? `1 min ${String(depuis % 60).padStart(2, "0")}` : `${depuis} s`}` : "Maintenant")
      : heure(passe.debut + i * passe.pas);
    const v = trace.series.map((s) => s[i]);
    t = `${quand} : ` + (v[0] == null ? "pas de mesure" : enDebit() ? v.map((x, k) => `${SIGNES_DEBIT[trace.champs[k]]} ${debit(x)}`).join("  ") : pct(v[0]));
    viser(i / (n - 1) * LARGE, v);
  } else {
    viser(null);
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
function viser(x, valeurs = []) {
  const g = $("#viseur");
  g.toggleAttribute("hidden", x === null);
  if (x === null) return;
  g.setAttribute("transform", `translate(${x.toFixed(1)} 0)`);
  g.querySelectorAll("circle").forEach((c) => c.remove());
  valeurs.forEach((v, i) => {
    if (v == null) return;
    const c = document.createElementNS("http://www.w3.org/2000/svg", "circle");
    for (const [k, a] of Object.entries({ r: 4, cy: HAUT - 1.5 - v / trace.max * (HAUT - 5), fill: `var(--c${i})` })) c.setAttribute(k, a);
    g.append(c);
  });
}
const survoler = (x) => { visee = x; resumer(!trace); if (derniere && ["cpu", "ram", "batterie"].includes(choix)) lister(); };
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

// --- Ce qui remplit la capsule choisie ---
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
// `liste` : [{ cle, texte, valeur, app, disque, action }]. Une ligne qui change de rang glisse à sa place.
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
      if (x.app) l.append(el("button", { class: "fermer", "aria-label": `Quitter ${x.app}`, onclick: () => fermer(l) }, "Quitter"));
      if (x.disque) { l.append(el("button", { class: "fermer", "aria-label": `Éjecter ${x.texte}`, onclick: () => ejecter(l, x.disque) }, "Éjecter")); l.classList.add("quittable"); }
      l.style.setProperty("--rang", rang);
      lignes.set(x.cle, l);
      detail.append(l);
      l.offsetWidth;
      l.classList.remove("naissante");
      if (x.app) { l.dataset.app = x.app; habiller(l); ficheDe(x.app); }
    }
    l.style.setProperty("--rang", rang);
    const v = l.dataset.fin ?? x.valeur;
    if ($("b", l).textContent !== v) $("b", l).textContent = v;
  });
}
const watts = (v) => `${nombre(v, 1)} W`;
const lignesApps = (apps, valeur) => apps.map((a) => ({ cle: `${choix} ${a.nom}`, app: a.nom, texte: a.nom, valeur: valeur(a) }));
function lister() {
  const m = derniere, c = complement[choix], alors = applicationsVisees();
  if (alors) return montrer(`À ${heure(alors.instant)}`, lignesApps((alors.applications ?? []).map(([nom, v]) => ({ nom, v })),
    ({ v }) => (choix === "batterie" ? watts(v) : choix === "cpu" ? pct(v * m.cpu.coeurs.length) : memoire(v * 1e6))),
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
  montrer("Applications les plus actives", lignesApps(m.applications.cpu.slice(0, 3), (a) => pct(a.cpu)));
}

// Certaines informations coûtent cher : elles ne sont lues que pour la capsule affichée.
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
  document.body.dataset.choix = c;
  CLES.forEach((n, i) => boutons[i].setAttribute("aria-pressed", n === c));
  eau.reveiller(1800);
  cocherEtendue();
  if (!derniere) return;
  tracer(); chiffrer(); lister(); lirePasse(); completer();
}

let tour = 0;
suivre((m) => {
  derniere = m;
  if (choix === "batterie" && !m.batterie) choisir("cpu");
  voyant($(".voyant"), m.verdict.niveau);
  if ($("#options").hidden) $("h1").textContent = m.verdict.titre;
  $("h1").title = m.verdict.detail;
  $("#batterie").hidden = !m.batterie;
  annoncer(m.version_prete);
  const n = m.niveaux;
  remplir(0, n.cpu, n.cpu, .8 + n.cpu / 22, profilCoeurs(m.cpu.coeurs));
  remplir(1, n.ram, n.ram, { elevee: 3, critique: 5 }[m.ram.pression] ?? .9);
  remplir(2, n.disque, n.disque, .8);
  if (m.batterie) remplir(3, n.batterie, n.batterie, m.batterie.secteur ? 2 : .8);
  remplir(4, m.reseau.recu + m.reseau.envoye, n.net, .8 + n.net / 25);
  if (!$("#options").hidden) return;
  tracer(); chiffrer(); lister(); lirePasse();
  if (tour++ % 3 === 0) completer();
});

// --- Réglages ---
let reglages = null;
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
  for (const n of ["couleur", "raccourci", "demarrage", "versions"]) $("#o-" + n).checked = reglages[n];
  $("#version").textContent = `Vigie ${reglages.version}`;
}
async function regler(nom, valeur) {
  reglages = await api().regler(nom, valeur);
  dessinerReglages();
}
function cocher(nom, c) {
  if (nom === "chiffre") return regler(nom, c);
  const avant = reglages[nom], apres = avant.includes(c) ? avant.filter((x) => x !== c) : [...avant, c];
  $("#mot").textContent = nom === "barre" && !apres.length ? "Gardez au moins une capsule : sans elle, l'icône disparaîtrait." : "";
  return regler(nom, apres);
}
for (const n of ["couleur", "demarrage", "raccourci", "versions"]) $("#o-" + n).onchange = async (e) => {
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

// Appelée aussi par Vigie : une capsule, ou « reglages ».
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

// --- Ouverture : le liquide se verse, les chiffres montent avec lui ---
function vider() {
  if (epingle) return;
  if (!$("#options").hidden) montrerVue(choix);
  if (immobile.matches) return;
  for (const b of eau.bacs) { b.surface.fill(0); b.vitesse.fill(0); }
  for (const n of chiffres) { n.p = 0; n.v = 0; }
}
document.addEventListener("visibilitychange", () => (document.hidden ? vider() : eau.reveiller(2600)));

// Appelée par Vigie. Épinglé, le panneau reste longtemps à l'écran : moins d'images, moins de batterie.
function etatEpingle(oui) {
  epingle = oui;
  Object.assign(eau, oui ? { repos: 24, calme: 8 } : { repos: 40, calme: 24 });
  const b = $("#epingler"), titre = oui ? "Ranger dans la barre des menus" : "Garder à l'écran";
  b.setAttribute("aria-pressed", oui); b.title = titre; b.setAttribute("aria-label", titre);
}
const lire = async () => etatEpingle((await api().preferences()).epingle);
if (window.pywebview?.api?.preferences) lire(); else addEventListener("pywebviewready", lire, { once: true });

// --- Souris ---
const position = (e) => { const r = scene.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
document.documentElement.addEventListener("pointerleave", () => eau.sortir());
// Tirer le panneau le détache de la barre des menus : ce n'est un clic que s'il n'a pas bougé.
let depart = null, tire = false;
document.addEventListener("pointerdown", (e) => {
  depart = [e.screenX, e.screenY]; tire = false;
  const [x, y] = position(e), i = eau.bacs.findIndex((b) => b.l && x >= b.x && x <= b.x + b.l);
  if (i >= 0 && y > 0 && y < scene.clientHeight) eau.eclabousser(i, x, .7);
});
document.addEventListener("pointermove", (e) => {
  eau.bouger(...position(e));
  if (e.buttons && depart && Math.hypot(e.screenX - depart[0], e.screenY - depart[1]) > 6) tire = true;
});
document.addEventListener("pointerup", () => { if (tire) api().epingler(true); depart = null; });
document.addEventListener("click", (e) => { if (tire && e.detail) { e.stopPropagation(); e.preventDefault(); } }, true);

CLES.forEach((c, i) => (boutons[i].onclick = () => choisir(c)));
$("#ouvrir").onclick = () => api().ouvrir(choix === "net" ? null : choix);
$("#epingler").onclick = () => api().epingler(!epingle);
choisir("cpu");
