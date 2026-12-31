// Onglet Nettoyage : caches, fichiers en double et restes d'applications.
// Le réservoir contient ce qui est coché ; le reste flotte au-dessus. Cocher un
// élément le fait tomber dans le liquide, dont le niveau monte d'autant.
const MODES = {
  caches: { boite: $("#categories"), titre: "Nettoyage", bouton: "Rechercher", agir: chercherCaches,
    detail: "Recherche des caches et journaux que macOS et vos applications savent recréer. Vos documents ne sont jamais concernés." },
  doublons: { boite: $("#doublons"), titre: "Fichiers en double", bouton: "Rechercher", agir: chercherDoublons,
    detail: "Vigie compare le contenu des fichiers de plus de 1 Mo de votre dossier personnel, sans rien envoyer hors de ce Mac. Un exemplaire reste toujours en place." },
  restes: { boite: $("#restes"), titre: "Restes d'applications", bouton: "Rechercher", agir: chercherRestes,
    detail: "Recherche de ce que des applications supprimées ont laissé dans votre bibliothèque : caches, réglages, données." },
};
for (const m of Object.values(MODES)) Object.assign(m, { bloque: false, relire: null, choix: 0, total: 0, gouttes: [] });
let mode = "caches";

/** Change ce qu'affiche un mode, à l'écran seulement s'il est ouvert. */
function presenter(cle, changement) {
  Object.assign(MODES[cle], changement);
  if (cle === mode) afficherMode();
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
  const part = m.avance ?? (m.total ? m.choix / m.total : 0);
  niveau(NET, 92 * part);
  $("#net-total").textContent = m.avance != null ? pct(100 * m.avance) : m.total ? octets(m.choix) : "0";
  $(".bac[data-cle=net] .nom").textContent = m.avance != null ? "comparés" : "sélectionnés";
  $("#net-sous").textContent = m.avance == null && m.total ? `sur ${octets(m.total)} trouvés` : "";
  eau.definirGouttes(NET, m.gouttes);
}
document.querySelectorAll("#net-mode button").forEach((b) => (b.onclick = () => { mode = b.dataset.mode; viser(null); afficherMode(); }));

const somme = (l) => l.reduce((s, x) => s + Number(x.dataset?.octets ?? x), 0);
const casesDe = (cle) => [...MODES[cle].boite.querySelectorAll(".elements input")];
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

// Caches et restes ont la même forme : des catégories repliées, avec leurs éléments.
function dessinerCategories(cle, categories, ouvertes) {
  MODES[cle].boite.replaceChildren(...categories.filter((c) => c.elements.length).map((c) => {
    const liste = c.elements.map((e) => el("input", { type: "checkbox", checked: c.precoche && e.coche !== false, "data-id": e.id, "data-octets": e.octets, "data-nom": e.nom }));
    return el("div", { class: "categorie" },
      el("header", {}, maitresse(liste, c.titre, () => compter(cle)), el("div", {}, el("h2", {}, c.titre), el("p", {}, c.detail)), el("b", {}, octets(c.octets))),
      el("details", { open: ouvertes }, el("summary", {}, `Voir le détail (${c.elements.length})`),
        el("ul", { class: "elements" }, ...c.elements.map((e, i) => lier(el("li", {},
          el("label", {}, liste[i], el("span", {}, e.nom, ...(e.identifiant ? [el("small", { title: e.lieux.join("\n") }, `${e.identifiant}, modifié ${depuis(Date.now() / 1000 - e.date)}`)] : [])), el("b", {}, octets(e.octets))),
          ...(e.identifiant ? [voir(e.id, e.nom)] : [])), `${NET}:${e.id}`)))));
  }));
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
  presenter(cle, { bouton: "Recherche…", bloque: true, relire: null });
  try { await recherche(); }
  catch (e) {
    console.error(e);
    dire("La recherche a échoué. Relancez-la.");
    presenter(cle, { bouton: "Rechercher", bloque: false, avance: null, agir: () => rechercher(cle, recherche) });
  }
  dessinerCorbeille();
}
const rien = (cle, titre, detail, agir) => { MODES[cle].boite.replaceChildren(); presenter(cle, { titre, detail, agir, bouton: "Rechercher à nouveau", bloque: false, relire: null, choix: 0, total: 0, gouttes: [] }); };
function viderReservoir(cle) {
  presenter(cle, { choix: 0, gouttes: [] });
  if (cle === mode) eau.eclabousser(NET, eau.bacs[NET].l / 2, 2);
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
    presenter("caches", { titre: `${octets(total)} à récupérer`, detail, agir: nettoyer, relire: chercherCaches });
    dessinerCategories("caches", scan.categories, false);
  });
}
async function nettoyer() {
  const choix = casesDe("caches").filter((c) => c.checked);
  if (!await confirmer(`Supprimer ${octets(somme(choix))} ?`, "La suppression est définitive. Les applications recréeront ces fichiers au besoin, et leur prochain lancement peut être un peu plus lent.", "Supprimer")) return;
  presenter("caches", { bouton: "Suppression…", bloque: true, relire: null });
  const r = await api().nettoyer(choix.map((c) => c.dataset.id));
  dire(`${octets(r.libere)} supprimés.` + (r.echecs ? ` ${nombre(r.echecs)} éléments en cours d'utilisation ou protégés ont été conservés.` : ""));
  viderReservoir("caches");
  chercherCaches();
}

// --- Restes d'applications ------------------------------------------------------------------
function chercherRestes() {
  return rechercher("restes", async () => {
    const { categories } = await api().chercher_restes(), total = categories.reduce((s, c) => s + c.octets, 0);
    if (!categories.some((c) => c.elements.length)) return rien("restes", "Aucun reste trouvé", "Vigie ne propose que les fichiers dont l'application a disparu à coup sûr.", chercherRestes);
    const noms = new Set(categories.flatMap((c) => c.elements.map((e) => e.identifiant)));
    presenter("restes", { titre: `${octets(total)} de restes`, agir: jeterRestes, relire: chercherRestes,
      detail: `${pluriel(noms.size, "Une application n'est plus", "applications ne sont plus")} sur ce Mac mais y ${noms.size > 1 ? "ont" : "a"} laissé des fichiers.` });
    dessinerCategories("restes", categories, true);
  });
}
async function jeterRestes() {
  const choix = casesDe("restes").filter((c) => c.checked);
  if (!await confirmer(`Mettre ${octets(somme(choix))} à la corbeille ?`, "Si vous réinstallez une de ces applications, elle repartira de zéro. Vous pourrez ressortir ces fichiers tant que la corbeille n'est pas vidée.", "Mettre à la corbeille")) return;
  presenter("restes", { bouton: "En cours…", bloque: true, relire: null });
  dire(aLaCorbeille(await api().jeter_restes(choix.map((c) => c.dataset.id)), "protégé, ou son application est revenue"));
  viderReservoir("restes");
  chercherRestes();
}

// --- Fichiers en double -----------------------------------------------------------------------
let groupes = [];
function chercherDoublons() {
  return rechercher("doublons", async () => {
    await api().chercher_doublons();
    MODES.doublons.boite.replaceChildren();
    presenter("doublons", { titre: "Recherche en cours", bouton: "Arrêter", bloque: false, choix: 0, total: 0, gouttes: [], avance: 0, agir: () => { presenter("doublons", { bloque: true }); api().arreter_doublons(); } });
    for (;;) {
      const e = await api().etat_doublons();
      if (e.etat !== "en_cours") { presenter("doublons", { avance: null }); finDoublons(e); break; }
      const lecture = e.phase === "lecture";
      presenter("doublons", { avance: lecture || !e.a_lire ? 0 : e.lu / e.a_lire,
        detail: lecture ? `Lecture de vos dossiers : ${nombre(e.vus)} fichiers.` : `Comparaison : ${octets(e.lu)} sur ${octets(e.a_lire)}.` });
      await new Promise((r) => setTimeout(r, 300));
    }
  });
}
function finDoublons(e) {
  if (e.etat === "arrete") return rien("doublons", "Recherche arrêtée", "Rien n'a été modifié.", chercherDoublons);
  if (e.etat !== "fini") throw new Error(e.message);
  groupes = e.groupes;
  const notes = [e.partages && `${pluriel(e.partages, "Une autre copie partage", "autres copies partagent")} déjà ${e.partages > 1 ? "leur" : "sa"} place avec l'original : ${e.partages > 1 ? "les" : "la"} jeter ne libérerait rien.`,
    e.illisibles && `${pluriel(e.illisibles, "Un dossier protégé n'a", "dossiers protégés n'ont")} pas pu être lu${e.illisibles > 1 ? "s" : ""}.`].filter(Boolean).join(" ");
  if (!groupes.length) return rien("doublons", "Aucun doublon à jeter", notes || "Aucun fichier de plus de 1 Mo n'existe en double dans votre dossier personnel.", chercherDoublons);
  const gain = groupes.reduce((s, g) => s + aGagner(g), 0);
  presenter("doublons", { titre: `${octets(gain)} en double`, detail: notes || "Les contenus ont été comparés en entier : ces copies sont strictement identiques.", agir: jeterDoublons, relire: chercherDoublons });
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
  const cochees = new Set(casesDe("doublons").filter((c) => c.checked).map((c) => c.dataset.id));
  const restent = groupes.map((g) => [g, aGagner(g, g.copies.filter((c) => cochees.has(c.id)).length)]);
  const total = groupes.reduce((s, g) => s + aGagner(g), 0), choix = total - restent.reduce((s, [, r]) => s + r, 0);
  presenter("doublons", { choix, total, bloque: !choix, bouton: choix ? `Jeter ${octets(choix)}` : "Rien de sélectionné",
    gouttes: restent.filter(([, r]) => r > 0).sort((a, b) => b[1] - a[1]).slice(0, 10).map(([g, r]) => goutte(g.copies[0].id, g.nom, r, total, "encore en double")) });
}
async function jeterDoublons() {
  const choix = casesDe("doublons").filter((c) => c.checked), n = choix.length;
  if (!await confirmer(`Mettre ${pluriel(n, "une copie", "copies")} à la corbeille ?`, "Un exemplaire de chaque fichier reste en place. Si un montage ou un projet utilise une de ces copies, il ne la trouvera plus. Vous pourrez les ressortir tant que la corbeille n'est pas vidée.", "Mettre à la corbeille")) return;
  presenter("doublons", { bouton: "En cours…", bloque: true, relire: null });
  dire(aLaCorbeille(await api().jeter_doublons(choix.map((c) => c.dataset.id)), "protégé, ou modifié depuis la recherche"));
  viderReservoir("doublons");
  finDoublons(await api().etat_doublons());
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
