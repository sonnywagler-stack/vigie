const api = () => window.pywebview.api;
const CLES = ["cpu", "ram", "disque", "batterie", "net"];
const [CPU, RAM, DISQUE, BATTERIE, NET] = CLES.keys();
let vue = "direct", ouvert = null, survole = null, vise = null;
let derniere = null, recueA = 0, recueTour = 0, passe = null, fiche = null, version = null, prete = null;

const scene = $("#scene"), blocs = CLES.map((c) => $(`.bac[data-cle=${c}]`)), tuiles = blocs.map((b) => $(".tuile", b));
const relief = new Relief($("#relief"), { socles: CLES, marge: 24, ambiance: 1, calme: 12 });
relief.socles[NET].inverse = true;  // ses groupes sont ce qui reste à sélectionner
const NIVEAU_CHAUD = { disque: 90, batterie: -20 };  // au-delà, ou en dessous, le socle chauffe

// --- Disposition ---------------------------------------------------------------
// Une vue, c'est une place pour chaque socle et pour son chiffre. Des ressorts font le trajet.
const PLACES = ["tx", "ty", "cx", "cy", "cote", "dx", "dy", "dz", "focale", "a"];
const ressorts = CLES.map(() => Object.fromEntries(PLACES.map((n) => [n, { p: 0, v: 0 }])));
const largeurPages = () => Math.round(Math.max(230, scene.clientWidth * .33));
// Ensemble, les quatre socles forment une seule carte : gauche, fond, droite, devant.
const QUARTS = [[-.54, -.54], [.54, -.54], [.54, .54], [-.54, .54], [0, 0]];
const LARGEUR_DETAIL = 290;

const soclePage = () => (vue === "nettoyage" ? NET : jourVu() ? socleDuMoment() : vue === "bilan" && epoque === "batterie" ? BATTERIE : DISQUE);
function places() {
  const L = scene.clientWidth, H = scene.clientHeight, G = largeurPages(), presents = [CPU, RAM, DISQUE, BATTERIE].slice(0, derniere && !derniere.batterie ? 3 : 4);
  const tuile = tuiles.map((t) => [t.offsetWidth, t.offsetHeight]);
  const carte = { cx: L / 2, cy: H * .5, cote: Math.min((L - 200) / 2.95, H / 1.96), dy: 0, focale: 7 };
  const milieu = [0, 1].map((k) => presents.reduce((s, i) => s + QUARTS[i][k], 0) / presents.length), quart = (i) => ({ dx: QUARTS[i][0] - milieu[0], dz: QUARTS[i][1] - milieu[1] });
  const sortie = CLES.map((_, i) => ({ ...carte, ...quart(i), tx: 0, ty: H - tuile[i][1], a: 0 }));
  const poser = (i, place, tx, ty) => { sortie[i] = { dx: 0, dy: 0, dz: 0, focale: 3.6, ...place, tx, ty, a: 1 }; };
  if (vue === "direct" && !ouvert) {
    for (const i of presents) poser(i, { ...carte, ...quart(i), dy: survole === i ? .09 : 0 }, i === RAM || i === DISQUE ? L - tuile[i][0] : 0, i === CPU || i === RAM ? 0 : H - tuile[i][1]);
  } else if (vue === "direct") {
    const libre = L - LARGEUR_DETAIL - 12, bas = Math.max(74, Math.min(112, H * .22)), autres = presents.filter((i) => CLES[i] !== ouvert), part = libre / autres.length;
    for (const i of presents) if (CLES[i] === ouvert) poser(i, Relief.seul(0, 0, libre, H - bas - 14), 0, 0);
    autres.forEach((i, n) => { const c = Math.min(part * .46, bas * 1.25); poser(i, { ...Relief.seul(n * part, H - bas, c, bas), dy: survole === i ? .1 : 0 }, n * part + c + 2, H - bas / 2 - tuile[i][1] / 2); });
  } else if (vue === "machine") {
    // La vue éclatée : le Mac, couche par couche.
    const cote = Math.min((G - 96) / 1.42, H / 2.5), cran = Math.min(.72, (H / cote - .85) / presents.length / .83);
    presents.forEach((i, n) => {
      const dy = ((presents.length - 1) / 2 - n) * cran;
      poser(i, { cx: G - cote * .74, cy: H * .5, cote, dy, focale: 7 }, 0, H * .5 - dy * cote * .83 - tuile[i][1] / 2);
    });
  } else {
    const i = soclePage();
    for (const c of sortie) { c.dx *= 1.7; c.dz *= 1.7; }
    poser(i, Relief.seul(0, 0, G, H - tuile[i][1] - 6), 0, H - tuile[i][1]);
  }
  return sortie;
}

let pose = false;
relief.avant = (dt) => {
  places().forEach((c, i) => {
    const r = ressorts[i], s = relief.socles[i];
    for (const n of PLACES) {
      if (!pose) r[n].p = c[n];
      const avant = r[n].p;
      ressort(r[n], c[n], dt, n !== "a" ? 95 : c.a ? 60 : 260, n !== "a" ? 15.5 : c.a ? 16 : 32);
      if (pose && n !== "a" && Math.abs(r[n].p - avant) > .05) relief.reveiller(500);
    }
    for (const n of ["cx", "cy", "cote", "dx", "dy", "dz", "focale"]) s[n] = r[n].p;
    s.opacite = borner(r.a.p);
    const t = tuiles[i].style;
    t.transform = `translate(${r.tx.p.toFixed(1)}px, ${r.ty.p.toFixed(1)}px)`; t.opacity = s.opacite.toFixed(2);
    t.visibility = s.opacite < .02 ? "hidden" : "visible";
  });
  pose = derniere !== null;
  glisser(dt);
};

function classer() {
  CLES.forEach((c, i) => {
    const moi = vue === "direct" && ouvert === c;
    blocs[i].classList.toggle("ouvert", moi);
    blocs[i].classList.toggle("serre", vue === "direct" && ouvert !== null && !moi);
    blocs[i].classList.toggle("droite", vue === "direct" && !ouvert && (i === RAM || i === DISQUE));
    const prise = $(".prise", blocs[i]);
    if (prise) { prise.setAttribute("aria-expanded", moi); prise.tabIndex = vue === "direct" ? 0 : -1; }
  });
  scene.classList.toggle("mini", vue === "machine");
  scene.classList.toggle("ferme", vue === "direct" && !ouvert);
  relief.reveiller(2200);
}
function ouvrirBac(cle) { ouvert = ouvert === cle ? null : cle; classer(); if (derniere) dessiner(derniere); }
function montrerOnglet(nom) {
  if (nom === "bilan") choisirEpoque("semaine");  // la bulle du lundi parle de la semaine
  choisir($(`#t-${nom}`));
}
// Appelée par le panneau : montre directement le socle demandé.
function montrerBac(cle) { choisir($("#t-direct")); ouvert = cle; classer(); if (derniere) dessiner(derniere); }

const survoler = (i) => { if (survole !== i) { survole = i; scene.dataset.survole = CLES[i] ?? ""; relief.reveiller(); } };
blocs.forEach((b, i) => {
  const prise = $(".prise", b);
  if (!prise) return;
  prise.onclick = () => { if (vue === "direct") ouvrirBac(CLES[i]); };
  tuiles[i].addEventListener("pointerenter", () => survoler(i));
  tuiles[i].addEventListener("pointerleave", () => survoler(null));
});
document.querySelectorAll(".detail").forEach((d) => d.prepend(el("button", { class: "croix", "aria-label": "Revenir à la vue d'ensemble", title: "Revenir à la vue d'ensemble", onclick: () => ouvrirBac(ouvert) })));
addEventListener("keydown", (e) => { if (e.key === "Escape" && ouvert && !$("dialog[open]")) ouvrirBac(ouvert); });

// --- Onglets -------------------------------------------------------------------
const onglets = [...document.querySelectorAll("[role=tab]")];
const gauche = { p: 3, v: 0 }, droite = { p: 80, v: 0 };
let glissPose = false;
function glisser(dt) {  // les deux bords ont des ressorts différents : la pastille s'étire
  const o = onglets.find((t) => t.getAttribute("aria-selected") === "true"), g = o.offsetLeft + 12, d = g + o.offsetWidth - 24;
  if (!glissPose) { gauche.p = g; droite.p = d; glissPose = true; }
  const versDroite = g > gauche.p;
  ressort(gauche, g, dt, versDroite ? 150 : 420, versDroite ? 22 : 34);
  ressort(droite, d, dt, versDroite ? 420 : 150, versDroite ? 34 : 22);
  const s = $(".glisseur").style;
  s.transform = `translateX(${gauche.p.toFixed(1)}px)`; s.width = `${Math.max(10, droite.p - gauche.p).toFixed(1)}px`;
}
function choisir(o, focus) {
  for (const t of onglets) {
    const actif = t === o, cible = t.getAttribute("aria-controls");
    t.setAttribute("aria-selected", actif);
    t.tabIndex = actif ? 0 : -1;
    if (cible !== "direct") $("#" + cible).hidden = !actif;
    if (actif) vue = cible;
  }
  if (focus) o.focus();
  viser(null);
  classer();
  if (vue === "applications" && !apps) lireApplications();
  if (vue === "bilan") lireEpoque();
  groupesDisque();
  if (derniere) dessiner(derniere);
}
onglets.forEach((o, i) => {
  o.onclick = () => choisir(o);
  o.onkeydown = (e) => {
    const pas = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (pas) choisir(onglets[(i + pas + onglets.length) % onglets.length], true);
  };
});

// --- Souris : les pions se lèvent, un clic envoie une onde, tirer fait tourner ------
let tire = null;
const position = (e) => { const r = scene.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
const surPanneau = (e) => e.target.closest?.(".detail, .page, .tuile");
const visibles = () => relief.socles.map((s, i) => i).filter((i) => relief.socles[i].opacite > .5);

scene.addEventListener("pointermove", (e) => {
  const [x, y] = position(e);
  if (tire) {
    const dt = (e.timeStamp - tire.t) / 1000, dx = e.clientX - tire.x, dy = e.clientY - tire.y;
    if (!tire.bouge && Math.hypot(dx, dy) < 4) return;
    if (!tire.bouge) { tire.bouge = true; scene.setPointerCapture(e.pointerId); scene.classList.add("attrape"); viser(null); }
    for (const i of tire.socles) relief.tourner(i, dx, dy, dt);
    Object.assign(tire, { x: e.clientX, y: e.clientY, t: e.timeStamp });
    return;
  }
  if (surPanneau(e)) { relief.sortir(); scene.classList.remove("dessus"); if (e.target.closest(".detail, .page")) survoler(null); return; }
  relief.bouger(x, y);
  const p = relief.pionSous(x, y), g = p && relief.groupeSous(x, y);
  scene.classList.toggle("dessus", !!p);
  if (vue === "direct") survoler(p && (!ouvert || CLES[p.rang] !== ouvert) ? p.rang : null);
  viser(g, e);
  if (p && !g) { const t = infoPion(p); if (t) montrerBulle(t, e); }
});
scene.addEventListener("pointerleave", () => { relief.sortir(); if (!tire) { viser(null); survoler(null); } });
scene.addEventListener("pointerdown", (e) => {
  if (surPanneau(e) || e.button) return;
  const p = relief.pionSous(...position(e));
  // La vue d'ensemble et la vue éclatée tournent d'un bloc.
  const ensemble = (vue === "direct" && !ouvert) || vue === "machine";
  tire = { socles: !p ? [] : ensemble ? visibles() : [p.rang], rang: p?.rang ?? null, x: e.clientX, y: e.clientY, t: e.timeStamp, bouge: false };
});
function lacher(e) {
  if (!tire) return;
  const { bouge, socles, rang } = tire;
  tire = null;
  scene.classList.remove("attrape");
  if (bouge) return socles.forEach((i) => relief.lacher(i));
  if (e.type !== "pointerup") return;
  if (rang !== null) relief.onde(rang, 1, ...position(e));
  if (vue === "direct" && (rang === null ? ouvert : CLES[rang] !== ouvert)) ouvrirBac(rang === null ? ouvert : CLES[rang]);
}
scene.addEventListener("pointerup", lacher);
scene.addEventListener("pointercancel", lacher);

// Le terrain du processeur se lit pion par pion : un cœur de gauche à droite, le temps vers le fond.
function infoPion(p) {
  if (p.rang !== CPU || p.socle.mode !== "terrain" || !derniere || ouvert !== "cpu") return null;
  const n = derniere.cpu.coeurs.length, coeur = Math.min(n - 1, Math.floor((p.i + .5) / relief.n * n)), age = relief.n - 1 - p.j + Math.round(p.socle.recul);
  const v = p.socle.rangees[Math.min(p.socle.rangees.length - 1, age)]?.[p.i];
  return v == null ? null : `Cœur ${coeur + 1} : ${pct(100 * v)}\n${age ? `Il y a ${age} s` : "Maintenant"}`;
}

// Un groupe de pions et sa ligne dans la liste s'éclairent ensemble.
function viser(g, e) {
  const cle = g?.cle ?? null;
  if (cle !== vise) {
    vise = cle;
    for (const x of relief.groupes) x.vedette = x.cle === cle;
    document.querySelectorAll("[data-groupe]").forEach((n) => n.classList.toggle("vise", n.dataset.groupe === cle));
    relief.reveiller();
  }
  const bulle = $("#bulle");
  bulle.hidden = !(g && e);
  if (g && e) {
    montrerBulle(`${g.infos.titre}\n${g.infos.detail}`, e);
  }
}
function montrerBulle(texte, e) {
  const bulle = $("#bulle");
  bulle.hidden = false;
  bulle.textContent = texte;
  const x = Math.min(e.clientX + 16, innerWidth - bulle.offsetWidth - 10), y = Math.max(8, e.clientY - bulle.offsetHeight - 12);
  bulle.style.transform = `translate(${x}px, ${y}px)`;
}
function lier(noeud, cle) {
  noeud.dataset.groupe = cle;
  if (cle === vise) noeud.classList.add("vise");
  noeud.addEventListener("pointerenter", () => viser(relief.groupes.find((g) => g.cle === cle)));
  noeud.addEventListener("pointerleave", () => viser(null));
  return noeud;
}

// Les noms flottent au-dessus des plus grands groupes, tant qu'ils ne se gênent pas.
const etiquettes = new Map();
relief.apres = () => {
  const posees = [], grand = vue !== "direct" || ouvert, rang = grand ? (vue === "direct" ? CLES.indexOf(ouvert) : vue === "machine" ? -1 : soclePage()) : -1;
  const s = relief.socles[rang], terrain = s?.mode === "terrain";
  for (const g of relief.groupes) {
    const utile = g.socle === rang && g.visible && g.pions >= 5 && s.cote > 120 && (!terrain || g.vedette);
    let n = etiquettes.get(g.cle);
    if (!utile) { if (n) n.style.opacity = 0; continue; }
    if (!n) { n = el("div", {}, el("span"), el("b")); etiquettes.set(g.cle, n); $("#etiquettes").append(n); }
    if (n.firstChild.textContent !== g.infos.nom) n.firstChild.textContent = g.infos.nom;
    if (n.lastChild.textContent !== g.infos.valeur) n.lastChild.textContent = g.infos.valeur;
    const l = n.offsetWidth / 2 + 5, libre = posees.length < 5 && !posees.some(([x, y, m]) => Math.abs(x - g.x) < l + m && Math.abs(y - g.y) < 34);
    n.style.opacity = g.vedette || (libre && !s.groupes.some((x) => x.vedette)) ? 1 : 0;
    if (libre || g.vedette) posees.push([g.x, g.y, l]);
    n.style.transform = `translate(${g.x.toFixed(1)}px, ${g.y.toFixed(1)}px) translate(-50%, -100%)`;
  }
  for (const [cle, n] of etiquettes) if (!relief.groupes.some((g) => g.cle === cle)) { n.remove(); etiquettes.delete(cle); }
  dessinerTemps();
};

// --- Messages --------------------------------------------------------------------
let minuterie;
function dire(texte) {
  $("#message").textContent = texte;
  clearTimeout(minuterie);
  minuterie = setTimeout(() => ($("#message").textContent = ""), 6000);
}

// `choix` : cases à cocher { cle, titre, detail, coche }. Renvoie faux, ou l'état de chacune.
function confirmer(titre, detail, action, choix = []) {
  const d = $("#confirmer");
  $("h2", d).textContent = titre;
  $("p", d).textContent = detail;
  const cases = choix.map((c) => el("input", { type: "checkbox", checked: c.coche }));
  $("ul", d).replaceChildren(...choix.map((c, i) => el("li", {}, el("label", {}, cases[i], el("span", {}, c.titre, el("small", {}, c.detail))))));
  const [non, oui] = d.querySelectorAll("button");
  oui.textContent = action;
  d.returnValue = "non";
  non.onclick = () => d.close("non");
  oui.onclick = () => d.close("oui");
  d.showModal();
  return new Promise((r) => d.addEventListener("close", () => r(d.returnValue === "oui" && Object.fromEntries(choix.map((c, i) => [c.cle, cases[i].checked]))), { once: true }));
}

// --- En direct ---------------------------------------------------------------------
function legende(ul, lignes) {
  const l = lignes.filter(([, , v]) => v != null && v !== "");
  ul.replaceChildren(...l.map(([couleur, nom, valeur]) => {
    const i = el("i");
    if (couleur) i.style.background = couleur; else i.hidden = true;
    return el("li", { title: nom }, i, el("span", {}, nom), el("b", {}, valeur));
  }));
}
const MACOS = "Écran, Wi-Fi et macOS";

function listeProcessus(ol, liste, tri, bac) {
  const max = Math.max(1e-9, ...liste.map((p) => p[tri]));
  // On met à jour les lignes existantes : la barre glisse au lieu de sauter.
  while (ol.childElementCount > liste.length) ol.lastChild.remove();
  liste.forEach((p, i) => {
    let li = ol.children[i];
    const cle = `${bac}:${p.nom}`;
    if (!li || li.dataset.groupe !== cle) {
      const neuf = lier(el("li", {}, el("span"), el("b"), cloche(() => surveiller(p.nom)), el("div", { class: "trait" }, el("i"))), cle);
      if (li) li.replaceWith(neuf); else ol.append(neuf);
      li = neuf;
    }
    li.children[0].textContent = p.nom;
    regleCloche(li.children[2], p.nom === MACOS ? null : derniere.suivi, p.nom);
    li.children[1].textContent = tri === "cpu" ? pct(p.cpu) : tri === "watts" ? watts(p.watts) : memoire(p.memoire);
    $("i", li).style.width = `${100 * p[tri] / max}%`;
  });
}

// --- Prévenir quand une application a fini ---
async function surveiller(nom, oui = !estSuivie(derniere.suivi, nom)) {
  const r = await api().suivre(nom, oui);
  derniere.suivi = r.suivi;
  if (oui) dire(r.fait ? `Vigie vous préviendra quand ${nom} aura fini.` : r.suivi.apps.length >= 5 ? "Vigie surveille cinq applications au maximum." : `${nom} ne tourne plus.`);
  dessiner(derniere);
}
const ETATS_SUIVI = { attente: "Attend de se mettre au travail", travail: "Au travail", calme: "Au calme, Vigie vérifie" };
function dessinerSuivis(s) {
  $("#suivis").hidden = !s?.apps.length && !s?.finies.length;
  if (!s) return;
  $("#suivis h2").textContent = s.apps.length ? "Vigie vous préviendra" : "C'est fini";
  $("#suivis-choix").hidden = !s.apps.length;
  const lignes = [...s.apps.map((a) => [a.nom, a.nom, a.etat === "travail" ? `Au travail, ${pct(a.cpu)} d'un cœur` : ETATS_SUIVI[a.etat], "Arrêter"]), ...s.finies.map((f) => [f.nom, f.titre, f.detail, "Effacer"])];
  const ul = $("#suivis-liste"), cle = lignes.map(([n, , , b]) => `${b} ${n}`).join("|");
  if (ul.dataset.cle !== cle) {
    ul.dataset.cle = cle;
    ul.replaceChildren(...lignes.map(([nom, titre, , bouton]) => el("li", {}, el("div", {}, el("span", {}, titre), el("small")), el("button", { class: "lien", "aria-label": `${bouton} : ${titre}`, onclick: () => surveiller(nom, false) }, bouton))));
  }
  lignes.forEach(([, , detail], i) => { $("small", ul.children[i]).textContent = detail; });
  for (const n of ["eveil", "son"]) $(`#s-${n}`).checked = s[n];
}
for (const n of ["eveil", "son"]) $(`#s-${n}`).onchange = (e) => { derniere.suivi[n] = e.target.checked; api().regler(n, e.target.checked); };

function groupesProcessus(m) {
  if (jourVu()) return groupesMoment();
  if (dechargeVue()) return groupesDecharge();
  groupesBatterie(m);
  const infos = (p, valeur) => ({ id: p.nom, nom: p.nom, valeur, titre: p.nom, detail: `${pct(p.cpu)} d'un cœur, ${memoire(p.memoire)}` });
  relief.definirGroupes(CPU, m.applications.cpu.filter((p) => p.cpu >= .5).map((p) => ({ ...infos(p, pct(p.cpu)), part: p.cpu / 100 / m.cpu.coeurs.length })));
  relief.definirGroupes(RAM, m.applications.memoire.map((p) => ({ ...infos(p, memoire(p.memoire)), part: p.memoire / m.ram.total })));
}

function niveau(i, valeur) {
  const s = relief.socles[i], seuil = NIVEAU_CHAUD[CLES[i]];
  s.niveau = valeur;
  s.chaleur = i === NET || (seuil && (seuil < 0 ? valeur <= -seuil : valeur >= seuil)) ? .9 : .32;
  blocs[i].style.setProperty("--niveau", `${valeur}%`);
}
// Le signe % est plus petit que le nombre, mais le texte reste « 34 % ».
function texteBac(id, valeur, sous) {
  const [, n, unite] = valeur.match(/^([\d\s.,]*\d)?(.*)$/);
  $(`#${id}-total`).replaceChildren(n ?? "", el("small", {}, unite));
  $(`#${id}-${id === "net" ? "sous" : "detail"}`).textContent = sous;
}
let secondeVue = null;
function avancerTerrain(m) {
  const s = relief.socles[CPU], n = m.historique.cpu.length;
  s.mode = jourVu() ? "groupes" : "terrain";
  s.recul = passe === null ? 0 : n - 1 - passe;
  if (m === secondeVue) return;
  secondeVue = m;
  relief.pousserRangee(CPU, m.cpu.coeurs, m.historique.cpu.slice(0, -1));
}

function dessinerBacs(m) {
  // En remontant le temps, processeur et mémoire reprennent leur niveau d'alors.
  const cpu = passe === null ? m.cpu.total : m.historique.cpu[passe], ram = passe === null ? m.ram.pourcentage : m.historique.ram[passe];
  avancerTerrain(m);
  niveau(CPU, cpu);
  niveau(RAM, ram);
  const externe = externeVu(), plein = externe ? remplissage(externe) : m.disque.pourcentage;
  niveau(DISQUE, plein);
  if (m.batterie) niveau(BATTERIE, m.batterie.pourcentage);
  const chaleur = ["", "Légèrement chaud", "Chaud, vitesse réduite", "Très chaud, vitesse réduite"][m.thermique ?? 0];
  texteBac("cpu", pct(cpu), chaleur || (m.gpu != null ? `Graphismes ${pct(m.gpu)}` : `${m.cpu.coeurs.length} cœurs`));
  texteBac("ram", pct(ram), `${memoire(m.ram.total * ram / 100)} sur ${memoire(m.ram.total)}`);
  texteBac("disque", pct(plein), `${octets((externe ?? m.disque).disponible)} libres`);
  $(".bac[data-cle=disque] .nom").textContent = externe?.nom ?? "Stockage";
  if (m.batterie) texteBac("bat", pct(m.batterie.pourcentage), etatBatterie(m.batterie));
  if (jourVu()) niveauMoment();
  if (dechargeVue()) niveauDecharge();

  // Une houle parcourt les pions : la batterie se charge, le disque travaille, la mémoire sature.
  relief.socles[RAM].agitation = { elevee: .6, critique: 1.4 }[m.ram.pression] ?? 0;
  relief.socles[DISQUE].agitation = Math.min(1.2, (m.disque.lecture + m.disque.ecriture) / 1.5e8);
  relief.socles[BATTERIE].agitation = m.batterie?.secteur && m.batterie.pourcentage < 100 ? 1 : 0;
}

function dessiner(m) {
  derniere = m;
  voyant($(".voyant"), m.verdict.niveau);
  $(".verdict h1").textContent = m.verdict.titre;
  $(".verdict p").textContent = $(".verdict p").title = m.verdict.detail;
  if (prete !== m.version_prete) { prete = m.version_prete; nommerMaj(); }
  suivreExternes(m.externes);
  $("[data-epoque=batterie]").hidden = !m.batterie;
  if (!m.batterie && epoque === "batterie") choisirEpoque("jour");
  dessinerBacs(m);
  groupesProcessus(m);

  if (ouvert === "cpu") $("#cpu-coeurs").textContent = `Le relief montre vos ${m.cpu.coeurs.length} cœurs, du premier à gauche au dernier à droite. Chaque rangée est une seconde, la plus récente devant.`;
  if (ouvert === "cpu") { listeProcessus($("#procs-cpu"), m.applications.cpu, "cpu", CPU); dessinerSuivis(m.suivi); }
  if (ouvert === "ram") {
    listeProcessus($("#procs-ram"), m.applications.memoire, "memoire", RAM);
    const r = m.ram, parts = [["var(--braise)", "Applications", r.app], ["var(--givre)", "Système", r.reservee], ["var(--bleu)", "Compressée", r.compressee], ["rgb(255 255 255 / .16)", "Libre ou en réserve", Math.max(0, r.total - r.utilisee)]];
    const barre = $("#ram-parts");
    if (!barre.childElementCount) for (const [c] of parts) { const i = el("i"); i.style.background = c; barre.append(i); }
    parts.forEach(([, , v], i) => (barre.children[i].style.flexGrow = v / r.total));
    barre.setAttribute("aria-label", parts.map(([, n, v]) => `${n} ${memoire(v)}`).join(", "));
    legende($("#ram-legende"), [...parts.map(([c, n, v]) => [c, n, memoire(v)]), [null, "État", LIBELLES_PRESSION[r.pression]]]);
  }
  if (ouvert === "disque") {
    const d = m.disque;
    legende($("#disque-legende"), [[null, "Libre", octets(d.disponible)], [null, "Utilisé", octets(d.utilise)], [null, "Capacité", octets(d.total)], [null, "Lecture", debit(d.lecture)], [null, "Écriture", debit(d.ecriture)], ...externes.slice(0, 2).map((x) => [null, x.nom, `${octets(x.disponible)} libres`])]);
  }
  if (ouvert === "batterie" && m.batterie) {
    const b = m.batterie;
    legende($("#bat-legende"), [[null, "État", etatBatterie(b)], [null, b.watts > 0 ? "Charge" : "Consommation", b.watts ? `${nombre(Math.abs(b.watts), 1)} W` : null],
      [null, "Température", b.temperature ? `${nombre(b.temperature)} °C` : null], [null, "Cycles de charge", b.cycles], [null, "Santé", fiche?.sante_batterie ? pct(fiche.sante_batterie) : null]]);
    if (!fiche) api().machine().then((f) => (fiche ??= f));
    $("#bat-partage").hidden = !b.partage?.apps.length;
    if (b.partage) listeProcessus($("#procs-bat"), [...b.partage.apps.slice(0, 4), { nom: MACOS, watts: b.partage.systeme }], "watts", BATTERIE);
  }
  if (vue === "stockage") dessinerStockage(m);
  if (vue === "machine") dessinerFiche(m);
  if (vue === "bilan" && performance.now() - { jour: journeeLue, semaine: bilanLu, batterie: dechargesLues }[epoque] > 60000) lireEpoque();
  ecrireTemps(m);
}

// --- Le fil du temps ------------------------------------------------------------------
const DUREE = 120, toile = $("#courbes"), temps = $("#temps");
const style = getComputedStyle(document.documentElement), teinte = (n) => style.getPropertyValue(n).trim();
const T = { glace: teinte("--glace"), ram: teinte("--t-ram"), envoye: teinte("--t-envoye"), encre: teinte("--encre"), encre2: teinte("--encre2"), trait: teinte("--trait"), braise: teinte("--braise") };
let maxReseau = 1e5;
const zonesTemps = () => { const L = toile.clientWidth, a = (L - 28) * .6; return [[0, a], [a + 28, L]]; };

function dessinerTemps() {
  const m = derniere;
  if (!m) return;
  const { c, H } = preparer(toile), h = m.historique, n = h.cpu.length;
  // Le dernier point entre par la droite pendant la seconde qui suit sa mesure.
  const retard = immobile.matches ? 0 : 1 - Math.min(1, (performance.now() - recueA) / 1000);
  const cible = Math.max(1e5, ...h.recu, ...h.envoye) * 1.1;
  maxReseau += (cible - maxReseau) * .08;
  const xs = ([g, d], i) => d - 3 - (n - 1 - i - retard) * (d - g) / (DUREE - 1);
  zonesTemps().forEach((z, k) => {
    c.save(); c.beginPath(); c.rect(z[0], 0, z[1] - z[0], H); c.clip();
    // Une colonne par seconde, ou toutes les deux secondes quand la place manque. Le rang suit la mesure, pas l'écran.
    const saut = (z[1] - z[0]) / DUREE < 4.2 ? 2 : 1, series = (nom, max) => h[nom].map((v, i) => [xs(z, i), v / max]).filter((_, i) => !((recueTour + DUREE * 2 - n + 1 + i) % saut));
    if (k === 0) { colonnesDePoints(c, series("cpu", 100), H, H); ligneDePoints(c, series("ram", 100), H, H, T.ram); }
    else {  // reçu vers le haut, envoyé vers le bas, à la même échelle
      const mi = H / 2;
      colonnesDePoints(c, series("recu", maxReseau), mi, mi, { couleur: () => T.glace });
      colonnesDePoints(c, series("envoye", maxReseau), mi, mi, { couleur: () => T.envoye, sens: -1 });
    }
    if (passe !== null) repere(c, xs(z, passe), 0, H, T.encre);
    c.restore();
  });
}
function ecrireTemps(m) {
  const h = m.historique, i = passe ?? h.cpu.length - 1;
  $("#h-cpu").textContent = pct(h.cpu[i]); $("#h-ram").textContent = pct(h.ram[i]);
  $("#h-recu").textContent = debit(h.recu[i]); $("#h-envoye").textContent = debit(h.envoye[i]);
  temps.classList.toggle("passe", passe !== null);
  const age = h.cpu.length - 1 - i;
  $("#h-quand").textContent = passe === null ? "Glissez sur les courbes pour revenir en arrière" : age ? `Il y a ${age} s` : "Maintenant";
}
temps.addEventListener("pointermove", (e) => {
  if (!derniere) return;
  const r = toile.getBoundingClientRect(), x = e.clientX - r.left, n = derniere.historique.cpu.length;
  const z = zonesTemps().find(([g, d]) => x >= g && x <= d);
  if (!z) return;
  const i = Math.round(n - 1 - (z[1] - x) / (z[1] - z[0]) * (DUREE - 1));
  passe = i >= 0 ? Math.min(n - 1, i) : null;
  relief.reveiller();
  dessinerBacs(derniere); ecrireTemps(derniere);
});
temps.addEventListener("pointerleave", () => { passe = null; relief.reveiller(); if (derniere) { dessinerBacs(derniere); ecrireTemps(derniere); } });

// --- Stockage ----------------------------------------------------------------------------
// Le socle du stockage montre les emplacements, les plus grosses applications,
// ou ce qui a grossi dans la semaine.
let groupesLieux = [];
function groupesDisque() {
  const plus = vue === "bilan" && bilan?.croissance?.plus;
  if (plus?.length) {
    const total = plus.reduce((s, p) => s + p.octets, 0);
    return relief.definirGroupes(DISQUE, plus.map((p) => ({ id: p.id, nom: p.nom, valeur: `+${octets(p.octets)}`, titre: p.nom, detail: `${octets(p.octets)} de plus`, part: p.octets / total * .5 })));
  }
  if (vue !== "applications") return relief.definirGroupes(DISQUE, externeVu() ? groupesExternes() : groupesLieux);
  const grosses = [...(apps ?? [])].filter((a) => a.octets).sort((a, b) => b.octets - a.octets), total = grosses.reduce((s, a) => s + a.octets, 0);
  relief.definirGroupes(DISQUE, grosses.slice(0, 10).map((a) => ({ id: a.id, nom: a.nom, valeur: octets(a.octets), titre: a.nom, detail: octets(a.octets), part: a.octets / total * .5 })));
}
$("#vers-stockage").onclick = () => choisir($("#t-stockage"), true);
function dessinerStockage(m) {
  if (dessinerExterne()) return;
  const d = m.disque;
  $("#st-titre").textContent = `${octets(d.disponible)} libres`;
  $("#st-detail").textContent = `${octets(d.utilise)} utilisés sur ${octets(d.total)}.` +
    (d.purgeable > 1e9 ? ` macOS peut récupérer seul ${octets(d.purgeable)}, déjà comptés comme libres.` : "");
}

// La même analyse sert à l'onglet Stockage et au bilan.
const boutonsAnalyse = [$("#analyser"), $("#bi-analyser")];
let analyseEnCours = false;
const noter = (texte) => { for (const n of [$("#st-note"), $("#bi-note")]) n.textContent = texte; };
for (const b of boutonsAnalyse) b.onclick = analyser;
async function analyser() {
  analyseEnCours = true;
  for (const b of boutonsAnalyse) { b.disabled = true; b.textContent = "Analyse…"; }
  await api().analyser();
  for (;;) {
    const e = await api().etat_analyse();
    if (e.etat === "en_cours") {
      noter(e.dossier ? `Lecture : ${e.dossier}…` : "Lecture…");
      relief.onde(DISQUE, .5);
      await new Promise((r) => setTimeout(r, 400));
      continue;
    }
    if (e.etat === "fini") resultatAnalyse(e);
    else noter(`L'analyse s'est arrêtée : ${e.message}. Relancez-la.`);
    analyseEnCours = false;
    if (e.etat === "fini" && bilan) lireBilan();
    break;
  }
  for (const b of boutonsAnalyse) { b.textContent = "Relancer l'analyse"; b.disabled = false; }
}

function resultatAnalyse(e) {
  $("#st-note").textContent = e.illisibles
    ? `${nombre(e.illisibles)} dossiers protégés par macOS n'ont pas pu être lus. Pour les inclure, donnez à Vigie l'accès complet au disque dans Réglages Système, Confidentialité et sécurité.`
    : "Analyse terminée.";
  $("#st-resultat").hidden = false;
  const lignes = [...e.dossiers, { nom: "macOS et le reste", octets: e.reste }];
  groupesLieux = groupesDe(lignes, derniere.disque.total);
  groupesDisque();
  dessinerLieux($("#lieux"), lignes);
  dessinerFichiers($("#fichiers"), e.fichiers, "Aucun fichier de plus de 200 Mo dans vos dossiers.");
}

const groupesDe = (lignes, total) => lignes.filter((d) => d.octets > total / 500).map((d) => ({
  id: d.nom, nom: d.nom, valeur: octets(d.octets), titre: d.nom, detail: `${octets(d.octets)}, soit ${pct(100 * d.octets / total)} du disque`, part: d.octets / total }));

function dessinerLieux(ul, lignes) {
  const max = Math.max(1, ...lignes.map((d) => d.octets));
  ul.replaceChildren(...lignes.map((d) => {
    const i = el("i");
    const li = lier(el("li", {}, el("span", { title: d.nom }, d.nom), el("div", { class: "trait" }, i), el("b", {}, d.bloque ? "Accès refusé" : octets(d.octets))), `${DISQUE}:${d.nom}`);
    i.style.width = "0";
    requestAnimationFrame(() => requestAnimationFrame(() => (i.style.width = `${100 * d.octets / max}%`)));
    return li;
  }));
}

function dessinerFichiers(ul, fichiers, vide, jetables = true) {
  if (!fichiers.length) return ul.replaceChildren(el("li", {}, vide));
  ul.replaceChildren(...fichiers.map((f) => {
    const li = el("li", {},
      el("div", {}, el("span", {}, f.nom), el("small", {}, `${f.lieu}, modifié le ${new Date(f.date * 1000).toLocaleDateString("fr-FR")}`)),
      el("b", {}, octets(f.octets)),
      el("div", {},
        el("button", { class: "discret", onclick: () => api().montrer(f.id) }, "Voir"),
        ...(jetables ? [el("button", { class: "discret", onclick: async () => {
          if (!await confirmer("Mettre ce fichier à la corbeille ?", `« ${f.nom} » pourra être récupéré tant que la corbeille n'est pas vidée.`, "Mettre à la corbeille")) return;
          const r = await api().mettre_corbeille(f.id);
          dire(r.message);
          if (r.ok) { fichiers.splice(fichiers.indexOf(f), 1); li.remove(); }
        } }, "Corbeille")] : [])));
    return li;
  }));
}

// --- Bilan des 7 derniers jours -----------------------------------------------------------
let bilan = null, bilanLu = -1e9;
const iconesBilan = new Map();  // nom: adresse de l'image, ou null
const leJour = (s) => new Date(s * 1000).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });

async function lireBilan() {
  bilanLu = performance.now();
  bilan = await api().bilan();
  dessinerBilan();
}
$("#bi-lundi").onchange = (e) => api().regler("lundi", e.target.checked);

function dessinerBilan() {
  const b = bilan, d = b.disque, jour = (j) => new Date(`${j.date}T12:00`), premier = b.jours.find((j) => j.suivi) ?? b.jours.at(-1);
  const texte = (j) => jour(j).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });
  $("#bi-lundi").checked = b.lundi;
  $("#bi-titre").textContent = d === null ? "Vos 7 derniers jours" : Math.abs(d) < 1e9 ? "Disque stable" : d > 0 ? `${octets(d)} de plus sur le disque` : `${octets(-d)} libérés sur le disque`;
  $("#bi-detail").textContent = b.complet ? `Du ${texte(b.jours[0])} au ${texte(b.jours.at(-1))}.` : `Depuis le ${texte(premier)}. Le bilan couvrira 7 jours quand Vigie aura tourné une semaine.`;

  const chiffres = [["Reçu", octets(b.recu), b.avant && octets(b.avant.recu)], ["Envoyé", octets(b.envoye), b.avant && octets(b.avant.envoye)],
    ["Autonomie réelle", b.autonomie && duree(b.autonomie)], ["Temps suivi par Vigie", heures(b.suivi), b.avant && heures(b.avant.suivi)]].filter(([, v]) => v);
  $("#bi-chiffres").replaceChildren(...chiffres.map(([nom, valeur, avant]) =>
    el("div", {}, el("dt", {}, nom), el("dd", {}, valeur, ...(avant ? [el("small", {}, `${avant} la semaine d'avant`)] : [])))));

  dessinerJours(b.jours, jour);
  dessinerCroissance(b.croissance);
  const max = Math.max(1, ...b.applications.map((a) => a.part));
  $("#bi-apps").replaceChildren(...b.applications.map((a) => {
    const barre = el("i"), li = el("li", {}, icone(a.nom),
      el("div", {}, el("span", {}, a.nom), el("small", {}, `${dureeCourte(a.travail)} à plein régime, ${memoire(a.memoire)} de mémoire`)),
      el("div", { class: "trait" }, barre), el("b", {}, a.part < 1 ? "< 1\u202f%" : pct(a.part)));
    barre.style.width = `${100 * a.part / max}%`;
    return li;
  }));
  if (!b.applications.length) $("#bi-apps").replaceChildren(el("li", { class: "vide" }, "Les premières applications apparaissent après quelques minutes."));
  groupesDisque();
}
const heures = (s) => (s < 36e3 ? duree(s) : `${nombre(s / 3600)} h`);
const dureeCourte = (s) => (s < 60 ? "Moins d'une minute" : duree(s));

function dessinerJours(jours, jour) {
  const max = Math.max(1, ...jours.map((j) => j.travail ?? 0)), ol = $("#bi-jours");
  jours.forEach((j, i) => {
    const li = ol.children[i] ?? ol.appendChild(el("li", {}, el("div", {}, el("b"), el("i")), el("span")));
    const dernier = i === jours.length - 1, long = jour(j).toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
    li.classList.toggle("rien", !j.suivi);
    $("b", li).textContent = j.travail >= 60 ? duree(j.travail) : j.suivi ? "0" : "";
    $("span", li).textContent = dernier ? "Auj." : jour(j).toLocaleDateString("fr-FR", { weekday: "short" }).replace(/^./, (c) => c.toUpperCase());
    requestAnimationFrame(() => ($("i", li).style.height = `${66 * (j.travail ?? 0) / max}px`));
    const lignes = !j.suivi ? ["Vigie ne tournait pas"] : [`${dureeCourte(j.travail)} à plein régime`, `Suivi pendant ${duree(j.suivi)}`, `Reçu ${octets(j.recu)}, envoyé ${octets(j.envoye)}`,
      j.disque === null || Math.abs(j.disque) < 1e8 ? "" : `Disque : ${j.disque > 0 ? "+" : "−"}${octets(Math.abs(j.disque))}`];
    const detail = [long, ...lignes.filter(Boolean)];
    li.setAttribute("aria-label", detail.join(", "));
    li.onpointermove = (e) => montrerBulle(detail.join("\n"), e);
    li.onpointerleave = () => ($("#bulle").hidden = true);
  });
}

function dessinerCroissance(c) {
  $("#bi-analyser").textContent = analyseEnCours ? "Analyse…" : c ? "Mesurer à nouveau" : "Mesurer les dossiers";
  if (!analyseEnCours) {
    $("#bi-note").textContent = !c ? "Vigie doit d'abord mesurer vos dossiers. macOS vous demandera l'accès au Bureau, aux Documents et aux Téléchargements. Rien n'est envoyé hors de ce Mac."
      : c.compare ? `Entre le ${leJour(c.depuis)} et le ${leJour(c.date)}.` + (c.libere ? ` ${octets(c.libere)} libérés ailleurs : ${c.moins.join(", ")}.` : "")
      : `Fichiers créés dans les 7 jours avant le ${leJour(c.date)}. Dès la prochaine analyse, un autre jour, Vigie comparera la taille des dossiers.`;
  }
  $("#bi-plus").replaceChildren(...(c?.plus ?? []).map((p) => lier(el("li", {},
    el("div", {}, el("span", {}, p.nom), el("small", {}, p.lieu)), el("b", {}, `+${octets(p.octets)}`),
    el("button", { class: "discret", "aria-label": `Voir ${p.nom} dans le Finder`, onclick: async () => { if (!await api().montrer_bilan(p.id)) dire("Ce dossier n'est plus à cet endroit."); } }, "Voir")), `${DISQUE}:${p.id}`)));
  if (c && !c.plus.length) $("#bi-plus").replaceChildren(el("li", {}, "Rien n'a grossi de plus de 100 Mo."));
}

// Une image, ou l'initiale pour ce qui n'est pas une application.
function icone(nom) {
  const carre = el("i", {}, nom[0].toUpperCase());
  const poser = (adresse) => { if (adresse) { const image = el("img", { alt: "" }); image.src = adresse; carre.replaceWith(image); } };
  if (iconesBilan.get(nom)) { const image = el("img", { alt: "" }); image.src = iconesBilan.get(nom); return image; }
  if (!iconesBilan.has(nom)) api().icone_bilan(nom).then((a) => { iconesBilan.set(nom, a); poser(a); });
  return carre;
}

// --- Applications ------------------------------------------------------------------------
let apps = null, tri = "octets";
const lignesApps = new Map(), OUBLIEE = 180 * 86400;
const age = (a) => Date.now() / 1000 - a.ouverte;
function depuis(s) {
  const j = Math.floor(s / 86400), n = j < 60 ? j : j < 730 ? Math.floor(j / 30.4) : Math.floor(j / 365);
  return j < 1 ? "aujourd'hui" : j < 2 ? "hier" : `il y a ${n} ${j < 60 ? "jours" : j < 730 ? "mois" : "ans"}`;
}

async function lireApplications() {
  const b = $("#ap-relire");
  b.disabled = true;
  apps ??= [];
  await api().lister_applications();
  for (;;) {
    const e = await api().etat_applications();
    // Pendant la lecture, l'ordre reste alphabétique : la liste ne saute pas sous la souris.
    const fini = e.etat === "fini", lues = e.apps.filter((a) => a.octets !== null).length;
    apps = e.apps;
    dessinerApplications(!fini);
    if (fini) break;
    $("#ap-detail").textContent = apps.length ? `Mesure de la taille : ${lues} sur ${apps.length}…` : "Lecture en cours…";
    await new Promise((r) => setTimeout(r, 400));
  }
  b.disabled = false;
}
$("#ap-relire").onclick = lireApplications;
$("#ap-chercher").oninput = () => dessinerApplications();
document.querySelectorAll("#ap-tri button").forEach((b) => (b.onclick = () => {
  tri = b.dataset.tri;
  document.querySelectorAll("#ap-tri button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  dessinerApplications();
}));

// Les icônes ne sont lues que pour les lignes qui arrivent à l'écran.
const veille = new IntersectionObserver((vues) => vues.forEach(async (v) => {
  if (!v.isIntersecting) return;
  veille.unobserve(v.target);
  const adresse = await api().icone_application(v.target.dataset.app);
  if (adresse) { const image = el("img", { alt: "" }); image.src = adresse; $("i", v.target)?.replaceWith(image); }
}));

function ligneApplication(a) {
  const l = lier(el("li", { "data-app": a.id }, el("i"),
    el("div", {}, el("span", {}, a.nom), el("small")), el("b"),
    el("button", { class: "discret", "aria-label": `Désinstaller ${a.nom}`, onclick: () => desinstaller(a.id) }, "Désinstaller")), `${DISQUE}:${a.id}`);
  veille.observe(l);
  return l;
}
function dessinerApplications(enCours = false) {
  const sans = (t) => t.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase(), cherche = sans($("#ap-chercher").value.trim());
  const parNom = (a, b) => a.nom.localeCompare(b.nom, "fr"), ordre = enCours ? "nom" : tri;
  // « Oubliées » : la plus ancienne ouverture d'abord, puis celles que macOS n'a jamais vues ouvertes.
  const liste = apps.filter((a) => sans(a.nom).includes(cherche)).sort((a, b) =>
    (ordre === "octets" ? b.octets - a.octets : ordre === "ouverte" ? (a.ouverte ?? 1e12) - (b.ouverte ?? 1e12) : 0) || parNom(a, b));
  const connues = new Set(apps.map((a) => a.nom + a.id));
  for (const [cle] of lignesApps) if (!connues.has(cle)) lignesApps.delete(cle);
  $("#ap-liste").replaceChildren(...liste.map((a) => {
    const cle = a.nom + a.id;
    if (!lignesApps.has(cle)) lignesApps.set(cle, ligneApplication(a));
    const l = lignesApps.get(cle), sous = $("small", l), oubliee = a.ouverte && age(a) > OUBLIEE;
    sous.textContent = [a.version && `Version ${a.version}`, a.ouverte ? `${oubliee ? "pas ouverte depuis" : "ouverte"} ${oubliee ? depuis(age(a)).slice(7) : depuis(age(a))}` : "date d'ouverture inconnue"].filter(Boolean).join(", ").replace(/^./, (c) => c.toUpperCase());
    sous.classList.toggle("oubliee", !!oubliee);
    $("b", l).textContent = a.octets === null ? "…" : octets(a.octets);
    $("button", l).disabled = enCours;
    return l;
  }));
  $("#ap-vide").hidden = !!liste.length || enCours;
  if (enCours) return;
  const oubliees = apps.filter((a) => a.ouverte && age(a) > OUBLIEE), somme = (l) => octets(l.reduce((s, a) => s + a.octets, 0));
  $("#ap-titre").textContent = apps.length ? `${somme(apps)} d'applications` : "Aucune application";
  $("#ap-detail").textContent = oubliees.length
    ? `${oubliees.length > 1 ? `${oubliees.length} n'ont pas été ouvertes` : "Une seule n'a pas été ouverte"} depuis plus de 6 mois : ${somme(oubliees)}.`
    : `${nombre(apps.length)} installées. Celles de macOS ne sont pas listées.`;
  if (vue === "applications") groupesDisque();
}

async function desinstaller(id) {
  const a = apps.find((x) => x.id === id), f = await api().fichiers_associes(id);
  if (!a || !f) return dire("Cette application n'est plus à cet endroit. Actualisez la liste.");
  const choix = [
    { cle: "traces", titre: `Caches et réglages, ${octets(f.traces.octets)}`, detail: f.traces.lieux.join(", "), coche: true },
    { cle: "donnees", titre: `Ses données, ${octets(f.donnees.octets)}`, detail: `Elles peuvent contenir votre travail. ${f.donnees.lieux.join(", ")}`, coche: false },
  ].filter((c) => f[c.cle].lieux.length);
  const r = await confirmer(`Désinstaller ${a.nom} ?`, `L'application (${octets(a.octets)}) ira à la corbeille. Vous pourrez l'en ressortir tant que la corbeille n'est pas vidée.`, "Désinstaller", choix);
  if (!r) return;
  const l = lignesApps.get(a.nom + a.id), b = $("button", l);
  b.disabled = true;
  b.textContent = "En cours…";
  const e = await api().desinstaller(id, !!r.traces, !!r.donnees);
  b.disabled = false;
  b.textContent = "Désinstaller";
  if (!e.ok) return dire(e.message);
  dire(`${e.nom} est à la corbeille. Videz-la pour récupérer ${octets(e.octets)}.` + (e.restes ? ` ${e.restes} éléments associés n'ont pas pu être déplacés.` : ""));
  apps = apps.filter((x) => x.id !== id);
  l.classList.add("partie");
  setTimeout(() => dessinerApplications(), 300);
}

// --- Fiche ---------------------------------------------------------------------------------
async function dessinerFiche(m) {
  fiche ??= await api().machine();
  if (!fiche) { $("#fiche").replaceChildren(el("dt", {}, "Lecture en cours…"), el("dd", {}, "")); return; }
  const f = fiche, b = m.batterie, coeurs = f.coeurs_performance
    ? `${f.coeurs} (${f.coeurs_performance} performance, ${f.coeurs_efficacite} efficacité)` : f.coeurs;
  $("#m-titre").textContent = f.modele ?? "Ce Mac";
  const lignes = [["Système", f.systeme], ["Puce", f.puce], ["Cœurs du processeur", coeurs], ["Cœurs graphiques", f.coeurs_gpu],
    ["Mémoire installée", memoire(m.ram.total)], ["Mémoire d'échange utilisée", memoire(m.ram.echange)], ["Stockage", octets(m.disque.total)],
    ["Santé de la batterie", f.sante_batterie && `${pct(f.sante_batterie)} de la capacité d'origine`], ["Cycles de charge", b?.cycles],
    ...(f.ecrans ?? []).map((e) => ["Écran", [e.nom, e.resolution].filter(Boolean).join(", ")]),
    ["Allumé depuis", duree(m.allume_depuis)], ["Version de Vigie", version], ["Identifiant du modèle", f.identifiant], ["Numéro de série", f.serie]];
  const dl = $("#fiche"), texte = lignes.filter(([, v]) => v != null && v !== "" && v !== false);
  // Ne remplace que ce qui change, pour ne pas perdre une sélection en cours de copie.
  if (dl.childElementCount !== texte.length * 2) dl.replaceChildren(...texte.flatMap(([k]) => [el("dt", {}, k), el("dd")]));
  texte.forEach(([, v], i) => { const dd = dl.children[i * 2 + 1]; if (dd.textContent !== String(v)) dd.textContent = v; });
}

// --- Mise à jour ------------------------------------------------------------------------------
const bouton = $("#maj"), nouveautes = $("#nouveautes");
function nommerMaj() {
  if (!bouton.disabled) bouton.textContent = prete ? `Installer la ${prete}` : "Mettre à jour";
  bouton.classList.toggle("prete", !!prete);
}
async function installer() {
  nouveautes.close();
  bouton.disabled = true;
  bouton.textContent = "Mise à jour…";
  // En cas de succès, l'installateur ferme et rouvre l'app : la réponse n'arrive jamais.
  try { dire((await api().mettre_a_jour()).message); }
  finally { bouton.disabled = false; nommerMaj(); }
}
// Appelée aussi par Vigie, depuis la bulle et le menu : ce que changent les versions publiées.
async function montrerVersion() {
  const liste = await api().nouveautes();
  if (!liste.length || bouton.disabled || $("dialog[open]")) return;
  $("h2", nouveautes).textContent = `Vigie ${liste[0].version} est prête`;
  $("p", nouveautes).textContent = "Vos réglages sont conservés. Vigie se ferme et se rouvre seule.";
  $("section", nouveautes).replaceChildren(...liste.flatMap((n) => [
    ...(liste.length > 1 ? [el("h3", {}, `Version ${n.version}`)] : []),
    el("ul", {}, ...n.points.map((p) => el("li", {}, p)))]));
  nouveautes.showModal();
}
const [plusTard, oui] = nouveautes.querySelectorAll("button");
plusTard.onclick = () => nouveautes.close();
oui.onclick = installer;
bouton.onclick = () => (prete ? montrerVersion() : installer());
async function lireVersion() {
  if (version || !window.pywebview?.api?.version) return;
  const v = await api().version();
  version = v.version;
  if (v.vient_de_changer) dire(`Vigie ${v.version} est installée. ${v.nouveau}`.trim());
}

// --- Départ -----------------------------------------------------------------------------------
const caseWidget = $("#voir-widget");
caseWidget.onchange = () => api().epingler(caseWidget.checked);
let iconeSignalee = false;
async function lirePreferences() {
  if (!window.pywebview?.api?.preferences) return;
  const p = await api().preferences();
  caseWidget.checked = p.epingle;
  if (p.icone_visible !== false || iconeSignalee) return;
  iconeSignalee = true;
  dire("macOS cache l'icône de Vigie, faute de place dans la barre des menus. Retirez une autre icône pour la voir.");
}
setTimeout(lirePreferences, 20000);  // le temps de savoir si l'icône est vraiment cachée
for (const f of [lireVersion, lirePreferences]) { f(); window.addEventListener("pywebviewready", f); }
window.addEventListener("focus", lirePreferences);

const mesurerPages = () => { scene.style.setProperty("--bacs", `${largeurPages()}px`); relief.reveiller(); };
new ResizeObserver(mesurerPages).observe(scene);
mesurerPages();
classer();
suivre((m) => { if (derniere !== m) { recueA = performance.now(); recueTour++; } dessiner(m); });
