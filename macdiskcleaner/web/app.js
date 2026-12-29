"use strict";
const $ = id => document.getElementById(id);
const ONGLETS = [
  ["explorer", "Explorer"], ["conseils", "Ménage conseillé"], ["gros", "Gros fichiers"],
  ["applis", "Applications"], ["doublons", "Doublons"], ["evolution", "Évolution"],
  ["corbeille", "Corbeille"], ["erreurs", "Non lus"],
];
const NIVEAUX = {sur: "Sans risque", verifier: "À vérifier", info: "Autre outil"};
let infos = {}, etat = {}, onglet = "explorer", dossier = null, version = -1, conseils = new Map();
let enCours = false, rendu = 0, dateChoisie = null;
const choisis = new Map();   // chemin -> taille

// --- outils -------------------------------------------------------------------------------------

function el(balise, props = {}, ...enfants) {
  const e = document.createElement(balise);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "clic") e.addEventListener("click", v);
    else if (k === "classe") e.className = v;
    else if (k in e && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...enfants.flat().filter(x => x !== null && x !== undefined && x !== false));
  return e;
}
// Unités du Finder : 1 Go = 1 000 000 000 octets.
function taille(n) {
  const u = ["octets", "Ko", "Mo", "Go", "To"];
  let i = 0, v = Math.abs(n);
  while (v >= 999.5 && i < 4) { v /= 1000; i++; }
  const chiffres = i < 3 || v >= 100 ? 0 : 1;
  return (n < 0 ? "−" : "") + v.toLocaleString("fr-FR", {maximumFractionDigits: chiffres}) + " " + u[i];
}
const nombre = n => n.toLocaleString("fr-FR");
const date = t => new Date(t * 1000).toLocaleDateString("fr-FR", {day: "numeric", month: "short", year: "numeric"});
const dateHeure = t => new Date(t * 1000).toLocaleString("fr-FR", {dateStyle: "medium", timeStyle: "short"});
function anciennete(t) {
  const mois = Math.floor((Date.now() / 1000 - t) / 2629800);
  return mois < 1 ? "ce mois-ci" : mois < 12 ? `il y a ${mois} mois` : `il y a ${pluriel(Math.floor(mois / 12), "an", "ans")}`;
}
const parent = c => c.slice(0, c.lastIndexOf("/")) || "/";
const nomDe = c => c.slice(c.lastIndexOf("/") + 1) || c;
const pluriel = (n, un, des) => nombre(n) + " " + (n > 1 ? des : un);

let minuteur;
function message(texte) {
  $("message").textContent = texte;
  $("message").classList.add("visible");
  clearTimeout(minuteur);
  minuteur = setTimeout(() => $("message").classList.remove("visible"), 5000);
}

async function api(chemin, corps) {
  let r;
  try {
    r = await fetch("/api/" + chemin, corps === undefined ? {} :
      {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(corps)});
  } catch {
    throw new Error("L'outil ne répond plus : relance-le.");
  }
  const d = await r.json();
  if (!r.ok) throw new Error(d.erreur || "Erreur inconnue");
  return d;
}
const tenter = f => async (...a) => { try { return await f(...a); } catch (e) { message(e.message); } };

// --- état général -------------------------------------------------------------------------------

async function rafraichir() {
  let suite = 3000;
  try {
    etat = await api("etat");
    $("erreur").hidden = !etat.erreur;
    $("erreur").textContent = etat.erreur;
    afficherEtat();
    if (etat.en_cours || etat.doublons_en_cours || etat.applis_en_cours) suite = 500;
    const finie = enCours && !etat.en_cours;
    enCours = !!etat.en_cours;
    if (etat.version !== version || finie) {
      const premiere = version === -1;
      version = etat.version;
      if (!premiere && etat.analyse && dossier && !dossier.startsWith(etat.analyse.racine)) dossier = null;
      await afficher();
    }
  } catch (e) {
    $("erreur").hidden = false;
    $("erreur").textContent = e.message;
  }
  clearTimeout(rafraichir.t);
  rafraichir.t = setTimeout(rafraichir, suite);
}

function afficherEtat() {
  const d = etat.disque, c = etat.en_cours, r = etat.doublons_en_cours, a = etat.analyse;
  $("disque").hidden = !d;
  if (d) {
    $("jauge").style.width = 100 * d.utilise / d.total + "%";
    $("disque-texte").textContent = `${taille(d.libre)} libres sur ${taille(d.total)}`;
  }
  const occupe = c || r || etat.applis_en_cours;
  // Pendant l'analyse, le bouton « Analyser » devient « Annuler ».
  $("analyser").disabled = !!r;
  $("analyser").textContent = c ? "Annuler" : "Analyser";
  $("analyser").className = c ? "annuler" : "principal";
  $("progression").hidden = !occupe;
  $("arreter").hidden = !!c;
  if (occupe) {
    let part = null, titre, detail;
    if (c) {
      titre = `Analyse : ${taille(c.taille)}, ${pluriel(c.fichiers, "fichier", "fichiers")}, ${Math.round(c.duree)} s`;
      detail = c.courant;
      if (c.attendu) part = Math.min(.99, c.taille / c.attendu);
    } else if (r) {
      titre = "Comparaison des fichiers";
      detail = r.a_lire ? `${taille(r.lu)} lus sur ${taille(r.a_lire)}` : "Repérage des tailles identiques";
      if (r.a_lire) part = r.lu / r.a_lire;
    } else {
      titre = "Mesure des applications";
      detail = etat.applis_en_cours;
    }
    $("prog-titre").textContent = titre;
    $("prog-detail").textContent = detail;
    $("prog-jauge").classList.toggle("inconnue", part === null);
    $("prog-jauge").firstElementChild.style.width = part === null ? "" : 100 * part + "%";
  }
  const lignes = [];
  // Conseil inutile si l'accès complet est déjà accordé : le reste est réservé au système.
  if (a && a.refus && infos.mac && a.acces_complet !== true) lignes.push(
    `${pluriel(a.refus, "élément n'a pas pu être lu", "éléments n'ont pas pu être lus")} : macOS les protège.`,
    "Pour tout voir : Réglages Système (ou Préférences Système) > Confidentialité et sécurité > Accès complet au disque, active Terminal, puis relance l'outil.");
  $("avis").hidden = !lignes.length;
  $("avis").replaceChildren(...lignes.map(t => el("p", {}, t)));
}

function dessinerOnglets() {
  const caches = new Set();
  if (!infos.mac) caches.add("applis");
  if (infos.lecture_seule) caches.add("corbeille");
  $("onglets").replaceChildren(...ONGLETS.filter(([id]) => !caches.has(id)).map(([id, nom]) =>
    el("button", {type: "button", role: "tab", "aria-selected": String(id === onglet), clic: () => {
      onglet = id;
      dessinerOnglets();
      afficher();
    }}, nom)));
}

// --- éléments communs ---------------------------------------------------------------------------

function ouvrir(chemin) {
  dossier = chemin;
  onglet = "explorer";
  dessinerOnglets();
  afficher();
  $("vue").focus({preventScroll: true});
}

// Logo d'une application ; rien ne s'affiche s'il est introuvable.
function logo(chemin) {
  if (!infos.mac || !chemin.endsWith(".app")) return null;
  const i = el("img", {classe: "logo", alt: "", loading: "lazy", width: "32", height: "32",
    src: "/api/icone?chemin=" + encodeURIComponent(chemin)});
  i.addEventListener("error", () => i.remove());
  return i;
}

function rang(x, options = {}) {
  const permis = x.permis && !options.sansCase;
  const ligne = el("div", {classe: "rang" + (choisis.has(x.chemin) ? " choisi" : "")});
  const coche = permis && el("input", {type: "checkbox", checked: choisis.has(x.chemin),
    "aria-label": "Choisir " + (options.nom || nomDe(x.chemin))});
  if (coche) coche.addEventListener("change", () => {
    coche.checked ? choisis.set(x.chemin, x.taille) : choisis.delete(x.chemin);
    ligne.classList.toggle("choisi", coche.checked);
    afficherSelection();
  });
  const nom = options.nom || nomDe(x.chemin);
  const titre = options.ouvrir
    ? el("button", {classe: "lien", type: "button", clic: options.ouvrir}, nom)
    : el("span", {classe: "nom"}, nom);
  const niveau = options.niveau && el("span", {classe: "niveau " + options.niveau}, NIVEAUX[options.niveau]);
  const actions = el("div", {classe: "actions"}, options.actions || [],
    !permis && x.raison && !infos.lecture_seule && !options.sansRaison && el("span", {classe: "verrou"}, x.raison),
    infos.mac && !options.sansFinder &&
      el("button", {type: "button", clic: tenter(() => api("montrer", {chemin: x.chemin}))}, "Finder"));
  ligne.append(
    coche || el("span"),
    el("span", {classe: "taille"}, options.taille || taille(x.taille)),
    el("div", {classe: "corps"}, logo(x.chemin), el("div", {}, titre, niveau, (options.sous || []).filter(Boolean).map(s => el("div", {classe: "sous"}, s)),
      options.part !== undefined && barre(options.part))),
    actions);
  return ligne;
}
function barre(part) {
  const b = el("div", {classe: "part"});
  b.style.width = 100 * Math.min(1, part) + "%";
  return b;
}
// Nom et description d'un conseil ; une sauvegarde porte le nom de son appareil.
function decrire(c) {
  const s = c.sauvegarde;
  if (s === undefined) return {nom: c.titre, details: [c.texte]};
  if (!s) return {nom: c.titre, details: ["Appareil et date illisibles : sauvegarde incomplète ou protégée.", c.texte]};
  const modele = [s.modele, s.version && (/ipad/i.test(s.modele) ? "iPadOS " : "iOS ") + s.version].filter(Boolean).join(", ");
  return {nom: "Sauvegarde : " + (s.appareil || s.modele || "appareil inconnu"), details: [modele,
    s.date ? `Sauvegardé le ${date(s.date)} (${anciennete(s.date)})` : "Date de sauvegarde inconnue", c.texte]};
}
async function chargerConseils() {
  const c = await api("conseils");
  conseils = new Map(c.map(x => [x.chemin, x]));
  return c;
}
const resumer = c => c.sauvegarde === undefined ? [c.titre + ". " + c.texte] : decrire(c).details;
const nomClair = chemin => conseils.get(chemin)?.sauvegarde && decrire(conseils.get(chemin)).nom;

function rangNonCompte(n, a) {
  const reste = n.taille - (n.internes || 0), causes = [];
  if (a.refus) causes.push(pluriel(a.refus, "élément protégé", "éléments protégés"));
  if (n.instantanes) causes.push(pluriel(n.instantanes, "instantané local", "instantanés locaux") + " (Time Machine ou mise à jour)");
  causes.push("fichiers temporaires du système");
  return rang({taille: n.taille, chemin: ""}, {nom: "Non compté", sansFinder: true, sous: [
    "Place utilisée sur le disque, mais absente des dossiers analysés.",
    n.internes ? `${taille(n.internes)} : volumes réservés à macOS (démarrage, mémoire virtuelle, secours).` : "",
    reste > 5e8 && `${taille(reste)} : causes possibles, ${causes.join(", ")}.`]});
}
const liste = rangs => el("div", {classe: "liste"}, rangs);
const vide = (texte, bouton) => el("div", {classe: "vide"}, el("p", {}, texte), bouton);
const theorique = x => x.theorique > 1.2 * x.taille + 1e6 && `Taille affichée ailleurs : ${taille(x.theorique)}`;

function parMorceaux(donnees, faire, pas = 150) {
  const boite = el("div"), corps = liste([]);
  let n = 0;
  const suite = el("button", {type: "button", clic: () => ajouter()}, "Afficher la suite");
  function ajouter() {
    corps.append(...donnees.slice(n, n + pas).map(faire));
    n += pas;
    suite.hidden = n >= donnees.length;
  }
  ajouter();
  boite.append(corps, el("div", {classe: "vide"}, suite));
  if (suite.hidden) boite.lastChild.remove();
  return boite;
}

// --- vues ---------------------------------------------------------------------------------------

const VUES = {
  async explorer() {
    const [d] = await Promise.all([api("dossier", {chemin: dossier}), chargerConseils()]);
    dossier = d.chemin;
    const fil = el("div", {classe: "fil"});
    const base = d.racine === "/" ? "" : d.racine;
    const reste = d.chemin === d.racine ? [] : d.chemin.slice(base.length + 1).split("/");
    fil.append(el("button", {classe: "lien", type: "button", clic: () => ouvrir(d.racine)}, d.racine));
    reste.forEach((nom, i) => fil.append(el("span", {}, "›"),
      el("button", {classe: "lien", type: "button",
        clic: () => ouvrir(base + "/" + reste.slice(0, i + 1).join("/"))}, nom)));
    fil.append(el("strong", {}, `${taille(d.taille)}, ${pluriel(d.fichiers, "fichier", "fichiers")}`));

    const rangs = d.elements.map(x => rang(x, {
      nom: nomClair(x.chemin),
      ouvrir: x.type === "dossier" ? () => ouvrir(x.chemin) : null,
      part: d.taille ? x.taille / d.taille : 0,
      niveau: conseils.get(x.chemin)?.niveau,
      sous: [...(conseils.has(x.chemin) ? resumer(conseils.get(x.chemin)) : []),
        x.type === "dossier" ? pluriel(x.fichiers, "fichier", "fichiers") : "Fichier du " + date(x.modifie), theorique(x)],
    }));
    if (d.petits) rangs.push(rang({taille: d.petits_taille, chemin: ""}, {
      nom: pluriel(d.petits, "petit dossier", "petits dossiers") + " de moins de 1 Mo", sansFinder: true}));
    if (d.autres_fichiers) rangs.push(rang({taille: d.autres_taille, chemin: ""}, {
      nom: pluriel(d.autres_fichiers, "autre fichier", "autres fichiers"), sansFinder: true}));
    if (d.chemin === d.racine && etat.analyse.non_compte) rangs.push(rangNonCompte(etat.analyse.non_compte, etat.analyse));
    const carte = d.elements.length ? el("div", {classe: "carte"}) : null;
    setTimeout(() => carte && dessinerCarte(carte, d));
    const a = etat.analyse;
    const note = [`Analyse du ${dateHeure(a.fin)}`];
    if (a.refus && a.acces_complet === true)
      note.push(`${pluriel(a.refus, "élément réservé", "éléments réservés")} au système ou à un autre compte, voir « Non lus »`);
    if (a.en_ligne) note.push(`${pluriel(a.en_ligne, "élément iCloud", "éléments iCloud")} en ligne, sans place occupée ici`);
    if (a.disques_sautes.length) note.push(`autres disques non comptés : ${a.disques_sautes.slice(0, 3).join(", ")}`);
    return [fil, carte, rangs.length ? liste(rangs) : vide("Ce dossier est vide."),
      el("div", {classe: "outils", style: "margin-top:12px"}, el("p", {}, note.join(". ") + "."),
        el("a", {href: "/export.csv", download: ""}, "Exporter en CSV"))];
  },

  async conseils() {
    const c = await chargerConseils();
    if (!c.length) return vide("Rien de particulier à signaler dans ce dossier.");
    const total = c.filter(x => x.niveau === "sur" && x.permis).reduce((s, x) => s + x.taille, 0);
    const ordre = {sur: 0, verifier: 1, info: 2};
    c.sort((a, b) => ordre[a.niveau] - ordre[b.niveau] || b.taille - a.taille);
    return [
      el("div", {classe: "outils"},
        el("p", {}, infos.lecture_seule ? "Ce qui peut être nettoyé, et comment." :
          total ? `${taille(total)} peuvent être libérés sans risque.` : "Rien à retirer sans vérification."),
        total > 0 && el("button", {type: "button", clic: () => {
          c.filter(x => x.niveau === "sur" && x.permis).forEach(x => choisis.set(x.chemin, x.taille));
          afficherSelection();
          afficher();
        }}, "Cocher ce qui est sans risque")),
      parMorceaux(c, x => rang(x, {
        nom: decrire(x).nom, niveau: x.niveau, sous: [...decrire(x).details, x.chemin], sansRaison: true,
        actions: [x.type === "dossier" &&
          el("button", {type: "button", clic: () => ouvrir(x.chemin)}, "Explorer")].filter(Boolean),
      }))];
  },

  async gros() {
    const g = await api("gros");
    if (!g.length) return vide("Aucun fichier de plus de 50 Mo.");
    const choix = el("select", {"aria-label": "Trier"},
      el("option", {value: "taille"}, "Les plus gros d'abord"), el("option", {value: "vieux"}, "Les plus anciens d'abord"));
    const zone = el("div");
    const trier = () => zone.replaceChildren(parMorceaux(
      choix.value === "vieux" ? [...g].sort((a, b) => a.modifie - b.modifie) : g,
      x => rang(x, {sous: [parent(x.chemin), "Modifié le " + date(x.modifie), theorique(x)]})));
    choix.addEventListener("change", trier);
    trier();
    return [el("div", {classe: "outils"},
      el("p", {}, `${pluriel(g.length, "fichier", "fichiers")} de plus de 50 Mo${g.length >= 1000 ? " (les 1 000 plus gros)" : ""}.`), choix), zone];
  },

  async applis() {
    const a = await api("applis");
    const bouton = el("button", {type: "button", classe: "principal", disabled: !!etat.applis_en_cours,
      clic: tenter(async () => { await api("applis", {}); rafraichir(); })}, "Mesurer les applications");
    if (!a) return vide("Mesure la taille de tes applications, leurs données et leur dernière ouverture.", bouton);
    if (!a.length) return vide("Aucune application trouvée.", bouton);
    return [el("div", {classe: "outils"},
      el("p", {}, "Mettre une application à la Corbeille ne retire pas ses données, affichées pour information.")),
      parMorceaux(a, x => rang(x, {
        nom: x.nom,
        sous: [x.ouverte ? "Ouverte le " + date(x.ouverte) : "Dernière ouverture inconnue",
          x.apple && "Application d'Apple, à retélécharger depuis l'App Store si besoin",
          x.donnees_taille > 0 && `Données : ${taille(x.donnees_taille)} dans ${x.donnees.map(d => d.chemin).join(", ")}`],
      }))];
  },

  async doublons() {
    const d = await api("doublons");
    const mini = el("select", {"aria-label": "Taille minimale"},
      [[5, "5 Mo"], [50, "50 Mo"], [500, "500 Mo"]].map(([v, t]) =>
        el("option", {value: String(v), selected: v === 50}, "Fichiers de plus de " + t)));
    const bouton = el("button", {type: "button", classe: "principal", disabled: !!etat.doublons_en_cours,
      clic: tenter(async () => { await api("doublons", {mini: mini.value * 1e6}); rafraichir(); })}, "Chercher les doublons");
    const outils = el("div", {classe: "outils"},
      el("p", {}, "Compare le contenu des fichiers de la dernière analyse. Les fichiers restés dans iCloud ne sont pas téléchargés."), mini, bouton);
    if (!d) return outils;
    if (!d.length) return [outils, vide("Aucun doublon.")];
    const gain = d.reduce((s, g) => s + g.taille * (g.fichiers.length - 1), 0);
    return [outils,
      el("p", {style: "margin-bottom:12px"}, el("strong", {}, `Jusqu'à ${taille(gain)} en double. `),
        "Le gain réel peut être plus faible : une copie faite dans le Finder partage parfois la place de l'original."),
      ...d.map(g => el("div", {classe: "liste groupe"},
        el("h3", {}, `${g.fichiers.length} copies de ${taille(g.taille)}`),
        g.fichiers.map((f, i) => rang(f, {sous: [parent(f.chemin), "Modifié le " + date(f.modifie) + (i ? "" : ", la plus ancienne")]}))))];
  },

  async evolution() {
    const [e] = await Promise.all([api("evolution", {quand: dateChoisie}), chargerConseils()]);
    if (!e.dates.length) return vide("Relance l'analyse de ce dossier dans quelques jours : tu verras ici ce qui a grossi.");
    const choix = el("select", {"aria-label": "Comparer avec"}, [...e.dates].reverse().map(d =>
      el("option", {value: String(d), selected: d === e.choisie}, "Depuis le " + dateHeure(d))));
    choix.addEventListener("change", () => { dateChoisie = Number(choix.value); afficher(); });
    const ecart = e.apres - e.avant, signe = n => (n > 0 ? "+" : "") + taille(n);
    const outils = el("div", {classe: "outils"},
      el("p", {}, `Total : ${signe(ecart)} (de ${taille(e.avant)} à ${taille(e.apres)}).`), choix);
    if (!e.lignes.length) return [outils, vide("Aucun dossier n'a changé de plus de 20 Mo.")];
    return [outils, parMorceaux(e.lignes, x => rang({chemin: x.chemin}, {
      taille: el("span", {classe: x.apres > x.avant ? "plus" : "moins"}, signe(x.apres - x.avant)),
      nom: nomClair(x.chemin), sansFinder: true, sous: [nomClair(x.chemin) ? x.chemin : parent(x.chemin), `De ${taille(x.avant)} à ${taille(x.apres)}`],
      ouvrir: x.apres > 1e6 ? () => ouvrir(x.chemin) : null}))];
  },

  async corbeille() {
    const c = await api("corbeille");
    const outils = el("div", {classe: "outils"},
      el("p", {}, "La place est libérée seulement quand tu vides la Corbeille, depuis le Finder."),
      el("button", {type: "button", clic: tenter(() => api("ouvrir-corbeille", {}))}, "Ouvrir la Corbeille"));
    if (!c.length) return [outils, vide("Rien n'a été mis à la Corbeille depuis le lancement de l'outil.")];
    return [outils, liste(c.map(x => rang(x, {sansFinder: true, sous: [parent(x.chemin), dateHeure(x.quand)],
      actions: [el("button", {type: "button", clic: tenter(async () => {
        await api("remettre", {chemin: x.chemin});
        message("Remis à sa place. Relance l'analyse pour mettre les tailles à jour.");
        rafraichir();
      })}, "Remettre")]})))];
  },

  async erreurs() {
    const e = await api("erreurs");
    if (!e.length) return vide("Tout a pu être lu.");
    return [el("div", {classe: "outils"}, el("p", {}, "Ces éléments ne sont pas comptés dans les tailles.")),
      parMorceaux(e, x => rang({chemin: x.chemin}, {taille: "—", nom: x.chemin, sous: [x.erreur], sansFinder: true}))];
  },
};

async function afficher() {
  const numero = ++rendu;
  if (!etat.analyse && !["applis", "corbeille"].includes(onglet)) {
    $("vue").replaceChildren(etat.en_cours ? "" :
      vide("Choisis un dossier, puis lance l'analyse. Rien n'est modifié et rien ne quitte cette machine."));
    return;
  }
  let contenu;
  try {
    contenu = await VUES[onglet]();
  } catch (e) {
    contenu = vide(e.message, onglet === "explorer" && dossier !== etat.analyse?.racine &&
      el("button", {type: "button", clic: () => ouvrir(null)}, "Revenir au début"));
  }
  if (numero === rendu) $("vue").replaceChildren(...[contenu].flat().filter(Boolean));
}

// --- carte --------------------------------------------------------------------------------------

function dessinerCarte(zone, d) {
  const L = zone.clientWidth, H = zone.clientHeight;
  const total = d.elements.reduce((s, x) => s + x.taille, 0);
  if (!total || !L) return zone.remove();
  const blocs = d.elements.filter(x => x.taille / total > .002).slice(0, 80);
  const somme = blocs.reduce((s, x) => s + x.taille, 0);
  const aires = blocs.map(x => x.taille / somme * L * H);
  let x = 0, y = 0, l = L, h = H, i = 0;
  const pire = (rangee, s, cote) => Math.max(...rangee.map(a => Math.max(cote * cote * a / (s * s), s * s / (cote * cote * a))));
  while (i < aires.length) {
    const cote = Math.min(l, h), rangee = [aires[i]];
    let s = aires[i], j = i + 1;
    while (j < aires.length && pire([...rangee, aires[j]], s + aires[j], cote) <= pire(rangee, s, cote)) {
      rangee.push(aires[j]);
      s += aires[j++];
    }
    const epaisseur = s / cote;
    let position = 0;
    rangee.forEach((a, k) => {
      const longueur = a / epaisseur;
      l >= h ? bloc(blocs[i + k], x, y + position, epaisseur, longueur) : bloc(blocs[i + k], x + position, y, longueur, epaisseur);
      position += longueur;
    });
    if (l >= h) { x += epaisseur; l -= epaisseur; } else { y += epaisseur; h -= epaisseur; }
    i = j;
  }
  function bloc(e, bx, by, bl, bh) {
    const estDossier = e.type === "dossier";
    // La liste juste en dessous donne la même chose au clavier : la carte n'est pas dans l'ordre de tabulation.
    const nom = nomClair(e.chemin) || e.nom;
    const b = el("button", {type: "button", tabindex: "-1", title: `${nom} : ${taille(e.taille)}`,
      classe: (estDossier ? "dossier" : "") + (conseils.has(e.chemin) ? " conseil" : ""),
      clic: estDossier ? () => ouvrir(e.chemin) : null},
      bl > 60 && bh > 26 && el("b", {}, nom), bl > 60 && bh > 46 && el("small", {}, taille(e.taille)));
    Object.assign(b.style, {left: bx + "px", top: by + "px", width: bl + "px", height: bh + "px"});
    zone.append(b);
  }
}
let retaille;
addEventListener("resize", () => {
  clearTimeout(retaille);
  retaille = setTimeout(() => onglet === "explorer" && etat.analyse && afficher(), 250);
});

// --- sélection et Corbeille ---------------------------------------------------------------------

// Un élément placé dans un dossier déjà coché n'est compté qu'une fois.
function selectionUtile() {
  return [...choisis].filter(([c]) => {
    for (let p = parent(c); p !== "/"; p = parent(p)) if (choisis.has(p)) return false;
    return true;
  });
}
function afficherSelection() {
  const s = selectionUtile();
  $("selection").hidden = !s.length;
  $("selection-texte").textContent =
    `${pluriel(s.length, "élément choisi", "éléments choisis")}, ${taille(s.reduce((t, x) => t + x[1], 0))}`;
}
$("selection-vider").onclick = () => { choisis.clear(); afficherSelection(); afficher(); };
$("selection-jeter").onclick = () => {
  const s = selectionUtile().sort((a, b) => b[1] - a[1]);
  $("conf-titre").textContent = `Mettre ${pluriel(s.length, "élément", "éléments")} à la Corbeille ?`;
  $("conf-liste").replaceChildren(...s.map(([c, t]) => el("li", {}, logo(c), el("span", {}, el("strong", {}, taille(t) + "  " + (nomClair(c) ? nomClair(c) + "  " : "")), c))));
  $("conf-note").textContent = "Tu pourras les remettre à leur place tant que la Corbeille n'est pas vidée. " +
    "Attention : un fichier synchronisé avec iCloud (Bureau et Documents, souvent) disparaît aussi de tes autres appareils.";
  $("confirmation").showModal();
};
$("conf-non").onclick = () => $("confirmation").close();
$("conf-oui").onclick = async () => {
  const chemins = selectionUtile().map(x => x[0]);
  $("conf-oui").disabled = $("conf-non").disabled = true;
  $("conf-oui").textContent = "En cours…";
  try {
    const r = await api("jeter", {chemins});
    const ok = r.filter(x => x.ok), rates = r.filter(x => !x.ok);
    const partis = ok.map(x => x.chemin);
    for (const c of [...choisis.keys()])
      if (partis.some(p => c === p || c.startsWith(p + "/"))) choisis.delete(c);
    message((ok.length ? `${taille(ok.reduce((s, x) => s + x.taille, 0))} à la Corbeille. Vide-la pour libérer la place.` : "") +
      (rates.length ? ` ${pluriel(rates.length, "échec", "échecs")} : ${nomDe(rates[0].chemin)}, ${rates[0].message}.` : ""));
  } catch (e) {
    message(e.message);
  }
  $("conf-oui").disabled = $("conf-non").disabled = false;
  $("conf-oui").textContent = "Mettre à la Corbeille";
  $("confirmation").close();
  afficherSelection();
  rafraichir();
};

// --- démarrage ----------------------------------------------------------------------------------

function marquerRaccourci() {
  for (const b of $("raccourcis").children) b.setAttribute("aria-pressed", String(b.title === $("chemin").value));
}
$("chemin").addEventListener("input", marquerRaccourci);
$("lancer").addEventListener("submit", tenter(async e => {
  e.preventDefault();
  if (etat.en_cours) {
    await api("arreter", {});
    return rafraichir();
  }
  await api("analyser", {chemin: $("chemin").value});
  choisis.clear();
  dossier = dateChoisie = null;
  onglet = "explorer";
  dessinerOnglets();
  afficherSelection();
  rafraichir();
}));
$("arreter").onclick = tenter(async () => { await api("arreter", {}); rafraichir(); });
$("quitter").onclick = tenter(async () => {
  await api("quitter", {});
  clearTimeout(rafraichir.t);
  document.querySelector("main").replaceChildren(vide("L'outil est arrêté. Tu peux fermer cette page."));
  $("quitter").hidden = $("selection").hidden = true;
});

tenter(async () => {
  infos = await api("infos");
  $("quitter").hidden = !infos.local;
  $("raccourcis").replaceChildren(...infos.raccourcis.map(r =>
    el("button", {type: "button", title: r.chemin, clic: () => { $("chemin").value = r.chemin; marquerRaccourci(); }}, r.nom)));
  $("chemin").value = infos.raccourcis[0]?.chemin || "/";
  marquerRaccourci();
  dessinerOnglets();
  await rafraichir();
  if (etat.analyse) $("chemin").value = etat.analyse.racine;
  marquerRaccourci();
})();
