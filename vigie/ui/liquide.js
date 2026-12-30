// Moteur du liquide : des réservoirs dont la surface ondule comme de l'eau, et
// des gouttes en apesanteur. Aucune donnée n'est décidée ici : la page donne les
// niveaux et les tailles, le moteur ne fait que les mettre en mouvement.

const COLS = 64, MAX_BACS = 5, MAX_GOUTTES = 24;

// Par réservoir : fond, corps, lumière. Le fond reste assez sombre pour porter du texte blanc.
const LIQUIDES = {
  cpu: ["#0f35a8", "#1f74ff", "#3de8ff"],
  ram: ["#6d1799", "#d02be0", "#ff7dbd"],
  disque: ["#a32a12", "#ff5f2b", "#ffcb45"],
  batterie: ["#0a6248", "#12bd7c", "#c8f53c"],
  net: ["#3440a8", "#7f8cff", "#eef1ff"],
};
const rvb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);

const SOMMETS = `#version 300 es
void main(){ vec2 p=vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position=vec4(p*2.-1.,0.,1.); }`;

const PIXELS = `#version 300 es
precision highp float;
out vec4 sortie;
uniform vec2 R; uniform float D, T, Z, H, E;   // E : opacité du verre vide
uniform vec4 B[${MAX_BACS}];      // x, y, largeur, hauteur
uniform vec3 Q[${MAX_BACS}];      // agitation, opacité, arrondi
uniform vec3 C1[${MAX_BACS}], C2[${MAX_BACS}], C3[${MAX_BACS}];
uniform sampler2D S;              // hauteur de la surface, en pixels
uniform vec4 G[${MAX_GOUTTES}];   // x, y, rayon, réservoir
uniform int N;
uniform vec3 M;                   // souris et intensité

float boite(vec2 p, vec4 b, float r){
  vec2 q=abs(p-b.xy-b.zw*.5)-b.zw*.5+r;
  return length(max(q,0.))+min(max(q.x,q.y),0.)-r;
}
float fondre(float a, float b, float k){ float h=max(k-abs(a-b),0.)/k; return min(a,b)-h*h*k*.25; }
float lire(int i, int c){ return texelFetch(S, ivec2(clamp(c,0,${COLS - 1}),i), 0).r; }

vec4 bac(int i, vec2 p){
  vec4 b=B[i];
  float x=(p.x-b.x)/b.z*float(${COLS})-.5, k=floor(x), f=x-k; int e=int(k);
  float a0=lire(i,e-1), a1=lire(i,e), a2=lire(i,e+1), a3=lire(i,e+2);
  float h=a1+.5*f*(a2-a0+f*(2.*a0-5.*a1+4.*a2-a3+f*(3.*(a1-a2)+a3-a0)));
  h+=Q[i].x*(sin(p.x*.021+T*1.6+float(i)*2.)*.6+sin(p.x*.049-T*2.2)*.4);
  float pente=mix(a2-a0,a3-a1,f)*.5*float(${COLS})/b.z;
  float ds=(b.y+b.w-h-p.y)/sqrt(1.+pente*pente);      // négatif sous la surface

  float dg=1e3, dmin=1e3; vec3 pres=vec3(0.,0.,1.);
  for(int n=0;n<N;n++){
    if(int(G[n].w)!=i) continue;
    float d=length(p-G[n].xy)-G[n].z;
    if(d<dmin){ dmin=d; pres=G[n].xyz; }
    dg=fondre(dg,d,12.);
  }
  float d=fondre(ds,dg,30.);

  vec2 q=(p-b.xy)*.0068+float(i)*3.1;                 // courants dans le liquide
  for(int j=0;j<4;j++) q+=.55*sin(q.yx*1.9+T*vec2(.23,.19)+float(j)*1.3);
  float flot=.5+.5*sin(q.x*1.6+q.y);

  float bas=b.y+b.w-p.y, haut=(p.y-b.y)/b.w;
  vec3 vide=E<1.?C2[i]:C1[i]*.26+C2[i]*.05*(1.-haut);
  float prof=max(max(p.y-(b.y+b.w-h),-dg),0.);
  vec3 eau=mix(C3[i],C2[i],smoothstep(0.,60.+70.*flot,prof));
  eau=mix(eau,C1[i]*1.3,smoothstep(60.,460.,prof)*.8);
  eau=mix(eau,mix(C2[i],C3[i],.55),flot*flot*flot*.45);
  eau+=C3[i]*.28*M.z*exp(-dot(p-M.xy,p-M.xy)/7000.);
  eau=mix(eau,C1[i],smoothstep(Z,Z*.45,bas)*.94);     // zone calme sous les chiffres

  float bord=smoothstep(-18.,0.,dg);
  vec3 goutte=mix(C1[i]*1.1,C2[i],.2+.3*flot);
  goutte=mix(goutte,C3[i],bord*bord*.95);
  goutte+=.45*smoothstep(.30,.0,length((p-pres.xy)/max(pres.z,1.)-vec2(-.45,-.52)));

  vec3 c=mix(vide,eau,clamp(.5-d*D,0.,1.));
  c=mix(c,goutte,clamp(.5-dg*D,0.,1.));
  float plein=max(clamp(.5-d*D,0.,1.),clamp(.5-dg*D,0.,1.));
  c+=C3[i]*(exp(-abs(d)*.6)*.5*smoothstep(-1.,3.,dg)*(.35+.65*smoothstep(Z*.5,Z,bas))+.16*exp(-max(d,0.)/24.)*step(0.,d));
  return vec4(min(c,1.),mix(E,1.,plein));
}

void main(){
  vec2 p=vec2(gl_FragCoord.x, R.y-gl_FragCoord.y)/D;
  vec4 c=vec4(0.);
  for(int i=0;i<${MAX_BACS};i++){
    if(Q[i].y<.004||B[i].z<3.) continue;
    float d=boite(p,B[i],min(Q[i].z,B[i].z*.5));
    if(d>H) continue;
    float a=Q[i].y*clamp(.5-d*D,0.,1.);
    c.rgb+=C2[i]*Q[i].y*.20*exp(-max(d,0.)/(H*.45))*smoothstep(H,H*.3,d)*(1.-a);   // halo autour du verre
    if(a>0.){ vec4 v=bac(i,p); a*=v.a; c=vec4(v.rgb*a,a)+c*(1.-a); }
  }
  sortie=c;
}`;

const immobile = matchMedia("(prefers-reduced-motion: reduce)");

// Ressort amorti : donne à chaque déplacement son élan et son petit rebond.
function ressort(o, cible, dt, raideur = 130, amorti = 19) {
  if (immobile.matches) { o.p = cible; o.v = 0; return o.p; }
  for (let i = 0; i < 2; i++) {
    o.v += (raideur * (cible - o.p) - amorti * o.v) * dt / 2;
    o.p += o.v * dt / 2;
  }
  return o.p;
}

class Liquide {
  // `repos` et `calme` : images par seconde sans interaction, selon que le liquide bouge ou non.
  // `vide` : opacité du verre au-dessus du liquide.
  // `marge` : débord du canevas autour des réservoirs, pour laisser passer le halo.
  constructor(canevas, { bacs, zone = 150, marge = 0, nettete = 1.5, repos = 30, calme = repos, arrondi = 26, vide = 1 }) {
    this.canevas = canevas;
    this.zone = zone; this.marge = marge; this.nettete = nettete; this.repos = repos; this.calme = calme; this.vide = vide; this.elan = 0;
    this.bacs = bacs.map((cle) => ({
      cle, x: 0, y: 0, l: 0, h: 0, opacite: 1, arrondi, agitation: 1.2, profil: () => 0,
      surface: new Float32Array(COLS), vitesse: new Float32Array(COLS), zoneGouttes: null,
    }));
    this.gouttes = [];
    this.souris = { x: -999, y: -999, vx: 0, vy: 0, force: 0, dedans: false };
    this.avant = () => {}; this.apres = () => {};
    this.temps = 0; this.dernier = 0; this.vif = performance.now() + 2500;
    this.tampon = new Float32Array(COLS * MAX_BACS);
    // La carte graphique peut être réinitialisée, au réveil du Mac par exemple.
    canevas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.#utiliser(null); });
    canevas.addEventListener("webglcontextrestored", () => this.#demarrer());
    this.#demarrer();
    this.image = (ts) => this.#boucle(ts);
    requestAnimationFrame(this.image);
  }

  // Une carte graphique défaillante ne doit jamais priver l'app de ses chiffres :
  // la classe « sans-gl » fait alors dessiner les niveaux par la feuille de style.
  #demarrer() {
    try { this.#utiliser(this.#preparer()); } catch (e) { console.error(e); this.#utiliser(null); }
  }
  #utiliser(gl) {
    this.gl = gl;
    document.body.classList.toggle("sans-gl", !gl);
    if (!gl) this.gouttes = [];
  }

  #preparer() {
    const gl = this.canevas.getContext("webgl2", { alpha: true, antialias: false, premultipliedAlpha: true, powerPreference: "low-power" });
    if (!gl) return null;
    const prog = gl.createProgram();
    for (const [type, code] of [[gl.VERTEX_SHADER, SOMMETS], [gl.FRAGMENT_SHADER, PIXELS]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, code); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) { console.error(gl.getShaderInfoLog(s)); return null; }
      gl.attachShader(prog, s);
    }
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) { console.error(gl.getProgramInfoLog(prog)); return null; }
    gl.useProgram(prog);
    this.u = Object.fromEntries(["R", "D", "T", "Z", "H", "E", "B", "Q", "C1", "C2", "C3", "S", "G", "N", "M"].map((n) => [n, gl.getUniformLocation(prog, n)]));
    gl.bindVertexArray(gl.createVertexArray());
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.NEAREST);
    for (const p of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, p, gl.CLAMP_TO_EDGE);
    const couleurs = this.bacs.map((b) => LIQUIDES[b.cle].map(rvb));
    ["C1", "C2", "C3"].forEach((n, k) => gl.uniform3fv(this.u[n], couleurs.flatMap((c) => c[k])));
    return gl;
  }

  reveiller(ms = 1500) { this.vif = Math.max(this.vif, performance.now() + ms); }

  // --- Interaction ---
  bouger(x, y) {
    const s = this.souris;
    if (s.dedans) { s.vx = x - s.x; s.vy = y - s.y; this.#remuer(x, y, s.vx, s.vy); }
    s.x = x; s.y = y; s.dedans = true;
    this.reveiller();
  }
  sortir() { this.souris.dedans = false; }

  #remuer(x, y, vx, vy) {
    if (immobile.matches) return;
    for (const b of this.bacs) {
      if (x < b.x || x > b.x + b.l || y < b.y || y > b.y + b.h) continue;
      const c = (x - b.x) / b.l * COLS, j0 = Math.round(c);
      const surface = b.y + b.h * (1 - b.surface[Math.min(COLS - 1, Math.max(0, j0))]);
      const force = Math.exp(-Math.abs(y - surface) / 70) * 9 / b.h;
      const elan = Math.max(-40, Math.min(40, -vy)) + Math.min(30, Math.abs(vx)) * .35;
      for (let j = Math.max(0, j0 - 9); j < Math.min(COLS, j0 + 10); j++) b.vitesse[j] += elan * force * Math.exp(-((j - c) ** 2) / 14);
    }
  }
  eclabousser(i, x, puissance = 1) {
    const b = this.bacs[i], c = (x - b.x) / b.l * COLS;
    if (immobile.matches || !b.h || b.l < 1) return;  // un réservoir replié n'a pas de surface
    for (let j = 0; j < COLS; j++) b.vitesse[j] -= puissance * 260 / b.h * Math.exp(-((j - c) ** 2) / 10);
    this.reveiller();
  }
  goutteSous(x, y) {
    return this.gouttes.findLast((g) => g.r > 5 && Math.hypot(g.x - x, g.y - y) < g.r + 3);
  }

  // --- Gouttes ---
  // `liste` : [{ id, taille, ...infos }], `taille` étant une part du réservoir (0 à 1).
  definirGouttes(i, liste) {
    if (!this.gl) return;  // rien à montrer sans carte graphique
    const vues = new Set(liste.map((g) => `${i}:${g.id}`)), b = this.bacs[i];
    for (const g of this.gouttes) if (g.bac === i && !vues.has(g.cle)) g.partante = true;
    for (const infos of liste) {
      const cle = `${i}:${infos.id}`;
      let g = this.gouttes.find((x) => x.cle === cle);
      if (!g) {
        if (this.gouttes.length >= MAX_GOUTTES) continue;
        const z = b.zoneGouttes ?? b, u = Math.random();
        const x = z.x + z.l * (.15 + .7 * u);
        g = { cle, bac: i, x, y: Math.min(this.#surface(b, x), z.y + z.h), vx: 0, vy: -90 - 60 * Math.random(), r: 0, vr: 0, phase: Math.random() * 6.3 };
        this.gouttes.push(g);
        this.eclabousser(i, x, .35);
      }
      g.partante = false;
      Object.assign(g, { infos, taille: infos.taille });
    }
  }
  #surface(b, x) {
    const j = Math.max(0, Math.min(COLS - 1, Math.floor((x - b.x) / Math.max(1, b.l) * COLS)));
    return b.y + b.h * (1 - b.surface[j]);
  }

  #gouttes(dt) {
    const t = this.temps;
    for (const [i, b] of this.bacs.entries()) {
      const g = this.gouttes.filter((x) => x.bac === i), z = b.zoneGouttes;
      if (!g.length) continue;
      const petit = z ? Math.min(z.l, z.h) : 0;
      const visible = z && petit > 70 && b.opacite > .5;
      // La surface de chaque goutte est proportionnelle à sa valeur ; si elles
      // ne tiennent pas, toutes rétrécissent ensemble pour rester comparables.
      let k = petit * .62;
      const aire = g.reduce((s, x) => s + (x.partante ? 0 : Math.PI * (k * Math.sqrt(x.taille)) ** 2), 0);
      if (visible && aire > z.l * z.h * .42) k *= Math.sqrt(z.l * z.h * .42 / aire);
      for (const a of g) {
        const cible = !visible || a.partante ? 0 : Math.max(9, k * Math.sqrt(a.taille)) * (a.vedette ? 1.12 : 1);
        a.vr += (90 * (cible - a.r) - 15 * a.vr) * dt; a.r = Math.max(0, a.r + a.vr * dt);
        if (a.tenue) continue;
        if (a.partante) { a.vy += 900 * dt; a.y += a.vy * dt; continue; }
        if (!z) continue;
        const cx = z.x + z.l / 2, cy = z.y + z.h / 2;
        let fx = (cx - a.x) * .9 + Math.sin(t * .5 + a.phase) * 16, fy = (cy - a.y) * .9 + Math.cos(t * .43 + a.phase * 2) * 16;
        for (const o of g) {
          if (o === a || o.partante) continue;
          const dx = a.x - o.x, dy = a.y - o.y, d = Math.hypot(dx, dy) || 1, vide = a.r + o.r + 9 - d;
          if (vide > 0) { fx += dx / d * vide * 26; fy += dy / d * vide * 26; }
        }
        const s = this.souris;
        if (s.dedans && !a.vedette) {
          const dx = a.x - s.x, dy = a.y - s.y, d = Math.hypot(dx, dy) || 1, vide = a.r + 34 - d;
          if (vide > 0) { fx += dx / d * vide * 14; fy += dy / d * vide * 14; }
        }
        a.vx = (a.vx + fx * dt) * Math.exp(-1.5 * dt); a.vy = (a.vy + fy * dt) * Math.exp(-1.5 * dt);
        a.x += a.vx * dt; a.y += a.vy * dt;
        const r = Math.min(a.r, petit / 2);
        if (a.x < z.x + r) { a.x = z.x + r; a.vx = Math.abs(a.vx) * .5; }
        if (a.x > z.x + z.l - r) { a.x = z.x + z.l - r; a.vx = -Math.abs(a.vx) * .5; }
        if (a.y < z.y + r) { a.y = z.y + r; a.vy = Math.abs(a.vy) * .5; }
        if (a.y > z.y + z.h - r) { a.y = z.y + z.h - r; a.vy = -Math.abs(a.vy) * .5; }
      }
    }
    this.gouttes = this.gouttes.filter((g) => {
      if (!Number.isFinite(g.x + g.y + g.r)) return false;  // renaîtra à la prochaine mesure
      if (!g.partante) return true;
      const b = this.bacs[g.bac], dansLeau = g.y > this.#surface(b, g.x);
      if (dansLeau && !g.plouf) { g.plouf = true; this.eclabousser(g.bac, g.x, .8); }
      return g.r > 1 && g.y < b.y + b.h + 60;
    });
  }

  // Équation des ondes, colonne par colonne, rappelée vers le niveau mesuré.
  #vagues(dt) {
    this.elan = 0;  // vitesse la plus forte à la surface, en pixels par seconde
    for (const b of this.bacs) {
      const s = b.surface, v = b.vitesse;
      if (immobile.matches) { for (let j = 0; j < COLS; j++) { s[j] = b.profil((j + .5) / COLS); v[j] = 0; } continue; }
      const pas = dt / 4;
      for (let n = 0; n < 4; n++) {
        for (let j = 0; j < COLS; j++) {
          const g = s[j ? j - 1 : 0], d = s[j < COLS - 1 ? j + 1 : j];
          v[j] += (22 * (b.profil((j + .5) / COLS) - s[j]) + 1500 * (g + d - 2 * s[j]) - 2.6 * v[j]) * pas;
        }
        for (let j = 0; j < COLS; j++) s[j] = Math.max(0, Math.min(1.02, s[j] + v[j] * pas));
      }
      // Une valeur impossible se propage à toute la surface et y reste : on repart du niveau mesuré.
      if (!Number.isFinite(s[0] + v[0])) for (let j = 0; j < COLS; j++) { s[j] = b.profil((j + .5) / COLS) || 0; v[j] = 0; }
      for (let j = 0; j < COLS; j += 4) this.elan = Math.max(this.elan, Math.abs(v[j]) * b.h);
    }
  }

  #boucle(ts) {
    requestAnimationFrame(this.image);
    const attente = ts < this.vif || this.souris.dedans ? 0 : 1000 / (this.elan > 8 ? this.repos : this.calme) - 4;
    if (ts - this.dernier < attente) return;  // au repos, moins d'images pour ménager la batterie
    const dt = Math.min(.04, (ts - this.dernier) / 1000);
    this.dernier = ts;
    if (!immobile.matches) this.temps += dt;
    this.avant(dt);
    this.#vagues(dt);
    this.#gouttes(dt);
    const f = this.souris;
    f.force += ((f.dedans ? 1 : 0) - f.force) * Math.min(1, dt * 6);
    this.#peindre();
    this.apres(dt);
  }

  #peindre() {
    const gl = this.gl;
    if (!gl) return;
    const D = Math.min(devicePixelRatio, this.nettete), c = this.canevas, m = this.marge;
    const L = Math.round(c.clientWidth * D), H = Math.round(c.clientHeight * D);
    if (c.width !== L || c.height !== H) { c.width = L; c.height = H; }
    gl.viewport(0, 0, L, H);
    this.bacs.forEach((b, i) => { for (let j = 0; j < COLS; j++) this.tampon[i * COLS + j] = b.surface[j] * b.h; });
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, COLS, MAX_BACS, 0, gl.RED, gl.FLOAT, this.tampon);
    const g = this.gouttes.filter((x) => x.r > .5).slice(0, MAX_GOUTTES), u = this.u;
    gl.uniform2f(u.R, L, H); gl.uniform1f(u.D, D); gl.uniform1f(u.T, this.temps); gl.uniform1f(u.Z, this.zone); gl.uniform1f(u.H, Math.max(1, m)); gl.uniform1f(u.E, this.vide);
    const plein = (n, v) => { const t = new Float32Array(n); t.set(v); return t; };
    gl.uniform4fv(u.B, plein(4 * MAX_BACS, this.bacs.flatMap((b) => [b.x + m, b.y + m, b.l, b.h])));
    gl.uniform3fv(u.Q, plein(3 * MAX_BACS, this.bacs.flatMap((b) => [immobile.matches ? 0 : b.agitation, b.opacite, b.arrondi])));
    gl.uniform4fv(u.G, plein(4 * MAX_GOUTTES, g.flatMap((x) => [x.x + m, x.y + m, x.r, x.bac])));
    gl.uniform1i(u.N, g.length);
    gl.uniform3f(u.M, this.souris.x + m, this.souris.y + m, this.souris.force);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}

// Surface du processeur : chaque cœur a sa portion, raccordée en douceur à la suivante.
function profilCoeurs(coeurs) {
  const n = coeurs.length;
  return (u) => {
    const x = Math.max(0, Math.min(n - 1, u * n - .5)), i = Math.floor(x), f = x - i;
    const a = coeurs[i], b = coeurs[Math.min(n - 1, i + 1)];
    return (a + (b - a) * f * f * (3 - 2 * f)) / 100;
  };
}
const plat = (v) => () => v / 100;
