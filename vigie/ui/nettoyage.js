// Onglet Nettoyage : caches, montage vidéo, fichiers en double, restes d'applications et fichiers oubliés.
// Le réservoir contient ce qui est coché ; le reste flotte au-dessus. Cocher un
// élément le fait tomber dans le liquide, dont le niveau monte d'autant.
const MODES = {
  tout: { boite: $("#tout"), titre: "Nettoyage", bouton: "Tout vérifier", agir: verifierTout,
    detail: "Vigie cherche d'un seul coup les caches, ceux du montage vidéo, les fichiers en double, les restes d'applications et les fichiers oubliés. Rien ne part sans votre accord. macOS peut vous demander l'accès à vos dossiers." },
  caches: { boite: $("#categories"), titre: "Caches", bouton: "Rechercher", agir: chercherCaches,
    detail: "Recherche des caches et journaux que macOS et vos applications savent recréer. Vos documents ne sont jamais concernés." },
  montage: { boite: $("#montage"), titre: "Montage vidéo", bouton: "Rechercher", agir: chercherMontage,
    detail: "Recherche des caches, rendus et proxys de DaVinci Resolve, Premiere Pro, After Effects, Final Cut Pro, iMovie et CapCut. Vos projets et vos rushes ne sont jamais concernés." },
  doublons: { boite: $("#doublons"), titre: "Fichiers en double", bouton: "Rechercher", agir: chercherDoublons,
    detail: "Vigie compare le contenu des fichiers de plus de 1 Mo de votre dossier personnel, sans rien envoyer hors de ce Mac. Un exemplaire reste toujours en place." },
  restes: { boite: $("#restes"), titre: "Restes d'applications", bouton: "Rechercher", agir: chercherRestes,
    detail: "Recherche de ce que des applications supprimées ont laissé dans votre bibliothèque : caches, réglages, données." },
  oublies: { boite: $("#oublies"), titre: "Fichiers oubliés", bouton: "Rechercher", agir: chercherOublies,
    detail: "Recherche des gros fichiers et des vieux téléchargements qui n'ont pas servi depuis des mois. Rien ne part sans votre accord." },
};
for (const m of Object.values(MODES)) Object.assign(m, { etat: "neuf", bloque: false, relire: null, choix: 0, total: 0, gouttes: [] });
let mode = "tout";

/** Change ce qu'affiche un mode, à l'écran seulement s'il est ouvert. */
function presenter(cle, changement) {
  Object.assign(MODES[cle], changement);
  if (verifie) resumer();
  if (cle === mode || mode === "tout") afficherMode();
}
function afficherMode() {
  const m = MODES[mode], b = $("#scanner"), relire = $("#net-relire");
  $("#net-titre").textContent = m.titre;
  $("#net-detail").textContent = m.detail;
  b.textContent = m.bouton;
  b.disabled = m.bloque;
  b.onclick = m.agir;
  relire.hidden = !m.relire;
  relire.onclick = m.relire;
  document.querySelectorAll("#net-mode button").forEach((x) => x.setAttribute("aria-pressed", x.dataset.mode === mode));
  for (const [cle, { boite }] of Object.entries(MODES)) boite.hidden = cle !== mode;
  dessinerOu();
  const part = m.avance ?? (m.total ? m.choix / m.total : 0);
  niveau(NET, 92 * part);
  $("#net-total").textContent = m.avance != null ? pct(100 * m.avance) : m.total ? octets(m.choix) : "0";
  $(".bac[data-cle=net] .nom").textContent = m.avance != null ? "comparés" : "sélectionnés";
  $("#net-sous").textContent = m.avance == null && m.total ? `sur ${octets(m.total)} trouvés` : "";
  eau.definirGouttes(NET, m.gouttes);
}
function choisirMode(cle) {
  mode = cle;
  viser(null);
  $("#nettoyage").scrollTop = 0;
  afficherMode();
}
document.querySelectorAll("#net-mode button").forEach((b) => (b.onclick = () => choisirMode(b.dataset.mode)));

const somme = (l) => l.reduce((s, x) => s + Number(x.dataset?.octets ?? x), 0);
const casesDe = (cle) => [...MODES[cle].boite.querySelectorAll(".elements input")];
const cochees = (cle) => casesDe(cle).filter((c) => c.checked);
const goutte = (id, nom, place, total, sort) => ({ id, nom, valeur: octets(place), titre: nom, detail: `${octets(place)}, ${sort}`, taille: place / total * .5 });

/** Une case qui commande toutes les autres, avec son état intermédiaire. */
function maitresse(liste, titre, apres) {
  const tout = el("input", { type: "checkbox", "aria-label": `Tout sélectionner : ${titre}` });
  const maj = () => {
    const n = liste.filter((x) => x.checked).length;
    tout.checked = n === liste.length;
    tout.indeterminate = n > 0 && n < liste.length;
  };
  tout.onchange = () => { liste.forEach((x) => (x.checked = tout.checked)); maj(); apres(); };
  liste.forEach((x) => (x.onchange = () => { maj(); apres(); }));
  maj();
  return tout;
}
const voir = (id, nom) => el("button", { class: "discret voir", "aria-label": `Voir ${nom} dans le Finder`, onclick: async () => {
  if (!await api().montrer_element(id)) dire("Cet élément n'est plus à cet endroit.");
} }, "Voir");

const moisDe = (date) => new Date(date * 1000).toLocaleDateString("fr-FR", { month: "long", year: "numeric" });
/** La deuxième ligne d'un élément : [texte, ce qu'il montre au survol]. */
const precision = (e) => (e.identifiant ? [`${e.identifiant}, modifié ${depuis(Date.now() / 1000 - e.date)}`, e.lieux.join("\n")]
  : e.servi ? [`Servi ${depuis(Date.now() / 1000 - e.date)}, ${e.lieu}`, e.lieu]
  : e.lieu ? [`Rien depuis ${moisDe(e.date)}, ${e.lieu}`, `${e.lieu}/${e.nom}`] : null);

// Ces modes ont la même forme : des catégories repliées, avec leurs éléments.
function dessinerCategories(cle, categories, ouvertes, avant = [], apres = []) {
  MODES[cle].boite.replaceChildren(...avant, ...categories.filter((c) => c.elements.length).map((c) => {
    const liste = c.elements.map((e) => el("input", { type: "checkbox", checked: e.garde ?? (c.precoche && e.coche !== false), "data-id": e.id, "data-octets": e.octets, "data-nom": e.nom }));
    return el("div", { class: "categorie" },
      el("header", {}, maitresse(liste, c.titre, () => compter(cle)), el("div", {}, el("h2", {}, c.titre), el("p", {}, c.detail)), el("b", {}, octets(c.octets))),
      el("details", { open: ouvertes }, el("summary", {}, `Voir le détail (${c.elements.length})`),
        el("ul", { class: "elements" }, ...c.elements.map((e, i) => lier(el("li", {},
          el("label", {}, liste[i], el("span", {}, e.nom, ...(precision(e) ? [el("small", { title: precision(e)[1] }, precision(e)[0])] : [])), el("b", {}, octets(e.octets))),
          ...(precision(e) ? [voir(e.id, e.nom)] : [])), `${NET}:${e.id}`)))));
  }), ...apres);
  compter(cle);
}
function compter(cle) {
  const toutes = casesDe(cle), choix = somme(toutes.filter((c) => c.checked)), total = somme(toutes);
  const libres = toutes.filter((c) => !c.checked).sort((a, b) => b.dataset.octets - a.dataset.octets).slice(0, 10);
  presenter(cle, { choix, total, bloque: !choix,
    bouton: !choix ? "Rien de sélectionné" : cle === "caches" ? `Supprimer ${octets(choix)}` : `Jeter ${octets(choix)}`,
    gouttes: libres.map((c) => goutte(c.dataset.id, c.dataset.nom, Number(c.dataset.octets), total, "conservé")) });
}

/** Lance une recherche, et rend la main à la personne si elle échoue. */
async function rechercher(cle, recherche) {
  presenter(cle, { etat: "cherche", bouton: "Recherche…", bloque: true, relire: null });
  try { await recherche(); }
  catch (e) {
    console.error(e);
    dire("La recherche a échoué. Relancez-la.");
    presenter(cle, { etat: "echec", bouton: "Rechercher", bloque: false, avance: null, agir: () => rechercher(cle, recherche) });
  }
  if (!enGroupe) dessinerCorbeille();
}
const rien = (cle, titre, detail, agir) => { MODES[cle].boite.replaceChildren(); presenter(cle, { etat: "rien", titre, detail, agir, bouton: "Rechercher à nouveau", bloque: false, relire: null, choix: 0, total: 0, gouttes: [] }); };
function viderReservoir(cle) {
  presenter(cle, { choix: 0, gouttes: [] });
  if (cle === mode || mode === "tout") eau.eclabousser(NET, eau.bacs[NET].l / 2, 2);
}
const aLaCorbeille = (r, raison) => (r.nombre ? `${octets(r.octets)} à la corbeille. Videz-la pour récupérer la place.` : "Rien n'a été déplacé.")
  + (r.echecs ? ` ${pluriel(r.echecs, "Un élément reste", "éléments restent")} en place : ${raison}.` : "");

// --- Caches -------------------------------------------------------------------------------
function chercherCaches() {
  return rechercher("caches", async () => {
    const scan = await api().scanner(), total = scan.categories.reduce((s, c) => s + c.octets, 0);
    const detail = scan.ignores.length
      ? `Applications ouvertes, laissées de côté : ${scan.ignores.join(", ")}. Quittez-les pour les inclure.`
      : "Vos documents ne sont jamais concernés.";
    if (!total) return rien("caches", "Rien à nettoyer", detail, chercherCaches);
    presenter("caches", { etat: "trouve", titre: `${octets(total)} à récupérer`, detail, agir: nettoyer, relire: chercherCaches });
    dessinerCategories("caches", scan.categories, false);
  });
}
async function viderCaches() {
  presenter("caches", { etat: "agit", bouton: "Suppression…", bloque: true, relire: null });
  const r = await api().nettoyer(cochees("caches").map((c) => c.dataset.id));
  viderReservoir("caches");
  return { octets: r.libere, echecs: r.echecs };
}
async function nettoyer() {
  if (!await confirmer(`Supprimer ${octets(MODES.caches.choix)} ?`, "La suppression est définitive. Les applications recréeront ces fichiers au besoin, et leur prochain lancement peut être un peu plus lent.", "Supprimer")) return;
  const r = await viderCaches();
  dire(`${octets(r.octets)} supprimés.` + (r.echecs ? ` ${nombre(r.echecs)} éléments en cours d'utilisation ou protégés ont été conservés.` : ""));
  chercherCaches();
}

// --- Montage vidéo ----------------------------------------------------------------------------
// Les disques externes où chercher aussi, au choix de la personne.
const pourMontage = () => externes.filter((d) => !d.sauvegarde && !d.lecture_seule);
function dessinerOu() {
  const disques = pourMontage(), ou = $("#net-ou"), occupe = ["cherche", "agit"].includes(MODES.montage.etat);
  ou.hidden = mode !== "montage" || !disques.length;
  const image = JSON.stringify([occupe, disques.map((d) => [d.id, d.nom, d.montage])]);
  if (ou.dataset.image === image) return;
  ou.dataset.image = image;
  $("div", ou).replaceChildren(...disques.map((d) => el("label", { class: "bascule" },
    el("input", { type: "checkbox", role: "switch", checked: d.montage, disabled: occupe, onchange: (e) => chercherSur(d.id, e.target.checked) }), el("i", { "aria-hidden": "true" }), d.nom)));
}
async function chercherSur(id, actif) {
  await api().choisir_disque(id, actif);
  externes = externes.map((d) => (d.id === id ? { ...d, montage: actif } : d));
  dessinerOu();
  if (["trouve", "rien"].includes(MODES.montage.etat)) chercherMontage();
}
function arreterMontage() {
  presenter("montage", { bloque: true });
  api().arreter_montage();
}
function chercherMontage() {
  return rechercher("montage", async () => {
    if (pourMontage().some((d) => d.montage)) presenter("montage", { bouton: "Arrêter", bloque: false, agir: arreterMontage });
    const { categories, ignores, logiciels, refuses, arrete } = await api().chercher_montage();
    const total = categories.reduce((s, c) => s + c.octets, 0), mesure = logiciels.reduce((s, l) => s + l.octets, 0);
    const avis = [arrete && "Recherche arrêtée avant la fin.",
      ignores.length && `Logiciels ouverts, laissés de côté : ${ignores.join(", ")}. Quittez-les pour les inclure.`,
      refuses.length && `Disques non lus : ${refuses.join(", ")}. Analysez-les dans l'onglet Stockage pour savoir pourquoi.`].filter(Boolean).join(" ");
    const aFaire = logiciels.length ? [el("div", { class: "categorie" },
      el("header", {}, el("div", {}, el("h2", {}, "À libérer dans le logiciel"), el("p", {}, "Ces fichiers se recréent aussi, mais seul le logiciel peut les retirer proprement.")), el("b", {}, octets(mesure))),
      el("ul", { class: "elements conseils" }, ...logiciels.map((l) => el("li", {},
        el("span", {}, l.nom, el("small", { title: l.conseil }, l.conseil)), el("b", {}, octets(l.octets)), voir(l.id, l.nom)))))] : [];
    if (!total) {
      rien("montage", mesure ? `${octets(mesure)} à libérer dans ${[...new Set(logiciels.map((l) => l.logiciel))].join(", ")}` : "Aucun cache de montage",
        avis || (mesure ? "Vigie mesure ces fichiers sans y toucher." : "Vigie a regardé les emplacements habituels de ces logiciels."), chercherMontage);
      presenter("montage", { detaille: mesure > 0 });
      return MODES.montage.boite.replaceChildren(...aFaire);
    }
    presenter("montage", { etat: "trouve", titre: `${octets(total)} de caches vidéo`, agir: jeterMontage, relire: chercherMontage,
      detail: avis || "Le logiciel les recrée à partir de vos rushes. Cochés d'avance\u00a0: ceux qui n'ont pas servi depuis 30 jours." });
    dessinerCategories("montage", categories, true, [], aFaire);
  });
}
const RECREES = "Le logiciel recréera les caches de montage à partir de vos rushes : gardez-les. Rouvrir un projet prendra plus de temps.";
async function viderMontage() {
  presenter("montage", { etat: "agit", bouton: "En cours…", bloque: true, relire: null });
  const r = await api().jeter_montage(cochees("montage").map((c) => c.dataset.id));
  viderReservoir("montage");
  return r;
}
async function jeterMontage() {
  if (!await confirmer(`Mettre ${octets(MODES.montage.choix)} à la corbeille ?`, `${RECREES} Vous pourrez ressortir ces fichiers tant que la corbeille n'est pas vidée.`, "Mettre à la corbeille")) return;
  dire(aLaCorbeille(await viderMontage(), "protégé, ou son logiciel est ouvert"));
  chercherMontage();
}

// --- Restes d'applications ------------------------------------------------------------------
function chercherRestes() {
  return rechercher("restes", async () => {
    const { categories } = await api().chercher_restes(), total = categories.reduce((s, c) => s + c.octets, 0);
    if (!categories.some((c) => c.elements.length)) return rien("restes", "Aucun reste trouvé", "Vigie ne propose que les fichiers dont l'application a disparu à coup sûr.", chercherRestes);
    const noms = new Set(categories.flatMap((c) => c.elements.map((e) => e.identifiant)));
    presenter("restes", { etat: "trouve", titre: `${octets(total)} de restes`, agir: jeterRestes, relire: chercherRestes,
      detail: `${pluriel(noms.size, "Une application n'est plus", "applications ne sont plus")} sur ce Mac mais y ${noms.size > 1 ? "ont" : "a"} laissé des fichiers.` });
    dessinerCategories("restes", categories, true);
  });
}
async function viderRestes() {
  presenter("restes", { etat: "agit", bouton: "En cours…", bloque: true, relire: null });
  const r = await api().jeter_restes(cochees("restes").map((c) => c.dataset.id));
  viderReservoir("restes");
  return r;
}
async function jeterRestes() {
  if (!await confirmer(`Mettre ${octets(MODES.restes.choix)} à la corbeille ?`, "Si vous réinstallez une de ces applications, elle repartira de zéro. Vous pourrez ressortir ces fichiers tant que la corbeille n'est pas vidée.", "Mettre à la corbeille")) return;
  dire(aLaCorbeille(await viderRestes(), "protégé, ou son application est revenue"));
  chercherRestes();
}

// --- Fichiers en double -----------------------------------------------------------------------
let groupes = [];
function arreterDoublons() {
  presenter("doublons", { bloque: true });
  api().arreter_doublons();
}
function chercherDoublons() {
  return rechercher("doublons", async () => {
    await api().chercher_doublons();
    MODES.doublons.boite.replaceChildren();
    presenter("doublons", { titre: "Recherche en cours", bouton: "Arrêter", bloque: false, choix: 0, total: 0, gouttes: [], avance: 0, agir: arreterDoublons });
    for (;;) {
      const e = await api().etat_doublons();
      if (e.etat !== "en_cours") { presenter("doublons", { avance: null }); finDoublons(e); break; }
      const lecture = e.phase === "lecture";
      presenter("doublons", { avance: lecture || !e.a_lire ? 0 : Math.min(1, e.lu / e.a_lire),
        detail: lecture ? `Lecture de vos dossiers : ${nombre(e.vus)} fichiers.` : `Comparaison : ${octets(e.lu)} sur ${octets(e.a_lire)}.` });
      await new Promise((r) => setTimeout(r, 300));
    }
  });
}
function finDoublons(e) {
  // Un fichier en double se trie ici, pas parmi les oubliés : les deux exemplaires partiraient.
  if (["trouve", "rien"].includes(MODES.oublies.etat)) trierOublies();
  if (e.etat === "arrete") {
    rien("doublons", "Recherche arrêtée", "Rien n'a été modifié.", chercherDoublons);
    return presenter("doublons", { etat: "arrete" });
  }
  if (e.etat !== "fini") throw new Error(e.message);
  groupes = e.groupes;
  const notes = [e.partages && `${pluriel(e.partages, "Une autre copie partage", "autres copies partagent")} déjà ${e.partages > 1 ? "leur" : "sa"} place avec l'original : ${e.partages > 1 ? "les" : "la"} jeter ne libérerait rien.`,
    e.illisibles && `${pluriel(e.illisibles, "Un dossier protégé n'a", "dossiers protégés n'ont")} pas pu être lu${e.illisibles > 1 ? "s" : ""}.`].filter(Boolean).join(" ");
  if (!groupes.length) return rien("doublons", "Aucun doublon à jeter", notes || "Aucun fichier de plus de 1 Mo n'existe en double dans votre dossier personnel.", chercherDoublons);
  const gain = groupes.reduce((s, g) => s + aGagner(g), 0);
  presenter("doublons", { etat: "trouve", titre: `${octets(gain)} en double`, detail: notes || "Les contenus ont été comparés en entier : ces copies sont strictement identiques.", agir: jeterDoublons, relire: chercherDoublons });
  dessinerDoublons(e.autres);
}
const aGagner = (g, cochees = 0) => g.octets * (g.copies.length - 1 - cochees);

function dessinerDoublons(autres) {
  const toutes = [];
  const blocs = groupes.map((g) => {
    const liste = g.copies.map((c) => el("input", { type: "checkbox", checked: c.coche, disabled: c.fixe, "data-id": c.id, "data-fixe": c.fixe && "1" }));
    const lignes = g.copies.map((c, i) => el("li", {},
      el("label", {}, liste[i], el("span", {}, c.nom, el("small", {}, `${c.lieu}, créé le ${new Date(c.date * 1000).toLocaleDateString("fr-FR")}`)), el("b")), voir(c.id, c.nom)));
    // La dernière copie non cochée ne peut pas l'être : un exemplaire reste toujours.
    const maj = () => {
      const libres = liste.filter((x) => !x.checked);
      liste.forEach((x, i) => {
        const gardee = libres.length === 1 && x === libres[0];
        x.disabled = gardee || !!x.dataset.fixe;
        $("b", lignes[i]).textContent = x.checked ? "À jeter" : x.disabled ? "Gardé" : "";
      });
    };
    liste.forEach((x) => (x.onchange = () => { maj(); compterDoublons(); }));
    toutes.push({ liste, maj });
    maj();
    return lier(el("div", { class: "categorie doublon" },
      el("header", {}, el("div", {}, el("h2", {}, g.nom), el("p", {}, `${g.copies.length} exemplaires de ${octets(g.octets)}`)), el("b", {}, octets(aGagner(g)))),
      el("ul", { class: "elements" }, ...lignes)), `${NET}:${g.copies[0].id}`);
  });
  const cocher = (tous) => { toutes.forEach(({ liste, maj }, i) => { liste.forEach((x, j) => (x.checked = tous && j > 0 && !groupes[i].copies[j].fixe)); maj(); }); compterDoublons(); };
  MODES.doublons.boite.replaceChildren(
    el("div", { class: "aide-doublons" }, el("p", {}, "Cochées d'avance : les copies restées dans Téléchargements, et celles nommées « copie » à côté de l'original."),
      el("button", { class: "discret", onclick: () => cocher(true) }, "Cocher toutes les copies"), el("button", { class: "discret", onclick: () => cocher(false) }, "Tout décocher")),
    ...blocs, ...(autres ? [el("p", { class: "aide" }, `${pluriel(autres, "Un autre fichier en double, plus petit, apparaîtra", "autres fichiers en double, plus petits, apparaîtront")} à une prochaine recherche.`)] : []));
  compterDoublons();
}
function compterDoublons() {
  const parties = new Set(cochees("doublons").map((c) => c.dataset.id));
  const restent = groupes.map((g) => [g, aGagner(g, g.copies.filter((c) => parties.has(c.id)).length)]);
  const total = groupes.reduce((s, g) => s + aGagner(g), 0), choix = total - restent.reduce((s, [, r]) => s + r, 0);
  presenter("doublons", { choix, total, bloque: !choix, bouton: choix ? `Jeter ${octets(choix)}` : "Rien de sélectionné",
    gouttes: restent.filter(([, r]) => r > 0).sort((a, b) => b[1] - a[1]).slice(0, 10).map(([g, r]) => goutte(g.copies[0].id, g.nom, r, total, "encore en double")) });
}
async function viderDoublons() {
  presenter("doublons", { etat: "agit", bouton: "En cours…", bloque: true, relire: null });
  const r = await api().jeter_doublons(cochees("doublons").map((c) => c.dataset.id));
  viderReservoir("doublons");
  return r;
}
async function jeterDoublons() {
  const n = cochees("doublons").length;
  if (!await confirmer(`Mettre ${pluriel(n, "une copie", "copies")} à la corbeille ?`, "Un exemplaire de chaque fichier reste en place. Si un montage ou un projet utilise une de ces copies, il ne la trouvera plus. Vous pourrez les ressortir tant que la corbeille n'est pas vidée.", "Mettre à la corbeille")) return;
  dire(aLaCorbeille(await viderDoublons(), "protégé, ou modifié depuis la recherche"));
  finDoublons(await api().etat_doublons());
  dessinerCorbeille();
}

// --- Fichiers oubliés -------------------------------------------------------------------------
const PERIODES = { 3: "3 mois", 6: "6 mois", 12: "un an" };
function chercherOublies() {
  return rechercher("oublies", async () => dessinerOublies(await api().chercher_oublies()));
}
/** Reprend la dernière recherche, en gardant ce que la personne a coché ou décoché. */
async function trierOublies(mois) {
  try {
    const r = await api().trier_oublies(mois), avant = new Map(casesDe("oublies").map((c) => [c.dataset.id, c.checked]));
    for (const c of r.categories) for (const e of c.elements) e.garde = avant.get(e.id);
    dessinerOublies(r);
  } catch (e) { console.error(e); dire("Le tri a échoué. Relancez la recherche."); }
}
function dessinerOublies({ mois, categories, autres, doubles }) {
  const periode = el("div", { class: "aide-doublons" }, el("p", {}, "Sans servir depuis"),
    el("div", { class: "choix", role: "group", "aria-label": "Sans servir depuis" }, ...Object.entries(PERIODES).map(([m, nom]) =>
      el("button", { "aria-pressed": String(Number(m) === mois), onclick: async () => {
        await trierOublies(Number(m));
        $("#oublies [aria-pressed=true]")?.focus();  // le bouton cliqué vient d'être redessiné
      } }, nom))));
  const n = categories.reduce((s, c) => s + c.elements.length, 0), total = categories.reduce((s, c) => s + c.octets, 0);
  const notes = [autres && `${pluriel(autres, "Un autre fichier, plus petit, apparaîtra", "autres fichiers, plus petits, apparaîtront")} quand vous aurez trié ceux-ci.`,
    doubles && `${pluriel(doubles, "Un fichier en double se trie", "fichiers en double se trient")} dans Doublons.`].filter(Boolean).join(" ");
  const aide = notes ? [el("p", { class: "aide" }, notes)] : [];
  if (!n) {
    rien("oublies", "Aucun fichier oublié", `Vos gros fichiers ont tous servi, ou sont arrivés sur ce Mac, depuis moins ${mois === 12 ? "d'un an" : `de ${PERIODES[mois]}`}.`, chercherOublies);
    return MODES.oublies.boite.replaceChildren(periode, ...aide);
  }
  presenter("oublies", { etat: "trouve", titre: `${octets(total)} oubliés`, agir: jeterOublies, relire: chercherOublies,
    detail: `${pluriel(n, "Un fichier n'a laissé", "fichiers n'ont laissé")} aucune trace d'utilisation depuis ${PERIODES[mois]}. Un logiciel de montage peut lire un fichier sans laisser de trace : vérifiez vos projets.` });
  const nuage = new Set(categories.flatMap((c) => c.elements.filter((e) => e.icloud).map((e) => e.id)));
  dessinerCategories("oublies", categories, true, [periode], aide);
  for (const c of casesDe("oublies")) if (nuage.has(c.dataset.id)) c.dataset.icloud = "1";
}
const PROJETS = "Si un montage ou un projet utilise un de ces fichiers, il ne le trouvera plus.";
const nuages = () => cochees("oublies").some((c) => c.dataset.icloud) && "Certains sont dans iCloud : ils partiront aussi de vos autres appareils.";
async function viderOublies(ids = cochees("oublies").map((c) => c.dataset.id)) {
  presenter("oublies", { etat: "agit", bouton: "En cours…", bloque: true, relire: null });
  const r = await api().jeter_oublies(ids);
  viderReservoir("oublies");
  return r;
}
async function jeterOublies() {
  const ids = cochees("oublies").map((c) => c.dataset.id);
  if (!await confirmer(`Mettre ${octets(MODES.oublies.choix)} à la corbeille ?`, [PROJETS, nuages(), "Vous pourrez les ressortir tant que la corbeille n'est pas vidée."].filter(Boolean).join(" "), "Mettre à la corbeille")) return;
  dire(aLaCorbeille(await viderOublies(ids), "protégé, ou modifié depuis la recherche"));
  await trierOublies();
  dessinerCorbeille();
}

// --- Tout à la fois -----------------------------------------------------------------------------
// Une carte par recherche, toujours d'accord avec l'onglet qui la détaille.
const PARTIES = {
  caches: { nom: "Caches", sort: "Suppression définitive.", vider: viderCaches },
  montage: { nom: "Montage vidéo", sort: "À la corbeille.", vider: viderMontage },
  doublons: { nom: "Fichiers en double", sort: "À la corbeille, sauf un exemplaire.", vider: viderDoublons },
  restes: { nom: "Restes d'applications", sort: "À la corbeille.", vider: viderRestes },
  // `avis` : à la personne de juger, donc seul ce qu'elle coche compte dans le total.
  oublies: { nom: "Fichiers oubliés", sort: "À la corbeille.", vider: viderOublies, avis: true },
};
let verifie = false, enGroupe = false;
for (const [cle, p] of Object.entries(PARTIES)) {
  p.case = el("input", { type: "checkbox", checked: true, "aria-label": p.nom, onchange: () => { resumer(); afficherMode(); } });
  p.texte = el("p");
  p.poids = el("b");
  p.detail = el("button", { class: "discret", "aria-label": `Détail : ${p.nom}`, onclick: () => choisirMode(cle) }, "Détail");
  p.carte = lier(el("div", { class: "categorie carte" }, el("header", {}, p.case, el("div", {}, el("h2", {}, p.nom), p.texte), p.poids, p.detail)), `${NET}:${cle}`);
}
const vu = (cle) => ["trouve", "agit"].includes(MODES[cle].etat);
const compte = (cle) => (!vu(cle) ? 0 : PARTIES[cle].avis ? MODES[cle].choix : MODES[cle].total);
const retenu = (cle) => (vu(cle) && PARTIES[cle].case.checked ? MODES[cle].choix : 0);

const arretables = () => ["montage", "doublons"].filter((c) => MODES[c].etat === "cherche" && !MODES[c].bloque);

function resumer() {
  const cles = Object.keys(PARTIES), en = (...etats) => cles.some((c) => etats.includes(MODES[c].etat));
  for (const [cle, p] of Object.entries(PARTIES)) {
    const m = MODES[cle], pret = m.etat === "trouve";
    p.case.disabled = !pret || !m.choix;
    p.case.style.visibility = m.choix || m.etat === "cherche" ? "" : "hidden";  // rien à décocher
    p.poids.textContent = vu(cle) && m.choix ? octets(m.choix) : "";
    p.detail.hidden = !vu(cle) && m.etat !== "echec" && !(m.etat === "rien" && m.detaille);
    p.texte.textContent = { neuf: "En attente", cherche: m.avance != null ? m.detail : "Recherche…", agit: "Nettoyage…", echec: "La recherche a échoué. Relancez-la dans son détail.", rien: `${m.titre}.`, arrete: `${m.titre}.`,
      trouve: `${octets(m.total)} ${p.avis ? "à revoir" : "trouvés"}` + (m.choix ? `. ${p.sort}` : ", rien de coché : ouvrez le détail pour choisir.") }[m.etat];
  }
  const choix = somme(cles.map(retenu)), total = somme(cles.map(compte)), d = MODES.doublons, avis = vu("oublies") && MODES.oublies.total;
  const base = { choix, total, avance: null, relire: null, bloque: true };
  Object.assign(MODES.tout, base, en("agit") ? { titre: "Nettoyage en cours", detail: "Quelques secondes suffisent en général.", bouton: "En cours…" }
    : en("cherche") ? { titre: "Vérification en cours", detail: "Cela peut prendre quelques minutes si vous avez beaucoup de gros fichiers.", bouton: "Arrêter", bloque: !arretables().length, agir: () => arretables().forEach((c) => (c === "montage" ? arreterMontage() : arreterDoublons())), avance: d.etat === "cherche" ? d.avance : null }
      : total ? { titre: `${octets(total)} à récupérer`, detail: "Le plus sûr est coché d'avance. Ouvrez un détail pour choisir vous-même.", bouton: choix ? `Nettoyer ${octets(choix)}` : "Rien de sélectionné", bloque: !choix, agir: nettoyerTout, relire: verifierTout }
        : { bouton: "Tout vérifier", bloque: false, agir: verifierTout, ...(en("echec", "arrete")
          ? { titre: "Vérification incomplète", detail: "Une recherche n'est pas allée au bout. Relancez la vérification." }
          : avis ? { titre: `${octets(avis)} à revoir`, detail: "Rien d'autre à nettoyer. Ouvrez le détail des fichiers oubliés pour choisir." }
            : { titre: "Rien à nettoyer", detail: "Aucun cache, doublon, reste d'application ni fichier oublié à retirer." }) });
  MODES.tout.gouttes = en("cherche") || !total ? [] : cles.map((c) => [c, compte(c) - retenu(c)]).filter(([, reste]) => reste > 0)
    .map(([c, reste]) => goutte(c, PARTIES[c].nom, reste, total, "non sélectionnés"));
}
/**
 * Restes et montage passent avant les caches : ce qui est aux deux ne doit compter qu'une fois.
 * Les oubliés passent avant les doublons, dont la lecture laisserait une trace récente.
 */
async function verifierTout() {
  verifie = enGroupe = true;
  MODES.tout.boite.replaceChildren(...Object.values(PARTIES).map((p) => p.carte));
  for (const p of Object.values(PARTIES)) p.case.checked = true;
  const attente = { etat: "cherche", bouton: "Recherche…", bloque: true, relire: null, avance: null }, lances = MODES.doublons.etat === "cherche";
  for (const c of lances ? ["caches", "montage"] : ["caches", "montage", "doublons"]) presenter(c, attente);
  const doublons = chercherOublies().then(() => lances || chercherDoublons());
  await chercherRestes();
  await chercherMontage();
  await chercherCaches();
  dessinerCorbeille();
  await doublons;
  enGroupe = false;
}
async function nettoyerTout() {
  const cles = Object.keys(PARTIES).filter(retenu), caches = retenu("caches"), doublons = retenu("doublons"), oublies = retenu("oublies"), montage = retenu("montage"), jetes = doublons + oublies + montage + retenu("restes");
  const phrases = [caches && `${octets(caches)} de caches seront supprimés définitivement. Les applications les recréeront au besoin.`,
    jetes && `${octets(jetes)} iront à la corbeille, et pourront en ressortir tant qu'elle n'est pas vidée.`,
    montage && RECREES,
    [doublons && "Un exemplaire de chaque fichier en double reste en place.", (doublons || oublies) && PROJETS, oublies && nuages()].filter(Boolean).join(" ")];
  if (!await confirmer(`Nettoyer ${octets(caches + jetes)} ?`, phrases.filter(Boolean).join("\n\n"), "Nettoyer")) return;
  enGroupe = true;
  for (const c of cles) presenter(c, { etat: "agit", bloque: true, relire: null });
  let supprimes = 0, corbeille = 0, echecs = 0;
  for (const c of cles) {
    try {
      const r = await PARTIES[c].vider();
      if (c === "caches") supprimes = r.octets; else corbeille += r.octets;
      echecs += r.echecs;
    } catch (e) { console.error(e); echecs++; }  // la recherche qui suit dira ce qui reste
  }
  const faits = [supprimes && `${octets(supprimes)} supprimés`, corbeille && `${octets(corbeille)} à la corbeille`].filter(Boolean).join(", ");
  dire(`${faits || "Rien n'a été retiré"}.` + (corbeille ? " Videz-la pour récupérer la place." : "")
    + (echecs ? ` ${pluriel(echecs, "Un élément protégé ou en cours d'utilisation reste", "éléments protégés ou en cours d'utilisation restent")} en place.` : ""));
  if (cles.includes("doublons")) {
    try { finDoublons(await api().etat_doublons()); }
    catch (e) { console.error(e); presenter("doublons", { etat: "echec", bouton: "Rechercher", bloque: false, agir: chercherDoublons }); }
  }
  if (cles.includes("oublies")) await trierOublies();
  if (cles.includes("restes")) await chercherRestes();
  if (cles.includes("montage")) await chercherMontage();
  if (cles.includes("caches")) await chercherCaches();
  enGroupe = false;
  dessinerCorbeille();
}

// --- Corbeille --------------------------------------------------------------------------------
async function dessinerCorbeille() {
  const t = await api().corbeille();
  const vider = el("button", { class: "discret", disabled: t.vide }, "Vider la corbeille");
  vider.onclick = async () => {
    if (!await confirmer("Vider la corbeille ?", "Son contenu sera supprimé définitivement.", "Vider la corbeille")) return;
    vider.disabled = true;
    const r = await api().vider_corbeille();
    dire(r.message);
    if (r.ok) $("p", vider.parentElement).textContent = "Vide.";
    else vider.disabled = false;
  };
  $("#corbeille").replaceChildren(el("div", { class: "categorie" }, el("header", {},
    el("div", {}, el("h2", {}, "Corbeille"), el("p", {}, t.vide ? "Vide." : t.lisible ? "Fichiers que vous avez déjà jetés." : "macOS ne permet pas d'en lire la taille, mais vous pouvez la vider.")),
    el("b", {}, t.octets ? octets(t.octets) : ""), vider)));
}
afficherMode();
