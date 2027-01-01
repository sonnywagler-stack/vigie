// Les courbes, dessinées avec les mêmes points que le relief. Partagées par la fenêtre et le panneau.
// La teinte d'une valeur de 0 à 1, pour les courbes et les listes.
function teinteDe(t, theme = "sombre") {
  const g = GAMMES[theme].teintes, x = borner(t) * 5, k = Math.min(4, Math.floor(x)), a = rvb(g[k]), b = rvb(g[k + 1]);
  const f = theme === "clair" && k === 3 ? Math.round(x - k) : x - k;
  return `rgb(${a.map((v, i) => Math.round(255 * (v + (b[i] - v) * f))).join(" ")})`;
}

function preparer(toile) {  // un canevas net, vide, à la bonne taille
  const c = toile.getContext("2d"), D = devicePixelRatio, L = toile.clientWidth, H = toile.clientHeight;
  if (toile.width !== Math.round(L * D) || toile.height !== Math.round(H * D)) { toile.width = Math.round(L * D); toile.height = Math.round(H * D); }
  c.setTransform(D, 0, 0, D, 0, 0);
  c.clearRect(0, 0, L, H);
  c.font = `11px ${getComputedStyle(document.body).fontFamily}`;
  return { c, L, H };
}

// Les courbes sont faites des mêmes points que le relief, du froid au chaud.
// `colonnes` : [[x, valeur de 0 à 1], …]. `sens` : 1 vers le haut, -1 vers le bas.
const PAS = 5, GROS = 1.8;
function colonnesDePoints(c, colonnes, bas, hauteur, { couleur = (v) => teinteDe(.14 + .86 * v), sens = 1 } = {}) {
  const rangs = Math.max(1, Math.floor(hauteur / PAS));
  for (let r = 0; r < rangs; r++) {
    c.beginPath();
    for (const [x, v] of colonnes) if (v !== null && (v * rangs > r + .25 || (!r && v > 0))) { c.moveTo(x + GROS, bas); const y = bas - sens * (r + .5) * PAS; c.moveTo(x + GROS, y); c.arc(x, y, GROS, 0, 7); }
    c.fillStyle = couleur((r + .5) / rangs); c.fill();
  }
}
// Une seconde série, en points blancs isolés par-dessus.
function ligneDePoints(c, colonnes, bas, hauteur, couleur) {
  c.beginPath();
  for (const [x, v] of colonnes) if (v !== null) { const y = bas - PAS / 2 - v * (hauteur - PAS); c.moveTo(x + 1.3, y); c.arc(x, y, 1.3, 0, 7); }
  c.fillStyle = couleur; c.fill();
}
function repere(c, x, haut, bas, couleur) { c.fillStyle = couleur; c.globalAlpha = .9; c.fillRect(x - .75, haut, 1.5, bas - haut); c.globalAlpha = 1; }

