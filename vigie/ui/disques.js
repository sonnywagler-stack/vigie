// Disques externes, dans l'onglet Stockage : en choisir un, voir ce qui le remplit, l'éjecter.
let externes = [], choisi = null;  // identifiant du disque montré, ou null pour ce Mac
let analyse = null;                // { id, avance, dossier } pendant l'analyse d'un disque
const analyses = new Map();        // identifiant: résultat de sa dernière analyse
const ejectes = new Set();

const externeVu = () => (vue === "stockage" ? externes.find((d) => d.id === choisi) : null) ?? null;
const remplissage = (d) => (d.total ? 100 * (1 - d.disponible / d.total) : 0);
const gouttesExternes = () => { const d = externeVu(), a = analyses.get(d.id); return a?.lignes ? gouttesDe(a.lignes, d.total) : []; };

/** Reçoit chaque seconde les disques branchés. Ne redessine le choix que s'il change. */
function suivreExternes(liste = []) {
  const image = (l) => JSON.stringify(l.map((d) => [d.id, d.nom]));
  const avant = externes, change = image(avant) !== image(liste);
  externes = liste;
  if (!change) return;
  const parti = choisi !== null && !liste.some((d) => d.id === choisi) && avant.find((d) => d.id === choisi);
  if (parti && !ejectes.has(parti.id) && vue === "stockage") dire(`« ${parti.nom} » n'est plus branché.`);
  $("#st-disques .choix").replaceChildren(...[{ id: null, nom: "Ce Mac" }, ...liste].map((d) =>
    el("button", { "data-disque": d.id ?? "", title: d.nom, onclick: () => choisirDisque(d.id) }, d.nom)));
  $("#st-disques").hidden = !liste.length;
  dessinerOu();
  choisirDisque(parti ? null : choisi);
}

function choisirDisque(id) {
  if (id !== choisi) { viser(null); $("#stockage").scrollTop = 0; }
  choisi = id;
  document.querySelectorAll("#st-disques .choix button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.disque === (id ?? "")));
  document.querySelectorAll("#stockage .pour-mac").forEach((n) => (n.hidden = id !== null));
  document.querySelectorAll("#stockage .pour-externe").forEach((n) => (n.hidden = id === null));
  const a = analyses.get(id);
  $("#ex-resultat").hidden = !a?.lignes;
  if (a?.lignes) {
    dessinerLieux($("#ex-lieux"), a.lignes);
    dessinerFichiers($("#ex-fichiers"), a.fichiers, "Aucun fichier de plus de 200 Mo sur ce disque.", !externes.find((d) => d.id === id)?.lecture_seule);
  }
  gouttesDisque();
  if (vue === "stockage" && derniere) { dessinerStockage(derniere); dessinerBacs(derniere); }
}

/** Le haut de la page, pour un disque externe. Renvoie faux si c'est ce Mac qui est montré. */
function dessinerExterne() {
  const d = externeVu(), b = $("#ex-analyser"), a = d && analyses.get(d.id), enCours = analyse?.id === d?.id;
  if (!d) return false;
  $("#st-titre").textContent = `${octets(d.disponible)} libres`;
  const nature = [d.lien, d.ssd && "SSD", d.format].filter(Boolean).join(", ");
  $("#st-detail").textContent = `${octets(d.total - d.disponible)} utilisés sur ${octets(d.total)}.` + (nature && ` ${nature}.`)
    + (d.lecture_seule ? " Lecture seule : ce Mac ne peut rien y écrire." : "");
  b.hidden = d.sauvegarde;
  b.disabled = !!analyse && !enCours;
  b.textContent = enCours ? "Arrêter" : analyse ? "Autre analyse en cours…" : a?.lignes ? "Relancer l'analyse" : "Analyser ce disque";
  $("#ex-note").textContent = d.sauvegarde ? "Ce disque reçoit vos sauvegardes Time Machine. Vigie ne le fouille pas : macOS y supprime seul les plus anciennes quand la place manque."
    : enCours ? `${pct(100 * analyse.avance)} lus${analyse.dossier && analyse.dossier !== "." ? `, en ce moment « ${analyse.dossier} »` : ""}.`
      : a ? a.note : "L'analyse mesure les dossiers de ce disque et repère les fichiers de plus de 200 Mo. macOS vous demandera l'accès aux volumes amovibles. Rien n'est envoyé hors de ce Mac.";
  return true;
}

$("#ex-analyser").onclick = async () => {
  const d = externeVu();
  if (analyse) return api().arreter_disque();
  analyse = { id: d.id, avance: 0, dossier: "" };
  dessinerExterne();
  try {
    if (!await api().analyser_disque(d.id)) return dire("Ce disque ne peut pas être analysé pour le moment.");
    for (;;) {
      const e = await api().etat_disque();
      if (e.etat === "en_cours") {
        Object.assign(analyse, { avance: e.avance, dossier: e.dossier });
        if (externeVu()?.id === d.id) { dessinerExterne(); eau.eclabousser(DISQUE, eau.bacs[DISQUE].l * Math.random(), .3); }
        await new Promise((r) => setTimeout(r, 400));
        continue;
      }
      if (e.etat === "fini") analyses.set(d.id, { fichiers: e.fichiers, lignes: [...e.dossiers, { nom: "Le reste du disque", octets: e.reste }],
        note: e.illisibles ? `Analyse terminée. ${pluriel(e.illisibles, "Un dossier protégé n'a pas pu être lu", "dossiers protégés n'ont pas pu être lus")}.` : "Analyse terminée." });
      else analyses.set(d.id, { note: e.etat === "arrete" ? "Analyse arrêtée." : e.message });
      break;
    }
  } finally {
    analyse = null;
    if (externes.some((x) => x.id === choisi)) choisirDisque(choisi);
  }
};

$("#ex-ejecter").onclick = async () => {
  const d = externeVu(), b = $("#ex-ejecter"), n = d.voisins.length;
  if (n && !await confirmer(`Éjecter ${n + 1} volumes ?`, `« ${d.nom} » partage le même disque que ${d.voisins.map((v) => `« ${v} »`).join(", ")}. Ils seront éjectés ensemble.`, "Éjecter")) return;
  b.disabled = true;
  b.textContent = "Éjection…";
  try {
    const r = await api().ejecter(d.id);
    if (r.ok) ejectes.add(d.id);
    dire(r.message);
  } finally { b.disabled = false; b.textContent = "Éjecter"; }
};
