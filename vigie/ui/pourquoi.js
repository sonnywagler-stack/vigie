// « Pourquoi ça a ramé ? » : les 24 dernières heures, et ce qui occupait ce Mac à chaque minute.
// Les moments sont des numéros de minute depuis 1970 : ils restent justes quand la courbe avance.
let epoque = "jour", journee = null, journeeLue = -1e9;
let choisie = null, survolee = null;  // moment choisi d'un clic, moment sous la souris
const CAUSES = { cpu: "Processeur saturé", ram: "Mémoire saturée", chaleur: "Surchauffe" };
const toileJour = $("#pq-courbe"), MARGE_JOUR = 20;  // en bas, les heures

const jourVu = () => vue === "bilan" && epoque === "jour" && !!journee;
const derniereMinute = () => journee.debut + journee.cpu.length - 1;
const moment = () => Math.max(journee.debut, Math.min(derniereMinute(), survolee ?? choisie ?? derniereMinute()));
const valeurA = (serie, minute) => journee[serie][minute - journee.debut] ?? null;
const ralentissementA = (minute) => journee.ralentissements.find((r) => minute >= r.debut && minute <= r.fin);
const bacDuMoment = () => (ralentissementA(moment())?.cause === "ram" ? RAM : CPU);

function lireEpoque() { return { jour: lireJournee, semaine: lireBilan, batterie: lireDecharges }[epoque](); }
async function lireJournee() {
  journeeLue = performance.now();
  const premiere = !journee;
  journee = await api().journee();
  // On arrive sur la réponse : le dernier ralentissement.
  if (premiere && choisie === null) choisie = journee.ralentissements.at(-1)?.pic ?? null;
  dessinerJournee();
}
function choisirEpoque(nom) {
  epoque = nom;
  document.querySelectorAll("#bi-epoques button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.epoque === nom));
  document.querySelectorAll("#bilan .pour-jour").forEach((n) => (n.hidden = nom !== "jour"));
  document.querySelectorAll("#bilan .pour-semaine").forEach((n) => (n.hidden = nom !== "semaine"));
  $("#bilan .pour-batterie").hidden = nom !== "batterie";
  $("#en").hidden = nom !== "batterie" || !decharges?.vue;
}
document.querySelectorAll("#bi-epoques button").forEach((b) => (b.onclick = () => {
  dechargeVoulue = null;
  choisirEpoque(b.dataset.epoque);
  $("#bilan").scrollTop = 0;
  classer();
  lireEpoque();
  if (derniere) dessiner(derniere);
}));
document.querySelectorAll(".vers-pourquoi").forEach((b) => (b.onclick = () => { choisirEpoque("jour"); choisir($("#t-bilan")); }));
// Appelée par le panneau, avec une date en secondes.
function montrerMoment(instant) {
  choisie = Math.floor(instant / 60);
  choisirEpoque("jour");
  choisir($("#t-bilan"));
}

// --- Le réservoir et ses gouttes -----------------------------------------------------
const nommees = (champ, minute) => (valeurA(champ, minute) ?? []).map(([i, v]) => [journee.noms[i], v]);
const enOctets = (mo) => memoire(mo * 1e6);
function niveauMoment() {
  const bac = bacDuMoment(), v = valeurA(CLES[bac], moment());
  niveau(bac, v ?? 0);
  eau.bacs[bac].agitation = 1 + (v ?? 0) / 14;
  texteBac(CLES[bac], v === null ? "–" : pct(v), `à ${heure(moment() * 60)}`);
}
function gouttesMoment() {
  const m = moment();
  eau.definirGouttes(CPU, nommees("apps", m).map(([nom, v]) => ({ id: nom, nom, valeur: pct(v), titre: nom, detail: `${pct(v)} du processeur à ${heure(m * 60)}`, taille: v / 100 * .8 })));
  eau.definirGouttes(RAM, nommees("memoires", m).map(([nom, v]) => ({ id: nom, nom, valeur: enOctets(v), titre: nom, detail: `${enOctets(v)} de mémoire à ${heure(m * 60)}`, taille: v * 1e6 / (derniere?.ram.total ?? 16e9) * 1.6 })));
}

// --- La page ----------------------------------------------------------------------------
const dureeDe = (s) => (s < 60 ? `${s} s` : duree(s));
const plage = (r) => (r.debut === r.fin ? `À ${heure(r.debut * 60)}` : `De ${heure(r.debut * 60)} à ${heure((r.fin + 1) * 60)}`);
function dessinerJournee() {
  const j = journee, tous = [...j.ralentissements].reverse(), liste = tous.filter((r) => r.liste), dernier = tous[0], nombreTous = tous.length;
  const hier = j.depuis && new Date(j.depuis * 60000).getDate() !== new Date().getDate(), depuis = j.depuis ? `depuis ${hier ? "hier, " : ""}${heure(j.depuis * 60)}` : "en 24 heures";
  $("#pq-titre").textContent = nombreTous ? pluriel(nombreTous, `Un ralentissement ${depuis}`, `ralentissements ${depuis}`) : `Aucun ralentissement ${depuis}`;
  const fois = new Map();
  for (const r of tous) if (r.nom) fois.set(r.nom, (fois.get(r.nom) ?? 0) + 1);
  const [nom, n] = [...fois].sort((a, b) => b[1] - a[1])[0] ?? [];
  $("#pq-detail").textContent = !dernier ? "Le processeur et la mémoire ont toujours gardé de la marge." : n > 1 ? `${nom} revient le plus souvent : ${n} fois.` : `Le dernier à ${heure(dernier.debut * 60)}${dernier.nom ? `, surtout à cause de ${dernier.nom}` : ""}.`;
  $("#pq-cle").hidden = $("#pq-tous").hidden = !nombreTous;
  $("#pq-note").hidden = nombreTous <= liste.length;
  $("#pq-note").textContent = `Les ${liste.length} plus longs.`;
  $("#pq-liste").replaceChildren(...liste.map((r) => el("li", {}, el("button", { "data-debut": r.debut, onclick: () => choisirMoment(r.pic) },
    r.nom ? icone(r.nom) : el("i", {}, "?"),
    el("div", {}, el("span", {}, r.nom ?? "Tâches de macOS"), el("small", {}, `${CAUSES[r.cause]}, ${plage(r).replace(/^./, (c) => c.toLowerCase())}`)), el("b", {}, dureeDe(r.secondes))))));
  dessinerMoment();
}
function choisirMoment(minute) {
  choisie = minute; survolee = null;
  dessinerMoment();
  $("#bilan").scrollTo({ top: 0, behavior: immobile.matches ? "auto" : "smooth" });
}

function dessinerMoment() {
  if (!jourVu()) return;
  const m = moment(), r = ralentissementA(m), cpu = valeurA("cpu", m), ram = valeurA("ram", m);
  $("#pq-quand").textContent = r ? `${plage(r)}, ${CAUSES[r.cause].toLowerCase()}` : m === derniereMinute() ? "En ce moment" : `À ${heure(m * 60)}`;
  $("#pq-phrase").textContent = r ? [r.phrase, r.conseil].filter(Boolean).join(" ")
    : cpu === null ? "Le Mac dormait, ou Vigie était fermée." : `Processeur à ${pct(cpu)}, mémoire à ${pct(ram)}. Rien qui ralentisse tout le Mac.`;
  const vide = cpu === null ? "" : valeurA("apps", m) ? "Rien de notable." : "Vigie ne retenait pas encore les applications.";
  lignesMoment($("#pq-apps"), nommees("apps", m).slice(0, 3), pct, CPU, vide);
  lignesMoment($("#pq-memoires"), nommees("memoires", m), enOctets, RAM, vide);
  document.querySelectorAll("#pq-liste button").forEach((b) => b.setAttribute("aria-pressed", +b.dataset.debut === r?.debut));
  for (const [k, v] of Object.entries({ "aria-valuemin": journee.debut, "aria-valuemax": derniereMinute(), "aria-valuenow": m, "aria-valuetext": `${$("#pq-quand").textContent}. ${$("#pq-phrase").textContent}` })) toileJour.setAttribute(k, v);
  classer();
  if (derniere) { gouttesMoment(); dessinerBacs(derniere); }
  tracerJournee();
}
// Les lignes restent en place : seuls les noms et les chiffres changent sous la souris.
function lignesMoment(ul, liste, dire1, bac, vide) {
  if (!liste.length) return ul.replaceChildren(...(vide ? [el("li", { class: "vide" }, vide)] : []));
  if ($(".vide", ul)) ul.replaceChildren();
  while (ul.childElementCount > liste.length) ul.lastChild.remove();
  liste.forEach(([nom, v], i) => {
    let li = ul.children[i];
    if (li?.dataset.goutte !== `${bac}:${nom}`) {
      const neuf = lier(el("li", {}, icone(nom), el("span", { title: nom }, nom), el("b")), `${bac}:${nom}`);
      if (li) li.replaceWith(neuf); else ul.append(neuf);
      li = neuf;
    }
    li.lastChild.textContent = dire1(v);
  });
}

// --- La courbe ----------------------------------------------------------------------------
const placeDe = (minute) => (minute - journee.debut) / (journee.cpu.length - 1) * toileJour.clientWidth;
function tracerJournee() {
  const c = toileJour.getContext("2d"), D = devicePixelRatio, L = toileJour.clientWidth, H = toileJour.clientHeight, bas = H - MARGE_JOUR;
  if (!L) return;
  if (toileJour.width !== Math.round(L * D) || toileJour.height !== Math.round(H * D)) { toileJour.width = L * D; toileJour.height = H * D; }
  c.setTransform(D, 0, 0, D, 0, 0);
  c.clearRect(0, 0, L, H);
  c.font = `11px ${getComputedStyle(document.body).fontFamily}`;
  // Une marque aux heures rondes, dans l'heure du Mac.
  const t = new Date((journee.debut + 60) * 60000), saut = L < 560 ? 4 : 3;
  t.setMinutes(0, 0, 0);
  for (; t / 60000 <= derniereMinute(); t.setHours(t.getHours() + 1)) {
    if (t.getHours() % saut || t / 60000 < journee.debut) continue;
    const x = placeDe(t / 60000), texte = `${t.getHours()} h`, l = c.measureText(texte).width;
    c.fillStyle = "rgb(185 178 224 / .14)"; c.fillRect(Math.round(x), 0, 1, bas);
    if (x > l / 2 && x < L - l / 2) { c.fillStyle = teinte("--encre2"); c.fillText(texte, x - l / 2, H - 4); }
  }
  for (const r of journee.ralentissements) {
    const x = placeDe(r.debut), l = Math.max(4, placeDe(r.fin + 1) - x), actif = r === ralentissementA(moment());
    c.fillStyle = teinte("--disque");
    c.globalAlpha = actif ? .38 : .2; c.fillRect(x, 0, l, bas);
    c.globalAlpha = 1; c.fillRect(x, 0, l, 3);
  }
  // Une journée tient dans quelques centaines de points : chacun garde le pic de son intervalle.
  const pas = Math.max(1, Math.ceil(2.5 * journee.cpu.length / L)), y = (v) => bas - 1 - (bas - 10) * v / 100;
  const ligne = (serie, couleur, plein) => {
    let trait = [];
    const finir = () => {
      if (!trait.length) return;
      if (trait.length === 1) trait.push([trait[0][0] + 1.5, trait[0][1]]);
      c.beginPath();
      trait.forEach(([x, v], i) => (i ? c.lineTo(x, v) : c.moveTo(x, v)));
      c.strokeStyle = couleur; c.lineWidth = 1.6; c.lineJoin = "round"; c.stroke();
      if (plein) { c.lineTo(trait.at(-1)[0], bas); c.lineTo(trait[0][0], bas); c.closePath(); c.globalAlpha = .22; c.fillStyle = couleur; c.fill(); c.globalAlpha = 1; }
      trait = [];
    };
    for (let i = 0; i < serie.length; i += pas) {
      const vus = serie.slice(i, i + pas).filter((v) => v !== null);
      if (vus.length) trait.push([placeDe(journee.debut + Math.min(serie.length - 1, i + pas / 2)), y(Math.max(...vus))]); else finir();
    }
    finir();
  };
  ligne(journee.ram, T.ram); ligne(journee.cpu, T.cpu, true);
  const x = Math.max(1, Math.min(L - 1, placeDe(moment()))), v = valeurA("cpu", moment());
  c.fillStyle = T.encre; c.globalAlpha = .9; c.fillRect(x - 1, 0, 2, bas); c.globalAlpha = 1;
  if (v !== null) { c.beginPath(); c.arc(x, y(v), 4.5, 0, 7); c.fill(); }
}
// Un ralentissement d'une minute ne fait qu'un pixel : la souris s'y accroche en passant à côté.
function minuteSous(e) {
  const x = e.clientX - toileJour.getBoundingClientRect().left, exacte = journee.debut + Math.round(x / toileJour.clientWidth * (journee.cpu.length - 1));
  const pres = journee.ralentissements.find((r) => x >= placeDe(r.debut) - 5 && x <= placeDe(r.fin + 1) + 5);
  return pres ? Math.max(pres.debut, Math.min(pres.fin, exacte)) : exacte;
}
const survolerJour = (minute) => { if (journee && minute !== survolee) { survolee = minute; dessinerMoment(); } };
toileJour.addEventListener("pointermove", (e) => journee && survolerJour(minuteSous(e)));
toileJour.addEventListener("pointerleave", () => survolerJour(null));
toileJour.addEventListener("click", (e) => { if (journee) { choisie = minuteSous(e); dessinerMoment(); } });
toileJour.addEventListener("keydown", (e) => {
  const saut = { ArrowLeft: -5, ArrowRight: 5, PageDown: -60, PageUp: 60 }[e.key];
  if (!saut || !journee) return;
  e.preventDefault();
  choisie = moment() + saut; survolee = null;
  choisie = moment();
  dessinerMoment();
});
new ResizeObserver(() => jourVu() && tracerJournee()).observe($("#pq-cadre"));
document.fonts?.ready.then(() => jourVu() && tracerJournee());
