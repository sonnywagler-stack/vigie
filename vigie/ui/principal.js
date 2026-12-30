const api = () => window.pywebview.api;
const CLES = ["cpu", "ram", "disque", "batterie", "net"];
const [CPU, RAM, DISQUE, BATTERIE, NET] = CLES.keys();
const TEXTE = 150;  // hauteur réservée aux chiffres en bas de chaque réservoir
let vue = "direct", ouvert = null, survole = null, vise = null;
let derniere = null, recueA = 0, passe = null, fiche = null, version = null;

const scene = $("#scene"), blocs = CLES.map((c) => $(`.bac[data-cle=${c}]`));
const eau = new Liquide($("#eau"), { bacs: CLES, zone: TEXTE, marge: 24 });
CLES.forEach((c, i) => { blocs[i].style.setProperty("--c1", LIQUIDES[c][0]); blocs[i].style.setProperty("--c2", LIQUIDES[c][1]); });
const niveaux = [0, 0, 0, 0, 0];
const verre = CLES.map(() => ({ x: { p: 0, v: 0 }, l: { p: 0, v: 0 }, a: { p: 0, v: 0 } }));

// --- Disposition ---------------------------------------------------------------
// Une vue, c'est une place pour chaque réservoir. Des ressorts font le trajet.
const largeurPages = () => Math.round(Math.max(230, scene.clientWidth * .33));

function places() {
  const L = scene.clientWidth, G = largeurPages(), presents = CLES.slice(0, derniere && !derniere.batterie ? 3 : 4);
  const sortie = CLES.map((_, i) => ({ x: i < DISQUE ? 0 : G, l: 0, a: 0 }));
  if (vue === "direct" || vue === "machine") {
    const total = vue === "direct" ? L : G, vide = vue === "direct" ? 12 : 6;
    const poids = presents.map((c, i) => (vue === "machine" ? 1 : ouvert === c ? 3.6 : ouvert ? .66 : 1) * (vue === "direct" && survole === i && ouvert !== c ? 1.09 : 1));
    const unite = (total - vide * (presents.length - 1)) / poids.reduce((a, b) => a + b, 0);
    let x = 0;
    presents.forEach((_, i) => { sortie[i] = { x, l: poids[i] * unite, a: 1 }; x += poids[i] * unite + vide; });
    sortie[NET].x = total;
  } else {
    sortie[vue === "nettoyage" ? NET : DISQUE] = { x: 0, l: G, a: 1 };
  }
  return sortie;
}

let pose = false;
eau.avant = (dt) => {
  const H = scene.clientHeight;
  places().forEach((c, i) => {
    const r = verre[i], b = eau.bacs[i], avantL = r.l.p;
    if (!pose) { r.x.p = c.x; r.l.p = c.l; r.a.p = c.a; }
    ressort(r.x, c.x, dt); ressort(r.l, c.l, dt); ressort(r.a, c.a, dt, 130, 24);
    b.x = r.x.p; b.l = Math.max(0, r.l.p); b.h = H; b.opacite = Math.max(0, Math.min(1, r.a.p));
    const elan = (r.l.p - avantL) / Math.max(dt, .001);  // élargir un réservoir fait tanguer son contenu
    if (pose && Math.abs(elan) > 30) {
      eau.reveiller(900);
      for (let j = 0; j < COLS; j++) b.vitesse[j] += (j / COLS - .5) * elan * dt * .0036;
    }
    const s = blocs[i].style;
    s.transform = `translateX(${b.x.toFixed(1)}px)`; s.width = `${b.l.toFixed(1)}px`; s.opacity = b.opacite.toFixed(2);
    s.visibility = b.opacite < .02 ? "hidden" : "visible";
    const detail = ouvert === CLES[i] && vue === "direct" ? 290 : 0;
    b.zoneGouttes = c.a && c.l > 150 ? { x: b.x + 12, y: 12, l: b.l - 24 - detail, h: H - TEXTE - 12 } : null;
  });
  pose = true;
  glisser(dt);
};

function classer() {
  CLES.forEach((c, i) => {
    const moi = vue === "direct" && ouvert === c;
    blocs[i].classList.toggle("ouvert", moi);
    blocs[i].classList.toggle("serre", vue === "direct" && ouvert !== null && !moi);
    const prise = $(".prise", blocs[i]);
    if (prise) { prise.setAttribute("aria-expanded", moi); prise.tabIndex = vue === "direct" ? 0 : -1; }
  });
  scene.classList.toggle("mini", vue === "machine");
  eau.reveiller(2200);
}
function ouvrirBac(cle) { ouvert = ouvert === cle ? null : cle; classer(); if (derniere) dessiner(derniere); }
function montrerOnglet(nom) { choisir($(`#t-${nom}`)); }
// Appelée par le panneau : montre directement le réservoir demandé.
function montrerBac(cle) { choisir($("#t-direct")); ouvert = cle; classer(); if (derniere) dessiner(derniere); }

blocs.forEach((b, i) => {
  const prise = $(".prise", b);
  if (!prise) return;
  // Au clavier (detail nul), le dernier geste de souris ne compte pas.
  prise.onclick = (e) => { if (vue === "direct" && (!e.detail || !aGlisse)) ouvrirBac(CLES[i]); };
  b.addEventListener("pointerenter", () => { survole = i; });
  b.addEventListener("pointerleave", () => { if (survole === i) survole = null; });
});
addEventListener("keydown", (e) => { if (e.key === "Escape" && ouvert && !$("#confirmer").open) ouvrirBac(ouvert); });

// --- Onglets -------------------------------------------------------------------
const onglets = [...document.querySelectorAll("[role=tab]")];
const gauche = { p: 3, v: 0 }, droite = { p: 80, v: 0 };
let glissPose = false;
function glisser(dt) {  // les deux bords ont des ressorts différents : la pastille s'étire
  const o = onglets.find((t) => t.getAttribute("aria-selected") === "true"), g = o.offsetLeft, d = g + o.offsetWidth;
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
  if (vue === "bilan") lireBilan();
  gouttesDisque();
  if (derniere) dessiner(derniere);
}
onglets.forEach((o, i) => {
  o.onclick = () => choisir(o);
  o.onkeydown = (e) => {
    const pas = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (pas) choisir(onglets[(i + pas + onglets.length) % onglets.length], true);
  };
});

// --- Souris : vagues, gouttes à attraper, bulle d'information ------------------
let aGlisse = false, tenue = null;
const position = (e) => { const r = scene.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
const surPanneau = (e) => e.target.closest?.(".detail, .page");

scene.addEventListener("pointermove", (e) => {
  const [x, y] = position(e);
  if (surPanneau(e) && !tenue) { eau.sortir(); scene.classList.remove("dessus"); return; }
  if (tenue) {
    const dt = Math.max(.008, (e.timeStamp - tenue.t) / 1000), g = tenue.g;
    const nx = x - tenue.dx, ny = y - tenue.dy;
    g.vx = g.vx * .5 + (nx - g.x) / dt * .5; g.vy = g.vy * .5 + (ny - g.y) / dt * .5;
    if (Math.hypot(e.clientX - tenue.x0, e.clientY - tenue.y0) > 4) aGlisse = true;
    g.x = nx; g.y = ny; tenue.t = e.timeStamp;
    eau.reveiller();
  } else eau.bouger(x, y);
  const g = tenue?.g ?? eau.goutteSous(x, y);
  scene.classList.toggle("dessus", !!g);
  viser(g && !g.partante ? g : null, e);
});
scene.addEventListener("pointerleave", () => { eau.sortir(); if (!tenue) viser(null); });
scene.addEventListener("pointerdown", (e) => {
  aGlisse = false;
  if (surPanneau(e) || e.button) return;
  const [x, y] = position(e), g = eau.goutteSous(x, y);
  if (!g) { const i = eau.bacs.findIndex((b) => x >= b.x && x <= b.x + b.l && b.opacite > .5); if (i >= 0) eau.eclabousser(i, x, .9); return; }
  tenue = { g, dx: x - g.x, dy: y - g.y, x0: e.clientX, y0: e.clientY, t: e.timeStamp };
  g.tenue = true; g.vx = g.vy = 0;
  aGlisse = true;  // attraper une goutte n'ouvre pas le réservoir
  scene.setPointerCapture(e.pointerId);
  scene.classList.add("attrape");
});
const lacher = () => {
  if (!tenue) return;
  const v = Math.hypot(tenue.g.vx, tenue.g.vy), k = v > 1400 ? 1400 / v : 1;
  tenue.g.vx *= k; tenue.g.vy *= k; tenue.g.tenue = false;
  tenue = null;
  scene.classList.remove("attrape");
};
scene.addEventListener("pointerup", lacher);
scene.addEventListener("pointercancel", lacher);

// Une goutte et sa ligne dans la liste s'éclairent ensemble.
function viser(g, e) {
  const cle = g?.cle ?? null;
  if (cle !== vise) {
    vise = cle;
    for (const x of eau.gouttes) x.vedette = x.cle === cle;
    document.querySelectorAll("[data-goutte]").forEach((n) => n.classList.toggle("vise", n.dataset.goutte === cle));
    eau.reveiller();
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
  noeud.dataset.goutte = cle;
  if (cle === vise) noeud.classList.add("vise");
  noeud.addEventListener("pointerenter", () => viser(eau.gouttes.find((g) => g.cle === cle)));
  noeud.addEventListener("pointerleave", () => viser(null));
  return noeud;
}

// Le nom suit sa goutte quand elle est assez grande pour le porter.
const etiquettes = new Map();
eau.apres = () => {
  for (const g of eau.gouttes) {
    let n = etiquettes.get(g.cle);
    if (!n) { n = el("div", {}, el("span"), el("b")); etiquettes.set(g.cle, n); $("#etiquettes").append(n); }
    const visible = g.r > 25 && !g.partante;
    n.style.opacity = visible ? Math.min(1, (g.r - 25) / 5) : 0;
    if (!visible) continue;
    const l = Math.round(g.r * 1.62);
    if (n.firstChild.textContent !== g.infos.nom) n.firstChild.textContent = g.infos.nom;
    if (n.lastChild.textContent !== g.infos.valeur) n.lastChild.textContent = g.infos.valeur;
    n.style.width = `${l}px`;
    n.style.transform = `translate(${(g.x - l / 2).toFixed(1)}px, ${(g.y - 15).toFixed(1)}px)`;
  }
  for (const [cle, n] of etiquettes) if (!eau.gouttes.some((g) => g.cle === cle)) { n.remove(); etiquettes.delete(cle); }
  // La goutte sous la souris a pu s'éloigner ou disparaître.
  if (vise && !$("#bulle").hidden && !tenue && !eau.goutteSous(eau.souris.x, eau.souris.y)) viser(null);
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
    return el("li", {}, i, nom, el("b", {}, valeur));
  }));
}
const enseignes = { cpu: "var(--cpu)", ram: "var(--ram)" };

function listeProcessus(ol, liste, tri, bac) {
  const max = Math.max(1e-9, ...liste.map((p) => p[tri]));
  // On met à jour les lignes existantes : la barre glisse au lieu de sauter.
  while (ol.childElementCount > liste.length) ol.lastChild.remove();
  liste.forEach((p, i) => {
    let li = ol.children[i];
    const cle = `${bac}:${p.nom}`;
    if (!li || li.dataset.goutte !== cle) {
      const neuf = lier(el("li", {}, el("span"), el("b"), el("div", { class: "trait" }, el("i"))), cle);
      neuf.style.setProperty("--c", enseignes[CLES[bac]]);
      if (li) li.replaceWith(neuf); else ol.append(neuf);
      li = neuf;
    }
    li.children[0].textContent = p.nom;
    li.children[1].textContent = tri === "cpu" ? pct(p.cpu) : memoire(p.memoire);
    $("i", li).style.width = `${100 * p[tri] / max}%`;
  });
}

function gouttesProcessus(m) {
  const infos = (p, nombreAffiche) => ({ id: p.nom, nom: p.nom, valeur: nombreAffiche, titre: p.nom, detail: `${pct(p.cpu)} du processeur, ${memoire(p.memoire)}` });
  eau.definirGouttes(CPU, m.applications.cpu.filter((p) => p.cpu >= .5).map((p) => ({ ...infos(p, pct(p.cpu)), taille: Math.min(1.2, p.cpu / 100) * .5 })));
  eau.definirGouttes(RAM, m.applications.memoire.map((p) => ({ ...infos(p, memoire(p.memoire)), taille: p.memoire / m.ram.total * 1.6 })));
}

function niveau(i, valeur, profil) {
  niveaux[i] = valeur;
  eau.bacs[i].profil = profil ?? plat(valeur);
  blocs[i].style.setProperty("--niveau", `${valeur}%`);
}
function texteBac(id, valeur, sous) {
  $(`#${id}-total`).textContent = valeur;
  $(`#${id}-detail`).textContent = sous;
}

function dessinerBacs(m) {
  // En remontant le temps, processeur et mémoire reprennent leur niveau d'alors.
  const cpu = passe === null ? m.cpu.total : m.historique.cpu[passe], ram = passe === null ? m.ram.pourcentage : m.historique.ram[passe];
  niveau(CPU, cpu, passe === null ? profilCoeurs(m.cpu.coeurs) : null);
  niveau(RAM, ram);
  niveau(DISQUE, m.disque.pourcentage);
  if (m.batterie) niveau(BATTERIE, m.batterie.pourcentage);
  const chaleur = ["", "Légèrement chaud", "Chaud, vitesse réduite", "Très chaud, vitesse réduite"][m.thermique ?? 0];
  texteBac("cpu", pct(cpu), chaleur || (m.gpu != null ? `Graphismes ${pct(m.gpu)}` : `${m.cpu.coeurs.length} cœurs`));
  texteBac("ram", pct(ram), `${memoire(m.ram.total * ram / 100)} sur ${memoire(m.ram.total)}`);
  texteBac("disque", pct(m.disque.pourcentage), `${octets(m.disque.disponible)} libres`);
  if (m.batterie) texteBac("bat", pct(m.batterie.pourcentage), etatBatterie(m.batterie));

  // L'agitation dit l'activité : plus ça travaille, plus ça ondule.
  eau.bacs[CPU].agitation = 1 + cpu / 12;
  eau.bacs[RAM].agitation = { elevee: 5, critique: 9 }[m.ram.pression] ?? 1.3;
  eau.bacs[DISQUE].agitation = 1 + Math.min(7, (m.disque.lecture + m.disque.ecriture) / 2e7);
  eau.bacs[BATTERIE].agitation = m.batterie?.secteur ? 3 : 1.2;
}

function dessiner(m) {
  derniere = m;
  voyant($(".voyant"), m.verdict.niveau);
  $(".verdict h1").textContent = m.verdict.titre;
  $(".verdict p").textContent = $(".verdict p").title = m.verdict.detail;
  dessinerBacs(m);
  gouttesProcessus(m);

  if (ouvert === "cpu") $("#cpu-coeurs").textContent = `Le relief de la surface suit vos ${m.cpu.coeurs.length} cœurs, du premier à gauche au dernier à droite.`;
  if (ouvert === "cpu") listeProcessus($("#procs-cpu"), m.applications.cpu, "cpu", CPU);
  if (ouvert === "ram") {
    listeProcessus($("#procs-ram"), m.applications.memoire, "memoire", RAM);
    const r = m.ram, parts = [["#ff7dbd", "Applications", r.app], ["#8d6bff", "Système", r.reservee], ["#16a6dc", "Compressée", r.compressee], ["rgb(255 255 255 / .16)", "Libre ou en réserve", Math.max(0, r.total - r.utilisee)]];
    const barre = $("#ram-parts");
    if (!barre.childElementCount) for (const [c] of parts) { const i = el("i"); i.style.background = c; barre.append(i); }
    parts.forEach(([, , v], i) => (barre.children[i].style.flexGrow = v / r.total));
    barre.setAttribute("aria-label", parts.map(([, n, v]) => `${n} ${memoire(v)}`).join(", "));
    legende($("#ram-legende"), [...parts.map(([c, n, v]) => [c, n, memoire(v)]), [null, "État", LIBELLES_PRESSION[r.pression]]]);
  }
  if (ouvert === "disque") {
    const d = m.disque;
    legende($("#disque-legende"), [[null, "Libre", octets(d.disponible)], [null, "Utilisé", octets(d.utilise)], [null, "Capacité", octets(d.total)], [null, "Lecture", debit(d.lecture)], [null, "Écriture", debit(d.ecriture)]]);
  }
  if (ouvert === "batterie" && m.batterie) {
    const b = m.batterie;
    legende($("#bat-legende"), [[null, "État", etatBatterie(b)], [null, b.watts > 0 ? "Charge" : "Consommation", b.watts ? `${nombre(Math.abs(b.watts), 1)} W` : null],
      [null, "Température", b.temperature ? `${nombre(b.temperature)} °C` : null], [null, "Cycles de charge", b.cycles], [null, "Santé", fiche?.sante_batterie ? pct(fiche.sante_batterie) : null]]);
    if (!fiche) api().machine().then((f) => (fiche ??= f));
  }
  if (vue === "stockage") dessinerStockage(m);
  if (vue === "machine") dessinerFiche(m);
  if (vue === "bilan" && performance.now() - bilanLu > 60000) lireBilan();
  ecrireTemps(m);
}

// --- Le fil du temps ------------------------------------------------------------------
const DUREE = 120, toile = $("#courbes"), temps = $("#temps");
const style = getComputedStyle(document.documentElement), teinte = (n) => style.getPropertyValue(n).trim();
const T = { cpu: teinte("--t-cpu"), ram: teinte("--t-ram"), recu: teinte("--t-recu"), envoye: teinte("--t-envoye"), encre: teinte("--encre") };
let maxReseau = 1e5;
const zonesTemps = () => { const L = toile.clientWidth, a = (L - 28) * .6; return [[0, a], [a + 28, L]]; };

function dessinerTemps() {
  const m = derniere;
  if (!m) return;
  const c = toile.getContext("2d"), D = devicePixelRatio, L = toile.clientWidth, H = toile.clientHeight;
  if (toile.width !== Math.round(L * D) || toile.height !== Math.round(H * D)) { toile.width = L * D; toile.height = H * D; }
  c.setTransform(D, 0, 0, D, 0, 0);
  c.clearRect(0, 0, L, H);
  const n = m.historique.cpu.length;
  // Le dernier point entre par la droite pendant la seconde qui suit sa mesure.
  const retard = immobile.matches ? 0 : 1 - Math.min(1, (performance.now() - recueA) / 1000);
  const h = m.historique;
  const cible = Math.max(1e5, ...h.recu, ...h.envoye) * 1.1;
  maxReseau += (cible - maxReseau) * .08;
  const zones = zonesTemps(), xs = ([g, d], i) => d - (n - 1 - i - retard) * (d - g) / (DUREE - 1);
  const ligne = (z, serie, y, couleur, base) => {
    const pts = serie.map((v, i) => [xs(z, i), y(v)]);
    c.beginPath();
    pts.forEach(([x, yy], i) => { if (!i) return c.moveTo(x, yy); const [px, py] = pts[i - 1]; c.quadraticCurveTo(px, py, (px + x) / 2, (py + yy) / 2); });
    c.lineTo(...pts.at(-1));
    c.strokeStyle = couleur; c.lineWidth = 2; c.lineJoin = "round"; c.stroke();
    c.lineTo(pts.at(-1)[0], base); c.lineTo(pts[0][0], base); c.closePath();
    c.globalAlpha = .22; c.fillStyle = couleur; c.fill(); c.globalAlpha = 1;
  };
  zones.forEach((z, k) => {
    c.save(); c.beginPath(); c.rect(z[0], 0, z[1] - z[0], H); c.clip();
    if (k === 0) {
      const y = (v) => H - 2 - (H - 8) * v / 100;
      ligne(z, h.ram, y, T.ram, H); ligne(z, h.cpu, y, T.cpu, H);
    } else {  // reçu vers le haut, envoyé vers le bas, à la même échelle
      const mi = H / 2, e = (H / 2 - 4) / maxReseau;
      ligne(z, h.recu, (v) => mi - 1 - Math.min(maxReseau, v) * e, T.recu, mi);
      ligne(z, h.envoye, (v) => mi + 1 + Math.min(maxReseau, v) * e, T.envoye, mi);
    }
    if (passe !== null) {
      const x = xs(z, passe);
      c.fillStyle = T.encre; c.globalAlpha = .9; c.fillRect(x - 1, 0, 2, H); c.globalAlpha = 1;
    }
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
  eau.reveiller();
  dessinerBacs(derniere); ecrireTemps(derniere);
});
temps.addEventListener("pointerleave", () => { passe = null; eau.reveiller(); if (derniere) { dessinerBacs(derniere); ecrireTemps(derniere); } });

// --- Stockage ----------------------------------------------------------------------------
// Dans le réservoir du stockage flottent les emplacements, les plus grosses applications,
// ou ce qui a grossi dans la semaine.
let gouttesLieux = [];
function gouttesDisque() {
  const plus = vue === "bilan" && bilan?.croissance?.plus;
  if (plus?.length) {
    const total = plus.reduce((s, p) => s + p.octets, 0);
    return eau.definirGouttes(DISQUE, plus.map((p) => ({ id: p.id, nom: p.nom, valeur: `+${octets(p.octets)}`, titre: p.nom, detail: `${octets(p.octets)} de plus`, taille: p.octets / total * .5 })));
  }
  if (vue !== "applications") return eau.definirGouttes(DISQUE, gouttesLieux);
  const grosses = [...(apps ?? [])].filter((a) => a.octets).sort((a, b) => b.octets - a.octets), total = grosses.reduce((s, a) => s + a.octets, 0);
  eau.definirGouttes(DISQUE, grosses.slice(0, 10).map((a) => ({ id: a.id, nom: a.nom, valeur: octets(a.octets), titre: a.nom, detail: octets(a.octets), taille: a.octets / total * .5 })));
}
$("#vers-stockage").onclick = () => choisir($("#t-stockage"), true);
function dessinerStockage(m) {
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
      eau.eclabousser(DISQUE, eau.bacs[DISQUE].l * Math.random(), .3);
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
  const max = Math.max(e.reste, ...e.dossiers.map((d) => d.octets), 1), total = derniere.disque.total;
  const lignes = [...e.dossiers, { nom: "macOS et le reste", octets: e.reste }];
  gouttesLieux = lignes.filter((d) => d.octets > total / 500).map((d) => ({
    id: d.nom, nom: d.nom, valeur: octets(d.octets), titre: d.nom, detail: `${octets(d.octets)}, soit ${pct(100 * d.octets / total)} du disque`, taille: d.octets / total }));
  gouttesDisque();
  $("#lieux").replaceChildren(...lignes.map((d) => {
    const i = el("i");
    const li = lier(el("li", {}, el("span", {}, d.nom), el("div", { class: "trait" }, i), el("b", {}, d.bloque ? "Accès refusé" : octets(d.octets))), `${DISQUE}:${d.nom}`);
    li.style.setProperty("--c", "var(--disque)");
    i.style.width = "0";
    requestAnimationFrame(() => requestAnimationFrame(() => (i.style.width = `${100 * d.octets / max}%`)));
    return li;
  }));
  dessinerFichiers(e.fichiers);
}

function dessinerFichiers(fichiers) {
  if (!fichiers.length) return $("#fichiers").replaceChildren(el("li", {}, "Aucun fichier de plus de 200 Mo dans vos dossiers."));
  $("#fichiers").replaceChildren(...fichiers.map((f) => {
    const li = el("li", {},
      el("div", {}, el("span", {}, f.nom), el("small", {}, `${f.lieu}, modifié le ${new Date(f.date * 1000).toLocaleDateString("fr-FR")}`)),
      el("b", {}, octets(f.octets)),
      el("div", {},
        el("button", { class: "discret", onclick: () => api().montrer(f.id) }, "Voir"),
        el("button", { class: "discret", onclick: async () => {
          if (!await confirmer("Mettre ce fichier à la corbeille ?", `« ${f.nom} » pourra être récupéré tant que la corbeille n'est pas vidée.`, "Mettre à la corbeille")) return;
          const r = await api().mettre_corbeille(f.id);
          dire(r.message);
          if (r.ok) li.remove();
        } }, "Corbeille")));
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
  gouttesDisque();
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
  if (vue === "applications") gouttesDisque();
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

// --- Nettoyage ---------------------------------------------------------------------------
// Le réservoir contient ce qui est coché ; le reste flotte au-dessus. Cocher un
// élément le fait tomber dans le liquide, dont le niveau monte d'autant.
let scan = null;
$("#scanner").onclick = () => rechercher();

async function rechercher() {
  const bouton = $("#scanner");
  bouton.disabled = true;
  bouton.textContent = "Recherche…";
  try { scan = await api().scanner(); dessinerScan(); }
  catch { dire("La recherche a échoué. Relancez-la."); bouton.textContent = "Rechercher"; bouton.disabled = false; bouton.onclick = rechercher; }
}

const cases = () => [...document.querySelectorAll("#categories .elements input")];
const cochees = () => cases().filter((c) => c.checked);
function majSelection() {
  const somme = (l) => l.reduce((s, c) => s + Number(c.dataset.octets), 0);
  const toutes = cases(), choix = somme(cochees()), total = somme(toutes), b = $("#scanner");
  b.disabled = !choix;
  b.textContent = choix ? `Supprimer ${octets(choix)}` : "Rien de sélectionné";
  niveau(NET, total ? 92 * choix / total : 0);
  $("#net-total").textContent = total ? octets(choix) : "0";
  $("#net-sous").textContent = total ? `sur ${octets(total)} trouvés` : "";
  eau.definirGouttes(NET, toutes.filter((c) => !c.checked).sort((a, b) => b.dataset.octets - a.dataset.octets).slice(0, 10).map((c) => ({
    id: c.dataset.id, nom: c.dataset.nom, valeur: octets(Number(c.dataset.octets)), titre: c.dataset.nom, detail: `${octets(Number(c.dataset.octets))}, conservé`, taille: c.dataset.octets / total * .5 })));
}

function dessinerScan() {
  const total = scan.categories.reduce((s, c) => s + c.octets, 0);
  $("#net-titre").textContent = total ? `${octets(total)} à récupérer` : "Rien à nettoyer";
  $("#net-detail").textContent = scan.ignores.length
    ? `Applications ouvertes, laissées de côté : ${scan.ignores.join(", ")}. Quittez-les pour les inclure.`
    : "Vos documents ne sont jamais concernés.";
  const parties = scan.categories.filter((c) => c.elements.length).map((c) => {
    const liste = c.elements.map((e) => el("input", { type: "checkbox", checked: c.precoche, "data-id": e.id, "data-octets": e.octets, "data-nom": e.nom }));
    const tout = el("input", { type: "checkbox", checked: c.precoche, "aria-label": `Tout sélectionner : ${c.titre}` });
    const maj = () => {
      const n = liste.filter((x) => x.checked).length;
      tout.checked = n === liste.length;
      tout.indeterminate = n > 0 && n < liste.length;
      majSelection();
    };
    tout.onchange = () => { liste.forEach((x) => (x.checked = tout.checked)); maj(); };
    liste.forEach((x) => (x.onchange = maj));
    return el("div", { class: "categorie" },
      el("header", {}, tout, el("div", {}, el("h2", {}, c.titre), el("p", {}, c.detail)), el("b", {}, octets(c.octets))),
      el("details", {}, el("summary", {}, `Voir le détail (${c.elements.length})`),
        el("ul", { class: "elements" }, ...c.elements.map((e, i) => lier(el("li", {}, el("label", {}, liste[i], el("span", {}, e.nom), el("b", {}, octets(e.octets)))), `${NET}:${e.id}`)))));
  });
  const t = scan.corbeille;
  const vider = el("button", { class: "discret", disabled: t.vide }, "Vider la corbeille");
  vider.onclick = async () => {
    if (!await confirmer("Vider la corbeille ?", "Son contenu sera supprimé définitivement.", "Vider la corbeille")) return;
    vider.disabled = true;
    const r = await api().vider_corbeille();
    dire(r.message);
    if (r.ok) $("p", vider.parentElement).textContent = "Vide.";
    else vider.disabled = false;
  };
  parties.push(el("div", { class: "categorie" }, el("header", {},
    el("div", {}, el("h2", {}, "Corbeille"), el("p", {}, t.vide ? "Vide." : t.lisible ? "Fichiers que vous avez déjà jetés." : "macOS ne permet pas d'en lire la taille, mais vous pouvez la vider.")),
    el("b", {}, t.octets ? octets(t.octets) : ""), vider)));
  $("#categories").replaceChildren(...parties);
  $("#scanner").onclick = nettoyer;
  majSelection();
  if (!total) { $("#scanner").textContent = "Rechercher à nouveau"; $("#scanner").disabled = false; $("#scanner").onclick = rechercher; }
}

async function nettoyer() {
  const choix = cochees(), total = choix.reduce((s, c) => s + Number(c.dataset.octets), 0);
  if (!await confirmer(`Supprimer ${octets(total)} ?`, "La suppression est définitive. Les applications recréeront ces fichiers au besoin, et leur prochain lancement peut être un peu plus lent.", "Supprimer")) return;
  $("#scanner").disabled = true;
  $("#scanner").textContent = "Suppression…";
  const r = await api().nettoyer(choix.map((c) => c.dataset.id));
  dire(`${octets(r.libere)} supprimés.` + (r.echecs ? ` ${nombre(r.echecs)} éléments en cours d'utilisation ou protégés ont été conservés.` : ""));
  niveau(NET, 0);  // le réservoir se vide
  eau.eclabousser(NET, eau.bacs[NET].l / 2, 2);
  rechercher();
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
$("#maj").onclick = async () => {
  const bouton = $("#maj");
  bouton.disabled = true;
  bouton.textContent = "Mise à jour…";
  // En cas de succès, l'installateur ferme et rouvre l'app : la réponse n'arrive jamais.
  try { dire((await api().mettre_a_jour()).message); }
  finally { bouton.textContent = "Mettre à jour"; bouton.disabled = false; }
};
async function lireVersion() {
  if (version || !window.pywebview?.api?.version) return;
  const v = await api().version();
  version = v.version;
  if (v.vient_de_changer) dire(`Vigie ${v.version} est installée. ${v.nouveau}`);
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
for (const f of [lireVersion, lirePreferences]) { f(); window.addEventListener("pywebviewready", f); }
window.addEventListener("focus", lirePreferences);

const mesurerPages = () => { scene.style.setProperty("--bacs", `${largeurPages()}px`); eau.reveiller(); };
new ResizeObserver(mesurerPages).observe(scene);
mesurerPages();
classer();
suivre((m) => { if (derniere !== m) recueA = performance.now(); dessiner(m); });
