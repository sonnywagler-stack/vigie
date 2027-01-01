// « Ce qui vide la batterie » : chaque décharge de la semaine, et ce qu'ont pris les applications.
// Un point : [minute depuis 1970, charge en %, watts, arrêt juste avant, [[application, watts], …]].
let decharges = null, dechargesLues = -1e9, dechargeVoulue = null, instantVoulu = null, pointVise = null;
const toileBatterie = $("#en-courbe"), MARGE_BATTERIE = 20, TROU_BATTERIE = 16;
const AUTRES_PARTS = {
  systeme: ["Écran, Wi-Fi et macOS", "M12 7.5a4.5 4.5 0 1 0 0 9 4.5 4.5 0 0 0 0-9M12 2.500v2M12 19.500v2M2.5 12h2M19.5 12h2M5.3 5.300l1.4 1.400M17.3 17.300l1.4 1.400M5.3 18.700l1.4-1.400M17.3 6.700l1.4-1.4"],
  veille: ["Mac en veille", "M19.5 14.500A8 8 0 0 1 9.5 4.500a8 8 0 1 0 10 10z"],
  fermee: ["Vigie fermée", "M12 3.500v8M7.3 6.500a7 7 0 1 0 9.4 0"],
  autres: ["Autres applications", "M6 12h.01M12 12h.01M18 12h.01"],
};
const watts = (v) => `${nombre(v, 1)} W`;

const dechargeVue = () => (vue === "bilan" && epoque === "batterie" ? decharges?.vue ?? null : null);
const pointsVus = () => dechargeVue()?.points ?? [];
const pointMontre = () => (pointVise === null ? null : pointsVus()[Math.min(pointVise, pointsVus().length - 1)] ?? null);

async function lireDecharges() {
  dechargesLues = performance.now();
  decharges = await api().decharges(dechargeVoulue);
  if (instantVoulu !== null) {
    // Le panneau demande une date : elle peut tomber dans une décharge plus ancienne.
    const minute = Math.floor(instantVoulu / 60), d = decharges.decharges.find((x) => minute >= x.debut && minute <= x.fin);
    instantVoulu = null;
    if (d && d.debut !== decharges.vue.debut) { dechargeVoulue = d.debut; decharges = await api().decharges(d.debut); }
  }
  dessinerDecharge();
}
async function choisirDecharge(debut) {
  dechargeVoulue = debut; pointVise = null;
  await lireDecharges();
  $("#bilan").scrollTo({ top: 0, behavior: immobile.matches ? "auto" : "smooth" });
}
function montrerEnergie(instant) {
  dechargeVoulue = null; pointVise = null; instantVoulu = instant;
  choisirEpoque("batterie");
  choisir($("#t-bilan"));
}
$("#vers-batterie").onclick = () => montrerEnergie(null);

// --- Le réservoir et ses gouttes -----------------------------------------------------
function niveauDecharge() {
  const d = dechargeVue(), p = pointMontre(), charge = p ? p[1] : d.en_cours && derniere.batterie ? derniere.batterie.pourcentage : d.a;
  niveau(BATTERIE, charge);
  texteBac("bat", pct(charge), p || !d.en_cours ? `à ${heure((p ? p[0] : d.fin) * 60)}` : etatBatterie(derniere.batterie));
}
function gouttesDecharge() {
  const d = dechargeVue(), p = pointMontre();
  eau.definirGouttes(BATTERIE, p
    ? p[4].filter(([, w]) => w >= .05).map(([i, w]) => ({ id: d.noms[i], nom: d.noms[i], valeur: watts(w), titre: d.noms[i], detail: `${watts(w)} à ${heure(p[0] * 60)}`, taille: w / Math.max(p[2], 1) * .8 }))
    : d.parts.filter((x) => x.genre === "app").map((x) => ({ id: x.nom, nom: x.nom, valeur: partDe(x), titre: x.nom, detail: `Environ ${partDe(x)} de la batterie, ${watts(x.watts)} en moyenne`, taille: x.points / Math.max(d.utilise, 1) * .8 })));
}
function gouttesBatterie(m) {
  const total = Math.max(6, Math.abs(m.batterie?.watts ?? 0));
  eau.definirGouttes(BATTERIE, (m.batterie?.partage?.apps ?? []).slice(0, 4).filter((a) => a.watts >= .1).map((a) => ({ id: a.nom, nom: a.nom, valeur: watts(a.watts), titre: a.nom, detail: `${watts(a.watts)} pris à la batterie`, taille: Math.min(1, a.watts / total) * .6 })));
}

// --- La page ----------------------------------------------------------------------------
const partDe = (x) => (x.points < 1 ? "< 1\u202f%" : pct(x.points));
function leJourDe(minute) {
  const d = new Date(minute * 60000), jours = Math.round((new Date().setHours(12, 0, 0, 0) - new Date(d).setHours(12, 0, 0, 0)) / 864e5);
  return jours === 0 ? "aujourd'hui" : jours === 1 ? "hier" : d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });
}
function glyphe(genre) {
  const i = el("i");
  i.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${AUTRES_PARTS[genre][1]}"/></svg>`;
  return i;
}
function dessinerDecharge() {
  const d = decharges.vue, liste = decharges.decharges;
  $("#en").hidden = !d || epoque !== "batterie";
  $("#en-tous").hidden = liste.length < 2;
  if (!d) {
    $("#en-titre").textContent = "Pas encore de relevé sur batterie";
    $("#en-detail").textContent = decharges.sur_batterie ? "Vigie commence à mesurer. Les premières applications arrivent dans une minute." : "Débranchez votre Mac : Vigie notera ce que prend chaque application.";
    return;
  }
  const quand = leJourDe(d.debut), depart = heure(d.debut * 60);
  $("#en-titre").textContent = d.utilise < 1 ? "Moins de 1\u202f% de batterie utilisé" : `${pct(d.utilise)} de batterie ${d.utilise > 1 ? "utilisés" : "utilisé"}`;
  $("#en-detail").textContent = `De ${pct(d.de)} à ${pct(d.a)} en ${duree(d.actives * 60)} d'utilisation, `
    + (d.en_cours ? `depuis ${quand === "aujourd'hui" ? "" : `${quand}, `}${depart}.` : `${quand} à partir de ${depart}.`);
  $("#en-phrase").textContent = [d.phrase, d.conseil].filter(Boolean).join(" ");
  const max = Math.max(1, ...d.parts.map((x) => x.points));
  $("#en-parts").replaceChildren(...d.parts.map((x) => {
    const app = x.genre === "app", nom = app ? x.nom : AUTRES_PARTS[x.genre][0], barre = el("i");
    barre.style.width = `${Math.max(1, 100 * x.points / max)}%`;
    const li = el("li", { class: app ? "" : "fond", "data-genre": x.genre }, app ? icone(nom) : glyphe(x.genre),
      el("div", {}, el("span", { title: nom }, nom), el("small", {}, x.minutes ? `Pendant ${duree(x.minutes * 60)}` : `${watts(x.watts)} en moyenne`)),
      el("div", { class: "trait" }, barre), el("b", {}, partDe(x)));
    return app ? lier(li, `${BATTERIE}:${nom}`) : li;
  }));
  $("#en-liste").replaceChildren(...liste.map((x) => {
    const jour = leJourDe(x.debut).replace(/^./, (c) => c.toUpperCase());
    return el("li", {}, el("button", { "aria-pressed": `${x.debut === d.debut}`, onclick: () => choisirDecharge(x.debut) },
      x.nom ? icone(x.nom) : glyphe("systeme"),
      el("div", {}, el("span", {}, `${jour}, ${heure(x.debut * 60)}${x.en_cours ? ", en cours" : ""}`), el("small", {}, `De ${pct(x.de)} à ${pct(x.a)}${x.nom ? `, ${x.nom} en tête des applications` : ""}`)), el("b", {}, duree(x.actives * 60))));
  }));
  $("#en-cle").hidden = !d.points.some((p) => p[3]);
  dessinerPoint();
}
function dessinerPoint() {
  const d = dechargeVue(), p = pointMontre();
  if (!d) return;
  const [i, w] = [...(p?.[4] ?? [])].sort((a, b) => b[1] - a[1])[0] ?? [];
  $("#en-quand").textContent = p ? `À ${heure(p[0] * 60)} : ${watts(p[2])}${w >= .1 ? `, dont ${watts(w)} pour ${d.noms[i]}` : ""}` : `${watts(d.watts)} en moyenne`;
  for (const [k, v] of Object.entries({ "aria-valuemin": 0, "aria-valuemax": d.points.length - 1, "aria-valuenow": pointVise ?? d.points.length - 1, "aria-valuetext": $("#en-quand").textContent })) toileBatterie.setAttribute(k, v);
  classer();
  if (derniere) { gouttesDecharge(); dessinerBacs(derniere); }
  tracerDecharge();
}

// --- La courbe ----------------------------------------------------------------------------
// Seules les minutes d'utilisation comptent : une nuit en veille se réduit à une coupure.
let placesBatterie = [];
function placerPoints(points, L) {
  const coupures = points.filter((p, i) => i && p[3]).length, trou = Math.min(TROU_BATTERIE, L / 3 / Math.max(1, coupures));
  const unite = (L - coupures * trou) / Math.max(1, points.length - 1);
  let x = 0;
  placesBatterie = points.map((p, i) => { if (i) x += p[3] ? trou : unite; return x; });
  return trou;
}
function tracerDecharge() {
  const points = pointsVus(), c = toileBatterie.getContext("2d"), D = devicePixelRatio, L = toileBatterie.clientWidth, H = toileBatterie.clientHeight, bas = H - MARGE_BATTERIE;
  if (!L || !points.length) return;
  if (toileBatterie.width !== Math.round(L * D) || toileBatterie.height !== Math.round(H * D)) { toileBatterie.width = L * D; toileBatterie.height = H * D; }
  c.setTransform(D, 0, 0, D, 0, 0);
  c.clearRect(0, 0, L, H);
  c.font = `11px ${getComputedStyle(document.body).fontFamily}`;
  const trou = placerPoints(points, L), pic = Math.max(...points.map((p) => p[2])), max = [5, 10, 15, 20, 30, 50, 80, 120, 200, 400].find((v) => v >= pic) ?? pic;
  const haut = 16, y = (w) => bas - 1 - (bas - 1 - haut) * w / max;
  c.fillStyle = "rgb(185 178 224 / .14)";
  c.fillRect(0, haut, L, 1); c.fillRect(0, bas, L, 1);
  c.fillStyle = teinte("--encre2"); c.fillText(`${max} W`, 0, haut - 5);
  // Une heure tous les 110 pixels environ, celle de la minute qui s'y trouve.
  let libre = 0;
  for (let x = 0; x < L; x += 110) {
    const i = placesBatterie.findIndex((v) => v >= x - .5), texte = i < 0 ? "" : heure(points[i][0] * 60), l = c.measureText(texte).width;
    const g = Math.max(0, placesBatterie[i] - (x ? l / 2 : 0));
    if (!texte || g < libre || g + l > L) continue;
    c.fillText(texte, g, H - 4); libre = g + l + 24;
  }
  points.forEach((p, i) => {
    if (!i || !p[3]) return;
    c.fillStyle = "rgb(185 178 224 / .16)";
    c.beginPath(); c.roundRect(placesBatterie[i] - trou + 3, haut, Math.max(2, trou - 6), bas - haut, 4); c.fill();
  });
  const pas = Math.max(1, Math.ceil(2.5 * points.length / L)), couleur = teinte("--t-batterie");
  let trait = [];
  const finir = () => {
    if (!trait.length) return;
    if (trait.length === 1) trait.push([trait[0][0] + 1.5, trait[0][1]]);
    c.beginPath();
    trait.forEach(([x, v], i) => (i ? c.lineTo(x, v) : c.moveTo(x, v)));
    c.strokeStyle = couleur; c.lineWidth = 1.8; c.lineJoin = "round"; c.stroke();
    c.lineTo(trait.at(-1)[0], bas); c.lineTo(trait[0][0], bas); c.closePath(); c.globalAlpha = .2; c.fillStyle = couleur; c.fill(); c.globalAlpha = 1;
    trait = [];
  };
  for (let i = 0; i < points.length;) {
    if (i && points[i][3]) finir();
    let j = i + 1;
    while (j < points.length && j < i + pas && !points[j][3]) j++;
    const vus = points.slice(i, j);
    trait.push([(placesBatterie[i] + placesBatterie[j - 1]) / 2, y(vus.reduce((s, p) => s + p[2], 0) / vus.length)]);
    i = j;
  }
  finir();
  const p = pointMontre();
  if (!p) return;
  const x = Math.max(1, Math.min(L - 1, placesBatterie[points.indexOf(p)]));
  c.fillStyle = T.encre; c.globalAlpha = .9; c.fillRect(x - 1, haut, 2, bas - haut); c.globalAlpha = 1;
  c.beginPath(); c.arc(x, y(p[2]), 4.5, 0, 7); c.fill();
}
const viserPoint = (i) => { if (i !== pointVise) { pointVise = i; dessinerPoint(); } };
toileBatterie.addEventListener("pointermove", (e) => {
  const x = e.clientX - toileBatterie.getBoundingClientRect().left;
  let proche = 0;
  placesBatterie.forEach((v, i) => { if (Math.abs(v - x) < Math.abs(placesBatterie[proche] - x)) proche = i; });
  if (placesBatterie.length) viserPoint(proche);
});
toileBatterie.addEventListener("pointerleave", () => viserPoint(null));
toileBatterie.addEventListener("blur", () => viserPoint(null));
toileBatterie.addEventListener("keydown", (e) => {
  const saut = { ArrowLeft: -5, ArrowRight: 5, PageDown: -60, PageUp: 60 }[e.key], n = pointsVus().length;
  if (!saut || !n) return;
  e.preventDefault();
  viserPoint(Math.max(0, Math.min(n - 1, (pointVise ?? n - 1) + saut)));
});
new ResizeObserver(() => dechargeVue() && tracerDecharge()).observe($("#en-cadre"));
document.fonts?.ready.then(() => dechargeVue() && tracerDecharge());
