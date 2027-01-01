// Moteur du relief : chaque partie du Mac est un socle de quelques centaines de pions, en 3D.
// Un pion monte avec ce qu'il mesure, et sa couleur va du froid (calme) au chaud (chargé).
// La page donne les valeurs et la place des socles ; le moteur ne fait que les mettre en mouvement.

const MAX_SOCLES = 5, MEMOIRE = 150;
// De froid à chaud, en six teintes. Le panneau clair a sa propre gamme, lisible sur du blanc.
const GAMMES = {
  sombre: { corps: "#39445c", teintes: ["#0b2f86", "#1268ff", "#27b6ff", "#c8f5ff", "#ff9a3c", "#ff3d0d"] },
  clair: { corps: "#e3e9f3", teintes: ["#a9c6f2", "#4d9bff", "#0a84ff", "#0b46c4", "#ff8a1f", "#ee3a08"] },
};
const rvb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
const immobile = matchMedia("(prefers-reduced-motion: reduce)");
const borner = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
// Le plus gros occupant est chaud, les suivants alternent : deux voisins se distinguent toujours.
const CHALEURS_RANGS = [.84, .58, .4, .5, .3, .44, .34, .54, .26, .42];

// Ressort amorti : donne à chaque déplacement son élan et son petit rebond.
function ressort(o, cible, dt, raideur = 130, amorti = 19) {
  if (immobile.matches) { o.p = cible; o.v = 0; return o.p; }
  for (let i = 0; i < 2; i++) {
    o.v += (raideur * (cible - o.p) - amorti * o.v) * dt / 2;
    o.p += o.v * dt / 2;
  }
  return o.p;
}

// Courbe de Hilbert généralisée : deux pions qui se suivent se touchent toujours. Une application
// occupe donc une seule tache, comme sur les vraies cartes de mémoire.
function parcours(COTE) {
  const ordre = [], s = Math.sign;
  (function tracer(x, y, ax, ay, bx, by) {
    const l = Math.abs(ax + ay), h = Math.abs(bx + by), dax = s(ax), day = s(ay), dbx = s(bx), dby = s(by);
    if (h === 1) { for (let i = 0; i < l; i++) { ordre.push(y * COTE + x); x += dax; y += day; } return; }
    if (l === 1) { for (let i = 0; i < h; i++) { ordre.push(y * COTE + x); x += dbx; y += dby; } return; }
    let ax2 = Math.trunc(ax / 2), ay2 = Math.trunc(ay / 2), bx2 = Math.trunc(bx / 2), by2 = Math.trunc(by / 2);
    if (2 * l > 3 * h) {
      if (Math.abs(ax2 + ay2) % 2 && l > 2) { ax2 += dax; ay2 += day; }
      tracer(x, y, ax2, ay2, bx, by);
      tracer(x + ax2, y + ay2, ax - ax2, ay - ay2, bx, by);
    } else {
      if (Math.abs(bx2 + by2) % 2 && h > 2) { bx2 += dbx; by2 += dby; }
      tracer(x, y, bx2, by2, ax2, ay2);
      tracer(x + bx2, y + by2, ax, ay, bx - bx2, by - by2);
      tracer(x + (ax - dax) + (bx2 - dbx), y + (ay - day) + (by2 - dby), -bx2, -by2, -(ax - ax2), -(ay - ay2));
    }
  })(0, COTE - 1, COTE, 0, 0, -COTE);
  return ordre;
}

const GLSL_PROJECTION = `
uniform vec4 S[${MAX_SOCLES}];    // centre x, centre y, côté (pixels), opacité
uniform vec4 O[${MAX_SOCLES}];    // décalage depuis ce centre (en côtés), recul de la caméra
uniform vec4 A[${MAX_SOCLES}];    // cosinus et sinus de la rotation, puis de l'inclinaison
uniform vec2 R;                   // taille du canevas
vec3 orienter(vec3 v, int i){     // du socle vers l'écran : x à droite, y en haut, z vers nous
  vec4 a=A[i];
  float x=v.x*a.x-v.z*a.y, z=v.x*a.y+v.z*a.x;
  return vec3(x, v.y*a.z-z*a.w, z*a.z+v.y*a.w);
}
vec4 projeter(vec3 v, int i){
  vec3 o=orienter(v+O[i].xyz,i); float e=O[i].w/(O[i].w-o.z);
  vec2 p=S[i].xy+vec2(o.x,-o.y)*S[i].z*e;
  return vec4(p/R*vec2(2.,-2.)+vec2(-1.,1.), -o.z*.3, 1.);
}`;
const SOMMETS = (COTE) => `#version 300 es
precision highp float;
layout(location=0) in vec3 V;     // place dans le pion, étage (0 pied, 1 épaule, 2 sommet)
layout(location=1) in vec3 N;
layout(location=2) in vec2 P;     // place du pion sur son socle
layout(location=3) in vec4 E;     // hauteur, chaleur, lueur, socle
out vec3 n; out vec3 etat; out float haut, op;
${GLSL_PROJECTION}
void main(){
  int i=int(E.w); float h=max(E.x,.006), t=V.z;
  vec3 v=vec3(P.x+V.x*.78/${COTE}., t<.5?0.:h-(t<1.5?min(.007,h*.5):0.), P.y+V.y*.78/${COTE}.);
  n=orienter(N,i); etat=vec3(E.yz,h); haut=t<.5?0.:1.; op=S[i].w;
  gl_Position=projeter(v,i);
}`;
const PIXELS = `#version 300 es
precision highp float;
in vec3 n; in vec3 etat; in float haut, op; out vec4 sortie;
uniform vec3 K[6], C; uniform float J;   // gamme, matière éteinte, thème clair (1) ou sombre (0)
vec3 gamme(float t){ t=clamp(t,0.,1.)*5.; int k=int(min(t,4.)); float f=t-float(k); if(J>.5&&k==3) f=smoothstep(.4,.6,f); return mix(K[k],K[k+1],f); }  // en clair, le bleu passe vite à l'orange : entre les deux, c'est terne
void main(){
  vec3 m=normalize(n), l=normalize(vec3(-.45,.85,.5));
  float d=max(dot(m,l),0.), s=pow(max(dot(reflect(-l,m),vec3(0.,0.,1.)),0.),18.);
  float dessus=smoothstep(.35,.9,m.y*.62+m.z*.78-.05);
  vec3 eteint=C*(mix(.13,.5,J)+mix(.5,.55,J)*d)*mix(.45+.55*haut,1.,J*.5)+s*mix(.10,.25,J);
  vec3 g=gamme(etat.x);
  float pied=mix(.10,.45,J)+mix(.62,.5,J)*haut*haut;              // la lumière descend le long du pion
  vec3 allume=g*mix(pied*(.75+.5*d),1.06+.1*d,dessus)+s*.18;
  vec3 c=mix(eteint,allume,etat.y);
  sortie=vec4(c,1.)*op;
}`;
const SOMMETS_SOCLE = `#version 300 es
precision highp float;
uniform int I; out vec2 q; out float op;
${GLSL_PROJECTION}
void main(){ vec2 c=vec2(gl_VertexID&1,gl_VertexID>>1)*2.-1.; q=c*.56; op=S[I].w; gl_Position=projeter(vec3(q.x,-.004,q.y),I); }`;
const PIXELS_SOCLE = `#version 300 es
precision highp float;
in vec2 q; in float op; out vec4 sortie; uniform vec3 C; uniform float J;
void main(){
  vec2 b=abs(q)-.53+.05; float d=length(max(b,0.))+min(max(b.x,b.y),0.)-.05, w=fwidth(d);
  float a=clamp(.5-d/w,0.,1.), bord=smoothstep(-.007-w,-.007+w,d);
  vec3 c=mix(C*mix(.10,.80,J),C*mix(.62,1.05,J),bord);
  sortie=vec4(c,1.)*a*mix(.9,.8,J)*op;
}`;
const SOMMETS_PLEIN = `#version 300 es
out vec2 p; void main(){ p=vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position=vec4(p*2.-1.,0.,1.); }`;
const PIXELS_FLOU = `#version 300 es
precision highp float; in vec2 p; out vec4 sortie; uniform sampler2D T; uniform vec2 F; uniform float L;
void main(){
  vec3 c=vec3(0.); float t=0.;
  for(int i=-6;i<=6;i++){ float w=exp(-float(i*i)/14.); vec3 v=texture(T,p+F*float(i)).rgb; if(L>0.) v=max(v-L,0.)*1.5; c+=v*w; t+=w; }
  sortie=vec4(c/t,1.);
}`;
const PIXELS_FINAL = `#version 300 es
precision highp float; in vec2 p; out vec4 sortie; uniform sampler2D T, B; uniform float L, M;
// Une lueur froide derrière les socles, puis un grain invisible qui efface les paliers des dégradés.
void main(){
  vec4 c=texture(T,p); vec2 q=(p-vec2(.5,.48))*vec2(1.9,2.); float r=max(0.,1.-dot(q,q));
  vec3 b=texture(B,p).rgb*L+vec3(.05,.082,.135)*r*r*M*(1.-c.a);
  b+=(fract(52.9829189*fract(dot(gl_FragCoord.xy,vec2(.06711056,.00583715))))-.5)/255.*step(.002,b.b);
  sortie=vec4(clamp(c.rgb+b,0.,1.),clamp(c.a+max(b.r,max(b.g,b.b))*.55,0.,1.));
}`;

class Relief {
  // `cote` : pions par côté. `marge` : débord du canevas, pour laisser passer le halo.
  // `repos` et `calme` : images par seconde sans interaction, selon que le relief bouge ou non.
  constructor(canevas, { socles, cote = 24, marge = 0, nettete = 2, repos = 30, calme = repos, lacet = -.62, tangage = .6, theme = "sombre", halo = 1, ambiance = 0, elevation = 1 }) {
    const PIONS = cote * cote;
    Object.assign(this, { n: cote, PIONS, parcours: parcours(cote), canevas, marge, nettete, repos, calme, lacet, tangage, halo, ambiance, elevation, elan: 0 });
    this.socles = socles.map((cle) => ({
      cle, opacite: 1, niveau: 0, chaleur: .3, agitation: 0, mode: "groupes", inverse: false,
      cx: 0, cy: 0, cote: 0, dx: 0, dy: 0, dz: 0, focale: 3.6, trigo: [1, 0, 1, 0],
      angle: { p: lacet, v: 0 }, bascule: { p: 0, v: 0 }, tenu: false, vibre: false, rangees: [], pousse: 0, recul: 0, groupes: [], appartenance: new Int16Array(PIONS).fill(-1),
      h0: new Float32Array(PIONS), v0: new Float32Array(PIONS), c0: new Float32Array(PIONS), l0: new Float32Array(PIONS),
      onde: new Float32Array(PIONS), elanOnde: new Float32Array(PIONS),
    }));
    this.groupes = [];
    this.souris = { x: -999, y: -999, dedans: false, force: 0 };
    this.avant = () => {}; this.apres = () => {};
    this.temps = 0; this.dernier = 0; this.vif = performance.now() + 2500;
    this.tampon = new Float32Array(PIONS * MAX_SOCLES * 4);
    this.theme = theme;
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
    if (!gl) this.groupes = [];
  }
  #programme(gl, sommets, pixels, noms) {
    const prog = gl.createProgram();
    for (const [type, code] of [[gl.VERTEX_SHADER, sommets], [gl.FRAGMENT_SHADER, pixels]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, code); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(prog, s);
    }
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(prog));
    return { prog, ...Object.fromEntries(noms.map((n) => [n, gl.getUniformLocation(prog, n)])) };
  }
  #preparer() {
    const gl = this.canevas.getContext("webgl2", { alpha: true, antialias: false, premultipliedAlpha: true, powerPreference: "low-power" });
    if (!gl) return null;
    this.pions = this.#programme(gl, SOMMETS(this.n), PIXELS, ["S", "O", "A", "R", "K", "C", "J"]);
    this.dalles = this.#programme(gl, SOMMETS_SOCLE, PIXELS_SOCLE, ["S", "O", "A", "R", "I", "C", "J"]);
    this.flou = this.#programme(gl, SOMMETS_PLEIN, PIXELS_FLOU, ["T", "F", "L"]);
    this.final = this.#programme(gl, SOMMETS_PLEIN, PIXELS_FINAL, ["T", "B", "L", "M"]);
    this.vide = gl.createVertexArray();
    // Un pion : un petit cylindre à l'épaule arrondie.
    const COTES = 14, v = [];
    const tour = (i) => { const a = i / COTES * 2 * Math.PI; return [Math.cos(a) * .5, Math.sin(a) * .5]; };
    for (let i = 0; i < COTES; i++) {
      const [x, y] = tour(i), [X, Y] = tour(i + 1), k = .8, n = [2 * x, 0, 2 * y], m = [2 * X, 0, 2 * Y], p = [1.3 * x, .76, 1.3 * y], q = [1.3 * X, .76, 1.3 * Y], h = [0, 1, 0];
      v.push(x, y, 0, ...n, X, Y, 0, ...m, X, Y, 1, ...m, x, y, 0, ...n, X, Y, 1, ...m, x, y, 1, ...n);
      v.push(x, y, 1, ...p, X, Y, 1, ...q, X * k, Y * k, 2, ...q, x, y, 1, ...p, X * k, Y * k, 2, ...q, x * k, y * k, 2, ...p);
      v.push(0, 0, 2, ...h, x * k, y * k, 2, ...h, X * k, Y * k, 2, ...h);
    }
    this.nombre = v.length / 6;
    this.assemblage = gl.createVertexArray();
    gl.bindVertexArray(this.assemblage);
    const place = (donnees, usage) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, donnees, usage); return b; };
    place(new Float32Array(v), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0);
    gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
    const { n: COTE, PIONS } = this, places = new Float32Array(PIONS * MAX_SOCLES * 2);
    for (let i = 0; i < PIONS * MAX_SOCLES; i++) { const k = i % PIONS; places[2 * i] = (k % COTE + .5) / COTE - .5; places[2 * i + 1] = (Math.floor(k / COTE) + .5) / COTE - .5; }
    place(places, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(2); gl.vertexAttribPointer(2, 2, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(2, 1);
    this.vivant = place(this.tampon, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(3); gl.vertexAttribPointer(3, 4, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(3, 1);
    gl.bindVertexArray(null);
    this.surfaces = null;
    return gl;
  }
  #surface(gl, l, h) {
    const t = gl.createTexture(), f = gl.createFramebuffer();
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, l, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
    for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, gl.LINEAR);
    for (const p of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, p, gl.CLAMP_TO_EDGE);
    gl.bindFramebuffer(gl.FRAMEBUFFER, f);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
    return { t, f, l, h };
  }
  #dimensionner(gl, L, H) {
    if (this.surfaces?.L === L && this.surfaces?.H === H) return;
    if (this.surfaces) {
      for (const s of [this.surfaces.net, this.surfaces.a, this.surfaces.b]) { gl.deleteTexture(s.t); gl.deleteFramebuffer(s.f); }
      for (const r of this.surfaces.tampons) gl.deleteRenderbuffer(r);
      gl.deleteFramebuffer(this.surfaces.scene);
    }
    const scene = gl.createFramebuffer(), tampons = [gl.RGBA8, gl.DEPTH_COMPONENT16].map((f) => {
      const r = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, r);
      gl.renderbufferStorageMultisample(gl.RENDERBUFFER, Math.min(4, gl.getParameter(gl.MAX_SAMPLES)), f, L, H);
      return r;
    });
    gl.bindFramebuffer(gl.FRAMEBUFFER, scene);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.RENDERBUFFER, tampons[0]);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, tampons[1]);
    const l = Math.max(1, Math.round(L / 5)), h = Math.max(1, Math.round(H / 5));
    this.surfaces = { L, H, scene, tampons, net: this.#surface(gl, L, H), a: this.#surface(gl, l, h), b: this.#surface(gl, l, h) };
  }

  reveiller(ms = 1500) { this.vif = Math.max(this.vif, performance.now() + ms); }

  // --- Projection, dans les deux sens ---
  // La place d'un socle seul dans un rectangle.
  static seul(x, y, l, h) { return { cx: x + l / 2, cy: y + h * .62, cote: Math.max(0, Math.min((l - 8) / 1.45, h / 1.22)), dx: 0, dy: 0, dz: 0, focale: 3.6 }; }
  #angles(s) {
    const f = this.souris, suit = borner((f.x - s.cx) / 900, -.5, .5) * f.force, leve = borner((f.y - s.cy) / 900, -.4, .4) * f.force;
    const a = s.angle.p + suit * .2, p = borner(this.tangage + s.bascule.p + leve * .16, .12, 1.45);
    return [Math.cos(a), Math.sin(a), Math.cos(p), Math.sin(p)];
  }
  versEcran(s, u, v, y) {
    u += s.dx; v += s.dz; y += s.dy;
    const [ca, sa, cp, sp] = s.trigo, x = u * ca - v * sa, z = u * sa + v * ca, e = s.focale / (s.focale - (z * cp + y * sp));
    return [s.cx + x * s.cote * e, s.cy - (y * cp - z * sp) * s.cote * e];
  }
  versSocle(s, px, py, y = .05) {
    y += s.dy;
    const [ca, sa, cp, sp] = s.trigo, q = (px - s.cx) / s.cote, r = (s.cy - py) / s.cote, d = s.focale;
    const z = (r * (1 - y * sp / d) - y * cp) / (r * cp / d - sp), x = q * (d - z * cp - y * sp) / d;
    return [x * ca + z * sa - s.dx, -x * sa + z * ca - s.dz, z * cp + y * sp];
  }
  // Le pion sous la souris, en tenant compte de sa hauteur. Le socle le plus proche de nous l'emporte.
  pionSous(x, y) {
    let trouve = null;
    for (const [rang, s] of this.socles.entries()) {
      if (s.opacite < .5 || s.cote < 3) continue;
      let haut = .05, ici = null;
      for (let n = 0; n < 4; n++) {
        const [u, v, z] = this.versSocle(s, x, y, haut), i = Math.floor((u + .5) * this.n), j = Math.floor((v + .5) * this.n);
        if (i < 0 || j < 0 || i >= this.n || j >= this.n) break;
        ici = { rang, socle: s, u, v, z, i, j, k: j * this.n + i };
        haut = haut * .4 + s.h0[ici.k] * .6;
      }
      if (ici && !(trouve?.z > ici.z)) trouve = ici;
    }
    return trouve;
  }
  groupeSous(x, y) {
    const p = this.pionSous(x, y);
    return p && p.socle.mode === "groupes" ? p.socle.groupes[p.socle.appartenance[p.k]] ?? null : null;
  }

  // --- Interaction ---
  bouger(x, y) {
    const s = this.souris, v = s.dedans ? Math.hypot(x - s.x, y - s.y) : 0;
    Object.assign(s, { x, y, dedans: true });
    if (v > 1) { const p = this.pionSous(x, y); if (p) this.#frapper(p.socle, p.u, p.v, Math.min(v, 40) * .012, .05); }
    this.reveiller();
  }
  sortir() { this.souris.dedans = false; }
  #frapper(s, u, v, force, rayon) {
    if (immobile.matches) return;
    const { n: COTE, PIONS } = this;
    s.vibre = true;
    for (let k = 0; k < PIONS; k++) {
      const du = (k % COTE + .5) / COTE - .5 - u, dv = (Math.floor(k / COTE) + .5) / COTE - .5 - v;
      s.elanOnde[k] -= force * Math.exp(-(du * du + dv * dv) / (rayon * rayon));
    }
  }
  // Une onde part du point touché, ou du centre du socle.
  onde(i, force = 1, x = null, y = null) {
    const s = this.socles[i], p = x === null ? null : this.pionSous(x, y);
    this.#frapper(s, p?.u ?? 0, p?.v ?? 0, force * 1.6, .07);
    this.reveiller();
  }
  tourner(i, dx, dy, dt) {
    const s = this.socles[i], k = Math.PI / Math.max(220, s.cote * 1.2);
    s.tenu = true;
    s.angle.p += dx * k; s.angle.v = s.angle.v * .5 + dx * k / Math.max(dt, .008) * .5;
    s.bascule.p = borner(s.bascule.p + dy * k * .6, -.45, .8); s.bascule.v = 0;
    this.reveiller();
  }
  lacher(i) { const s = this.socles[i]; s.tenu = false; s.angle.v = borner(s.angle.v, -14, 14); this.reveiller(3500); }

  // --- Données ---
  // `liste` : [{ id, part, ...infos }], `part` étant une part du socle entier (0 à 1). Les groupes
  // occupent les pions allumés, ou les pions éteints si le socle est `inverse`.
  definirGroupes(i, liste) {
    if (!this.gl) return;  // rien à montrer sans carte graphique
    const s = this.socles[i], avant = new Map(s.groupes.map((g) => [g.infos.id, g]));
    s.groupes = [...liste].sort((a, b) => b.part - a.part).map((infos) => {
      const g = avant.get(infos.id) ?? { cle: `${i}:${infos.id}`, socle: i, x: 0, y: 0, u: 0, v: 0, vedette: false };
      return Object.assign(g, { infos, part: infos.part });
    });
    this.groupes = this.socles.flatMap((x) => x.groupes);
    this.#repartir(s);
  }
  #repartir(s) {
    const { n: COTE, PIONS, parcours: PARCOURS } = this, allumes = Math.round(s.niveau / 100 * PIONS), plein = s.inverse ? PIONS : allumes;
    s.appartenance.fill(-1);
    s.reparti = s.niveau;
    let n = s.inverse ? allumes : 0;
    for (const [rang, g] of s.groupes.entries()) {
      const pions = Math.max(0, Math.round(Math.min(g.part * PIONS, plein - n)));
      g.pions = pions;
      let u = 0, v = 0;
      for (let k = n; k < n + pions; k++) { const p = PARCOURS[k]; s.appartenance[p] = rang; u += p % COTE; v += Math.floor(p / COTE); }
      if (pions > 0) {  // l'étiquette se pose sur le pion du groupe le plus proche de son centre
        u /= pions; v /= pions;
        let mieux = 1e9;
        for (let k = n; k < n + pions; k++) { const p = PARCOURS[k], d = (p % COTE - u) ** 2 + (Math.floor(p / COTE) - v) ** 2; if (d < mieux) { mieux = d; g.pion = p; } }
      }
      n += pions;
    }
  }
  // Terrain : une rangée de valeurs (0 à 100) par seconde, la plus récente devant.
  pousserRangee(i, valeurs, passees = []) {
    const s = this.socles[i], COTE = this.n;
    const etaler = (v) => Float32Array.from({ length: COTE }, (_, k) => {
      const n = v.length, x = borner((k + .5) / COTE * n - .5, 0, n - 1), a = Math.floor(x), f = x - a;
      return (v[a] + (v[Math.min(n - 1, a + 1)] - v[a]) * f * f * (3 - 2 * f)) / 100;
    });
    // Après une fenêtre fermée, les rangées gardées dateraient : on repart de l'historique.
    if (!s.rangees.length || Date.now() - s.recue > 3000) s.rangees = passees.slice(-MEMOIRE).reverse().map((v) => etaler([v].flat()));
    s.rangees.unshift(etaler(valeurs));
    s.rangees.length = Math.min(s.rangees.length, MEMOIRE);
    s.pousse = performance.now();
    s.recue = Date.now();
  }

  #animer(s, i, dt) {
    const { n: COTE, PIONS, parcours: PARCOURS } = this;
    if (s.reparti !== s.niveau) this.#repartir(s);
    const f = this.souris, pose = f.force > .02 ? this.versSocle(s, f.x, f.y, .1) : null, sous = pose && Math.abs(pose[0]) < .7 && Math.abs(pose[1]) < .7 ? pose : null;
    const { h0, v0, c0, l0, onde: o, elanOnde: e } = s, t = this.temps, fixe = immobile.matches;
    // Équation des ondes sur la grille : chaque pion tire sur ses quatre voisins.
    let fort = 0;
    if (!fixe && s.vibre) for (let n = 0; n < 2; n++) {
      const pas = dt / 2;
      for (let k = 0; k < PIONS; k++) {
        const x = k % COTE, a = o[k];
        const lap = (x ? o[k - 1] : a) + (x < COTE - 1 ? o[k + 1] : a) + (k >= COTE ? o[k - COTE] : a) + (k < PIONS - COTE ? o[k + COTE] : a) - 4 * a;
        e[k] += (520 * lap - 30 * a - 3.2 * e[k]) * pas;
      }
      for (let k = 0; k < PIONS; k++) { o[k] = borner(o[k] + e[k] * pas, -.3, .3); if (Math.abs(o[k]) > fort) fort = Math.abs(o[k]); }
      if (n && fort < 2e-4) { o.fill(0); e.fill(0); s.vibre = false; }
    }
    const terrain = s.mode === "terrain" && s.rangees.length, plein = s.niveau / 100 * PIONS, vedette = s.groupes.find((g) => g.vedette);
    const coule = fixe ? 1 : borner((performance.now() - s.pousse) / 1000), maxPart = Math.max(.02, ...s.groupes.map((g) => g.part));
    const fond = s.chaleur, pas = Math.min(1, dt * 9);
    for (let r = 0; r < PIONS; r++) {
      const k = PARCOURS[r], x = k % COTE, y = Math.floor(k / COTE);
      let haut = .012, chaud = fond, lueur = 0;
      if (terrain && !vedette) {
        const q = COTE - 1 - y + 1 - coule + s.recul, a = Math.min(s.rangees.length - 1, Math.floor(q)), b = Math.min(s.rangees.length - 1, a + 1);
        const v = s.rangees[a][x] + (s.rangees[b][x] - s.rangees[a][x]) * (q - Math.floor(q)), loin = 1 - .55 * (COTE - 1 - y) / COTE;
        haut = .02 + v * .46; chaud = .12 + v * .95; lueur = (.25 + .75 * Math.min(1, v * 3)) * loin;
      } else if (terrain) {
        // Une application visée : sa part du processeur, comptée en pions.
        const dedans = r < Math.max(3, vedette.part * PIONS);
        haut = dedans ? .2 : .02; chaud = dedans ? .9 : .15; lueur = dedans ? 1 : .18;
      } else {
        const rang = s.appartenance[k], g = s.groupes[rang];
        if (g) {
          haut = .05 + .25 * Math.sqrt(g.part / maxPart); chaud = s.inverse ? .24 + .03 * (rang % 4) : CHALEURS_RANGS[rang % CHALEURS_RANGS.length]; lueur = .95;
          if (vedette) { if (g === vedette) { haut += .1; lueur = 1; } else { haut *= .45; lueur = .2; } }
        } else if (r < plein) { haut = s.inverse ? .16 : s.groupes.length ? .04 : .1; chaud = s.groupes.length && !s.inverse ? .2 : fond; lueur = vedette ? .2 : s.groupes.length && !s.inverse ? .55 : .9; }
      }
      if (s.agitation && lueur > .1 && !fixe) haut += .012 * s.agitation * Math.sin(t * 2.2 + x * .5 - y * .42);
      haut = haut * this.elevation + o[k];
      if (sous) { const du = (x + .5) / COTE - .5 - sous[0], dv = (y + .5) / COTE - .5 - sous[1], p = Math.exp(-(du * du + dv * dv) / .012) * f.force; haut += .1 * p; lueur = Math.max(lueur, .55 * p); }
      haut = Math.max(.006, haut);
      if (fixe) { h0[k] = haut; v0[k] = 0; c0[k] = chaud; l0[k] = lueur; continue; }
      v0[k] += (170 * (haut - h0[k]) - 17 * v0[k]) * dt; h0[k] += v0[k] * dt;
      c0[k] += (chaud - c0[k]) * pas; l0[k] += (lueur - l0[k]) * pas;
      const va = Math.abs(v0[k]); if (va > fort) fort = va;
    }
    if (!Number.isFinite(h0[0] + o[0])) { h0.fill(0); v0.fill(0); o.fill(0); e.fill(0); }
    this.elan = Math.max(this.elan, fort);
    const d = this.tampon, base = i * PIONS * 4;
    for (let k = 0; k < PIONS; k++) { const q = base + 4 * k; d[q] = h0[k]; d[q + 1] = c0[k]; d[q + 2] = l0[k]; d[q + 3] = i; }
  }

  #boucle(ts) {
    requestAnimationFrame(this.image);
    const attente = ts < this.vif || this.souris.dedans ? 0 : 1000 / (this.elan > .02 ? this.repos : this.calme) - 4;
    if (ts - this.dernier < attente) return;  // au repos, moins d'images pour ménager la batterie
    const dt = Math.min(.033, (ts - this.dernier) / 1000);
    this.dernier = ts;
    if (!immobile.matches) this.temps += dt;
    this.avant(dt);
    const f = this.souris;
    f.force += ((f.dedans ? 1 : 0) - f.force) * Math.min(1, dt * 6);
    this.elan = 0;
    for (const [i, s] of this.socles.entries()) {
      if (!s.tenu) {
        const tour = 2 * Math.PI, retour = this.lacet + Math.round((s.angle.p - this.lacet) / tour) * tour;
        ressort(s.angle, retour, dt, 9, 3.2); ressort(s.bascule, 0, dt, 30, 9);
      }
      s.trigo = this.#angles(s);
      if (s.opacite > .004 && s.cote > 2) this.#animer(s, i, dt);
    }
    for (const g of this.groupes) {
      const s = this.socles[g.socle], k = g.pion, COTE = this.n;
      if (k === undefined || !g.pions) { g.visible = false; continue; }
      g.visible = s.opacite > .5;
      [g.x, g.y] = this.versEcran(s, (k % COTE + .5) / COTE - .5, (Math.floor(k / COTE) + .5) / COTE - .5, s.h0[k]);
    }
    this.#peindre();
    this.apres(dt);
  }

  #peindre() {
    const gl = this.gl;
    if (!gl) return;
    const D = Math.min(devicePixelRatio, this.nettete), c = this.canevas, m = this.marge;
    const L = Math.round(c.clientWidth * D), H = Math.round(c.clientHeight * D);
    if (!L || !H) return;
    if (c.width !== L || c.height !== H) { c.width = L; c.height = H; }
    this.#dimensionner(gl, L, H);
    const PIONS = this.PIONS, S = new Float32Array(4 * MAX_SOCLES), O = new Float32Array(4 * MAX_SOCLES), A = new Float32Array(4 * MAX_SOCLES), g = GAMMES[this.theme], clair = this.theme === "clair" ? 1 : 0, f = this.surfaces;
    this.socles.forEach((s, i) => { S.set([(s.cx + m) * D, (s.cy + m) * D, s.cote * D, s.opacite], 4 * i); O.set([s.dx, s.dy, s.dz, s.focale], 4 * i); A.set(s.trigo, 4 * i); });
    gl.bindFramebuffer(gl.FRAMEBUFFER, f.scene);
    gl.viewport(0, 0, L, H);
    gl.clearColor(0, 0, 0, 0); gl.depthMask(true); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
    for (const p of [this.dalles, this.pions]) {
      gl.useProgram(p.prog);
      gl.uniform4fv(p.S, S); gl.uniform4fv(p.O, O); gl.uniform4fv(p.A, A); gl.uniform2f(p.R, L, H); gl.uniform3fv(p.C, rvb(g.corps)); gl.uniform1f(p.J, clair);
    }
    gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
    gl.useProgram(this.dalles.prog); gl.bindVertexArray(this.vide);
    // Un socle qui s'efface ne doit pas trouer ceux de derrière : les plus opaques écrivent seuls leur profondeur.
    this.socles.forEach((s, i) => { if (s.opacite > .004 && s.cote > 2) { gl.depthMask(s.opacite > .9); gl.uniform1i(this.dalles.I, i); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); } });
    gl.useProgram(this.pions.prog); gl.uniform3fv(this.pions.K, g.teintes.flatMap(rvb));
    gl.bindVertexArray(this.assemblage);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.vivant); gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.tampon);
    this.socles.forEach((s, i) => {
      if (s.opacite <= .004 || s.cote <= 2) return;
      gl.depthMask(true);
      gl.vertexAttribPointer(3, 4, gl.FLOAT, false, 0, i * PIONS * 16);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, this.nombre, PIONS);
    });
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER, f.scene); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, f.net.f);
    gl.blitFramebuffer(0, 0, L, H, 0, 0, L, H, gl.COLOR_BUFFER_BIT, gl.NEAREST);
    // Le halo : ce qui brille, flouté deux fois, puis ajouté.
    gl.bindVertexArray(this.vide); gl.useProgram(this.flou.prog); gl.viewport(0, 0, f.a.l, f.a.h); gl.activeTexture(gl.TEXTURE0); gl.uniform1i(this.flou.T, 0);
    for (const [de, vers, dx, dy, seuil] of [[f.net, f.a, 1, 0, .3], [f.a, f.b, 0, 1, 0], [f.b, f.a, 2, 0, 0], [f.a, f.b, 0, 2, 0]]) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, vers.f); gl.bindTexture(gl.TEXTURE_2D, de.t);
      gl.uniform2f(this.flou.F, dx / f.a.l, dy / f.a.h); gl.uniform1f(this.flou.L, seuil);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, L, H);
    gl.useProgram(this.final.prog); gl.uniform1i(this.final.T, 0); gl.uniform1i(this.final.B, 1); gl.uniform1f(this.final.L, this.halo * (clair ? .25 : .9)); gl.uniform1f(this.final.M, this.ambiance);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, f.b.t); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, f.net.t);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
}
