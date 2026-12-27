import { classIcon, MONSTERS, ARMOR_ICONS, CHARM_ICON, JEWEL_ICON, UNKNOWN_MONSTER, LOCK } from "./icons.js?v=17";
import { PROFILES_KEY, WEAPONS_ES, loadProfiles, activeProfile, newProfile, sanitizeCard, exportProfile, importProfile, huntedSummary } from "./profiles.js?v=17";

// ------------------------------------------------------------------ utilidades
const $app = document.getElementById("app");
const cache = new Map();

// 502/503/504 o respuesta que no es JSON: el gateway de Render cortó
// mientras el servidor calculaba (pasó con el dúo: dos builds seguidas).
// Mensaje claro en vez de «Error 502» o de un fallo al parsear el HTML.
const GATEWAY_MSG = "El servidor tardó demasiado calculando la build; inténtalo otra vez, la segunda suele entrar de caché.";
async function readJson(r, gatewayMsg = GATEWAY_MSG) {
  const txt = await r.text();
  let d = null;
  try { d = JSON.parse(txt); } catch { /* HTML del gateway */ }
  if (!r.ok) {
    if ([502, 503, 504].includes(r.status) || !d) throw new Error(gatewayMsg);
    throw new Error(d.detail || `Error ${r.status}`);
  }
  if (!d) throw new Error(gatewayMsg);
  return d;
}

async function api(path) {
  if (cache.has(path)) return cache.get(path);
  const attempt = async (tries) => {
    let r;
    try {
      r = await fetch(path);
    } catch (e) {
      if (tries > 0) { await new Promise((res) => setTimeout(res, 4000)); return attempt(tries - 1); }
      throw e;
    }
    // 502/503: el servidor gratuito despertando o saturado calculando otra
    // build. Reintentar con espera en vez de enseñar un error seco: la
    // segunda vez la build suele estar ya en la caché del servidor.
    if ([502, 503, 504].includes(r.status) && tries > 0) {
      await new Promise((res) => setTimeout(res, 5000));
      return attempt(tries - 1);
    }
    return readJson(r);
  };
  const p = attempt(2);
  cache.set(path, p);
  p.catch(() => cache.delete(path));
  return p;
}

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nm = (o) => esc(o?.name_es || o?.name || "");
const IMG_HOSTS = /^https:\/\/(assets\.mhw-db\.com|cdn\.kiranico\.net|mhwilds\.kiranico\.net|static0\.fextralifeimages\.com)\//;
const safeImg = (u) => {
  if (typeof u !== "string") return null;
  // Toda imagen remota se pide al proxy propio: el CDN puede no ser
  // alcanzable desde la conexión del visitante y la CSP solo permite 'self'.
  if (IMG_HOSTS.test(u)) return `/thumb?src=${encodeURIComponent(u)}`;
  return u.startsWith("/images/") || u.startsWith("/static/") || u.startsWith("/thumb?") ? u : null;
};
const img = (u, cls = "", alt = "") => {
  const s = safeImg(u);
  return s ? `<img src="${esc(s)}" class="${cls}" alt="${esc(alt)}" loading="lazy" referrerpolicy="no-referrer">` : "";
};
// Perfiles de cazador: todo el estado (progreso, adornos, talismanes,
// rangos, equipo) vive en el perfil activo. La primera vez se migra el
// estado antiguo de claves sueltas sin borrarlo (ver profiles.js).
const profilesStore = loadProfiles(localStorage);
const persistProfiles = () => {
  try { localStorage.setItem(PROFILES_KEY, JSON.stringify(profilesStore)); } catch { /* sin almacenamiento */ }
};
persistProfiles();
const store = {
  get(k, d) { const v = activeProfile(profilesStore).state[k]; return v === undefined || v === null ? d : v; },
  set(k, v) {
    const state = activeProfile(profilesStore).state;
    if (v === null || v === undefined) delete state[k]; else state[k] = v;
    persistProfiles();
  },
};
const rc = (r) => `r${Math.max(1, Math.min(r || 1, 12))}`;

const ELEMENTS = {
  fire: ["Fuego", "var(--sharpness-red)"], water: ["Agua", "var(--sharpness-blue)"], thunder: ["Rayo", "var(--sharpness-yellow)"],
  ice: ["Hielo", "var(--sharpness-white)"], dragon: ["Dragón", "var(--sharpness-purple)"], poison: ["Veneno", "var(--sharpness-purple)"],
  paralysis: ["Parálisis", "var(--sharpness-yellow)"], sleep: ["Sueño", "var(--sharpness-blue)"], blast: ["Nitro", "var(--sharpness-orange)"],
};
const KIND_ES = { head: "Casco", chest: "Peto", arms: "Brazales", waist: "Faja", legs: "Grebas", weapon: "Arma" };
const SHARP_ORDER = ["red", "orange", "yellow", "green", "blue", "white", "purple"];
const JEWEL_COLORS = { violet: "var(--sharpness-purple)", purple: "var(--sharpness-purple)", red: "var(--sharpness-red)", orange: "var(--sharpness-orange)",
  yellow: "var(--sharpness-yellow)", green: "var(--sharpness-green)", darkgreen: "var(--sharpness-green)", emerald: "var(--sharpness-green)",
  blue: "var(--sharpness-blue)", darkblue: "var(--sharpness-blue)", lightblue: "var(--sharpness-blue)", white: "var(--sharpness-white)",
  gray: "var(--sharpness-white)", grey: "var(--sharpness-white)", pink: "var(--sharpness-red)", rose: "var(--sharpness-red)",
  lightbeige: "var(--sharpness-yellow)", beige: "var(--sharpness-yellow)", gold: "var(--sharpness-yellow)", lemon: "var(--sharpness-yellow)" };
const jewelColor = (c) => JEWEL_COLORS[String(c || "").toLowerCase().replace(/[^a-z]/g, "")] || "var(--sharpness-blue)";

function elem(e, v, hidden) {
  if (!e || !v) return "";
  const [es, col] = ELEMENTS[String(e).toLowerCase()] || [e, "var(--text)"];
  return `<span class="stat">${esc(es)} <b style="color:${col}">${hidden ? "(" : ""}${esc(v)}${hidden ? ")" : ""}</b></span>`;
}

function sharpness(s) {
  if (!s) return "";
  const parts = SHARP_ORDER.filter((k) => s[k] > 0);
  return `<div class="sharpness" title="Afilado">${parts.map((k) => `<i class="s-${k}" style="flex:${s[k]}"></i>`).join("")}</div>`;
}

// Huecos: rombos vacíos o engarzados (con el color del adorno).
function slots(sizes, decos = []) {
  if (!sizes?.length) return "";
  const pool = [...decos];
  return `<span class="slots">${sizes.map((lv) => {
    const i = pool.findIndex((d) => d.size === lv);
    const d = i >= 0 ? pool.splice(i, 1)[0] : null;
    const filled = d && d.id;
    const title = filled ? `${d.name_es || d.name} (${(d.skills || []).map((s) => `${s.name_es || s.name} +${s.level}`).join(", ")})` : `Hueco nivel ${lv} libre`;
    return `<i class="slot lv${lv} ${filled ? "filled" : ""}" data-lv="${lv}" title="${esc(title)}" ${filled ? `style="--jewel:${jewelColor(d.color)}"` : ""}></i>`;
  }).join("")}</span>`;
}

function fallbackIcon(type, kind) {
  return type ? img(classIcon(type), "class-icon") : kind === "charm" ? CHARM_ICON : ARMOR_ICONS[kind] || JEWEL_ICON;
}

function iconFrame({ image, rarity, type, kind, size = "" }) {
  const main = img(image);
  const fb = `data-fb-type="${esc(type || "")}" data-fb-kind="${esc(kind || "")}"`;
  return `<div class="icon-frame ${size} ${rc(rarity)}" ${fb}>${main || fallbackIcon(type, kind)}</div>`;
}

// Si una imagen falla al cargar, se sustituye por el icono de clase o la silueta de la pieza.
document.addEventListener("error", (e) => {
  const el = e.target;
  if (!(el instanceof HTMLImageElement)) return;
  const frame = el.closest(".icon-frame");
  if (frame && !el.classList.contains("class-icon")) {
    frame.innerHTML = fallbackIcon(frame.dataset.fbType, frame.dataset.fbKind);
  } else if (el.closest(".poster-monster")) {
    el.replaceWith(Object.assign(document.createElement("span"), { innerHTML: UNKNOWN_MONSTER }));
  } else {
    el.style.visibility = "hidden";
  }
}, true);

const unlockTag = (o) => (o?.unlock_note ? `<span class="unlock-tag" title="${esc(o.unlock_note)}">${esc((o.unlock_note.match(/MR \d+/) || ["MR"])[0])}</span>` : "");
const rarTag = (r) => `<span class="rar-tag ${rc(r)}">Rareza ${esc(r ?? "?")}</span>`;
const loader = () => `<div class="loader"><i></i></div>`;
const rule = () => `<div class="rule"><i></i></div>`;

function crumbs(items) {
  return `<nav class="crumbs">${items.map(([t, h], i) => (h ? `<a href="${h}">${esc(t)}</a>` : `<span>${esc(t)}</span>`) + (i < items.length - 1 ? "<span>›</span>" : "")).join("")}</nav>`;
}

const games = () => api("/api/games");
function setNav(key) { document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === key)); }
function setGameTheme(id) { if (id) document.body.dataset.game = id; else delete document.body.dataset.game; }


// ------------------------------------------------------------------ monstruos no cazados
// Lista por juego (en este navegador) de monstruos que el jugador aún no ha cazado: las builds
// se recalculan sin el equipo que necesita materiales de esos monstruos.
const missingKey = (game) => `missing:${game}`;
const getMissing = (game) => store.get(missingKey(game), []);
const setMissing = (game, list) => store.set(missingKey(game), list);
const missingParam = (game) => {
  const ids = getMissing(game).map((m) => m.id);
  return ids.length ? `missing=${ids.join(",")}` : "";
};

// «Mi progreso»: especiales que el jugador SÍ ha cazado. Por defecto no se asume
// cazado ninguno (a RM 45 no se recomienda equipo de Alatreon/Safi/Fatalis); marcar
// uno aquí desbloquea su equipo en cacería y en builds por etapa.
const huntedKey = (game) => `hunted:${game}`;
const getHunted = (game) => store.get(huntedKey(game), []);
const setHunted = (game, list) => store.set(huntedKey(game), list);
const huntedParam = (game) => {
  const ids = getHunted(game).map((m) => m.id);
  return ids.length ? `hunted=${ids.join(",")}` : "";
};
// «Aún no lo he cazado» se deriva de «Mi progreso», no es un interruptor
// aparte: si Barioth Cynodon está marcado cazado (60 de 71), el checkbox de
// su cacería viene desmarcado y su equipo está permitido. Antes el checkbox
// vivía en su propia clave con defecto «marcado» y el perfil no se aplicaba.
const isHunted = (game, id) => getHunted(game).some((m) => m.id === id);
const isFirstHunt = (m) => !isHunted(m.game_id, m.id);
const setHuntedMonster = (m, hunted) => {
  let list = getHunted(m.game_id).filter((x) => x.id !== m.id);
  if (hunted) list.push({ id: m.id, name: m.name, name_es: m.name_es, icon: m.icon });
  setHunted(m.game_id, list);
};

// «Mis adornos»: inventario real del jugador por juego, con cantidades.
// Si está activo, las builds solo usan adornos que tiene (owned_decos en la
// API; «none» si no tiene ninguno). Si no, se usa el supuesto realista.
const decoKey = (game) => `decos:${game}`;
const decoActiveKey = (game) => `decosActive:${game}`;
const getDecos = (game) => store.get(decoKey(game), {});
const setDecos = (game, inv) => store.set(decoKey(game), inv);
const isDecoActive = (game) => store.get(decoActiveKey(game), false);
const setDecoActive = (game, on) => store.set(decoActiveKey(game), on);
const ownedDecosParam = (game) => {
  if (!isDecoActive(game)) return "";
  const entries = Object.entries(getDecos(game)).filter(([, q]) => q > 0);
  return `owned_decos=${entries.length ? entries.map(([id, q]) => `${id}:${q}`).join(",") : "none"}`;
};
const decoSummary = (game) => {
  const inv = Object.values(getDecos(game)).filter((q) => q > 0);
  return { kinds: inv.length, total: inv.reduce((a, b) => a + b, 0) };
};

function inventoryPanel(game) {
  const active = isDecoActive(game);
  const { kinds, total } = decoSummary(game);
  return `<div class="missing-panel tex-leather frame-bronze">
    <div><div class="eyebrow">Mis adornos</div>
      <p>${active
        ? `Inventario <b>activo</b>: ${total} adornos (${kinds} tipos). La build solo usa los que tienes.`
        : "Inventario <b>sin activar</b>: se asume un farmeo realista de adornos a tu rango."}
      Ajústalo en bloque en <a href="#/inventario/${esc(game)}">Mis adornos</a>.</p></div>
    <div class="missing-chips">
      <button class="mon-chip ${active ? "" : "off"}" data-deco-toggle="${esc(game)}"
        title="Activar o desactivar tu inventario de adornos">${active ? "✓ Usando mi inventario" : "Usar mi inventario"}</button>
    </div>
  </div>`;
}

document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-deco-toggle]");
  if (!t) return;
  e.preventDefault();
  const game = t.dataset.decoToggle;
  setDecoActive(game, !isDecoActive(game));
  route(true);
});

// «Mis talismanes»: inventario aleatorio propio por juego (Rise/Wilds; en
// World, cigua personalizada opcional, porque allí las ciguas son
// forjables). Por defecto los tuyos compiten contra el objetivo (sintético
// de Rise o amuleto forjable); con «Usar solo mis talismanes» el optimizador
// no puede recomendar ninguno que no sea tuyo. Sin talismanes ni
// interruptor no se manda parámetro: comportamiento de siempre.
const talismanKey = (game) => `talismans:${game}`;
const talismanOnlyKey = (game) => `talismansOnly:${game}`;
const getTalismans = (game) => {
  const list = store.get(talismanKey(game), []);
  return Array.isArray(list) ? list : [];
};
const setTalismans = (game, list) => store.set(talismanKey(game), list);
const isTalismansOnly = (game) => store.get(talismanOnlyKey(game), false);
const setTalismansOnly = (game, on) => store.set(talismanOnlyKey(game), on);
const talismansParam = (game) => {
  const list = getTalismans(game);
  const only = isTalismansOnly(game);
  if (!list.length && !only) return "";
  const payload = list.map((t) => ({
    name: t.name || "",
    skills: (t.skills || []).map((x) => [x.id, x.level]),
    slots: t.slots || [],
  }));
  return `owned_talismans=${encodeURIComponent(JSON.stringify(payload))}&talismans_only=${only ? 1 : 0}`;
};
const talismanLabel = (t) => t.name
  || (t.skills?.length ? `Tu talismán: ${t.skills.map((x) => `${x.name_es} ${x.level}`).join(" · ")}`
    : "Tu talismán (solo huecos)");

function talismanPanel(game) {
  const list = getTalismans(game);
  const only = isTalismansOnly(game);
  const world = game === "world";
  const what = world ? "cigua personalizada" : "talismanes";
  return `<div class="missing-panel tex-leather frame-bronze">
    <div><div class="eyebrow">Mis talismanes</div>
      <p>${list.length
        ? `Tienes <b>${list.length}</b> ${what} indicado${list.length > 1 ? "s" : ""}. ${only
          ? "La build se monta <b>solo con los tuyos</b>: ningún objetivo de fusión ni amuleto forjable."
          : "Compiten contra el objetivo de farmeo/forja; si gana el objetivo, la build lo dirá y no lo presentará como tuyo."}`
        : only
          ? "«Usar solo mis talismanes» está activo pero no has indicado ninguno: la build irá sin talismán."
          : world
            ? "En World las ciguas son <b>forjables</b>, así que no hace falta indicarlas; solo si quieres fijar una cigua personalizada."
            : "Aún no has indicado tus talismanes aleatorios: se propone un objetivo de farmeo realista para tu etapa."}
      Ajústalo en <a href="#/talismanes/${esc(game)}">Mis talismanes</a>.</p></div>
    <div class="missing-chips">
      <button class="mon-chip ${only ? "" : "off"}" data-talisman-only-toggle="${esc(game)}"
        title="Si está activo, la build solo puede usar tus talismanes">${only ? "✓ Solo mis talismanes" : "Usar solo mis talismanes"}</button>
    </div>
  </div>`;
}

document.addEventListener("click", (e) => {
  const t = e.target.closest("[data-talisman-only-toggle]");
  if (!t) return;
  e.preventDefault();
  const game = t.dataset.talismanOnlyToggle;
  setTalismansOnly(game, !isTalismansOnly(game));
  route(true);
});

const SPECIAL_MONSTERS = {
  world: ["Safi'jiiva", "Alatreon", "Raging Brachydios", "Furious Rajang", "Kulve Taroth",
    "Brute Tigrex", "Fatalis", "Rajang", "Stygian Zinogre", "Frostfang Barioth",
    "Gold Rathian", "Silver Rathalos", "Ruiner Nergigante", "Shara Ishvalda",
    "Scarred Yian Garuga", "Seething Bazelgeuse", "Savage Deviljho", "Blackveil Vaal Hazak"],
  rise: ["Primordial Malzeno", "Amatsu", "Scorned Magnamalo", "Crimson Glow Valstrax",
    "Furious Rajang", "Chaotic Gore Magala"],
  wilds: ["Arkveld", "Gore Magala", "Mizutsune", "Lagiacrus", "Seregios", "Gogmazios"],
};

function missingPanel(game, chained = [], assumed = []) {
  const list = getMissing(game);
  const hunted = getHunted(game);
  const chip = (m, attr, cls, title, mark) => `<button class="mon-chip ${cls}" ${attr}='${esc(JSON.stringify({ id: m.id, name: m.name, name_es: m.name_es, icon: m.icon }))}' title="${title}">
      ${m.icon ? img(m.icon) : ""}<span>${esc(m.name_es || m.name)}</span><b>${mark}</b></button>`;
  // En la vista de build solo lo accionable: especiales aún no cazados que
  // puedes desbloquear y exclusiones manuales. Listar todos los cazados con ✓
  // era un muro de chips redundante con la pestaña «Mi progreso».
  return `<div class="missing-panel tex-leather frame-bronze">
    <div><div class="eyebrow">Mi progreso</div>
      <p>Por defecto los especiales se dan por <b>no cazados</b> y su equipo no se usa.
      ${hunted.length ? `Tienes <b>${hunted.length}</b> marcados como cazados. ` : ""}
      Pulsa un especial si ya lo has derrotado para desbloquear su equipo, o
      gestiona la lista completa en <a href="#/progreso/${esc(game)}">Mi progreso</a>.</p></div>
    <div class="missing-chips">
      ${assumed.map((m) => chip(m, "data-hunted", "off", "Ya lo he cazado: desbloquear su equipo", "+")).join("")}
      ${list.map((m) => `<button class="mon-chip off" data-unmiss="${m.id}" title="Quitar exclusión manual">
      ${m.icon ? img(m.icon) : ""}<span>${esc(m.name_es || m.name)}</span><b>×</b></button>`).join("")}
    </div>
    ${chained.length ? `<div class="chained"><div class="eyebrow">También bloqueados (dependen de los anteriores)</div>
      <div class="missing-chips">${chained.map((m) => `<span class="mon-chip locked" title="${esc(m.unlock || "")}">
        ${m.icon ? img(m.icon) : ""}<span>${esc(m.name_es || m.name)}</span></span>`).join("")}</div></div>` : ""}
  </div>`;
}

function requiredHtml(b) {
  const groups = b.required_monsters || [];
  if (!groups.length) return "";
  const chip = (m) => `<button class="mon-chip" data-miss='${esc(JSON.stringify({ id: m.id, name: m.name, name_es: m.name_es, icon: m.icon }))}'
      title="Pulsa si NO lo has cazado: se recalcula la build sin su equipo${m.unlock ? ` · Desbloqueo: ${esc(m.unlock)}` : ""}">${m.icon ? img(m.icon) : ""}<span>${esc(m.name_es || m.name)}${m.unlock ? `<small class="unlock-hint">${esc(m.unlock)}</small>` : ""}</span></button>`;
  return `<div class="hn tex-parchment"><h4>¿Has cazado a estos monstruos? <span>${groups.length}</span></h4>
    <p class="req-help">Para forjar este equipo necesitas sus materiales. Pulsa los que <b>no</b> hayas cazado y la build se recalcula.</p>
    <div class="req-list">${groups.map((g) => g.any_of
      ? `<div class="req-any"><small>Uno de:</small>${g.monsters.map(chip).join("")}</div>`
      : chip(g.monsters[0])).join("")}</div></div>`;
}

document.addEventListener("click", (e) => {
  const add = e.target.closest("[data-miss]");
  const del = e.target.closest("[data-unmiss]");
  const hunt = e.target.closest("[data-hunted]");
  const unhunt = e.target.closest("[data-unhunted]");
  const game = document.body.dataset.game;
  if (!game || (!add && !del && !hunt && !unhunt)) return;
  if (hunt || unhunt) {
    e.preventDefault();
    let hunted = getHunted(game);
    if (hunt) {
      const m = JSON.parse(hunt.dataset.hunted);
      if (!hunted.some((x) => x.id === m.id)) hunted.push(m);
      setMissing(game, getMissing(game).filter((x) => x.id !== m.id));
    } else {
      const m = JSON.parse(unhunt.dataset.unhunted);
      hunted = hunted.filter((x) => x.id !== m.id);
    }
    setHunted(game, hunted);
    route(true);
    return;
  }
  e.preventDefault();
  let list = getMissing(game);
  if (add) {
    const m = JSON.parse(add.dataset.miss);
    if (!list.some((x) => x.id === m.id)) list.push(m);
  } else {
    list = del.dataset.unmiss === "all" ? [] : list.filter((x) => String(x.id) !== del.dataset.unmiss);
  }
  setMissing(game, list);
  route(true);
});

// ------------------------------------------------------------------ landing: tablón de misiones
const STARS = { world: 8, rise: 7, wilds: 8, outlanders: 1 };

function posterHtml(g) {
  const mon = MONSTERS[g.id];
  const weapons = g.expansions.reduce((a, e) => a + (e.counts?.weapons || 0), 0);
  const armor = g.expansions.reduce((a, e) => a + (e.counts?.armor || 0), 0);
  const ranks = g.expansions.map((e) => `${e.name} (${e.rank_label})`).join(" · ");
  const tag = g.has_data ? "a" : "div";
  return `<${tag} class="poster tex-parchment ${g.has_data ? "" : "unavailable"}" data-game="${esc(g.id)}" ${g.has_data ? `href="#/game/${esc(g.id)}"` : 'tabindex="0"'}>
    <span class="pin"></span>
    <div class="poster-kind">MISIÓN DE CAZA</div>
    <div class="poster-stars">${"★".repeat(STARS[g.id] || 1)}</div>
    <div class="poster-monster">${mon?.img ? img(mon.img, "", mon.name) : UNKNOWN_MONSTER}</div>
    <h3>${esc(g.name)}</h3>
    <div class="poster-sub">${esc(g.subtitle)}</div>
    <dl class="quest-fields">
      <dt>Objetivo</dt><dd>${mon?.img ? `Cazar a ${esc(mon.name)} y forjar tu build` : "Esperando informe del Gremio"}</dd>
      <dt>Rangos</dt><dd>${esc(ranks)}</dd>
      <dt>Arsenal</dt><dd>${g.has_data ? `${weapons.toLocaleString("es")} armas · ${armor.toLocaleString("es")} piezas` : "8 clases confirmadas"}</dd>
      <dt>Lanzado</dt><dd>${esc(g.year)} · ${esc(g.platforms)}</dd>
    </dl>
    <div class="poster-foot"><span class="accept">${g.has_data ? "ACEPTAR MISIÓN ›" : "SIN DATOS AÚN"}</span><span class="wax-seal">${g.has_data ? "✓" : "?"}</span></div>
    ${g.has_data ? "" : `<div class="stamp">PRÓXIMAMENTE</div>`}
  </${tag}>`;
}

async function viewHome() {
  setNav("home"); setGameTheme(null);
  const gs = await games();
  $app.innerHTML = `<div class="page fade-in">
    <section class="guild-hero">
      <div class="eyebrow">Gremio de Cazadores</div>
      <h1>Tablón de Misiones</h1>
      <p>Acepta el contrato de tu juego, elige tu arma y marca tu rango: te diremos qué equipo puedes forjar ahora mismo y cómo evoluciona hasta el final.</p>
    </section>
    <section class="board tex-wood">
      <div class="board-plaque tex-leather frame-bronze">MISIONES DISPONIBLES</div>
      <div class="posters">${gs.map(posterHtml).join("")}</div>
    </section>
    <h2 class="section-title">Archivos del Gremio</h2>
    <p class="section-sub">Todo el equipo registrado, aunque no forme parte de ninguna build recomendada.</p>
    <a class="hunt-banner tex-leather frame-bronze" href="#/caceria">
      <div class="hb-icons">${["world", "rise", "wilds"].map((k) => img(MONSTERS[k].img, "", MONSTERS[k].name)).join("")}</div>
      <div><div class="eyebrow">Nuevo</div><h3>Cacería: build contra un monstruo</h3>
        <p>Elige el monstruo y el rango de la misión: la build se adapta a sus debilidades, sus zonas débiles y sus ataques.</p></div>
      <span class="go">ELEGIR PRESA ›</span>
    </a>
    <div class="notes">
      <a class="note tex-leather frame-bronze" href="#/arsenal"><div class="icon-frame lg r5">${img(classIcon("long-sword"), "class-icon")}</div>
        <div><h3>Arsenal</h3><p>Árbol de forja de las 14 clases, juego a juego y expansión a expansión.</p><span class="go">ABRIR ›</span></div></a>
      <a class="note tex-leather frame-bronze" href="#/armeria"><div class="icon-frame lg r7">${ARMOR_ICONS.head}</div>
        <div><h3>Armería</h3><p>Sets de armadura con defensa, huecos, habilidades y bonificaciones.</p><span class="go">ABRIR ›</span></div></a>
      <a class="note tex-leather frame-bronze" href="#/adornos"><div class="icon-frame lg r9">${JEWEL_ICON}</div>
        <div><h3>Adornos</h3><p>Joyas por tamaño de hueco, rareza y habilidad.</p><span class="go">ABRIR ›</span></div></a>
    </div>
  </div>`;
}

// ------------------------------------------------------------------ juego: elegir expansión y arma
function rankTabs(g, current, href) {
  return `<div class="rank-tabs">${g.expansions.map((e) => `<a class="rank-tab ${e.id === current ? "active" : ""}" href="${href(e)}">
    ${esc(e.name)}<small>${e.is_dlc ? "EXPANSIÓN" : "JUEGO BASE"} · ${esc(e.rank_label)}</small></a>`).join("")}</div>`;
}

async function viewGame(gameId, expId) {
  setNav("home"); setGameTheme(gameId);
  const [gs, types] = await Promise.all([games(), api("/api/weapon-types")]);
  const g = gs.find((x) => x.id === gameId);
  if (!g) return notFound();
  const exp = g.expansions.find((e) => e.id === expId) || g.expansions[0];
  const mon = MONSTERS[exp.id] || MONSTERS[g.id];
  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], [g.name]])}
    <header class="plaque tex-leather frame-bronze">
      ${mon?.img ? img(mon.img, "monster", mon.name) : `<div style="width:92px">${UNKNOWN_MONSTER}</div>`}
      <div><div class="eyebrow">${esc(g.subtitle)}</div><h1>${esc(g.name)}</h1><p>${esc(g.year)} · ${esc(g.platforms)}</p></div>
      ${rankTabs(g, exp.id, (e) => `#/game/${g.id}/${e.id}`)}
    </header>
    ${g.has_data ? `
      <h2 class="section-title">Elige tu arma</h2>
      <p class="section-sub">Verás la mejor build en cada etapa de ${esc(exp.name)} según tu ${exp.rank_label === "MR" ? "Rango Maestro" : "Rango de Cazador"}.</p>
      <div class="class-grid">${g.weapon_types.map((t) => {
        const n = types.find((x) => x.id === t.id)?.counts?.[exp.id] || 0;
        return `<a class="class-card tex-leather frame-bronze ${n ? "" : "disabled"}" href="#/build/${esc(exp.id)}/${esc(t.id)}">
          <div class="icon-frame">${img(classIcon(t.id), "class-icon")}</div><div class="name">${esc(t.name)}</div><div class="count">${n} ARMAS</div></a>`;
      }).join("")}</div>`
    : `<div class="empty-state tex-parchment" style="margin-top:28px"><h3>Informe pendiente</h3><p>${esc(g.note || "")}</p>
        <p>Armas confirmadas: ${g.weapon_types.map((t) => esc(t.name)).join(" · ")}</p></div>`}
  </div>`;
}

// ------------------------------------------------------------------ builds por rango
function rankLabel(exp, t) {
  const range = t.max_rank ? (t.max_rank > t.min_rank ? `${t.min_rank}–${t.max_rank}` : `${t.min_rank}`) : `${t.min_rank}+`;
  return `${exp.rank_label} ${range}`;
}

async function viewBuilds(expId, typeId) {
  setNav("home");
  $app.innerHTML = loader();
  const gameOf = expId.split("-")[0];
  const qs = [missingParam(gameOf), huntedParam(gameOf), ownedDecosParam(gameOf), talismansParam(gameOf)].filter(Boolean).join("&");
  const res = await api(`/api/builds/${encodeURIComponent(expId)}/${encodeURIComponent(typeId)}${qs ? `?${qs}` : ""}`);
  const { game: g, expansion: exp, weapon_type: wt, tiers } = res;
  setGameTheme(g.id);
  const gfull = (await games()).find((x) => x.id === g.id);
  const key = `rank:${exp.id}`;
  let myRank = store.get(key, null);
  const rankName = exp.rank_label === "MR" ? "Rango Maestro" : "Rango de Cazador";

  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], [g.name, `#/game/${g.id}/${exp.id}`], [exp.name, `#/game/${g.id}/${exp.id}`], [wt.name]])}
    <header class="plaque tex-leather frame-bronze">
      <div class="icon-frame lg r8">${img(classIcon(wt.id), "class-icon")}</div>
      <div><div class="eyebrow">${esc(g.name)} · ${esc(exp.name)}</div><h1>${esc(wt.name)}</h1><p>${tiers.length} etapas con cambios de equipo</p></div>
      ${rankTabs(gfull, exp.id, (e) => `#/build/${e.id}/${wt.id}`)}
    </header>
    ${missingPanel(g.id, res.blocked_by_missing || [])}
    ${inventoryPanel(g.id)}
    ${talismanPanel(g.id)}
    <p class="section-sub">${qs ? "Builds recalculadas al momento con tu progreso, tus adornos y tus talismanes." : "Builds por etapa precalculadas con el optimizador; si marcas «Mi progreso» o activas tu inventario de adornos, se recalculan al momento con tu perfil."}</p>
    ${tiers.length ? `<div class="build-layout">
      <aside class="ledger tex-leather frame-bronze">
        <h4>REGISTRO DE RANGOS</h4>
        <div class="rank-field"><label for="myrank">Tu ${rankName}</label>
          <div class="box"><span>${esc(exp.rank_label)}</span><input id="myrank" type="number" min="1" max="999" inputmode="numeric" placeholder="—" value="${myRank ?? ""}"></div></div>
        <ol class="steps">${tiers.map((t, i) => `<li><a href="#tier-${i}" data-tier="${i}"><i class="gem"></i>
          <span><b>${esc(rankLabel(exp, t))}</b><small>${esc(t.title)}</small></span></a></li>`).join("")}</ol>
      </aside>
      <div>${tiers.map((t, i) => tierHtml(exp, t, i)).join("")}</div>
    </div>` : `<div class="empty-state tex-parchment" style="margin-top:28px"><h3>Sin builds</h3><p>No hay datos de esta arma en ${esc(exp.name)}.</p></div>`}
  </div>`;

  const input = document.getElementById("myrank");
  if (!input) return;
  const apply = () => {
    const v = parseInt(input.value, 10);
    myRank = Number.isFinite(v) && v > 0 ? v : null;
    store.set(key, myRank);
    let mine = -1;
    tiers.forEach((t, i) => { if (myRank && t.min_rank <= myRank) mine = i; });
    tiers.forEach((t, i) => {
      const sec = document.getElementById(`tier-${i}`);
      const link = document.querySelector(`[data-tier="${i}"]`);
      const locked = myRank != null && t.min_rank > myRank;
      sec.classList.toggle("locked", locked);
      link.classList.toggle("locked", locked);
      link.classList.toggle("open", myRank != null && !locked);
      link.classList.toggle("mine", i === mine);
      sec.querySelector(".tier-note").innerHTML = i === mine
        ? `<div class="notice mine">★ Tu build para ${esc(exp.rank_label)} ${myRank}: todo lo que ves aquí ya lo puedes forjar.</div>`
        : locked ? `<div class="notice locked">${LOCK}<span>Se desbloquea en ${esc(exp.rank_label)} ${t.min_rank}. Te la enseñamos para que sepas hacia dónde vas.</span></div>` : "";
    });
    return mine;
  };
  input.addEventListener("change", () => { const m = apply(); if (m >= 0) document.getElementById(`tier-${m}`).scrollIntoView(); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") input.dispatchEvent(new Event("change")); });
  apply();
  scrollSpy();
}

function tierHtml(exp, t, i) {
  const merged = t.merged_ranks.length ? ` Sin cambios hasta ${exp.rank_label} ${t.max_rank ?? "máx."}.` : "";
  return `<section class="tier" id="tier-${i}">
    <div class="tier-head tex-leather frame-bronze">
      <div class="tier-rank"><small>${exp.rank_label === "MR" ? "RANGO MAESTRO" : "RANGO DE CAZADOR"}</small><b>${esc(rankLabel(exp, t))}</b></div>
      <div><h2>${esc(t.title)}</h2><p>${esc(t.description)}${esc(merged)}</p>
        <div class="monsters">${(t.monsters || []).map((m) => `<span class="chip">${esc(m)}</span>`).join("")}</div></div>
    </div>
    <div class="tier-note"></div>
    ${buildHtml(t.build)}
  </section>`;
}

function skillChips(list, key = (s) => s.useful) {
  return (list || []).map((s) => s.dead
    ? `<span class="skill dead" title="Sin efecto en esta build: ${esc(s.dead_reason || "")}">${esc(s.name_es || s.name)} ${s.level} · sin efecto</span>`
    : `<span class="skill ${key(s) ? "key" : ""}">${esc(s.name_es || s.name)} ${s.level}</span>`).join("");
}

// «¿Por qué esta pieza?»: explicación generada por el modelo (sin LLM) que
// llega en p.why; el botón solo despliega el panel de esa pieza.
let buildWhySeq = 0;
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-why-toggle]");
  if (!btn) return;
  const panel = document.getElementById(btn.getAttribute("aria-controls"));
  if (!panel) return;
  const open = panel.hidden;
  panel.hidden = !open;
  btn.setAttribute("aria-expanded", String(open));
  btn.textContent = open ? "Ocultar el porqué" : "¿Por qué esta pieza?";
});

function pieceWhyHtml(p) {
  if (!p.why) return "";
  const id = `why-${++buildWhySeq}-${p.kind}`;
  const alt = p.why.alternative;
  return `<div class="row"><button type="button" class="why-btn" data-why-toggle
      aria-expanded="false" aria-controls="${id}">¿Por qué esta pieza?</button></div>
    <div class="piece-why" id="${id}" hidden>
      <p class="why-summary">${esc(p.why.summary)}</p>
      <ul>${(p.why.lines || []).map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
      ${alt ? `<p class="why-alt">Mejor alternativa en este hueco: <b>${esc(alt.name_es || alt.name || "dejar el hueco vacío")}</b>
        (${alt.delta_pct > 0 ? "+" : ""}${esc(alt.delta_pct)} % según el modelo)</p>` : ""}
    </div>`;
}

function jewelsLine(decos) {
  const used = decos.filter((d) => d.id);
  // label trae las dos habilidades en las joyas dobles («… 4 · Anti fuego 2 +
  // Protección divina 1»); sin eso no se sabe qué da cada combinada.
  return used.length ? `<div class="row">${used.map((d) => `<span class="jewel"><i class="slot filled lv${d.size}" data-lv="${d.size}" style="--jewel:${jewelColor(d.color)}"></i>${esc(d.label || d.name_es || d.name)}</span>`).join("")}</div>` : "";
}

function buildHtml(b, opts = {}) {
  const w = b.weapon;
  const wDecos = (b.decorations || []).filter((d) => d.owner === "weapon");
  const aff = w.affinity ? `<span class="stat ${w.affinity > 0 ? "pos" : "neg"}">Afinidad <b>${w.affinity > 0 ? "+" : ""}${w.affinity}%</b></span>` : "";
  const weapon = `<div class="equip weapon ${rc(w.rarity)}">
    ${iconFrame({ image: w.image, rarity: w.rarity, type: w.type, size: "lg" })}
    <div>
      <div class="kind">Arma ${rarTag(w.rarity)} ${unlockTag(w)}</div>
      <div class="ename">${nm(w)} ${w.name_es && w.name_es !== w.name ? `<small>${esc(w.name)}</small>` : ""}</div>
      <div class="row"><span class="stat">Ataque <b>${esc(w.attack)}</b></span>${elem(w.element, w.element_display ?? w.element_value, w.element_hidden)}${elem(w.element2, w.element2_display ?? w.element2_value)}${aff}
        ${w.defense_bonus ? `<span class="stat">Defensa <b>+${w.defense_bonus}</b></span>` : ""}${slots(w.slots, wDecos)}</div>
      ${w.sharpness ? `<div class="row">${sharpness(w.sharpness)}</div>` : ""}
      ${w.skills?.length ? `<div class="row">${skillChips(w.skills, () => true)}</div>` : ""}
      ${jewelsLine(wDecos)}
    </div></div>`;
  const pieces = b.armor.map((p) => {
    if (p.empty) return `<div class="equip">${iconFrame({ kind: p.kind })}<div><div class="kind">${KIND_ES[p.kind]}</div><div class="ename" style="color:var(--dim)">Sin pieza útil</div></div></div>`;
    const decos = (b.decorations || []).filter((d) => d.owner === p.kind);
    return `<div class="equip ${rc(p.rarity)}">
      ${iconFrame({ image: p.image, rarity: p.rarity, kind: p.kind })}
      <div>
        <div class="kind">${KIND_ES[p.kind]} ${rarTag(p.rarity)} ${unlockTag(p)} <span>DEF ${esc(p.defense)}</span> ${slots(p.slots, decos)}</div>
        <div class="ename">${nm(p)} ${p.set_name ? `<small>· ${esc(p.set_name_es || p.set_name)}</small>` : ""}</div>
        <div class="row">${skillChips(p.skills)}</div>
        ${jewelsLine(decos)}
        ${pieceWhyHtml(p)}
      </div></div>`;
  }).join("");
  const charmDecos = (b.decorations || []).filter((d) => d.owner === "charm");
  const charm = b.charm ? `<div class="equip ${rc(b.charm.rarity)}">${iconFrame({ rarity: b.charm.rarity, kind: "charm" })}<div>
      <div class="kind">${b.charm.owned ? "Tu talismán" : b.charm.synthetic ? "Talismán objetivo" : "Amuleto"}
        ${b.charm.rarity ? rarTag(b.charm.rarity) : ""} ${slots(b.charm.slots, charmDecos)}
        ${b.charm.owned ? '<span class="random-tag owned-tag" title="De tu inventario «Mis talismanes»">TUYO</span>'
          : b.charm.synthetic ? '<span class="random-tag" title="En Rise los talismanes son aleatorios: aún no lo tienes">ALEATORIO · OBJETIVO</span>' : ""}</div>
      <div class="ename">${nm(b.charm)}</div>
      <div class="row">${skillChips(b.charm.skills, () => true)}</div>
      ${jewelsLine(charmDecos)}
      ${b.charm.owned ? `<div class="row talisman-note">De tu inventario «Mis talismanes»: ya lo tienes, no hay que farmearlo.</div>`
        : b.charm.synthetic ? `<div class="row talisman-note">Objetivo de fusión para esta etapa · ${esc(b.charm.method || "Crisol de fusión")}. Aún no lo tienes: busca uno igual o mejor e indícalo en «Mis talismanes».</div>` : ""}
    </div></div>` : "";

  const skills = b.skills.filter((s) => s.level > 0).map((s) => `<div class="skill-line" title="${esc(s.description || "")}">
      <span class="n ${s.category}">${esc(s.name_es || s.name)}</span><span class="lv">${s.level}/${s.max}</span>
      <div class="gauge ${s.category}">${Array.from({ length: Math.min(s.max, 10) }, (_, i) => `<i class="${i < s.level ? "on" : ""} ${s.level >= s.max ? "max" : ""}"></i>`).join("")}</div></div>`).join("");
  const bonuses = b.set_bonuses.filter((x) => x.ranks.some((r) => r.active)).map((x) => `<div class="skill-line"><span class="n">${esc(x.name_es || x.name)}</span><span class="lv">${x.pieces} pzs</span>
      <div style="grid-column:1/-1;font-size:12px;color:var(--ink-soft)">${x.ranks.filter((r) => r.active).map((r) => esc(r.skill_es || r.skill)).join(" · ")}</div></div>`).join("");
  const alts = (b.alternatives || []).map((a) => `<div class="alt"><span>${nm(a)} · R${esc(a.rarity)}</span>
      <span class="num">${esc(a.attack)}${a.element && a.element_value && !a.element_hidden ? ` · ${esc((ELEMENTS[a.element.toLowerCase()] || [a.element])[0])} ${esc(a.element_display ?? a.element_value)}` : ""}</span></div>`).join("");
  // Kulve Taroth: rayo con el manto dorado, hielo sin él. Cada fase trae su
  // mejor arma (y cigua) calculada; la build principal es la fase sin manto.
  const phases = (b.phase_builds || []).map((p) => `<div class="phase">
      <div class="alt"><span><b>${esc(p.title)}</b> · ${esc(p.element_es)}</span>
      <span class="num">${nm(p.weapon)} · R${esc(p.weapon.rarity)}${p.weapon.element_value && !p.weapon.element_hidden ? ` · ${esc(p.element_es)} ${esc(p.weapon.element_display ?? p.weapon.element_value)}` : ""}</span></div>
      <div class="phase-note">${esc(p.objective)}</div>
      <div class="phase-note">Cigua: ${p.charm ? nm(p.charm) : "—"}${p.same_armor ? " · misma armadura que la otra variante: basta cambiar arma y cigua en el campamento." : ` · armadura: ${p.armor.map((a) => esc(a.name_es || a.name || "")).join(", ")} (guarda un conjunto para cada una).`}</div>
    </div>`).join("");
  // Alternativas clicables: pinchar una recalcula la build entera con esa
  // arma (p. ej. ir con sello de ancianos en vez de hielo contra Safi).
  const wcomp = (b.weapon_comparison || []).map((c) => `<div class="phase ${c.chosen ? "picked" : ""}">
      <div class="alt"><span>${c.chosen ? "★ " : ""}<b>${esc(c.name_es || c.name)}</b>${c.chosen ? (b.pinned_weapon ? " (fijada por ti)" : " (elegida)") : ""}</span>
      <span class="num">daño est. ${esc(c.power)}${c.chosen ? "" : ` (${c.delta_pct > 0 ? "+" : ""}${esc(c.delta_pct)}%)`}</span></div>
      <div class="phase-note">${esc(c.note)}</div>
      ${c.chosen ? "" : `<button class="pick-weapon" data-weapon-pick="${esc(c.id)}">Usar esta arma y recalcular la build</button>`}
    </div>`).join("") + (b.pinned_weapon
      ? `<button class="pick-weapon unpin" data-weapon-unpin="1">Volver a la arma recomendada</button>` : "");
  // Buscador de armas: nadie se sabe el nombre de cada arma, así que se
  // busca por monstruo del que procede («Odogaron», «Ébano»), por elemento
  // o por nombre, con filtros rápidos. La lista (ordenada por daño estimado
  // contra este monstruo) la rellena viewMonster desde /api/hunt/.../weapons.
  const weaponSearch = b.weapon_comparison && !opts.duo ? `<div class="weapon-search">
      <p class="phase-note">¿Quieres ir con otra arma? Búscala por el monstruo del que
      procede (p. ej. «Odogaron» o «Ébano»), por elemento o por nombre, y fíjala:
      la build se recalcula entera alrededor de ella.</p>
      <input class="search ws-q" type="search" placeholder="Buscar por monstruo, elemento o nombre…"
        aria-label="Buscar arma por monstruo, elemento o nombre">
      <div class="ws-filters">
        <button class="ws-chip active" data-ws-element="">Todos</button>
        ${Object.entries(ELEMENTS).map(([k, [es]]) =>
          `<button class="ws-chip" data-ws-element="${k}">${es}</button>`).join("")}
      </div>
      <div class="ws-filters">
        <button class="ws-chip" data-ws-toggle="seal">Sello de ancianos</button>
        <button class="ws-chip" data-ws-toggle="craftable">Solo forjables con mi progreso</button>
        ${b.pinned_weapon ? `<button class="ws-chip unpin" data-weapon-unpin="1">Volver a la recomendada</button>` : ""}
      </div>
      <div class="ws-results">${loader()}</div>
    </div>` : "";
  const mantles = (b.mantles || []).map((mt) => `<div class="phase">
      <div class="alt"><span><b>${esc(mt.name)}</b></span></div>
      <div class="phase-note">${esc(mt.why)}. Desbloqueo: ${esc(mt.unlock)}.</div>
    </div>`).join("") + (b.mantles_note ? `<div class="phase-note">${esc(b.mantles_note)}</div>` : "");
  // Joyas por bloques de fuente/misión: todo lo que sale de la misma
  // misión junto, niveles 1 a 4, sin repetir el párrafo por joya.
  const farming = (b.jewel_farming || []).map((blk) => `<div class="phase">
      <div class="alt"><span><b>${esc(blk.source)}</b></span></div>
      <div class="phase-note">${esc(blk.detail)}</div>
      ${blk.jewels.map((j) => `<div class="alt jewel-line"><span>${esc(j.label)}${j.copies > 1 ? ` ×${esc(j.copies)}` : ""}</span>
        <span class="num">hueco ${esc(j.size)}${j.rarity ? ` · rareza ${esc(j.rarity)}` : ""}</span></div>`).join("")}
    </div>`).join("");

  // Panel derecho acogedor: resumen de un vistazo arriba y el detalle en
  // secciones plegables. Antes era un muro de texto seguido que nadie lee.
  const activeBonuses = b.set_bonuses.filter((x) => x.ranks.some((r) => r.active))
    .flatMap((x) => x.ranks.filter((r) => r.active).map((r) => r.skill_es || r.skill));
  const keySkills = b.skills.filter((x) => x.level > 0 && x.category !== "comodidad")
    .slice(0, 5).map((x) => `${esc(x.name_es || x.name)} ${x.level}`);
  const summary = `<div class="hn tex-parchment summary-card"><h4>Resumen</h4>
    <p><b>${nm(w)}</b>${w.element && w.element_value && !w.element_hidden
      ? ` · ${esc((ELEMENTS[w.element.toLowerCase()] || [w.element])[0])} ${esc(w.element_display ?? w.element_value)}` : ""}
      ${b.pinned_weapon ? " · fijada por ti" : ""}</p>
    ${activeBonuses.length ? `<p>${activeBonuses.map(esc).join(" + ")}</p>` : ""}
    ${keySkills.length ? `<p>${keySkills.join(" · ")}</p>` : ""}
    ${b.mantles?.length ? `<p>Mantos: ${b.mantles.map((mt) => esc(mt.name)).join(" + ")}</p>` : ""}
    <p class="summary-hint">El porqué y el detalle, en las secciones de abajo.</p></div>`;
  const section = (title, body, open = false) => body
    ? `<details class="hn tex-parchment fold" ${open ? "open" : ""}><summary><h4>${esc(title)}</h4></summary>${body}</details>` : "";
  return `<div class="build ${opts.duo ? "duo-build" : ""}">
    <div class="loadout tex-leather frame-bronze"><h3>EQUIPAMIENTO</h3>${weapon}${pieces}${charm}</div>
    <div class="hunter-notes">
      ${summary}
      ${requiredHtml(b)}
      ${section(b.phase_title || "Fases", phases, true)}
      ${opts.duo ? "" : section("Por qué esta arma", wcomp, true)}
      ${section("Buscar otra arma", weaponSearch, true)}
      ${section("Mantos", mantles)}
      ${section("Cómo conseguir estas joyas", farming)}
      ${section("Notas del cazador", `<ul class="why">${b.explanation.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`)}
      ${section(`Habilidades (${b.skills.filter((s) => s.level > 0).length})`, skills + bonuses)}
      ${opts.duo ? "" : section("Otras armas a considerar", alts)}
    </div>
  </div>`;
}

let spyObserver;
function scrollSpy() {
  spyObserver?.disconnect();
  const links = [...document.querySelectorAll("[data-tier]")];
  spyObserver = new IntersectionObserver((entries) => {
    entries.forEach((en) => {
      if (en.isIntersecting) {
        const i = en.target.id.split("-")[1];
        links.forEach((l) => l.classList.toggle("spy", l.dataset.tier === i));
      }
    });
  }, { rootMargin: "-30% 0px -60% 0px" });
  document.querySelectorAll(".tier").forEach((s) => spyObserver.observe(s));
  links.forEach((l) => l.addEventListener("click", (e) => {
    e.preventDefault();
    document.getElementById(`tier-${l.dataset.tier}`)?.scrollIntoView({ behavior: "smooth" });
  }));
}

// ------------------------------------------------------------------ catálogo
function expTabs(gs, current, base) {
  return `<div class="tabs">${gs.filter((g) => g.has_data).flatMap((g) => g.expansions.map((e) =>
    `<a class="tab ${e.id === current ? "active" : ""}" href="${base}/${esc(e.id)}">${esc(g.name.replace("Monster Hunter", "MH").replace(":", ""))}${e.is_dlc ? ` · ${esc(e.name)}` : ""}</a>`)).join("")}</div>`;
}

function searchable(listId, inputId, render) {
  render("");
  document.getElementById(inputId).addEventListener("input", (e) => render(e.target.value));
}

async function viewArsenal(typeId, expId) {
  setNav("arsenal");
  const [gs, types] = await Promise.all([games(), api("/api/weapon-types")]);
  if (!typeId) {
    setGameTheme(null);
    $app.innerHTML = `<div class="page fade-in">${crumbs([["Misiones", "#/"], ["Arsenal"]])}
      <section class="guild-hero"><div class="eyebrow">Arsenal</div><h1>Clases de arma</h1><p>Elige una clase para recorrer su árbol de forja en cada juego.</p></section>
      ${rule()}
      <div class="class-grid">${types.map((t) => {
        const total = Object.values(t.counts).reduce((a, b) => a + b, 0);
        return `<a class="class-card tex-leather frame-bronze" href="#/arsenal/${esc(t.id)}"><div class="icon-frame">${img(classIcon(t.id), "class-icon")}</div>
          <div class="name">${esc(t.name)}</div><div class="count">${total} ARMAS · ${t.games.length} JUEGOS</div></a>`;
      }).join("")}</div></div>`;
    return;
  }
  const t = types.find((x) => x.id === typeId);
  if (!t) return notFound();
  expId = expId || gs.filter((g) => g.has_data).flatMap((g) => g.expansions)[0].id;
  const exp = gs.flatMap((g) => g.expansions).find((e) => e.id === expId);
  if (!exp) return notFound();
  setGameTheme(exp.game_id);
  $app.innerHTML = `<div class="page fade-in">${crumbs([["Arsenal", "#/arsenal"], [t.name]])}
    <header class="plaque tex-leather frame-bronze"><div class="icon-frame lg r8">${img(classIcon(t.id), "class-icon")}</div>
      <div><div class="eyebrow">Árbol de forja</div><h1>${esc(t.name)}</h1><p>${esc(t.name_en)}</p></div><div></div></header>
    <div class="toolbar">${expTabs(gs, expId, `#/arsenal/${t.id}`)}<input class="search" id="q" placeholder="Buscar arma…" aria-label="Buscar arma"></div>
    <div id="list">${loader()}</div></div>`;
  const list = await api(`/api/weapons?type=${encodeURIComponent(typeId)}&expansion=${encodeURIComponent(expId)}`);
  searchable("list", "q", (q) => {
    const ql = q.toLowerCase();
    const items = list.filter((w) => !ql || (w.name + " " + (w.name_es || "")).toLowerCase().includes(ql)).slice(0, 500);
    const byRar = {};
    items.forEach((w) => (byRar[w.rarity] ||= []).push(w));
    document.getElementById("list").innerHTML = items.length ? Object.keys(byRar).sort((a, b) => a - b).map((r) => `
      <section class="forge-tier ${rc(+r)}"><h3>RAREZA ${esc(r)}</h3><div class="forge-grid">${byRar[r].map((w) => `
        <div class="forge-node tex-leather frame-bronze ${rc(w.rarity)}">
          ${iconFrame({ image: w.image, rarity: w.rarity, type: w.weapon_type_id })}
          <div>
            <div class="fname">${nm(w)}</div>
            <div class="fsub">${w.name_es && w.name_es !== w.name ? esc(w.name) : ""}${w.extra?.category ? ` · ${esc(w.extra.category)}` : ""} ${unlockTag(w)}</div>
            <div class="row"><span class="stat">ATQ <b>${esc(w.attack_display)}</b></span>${elem(w.element, w.element_display ?? w.element_value, w.element_hidden)}${elem(w.element2, w.element2_display ?? w.element2_value)}
              ${w.affinity ? `<span class="stat ${w.affinity > 0 ? "pos" : "neg"}">AFI <b>${w.affinity > 0 ? "+" : ""}${w.affinity}%</b></span>` : ""}${slots(w.slots)}</div>
            ${w.sharpness ? `<div class="row">${sharpness(w.sharpness)}</div>` : ""}
            ${w.skills?.length ? `<div class="row">${skillChips(w.skills, () => true)}</div>` : ""}
          </div></div>`).join("")}</div></section>`).join("")
      : `<div class="empty-state tex-parchment"><h3>Sin resultados</h3><p>Esta clase no existe en ${esc(exp.name)} o no coincide con la búsqueda.</p></div>`;
  });
}

async function viewArmeria(expId) {
  setNav("armeria");
  const gs = await games();
  expId = expId || gs[0].expansions[0].id;
  const exp = gs.flatMap((g) => g.expansions).find((e) => e.id === expId);
  if (!exp) return notFound();
  setGameTheme(exp.game_id);
  $app.innerHTML = `<div class="page fade-in">${crumbs([["Misiones", "#/"], ["Armería"]])}
    <section class="guild-hero"><div class="eyebrow">Armería</div><h1>Sets de armadura</h1><p>Cada pieza con su rareza, defensa, huecos y habilidades.</p></section>
    <div class="toolbar">${expTabs(gs, expId, "#/armeria")}<input class="search" id="q" placeholder="Buscar set o pieza…" aria-label="Buscar armadura"></div>
    <div id="list">${loader()}</div></div>`;
  const sets = await api(`/api/armor?expansion=${encodeURIComponent(expId)}`);
  searchable("list", "q", (q) => {
    const ql = q.toLowerCase();
    const items = sets.filter((s) => !ql || [s.name, s.name_es, ...s.pieces.flatMap((p) => [p.name, p.name_es])].join(" ").toLowerCase().includes(ql));
    document.getElementById("list").innerHTML = items.length ? `<div class="catalog-grid">${items.slice(0, 300).map((s) => `
      <article class="set-card tex-leather frame-bronze"><h3>${nm(s)} ${rarTag(s.rarity)}</h3>
        ${s.bonus_name ? `<div class="bonus">◆ ${esc(s.bonus_name_es || s.bonus_name)}: ${s.bonus_ranks.map((r) => `${r.pieces} pzs → ${esc(r.skill)}`).join(" · ")}</div>` : ""}
        ${s.group_name ? `<div class="bonus">◇ ${esc(s.group_name_es || s.group_name)}: ${s.group_ranks.map((r) => `${r.pieces} pzs → ${esc(r.skill)}`).join(" · ")}</div>` : ""}
        ${s.pieces.map((p) => `<div class="piece">${iconFrame({ image: p.image, rarity: p.rarity, kind: p.kind, size: "sm" })}
          <div><div class="pn">${nm(p)} ${unlockTag(p)}</div><div class="ps">${KIND_ES[p.kind]} · DEF ${esc(p.defense_base)}${p.defense_max && p.defense_max !== p.defense_base ? `–${esc(p.defense_max)}` : ""} · ${p.skills.map((k) => `${esc(k.name_es || k.name)} ${k.level}`).join(", ") || "sin habilidades"}</div></div>
          ${slots(p.slots)}</div>`).join("")}
      </article>`).join("")}</div>` : `<div class="empty-state tex-parchment"><h3>Sin resultados</h3></div>`;
  });
}

async function viewAdornos(expId) {
  setNav("adornos");
  const gs = await games();
  expId = expId || gs[0].expansions[0].id;
  const exp = gs.flatMap((g) => g.expansions).find((e) => e.id === expId);
  if (!exp) return notFound();
  setGameTheme(exp.game_id);
  $app.innerHTML = `<div class="page fade-in">${crumbs([["Misiones", "#/"], ["Adornos"]])}
    <section class="guild-hero"><div class="eyebrow">Adornos</div><h1>Joyas y adornos</h1><p>Se engarzan en los huecos de armas y armaduras para sumar habilidades.</p></section>
    <div class="toolbar">${expTabs(gs, expId, "#/adornos")}<input class="search" id="q" placeholder="Buscar adorno o habilidad…" aria-label="Buscar adorno"></div>
    <div id="list">${loader()}</div></div>`;
  const ds = await api(`/api/decorations?expansion=${encodeURIComponent(expId)}`);
  searchable("list", "q", (q) => {
    const ql = q.toLowerCase();
    const items = ds.filter((d) => !ql || [d.name, d.name_es, ...d.skills.flatMap((s) => [s.name, s.name_es])].join(" ").toLowerCase().includes(ql));
    document.getElementById("list").innerHTML = items.length ? `<div class="catalog-grid">${items.map((d) => `
      <div class="piece tex-leather frame-bronze" style="padding:10px 12px;clip-path:var(--cut-a)">
        <div class="icon-frame sm ${rc(d.rarity || 5)}"><i class="slot filled lv${d.slot}" data-lv="${d.slot}" style="--jewel:${jewelColor(d.color)}"></i></div>
        <div><div class="pn">${nm(d)}</div><div class="ps">${d.skills.map((s) => `${esc(s.name_es || s.name)} +${s.level}`).join(" · ")}</div></div>
        <div>${d.rarity ? rarTag(d.rarity) : ""}<div class="ps" style="text-align:right">${d.kind !== "any" ? (d.kind === "weapon" ? "arma" : "armadura") : ""}</div></div>
      </div>`).join("")}</div>` : `<div class="empty-state tex-parchment"><h3>Sin resultados</h3></div>`;
  });
}

// ------------------------------------------------------------------ cacería: build contra un monstruo
const RANK_LABEL = { low: "Rango Bajo", high: "Rango Alto", master: "Rango Maestro" };
const RANK_SHORT = { low: "RB", high: "RA", master: "RM" };
const EL_KEYS = ["fire", "water", "thunder", "ice", "dragon"];
const ST_ES = { poison: "Veneno", sleep: "Sueño", paralysis: "Parálisis", blast: "Nitro", stun: "Aturdir" };
const QUEST_EXP = {
  world: { low: "world-base", high: "world-base", master: "world-iceborne" },
  rise: { low: "rise-base", high: "rise-base", master: "rise-sunbreak" },
  wilds: { low: "wilds-base", high: "wilds-base" },
};

function weakChips(weak, min = 2) {
  return EL_KEYS.filter((e) => (weak[`element:${e}`] || 0) >= min)
    .sort((a, b) => weak[`element:${b}`] - weak[`element:${a}`])
    .map((e) => `<span class="weak-chip" style="--el:${ELEMENTS[e][1]}">${ELEMENTS[e][0]} ${"★".repeat(weak[`element:${e}`])}</span>`).join("");
}

const monsterIcon = (m, cls = "") => (m.icon ? img(m.icon, cls, m.name) : `<span class="${cls}">${UNKNOWN_MONSTER}</span>`);

async function viewHunt(gameId) {
  setNav("caceria");
  const gs = (await games()).filter((g) => g.has_data);
  gameId = gs.some((g) => g.id === gameId) ? gameId : gs[0].id;
  setGameTheme(gameId);
  $app.innerHTML = `<div class="page fade-in">${crumbs([["Misiones", "#/"], ["Cacería"]])}
    <section class="guild-hero"><div class="eyebrow">Cacería</div><h1>Elige tu presa</h1>
      <p>Selecciona el monstruo y el rango de la misión: la build se calcula contra sus zonas débiles, su debilidad elemental y los ataques que usa.</p></section>
    <div class="toolbar"><div class="tabs">${gs.map((g) => `<a class="tab ${g.id === gameId ? "active" : ""}" href="#/caceria/${g.id}">${esc(g.name.replace("Monster Hunter", "MH").replace(":", ""))}</a>`).join("")}</div>
      <input class="search" id="q" placeholder="Buscar monstruo…" aria-label="Buscar monstruo"></div>
    <div id="list">${loader()}</div></div>`;
  const ms = await api(`/api/monsters?game=${encodeURIComponent(gameId)}`);
  searchable("list", "q", (q) => {
    const ql = q.toLowerCase();
    const items = ms.filter((m) => !ql || `${m.name} ${m.name_es || ""}`.toLowerCase().includes(ql));
    document.getElementById("list").innerHTML = items.length ? `<div class="monster-grid">${items.map((m) => `
      <a class="monster-card tex-leather frame-bronze" href="#/caceria/${esc(gameId)}/${m.id}">
        <div class="medallion">${monsterIcon(m)}</div>
        <div class="mname">${nm(m)}</div>
        <div class="ranks">${["low", "high", "master"].map((r) => ((m.quest_ranks || m.ranks).includes(r) ? `<span class="rank-pill ${r}">${RANK_SHORT[r]}</span>` : "")).join("")}</div>
        <div class="weaks">${weakChips(m.weaknesses) || '<span class="weak-chip none">Sin debilidad clara</span>'}</div>
      </a>`).join("")}</div>` : `<div class="empty-state tex-parchment"><h3>Sin resultados</h3></div>`;
  });
}

function hitzoneTable(m) {
  const cols = [["cut", "Corte"], ["impact", "Impacto"], ["shot", "Disparo"], ...EL_KEYS.map((e) => [e, ELEMENTS[e][0]])];
  const heat = (k, v) => {
    if (v == null) return "";
    const phys = ["cut", "impact", "shot"].includes(k);
    const lv = phys ? (v >= 45 ? 3 : v >= 30 ? 2 : 1) : (v >= 20 ? 3 : v >= 10 ? 2 : v > 0 ? 1 : 0);
    return `hz${lv}`;
  };
  return `<div class="hz-wrap"><table class="hz"><thead><tr><th>Parte</th>${cols.map(([, l]) => `<th>${esc(l)}</th>`).join("")}</tr></thead>
    <tbody>${m.hitzones.map((h) => `<tr><td>${esc(h.part)}</td>${cols.map(([k]) => `<td class="${heat(k, h[k])}">${h[k] == null ? "–" : Math.round(h[k])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

async function viewMonster(gameId, monsterId, rank, weapon) {
  setNav("caceria"); setGameTheme(gameId);
  const [m, gs] = await Promise.all([api(`/api/monsters/${monsterId}`), games()]);
  const g = gs.find((x) => x.id === m.game_id);
  // Misión y equipo van por separado: quest_ranks son las misiones reales
  // (Bégimo solo RA, Kulve RA+RM) y build_ranks añade «master» como
  // solo-equipo cuando no hay misión RM pero sí RA en un juego con expansión
  // RM. Por defecto, el rango más alto que el jugador ya usa: si tiene RM
  // guardado, la pestaña RM (misión real en Kulve, «Equipo RM» en Bégimo);
  // si no, Rango Alto.
  const questRanks = m.quest_ranks || m.ranks;
  const buildRanks = m.build_ranks || questRanks;
  const masterGearOnly = m.master_gear_only ?? (buildRanks.includes("master") && !questRanks.includes("master"));
  const savedMR = QUEST_EXP[m.game_id]?.master ? store.get(`rank:${QUEST_EXP[m.game_id].master}`, null) : null;
  rank = buildRanks.includes(rank) ? rank
    : (savedMR && buildRanks.includes("master")) ? "master"
    : questRanks.includes("high") ? "high" : questRanks[0];
  const gearOnlyTab = rank === "master" && masterGearOnly;
  const base = `#/caceria/${m.game_id}/${m.id}`;
  const stars = (n) => `<span class="stars">${"★".repeat(n)}<i>${"★".repeat(Math.max(0, 3 - n))}</i></span>`;
  const rankKey = `rank:${QUEST_EXP[m.game_id]?.[rank] || m.game_id}`;
  const rankLbl = rank === "master" ? "MR" : "HR";
  const rankName = rank === "master" ? "Rango Maestro" : "Rango de Cazador";
  const myRank = store.get(rankKey, null);
  // Modo dúo: se recuerda en el perfil (modo, arma y rango del compañero y
  // quién va más seguro), como el resto de preferencias de cacería.
  const duoMode = store.get("duo:mode", false) === true;
  const partnerWeapon = g.weapon_types.some((t) => t.id === store.get("duo:partnerWeapon", null))
    ? store.get("duo:partnerWeapon", null)
    : (g.weapon_types.find((t) => t.id === "insect-glaive") || g.weapon_types[0])?.id;
  const partnerRankKey = `duo:partnerRank:${QUEST_EXP[m.game_id]?.[rank] || m.game_id}`;
  const partnerRankStored = store.get(partnerRankKey, null);
  const partnerRank = partnerRankStored === 0 ? null
    : (partnerRankStored ?? myRank);
  const duoSafer = ["player", "partner", "none"].includes(store.get("duo:safer", null))
    ? store.get("duo:safer", null) : "partner";
  // Progreso propio del compañero: clave ausente = hereda el tuyo (como la
  // primera versión); en cuanto marcas algo, manda su lista. Su arma real
  // fijada se guarda con juego y clase para no colar una de otra clase.
  const partnerHuntedKey = `duo:partnerHunted:${m.game_id}`;
  const partnerHuntedStored = store.get(partnerHuntedKey, null);
  const partnerOwnProgress = Array.isArray(partnerHuntedStored);
  const partnerHunted = partnerOwnProgress ? partnerHuntedStored : getHunted(m.game_id);
  const partnerPinnedStored = store.get("duo:partnerPinnedWeapon", null);
  const partnerPinned = (partnerPinnedStored
    && partnerPinnedStored.game_id === m.game_id
    && partnerPinnedStored.weapon_type === partnerWeapon)
    ? partnerPinnedStored : null;
  const partnerMonsters = duoMode
    ? await api(`/api/monsters?game=${encodeURIComponent(m.game_id)}`).catch(() => [])
    : [];
  const partnerSpecials = new Set(SPECIAL_MONSTERS[m.game_id] || []);
  const partnerMonsterRows = [...partnerMonsters].sort((a, b) =>
    (b.id === m.id) - (a.id === m.id)
    || (partnerSpecials.has(b.name) - partnerSpecials.has(a.name))
    || (a.name_es || a.name).localeCompare(b.name_es || b.name, "es"));
  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Cacería", "#/caceria"], [g.name, `#/caceria/${m.game_id}`], [m.name_es || m.name]])}
    <header class="plaque tex-leather frame-bronze">
      <div class="medallion lg">${monsterIcon(m)}</div>
      <div><div class="eyebrow">Presa · ${esc(g.name)}</div><h1>${nm(m)}</h1>
        <p>${m.threats_es.length ? `Ataques: ${m.threats_es.map(esc).join(" · ")}` : ""}${m.threats_source === "estimado" ? " (estimado)" : ""}</p></div>
      <div class="rank-tabs">${["low", "high", "master"].filter((r) => buildRanks.includes(r)).map((r) => {
        const gearOnly = r === "master" && masterGearOnly;
        return `<a class="rank-tab ${r === rank ? "active" : ""}" href="${base}/${r}${weapon ? `/${weapon}` : ""}">${gearOnly ? "Equipo RM" : RANK_LABEL[r]}<small>${gearOnly ? "MISIÓN RA" : "MISIÓN"}</small></a>`;
      }).join("")}</div>
    </header>
    ${masterGearOnly ? `<div class="notice mine">★ ${nm(m)} solo tiene misión de Rango Alto, no de Rango Maestro. ${gearOnlyTab
      ? "Si quieres una build con equipo de Rango Maestro, es esta:"
      : "Si quieres una build con equipo de Rango Maestro, está en la pestaña «Equipo RM»."}</div>` : ""}
    <div class="hunt-controls">
      ${m.forms.length ? `<div class="forms"><span class="ctl-label">Forma</span><div class="tabs">${m.forms.map((f) =>
        `<a class="tab ${f.id === m.id ? "active" : ""}" href="#/caceria/${m.game_id}/${f.id}/${rank}${weapon ? `/${weapon}` : ""}">${esc(f.label)}</a>`).join("")}</div></div>` : ""}
      <div class="rank-field inline"><label for="myrank">Tu ${rankName}</label>
        <div class="box"><span>${esc(rankLbl)}</span><input id="myrank" type="number" min="1" max="999" inputmode="numeric" placeholder="—" value="${myRank ?? ""}"></div>
        <small>Vacío = mejor equipo del rango</small></div>
      <label class="hunt-stamp ${isHunted(m.game_id, m.id) ? "is-hunted" : ""}"
        title="Marca si ya has cazado a este monstruo; se guarda en «Mi progreso»">
        <input type="checkbox" id="firsthunt" ${isHunted(m.game_id, m.id) ? "checked" : ""}
          aria-label="Marcar a ${esc(m.name_es || m.name)} como cazado en Mi progreso">
        <span class="hunt-stamp-card">
          <span class="hunt-stamp-state">${isHunted(m.game_id, m.id) ? "Ya lo has cazado" : "Aún no lo has cazado"}</span>
          <small>${isHunted(m.game_id, m.id)
            ? "Su equipo está permitido en la build"
            : "Sin equipo de este monstruo · pulsa para marcarlo cazado"}</small>
          ${isHunted(m.game_id, m.id) ? '<span class="hunt-stamp-mark" aria-hidden="true">CAZADO</span>' : ""}
        </span></label>
      <div class="duo-controls">
        <span class="ctl-label">Modo</span>
        <div class="tabs duo-mode-tabs" role="group" aria-label="Modo solo o dúo">
          <button type="button" class="tab ${duoMode ? "" : "active"}" data-duo-mode="solo">Solo</button>
          <button type="button" class="tab ${duoMode ? "active" : ""}" data-duo-mode="duo">Dúo</button>
        </div>
        ${duoMode ? `<div class="duo-partner">
          <label>Arma del compañero
            <select id="duo-partner-weapon" class="duo-select">
              ${g.weapon_types.map((t) => `<option value="${esc(t.id)}" ${t.id === partnerWeapon ? "selected" : ""}>${esc(t.name)}</option>`).join("")}
            </select></label>
          <label>Su ${rankName}
            <span class="duo-rank-box"><span>${esc(rankLbl)}</span><input id="duo-partner-rank" type="number" min="1" max="999" inputmode="numeric" placeholder="—" value="${partnerRank ?? ""}"></span>
            <small>Vacío = mejor equipo del rango</small></label>
          <label>Quién va más seguro
            <select id="duo-safer" class="duo-select">
              <option value="partner" ${duoSafer === "partner" ? "selected" : ""}>Compañero</option>
              <option value="player" ${duoSafer === "player" ? "selected" : ""}>Tú</option>
              <option value="none" ${duoSafer === "none" ? "selected" : ""}>Ninguno, los dos a daño</option>
            </select></label>
        </div>
        <div class="duo-extra">
          <div class="duo-weapon-pin">
            <label>Su arma real (opcional)
              <input id="duo-partner-weapon-q" class="search" type="search"
                placeholder="Busca su arma o el monstruo…"
                aria-label="Buscar el arma real de tu compañero"></label>
            ${partnerPinned ? `<p class="duo-pinned">★ Arma de tu compañero fijada por ti:
              <b>${esc(partnerPinned.name_es || partnerPinned.name)}</b>
              <button type="button" class="mon-chip off" data-duo-unpin>Quitar y usar la recomendada</button></p>`
              : `<small>Si la fijas, su build se recalcula alrededor de ella.</small>`}
            <div id="duo-partner-weapon-results" class="duo-weapon-results"></div>
          </div>
          <details class="duo-progress">
            <summary>Monstruos cazados por tu compañero (${partnerHunted.length})${partnerOwnProgress ? "" : " · heredando tu progreso"}</summary>
            <p class="duo-note">Marca los especiales que él sí ha cazado y su equipo se desbloquea en su build. Si marcas el objetivo, para él no es primera cacería.</p>
            <div class="ws-filters">
              <button type="button" class="mon-chip" data-duo-same-progress>Mismo progreso que yo</button>
              <button type="button" class="mon-chip off" data-duo-clear-progress>Limpiar su progreso</button>
            </div>
            <input id="duo-partner-hunted-q" class="search" type="search"
              placeholder="Buscar monstruo…" aria-label="Buscar monstruo cazado por tu compañero">
            <div class="duo-progress-list">
              ${partnerMonsterRows.map((x) => `<label class="duo-check"
                data-search="${esc((x.name_es || x.name).toLowerCase())} ${esc(x.name.toLowerCase())}">
                <input type="checkbox" data-partner-hunted="${x.id}"
                  data-name="${esc(x.name)}" data-name-es="${esc(x.name_es || "")}"
                  data-icon="${esc(x.icon || "")}"
                  ${partnerHunted.some((y) => y.id === x.id) ? "checked" : ""}>
                <span>${esc(x.name_es || x.name)}${x.id === m.id ? " · objetivo" : partnerSpecials.has(x.name) ? " · especial" : ""}</span>
              </label>`).join("")}
            </div>
          </details>
        </div>
        <small class="duo-note">Compañero sin inventario de adornos: su build usa adornos ideales del rango${partnerOwnProgress ? " y su progreso marcado" : " y, de momento, tu progreso"}.</small>` : ""}
      </div>
    </div>
    ${m.notes?.length ? `<div class="notice mine variant-note">★ ${m.notes.map(esc).join(" ")}</div>` : ""}
    <div class="dossier">
      <div class="hn tex-parchment"><h4>Debilidades</h4>
        ${EL_KEYS.map((e) => `<div class="weak-line"><span class="ink-${e}">${ELEMENTS[e][0]}</span>${stars(m.weaknesses[`element:${e}`] || 0)}</div>`).join("")}
        <div class="weak-sep"></div>
        ${Object.entries(ST_ES).map(([k, l]) => `<div class="weak-line"><span>${l}</span>${stars(m.weaknesses[`status:${k}`] || 0)}</div>`).join("")}
      </div>
      <div class="hn tex-parchment"><h4>Zonas de golpe <span>% de daño recibido</span></h4>${hitzoneTable(m)}</div>
    </div>
    <h2 class="section-title">Elige tu arma</h2>
    <p class="section-sub">${duoMode
      ? `Builds de dúo contra ${nm(m)}: papeles repartidos (estado, partes, seguridad y mantos), no dos builds de solitario pegadas. Elige tu arma.`
      : gearOnlyTab
      ? `Build para cazar a ${nm(m)} en su misión de Rango Alto, con tu mejor equipo de Rango Maestro.`
      : `Build para cazar a ${nm(m)} en ${RANK_LABEL[rank]}, con el mejor equipo disponible en ese rango.`}</p>
    <div class="class-grid">${g.weapon_types.map((t) => `<a class="class-card tex-leather frame-bronze ${t.id === weapon ? "selected" : ""}" href="${base}/${rank}/${t.id}">
      <div class="icon-frame">${img(classIcon(t.id), "class-icon")}</div><div class="name">${esc(t.name)}</div></a>`).join("")}</div>
    <div id="missing-slot">${weapon ? missingPanel(m.game_id) : ""}</div>
    ${weapon ? inventoryPanel(m.game_id) : ""}
    ${weapon ? talismanPanel(m.game_id) : ""}
    ${weapon && !duoMode ? '<div id="my-equipment"></div>' : ""}
    <div id="hunt-build">${weapon ? loader() : ""}</div>
  </div>`;
  document.getElementById("myrank").addEventListener("change", (e) => {
    const v = parseInt(e.target.value, 10);
    store.set(rankKey, Number.isFinite(v) && v > 0 ? v : null);
    viewMonster(gameId, monsterId, rank, weapon);
  });
  document.getElementById("myrank").addEventListener("keydown", (e) => { if (e.key === "Enter") e.target.dispatchEvent(new Event("change")); });
  document.getElementById("firsthunt").addEventListener("change", (e) => {
    // Sello «CAZADO» sincronizado con «Mi progreso» en ambos sentidos:
    // marcado = cazado (sello visible y equipo permitido); al desmarcarlo
    // vuelve a primera cacería. «Mi progreso» lee la misma lista guardada.
    setHuntedMonster(m, e.target.checked);
    viewMonster(gameId, monsterId, rank, weapon);
  });
  document.querySelectorAll("[data-duo-mode]").forEach((b) =>
    b.addEventListener("click", () => {
      store.set("duo:mode", b.dataset.duoMode === "duo");
      viewMonster(gameId, monsterId, rank, weapon);
    }));
  document.getElementById("duo-partner-weapon")?.addEventListener("change", (e) => {
    store.set("duo:partnerWeapon", e.target.value);
    viewMonster(gameId, monsterId, rank, weapon);
  });
  document.getElementById("duo-safer")?.addEventListener("change", (e) => {
    store.set("duo:safer", e.target.value);
    if (weapon) loadBuild();
  });
  const partnerRankInput = document.getElementById("duo-partner-rank");
  partnerRankInput?.addEventListener("change", (e) => {
    const v = parseInt(e.target.value, 10);
    // 0 = vacío a propósito (mejor equipo), distinto de no haberlo tocado.
    store.set(partnerRankKey, Number.isFinite(v) && v > 0 ? v : 0);
    if (weapon) loadBuild();
  });
  partnerRankInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") e.target.dispatchEvent(new Event("change"));
  });
  // Arma real del compañero: buscador del catálogo (nombre o set/monstruo)
  // de su clase; al pincharla queda fijada y la build se recalcula.
  const partnerWeaponQ = document.getElementById("duo-partner-weapon-q");
  const partnerWeaponResults = document.getElementById("duo-partner-weapon-results");
  let partnerWeaponTimer = null;
  partnerWeaponQ?.addEventListener("input", () => {
    clearTimeout(partnerWeaponTimer);
    const q = partnerWeaponQ.value.trim();
    if (q.length < 2) { partnerWeaponResults.innerHTML = ""; return; }
    partnerWeaponTimer = setTimeout(async () => {
      try {
        const items = await api(`/api/showcase/catalog?game=${encodeURIComponent(m.game_id)}&slot=weapon&weapon_type=${encodeURIComponent(partnerWeapon)}&q=${encodeURIComponent(q)}&limit=12`);
        partnerWeaponResults.innerHTML = items.length
          ? items.map((w) => `<button type="button" class="duo-weapon-item"
              data-duo-weapon-pick="${w.id}" data-name="${esc(w.name)}"
              data-name-es="${esc(w.name_es || "")}">
              <b>${esc(w.name_es || w.name)}</b> ${rarTag(w.rarity)}
              <span>ATQ ${esc(w.attack_display)}${w.element ? ` · ${esc((ELEMENTS[w.element] || [w.element])[0])} ${esc(w.element_display ?? "")}` : ""}</span>
            </button>`).join("")
          : `<p class="duo-note">Sin armas con esa búsqueda en su clase.</p>`;
        partnerWeaponResults.querySelectorAll("[data-duo-weapon-pick]").forEach((b) =>
          b.addEventListener("click", () => {
            store.set("duo:partnerPinnedWeapon", {
              id: parseInt(b.dataset.duoWeaponPick, 10), name: b.dataset.name,
              name_es: b.dataset.nameEs || null, game_id: m.game_id,
              weapon_type: partnerWeapon,
            });
            viewMonster(gameId, monsterId, rank, weapon);
          }));
      } catch (err) {
        partnerWeaponResults.innerHTML = `<p class="duo-note">No se pudo buscar: ${esc(err.message)}</p>`;
      }
    }, 250);
  });
  document.querySelectorAll("[data-duo-unpin]").forEach((b) =>
    b.addEventListener("click", () => {
      store.set("duo:partnerPinnedWeapon", null);
      viewMonster(gameId, monsterId, rank, weapon);
    }));
  // Progreso del compañero: cada cambio materializa su lista propia.
  document.querySelectorAll("[data-partner-hunted]").forEach((box) =>
    box.addEventListener("change", () => {
      let list = partnerHunted.filter((x) => x.id !== parseInt(box.dataset.partnerHunted, 10));
      if (box.checked) list.push({ id: parseInt(box.dataset.partnerHunted, 10),
        name: box.dataset.name, name_es: box.dataset.nameEs || null,
        icon: box.dataset.icon || null });
      store.set(partnerHuntedKey, list);
      viewMonster(gameId, monsterId, rank, weapon);
    }));
  document.querySelector("[data-duo-same-progress]")?.addEventListener("click", () => {
    store.set(partnerHuntedKey, getHunted(m.game_id));
    viewMonster(gameId, monsterId, rank, weapon);
  });
  document.querySelector("[data-duo-clear-progress]")?.addEventListener("click", () => {
    store.set(partnerHuntedKey, []);
    viewMonster(gameId, monsterId, rank, weapon);
  });
  document.getElementById("duo-partner-hunted-q")?.addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    document.querySelectorAll(".duo-check").forEach((row) => {
      row.style.display = !q || row.dataset.search.includes(q) ? "" : "none";
    });
  });
  if (!weapon) return;
  // Arma fijada al pinchar una alternativa de «Por qué esta arma» o una del
  // buscador: se recalcula la build entera con ella; el botón de volver la suelta.
  let pinnedWeaponId = null;
  // Estado del buscador de armas: sobrevive al recálculo al fijar una, para
  // no perder la búsqueda («Odogaron») justo cuando la has encontrado.
  const wsState = { q: "", element: "", seal: false, craftable: false, list: null };
  const normQ = (s) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");
  const initWeaponSearch = async () => {
    const box = document.querySelector(".weapon-search");
    if (!box) return;
    const input = box.querySelector(".ws-q");
    const results = box.querySelector(".ws-results");
    input.value = wsState.q;
    box.querySelectorAll("[data-ws-element]").forEach((c) =>
      c.classList.toggle("active", c.dataset.wsElement === wsState.element));
    box.querySelectorAll("[data-ws-toggle]").forEach((c) =>
      c.classList.toggle("active", !!wsState[c.dataset.wsToggle]));
    const render = () => {
      if (!wsState.list) return;
      const q = normQ(wsState.q.trim());
      const hits = wsState.list.filter((w) =>
        (!q || w.search_text.includes(q))
        && (!wsState.element || w.element === wsState.element || w.element2 === wsState.element)
        && (!wsState.seal || w.elderseal)
        && (!wsState.craftable || w.craftable));
      results.innerHTML = hits.length
        ? `<div class="phase-note">${hits.length} armas · ordenadas por daño estimado contra ${nm(m)}${hits.length > 30 ? " · se muestran las 30 primeras, afina la búsqueda" : ""}</div>`
          + hits.slice(0, 30).map((w) => `<div class="phase ws-item ${w.id === pinnedWeaponId ? "picked" : ""}">
            <div class="ws-head">${iconFrame({ image: w.image, rarity: w.rarity, type: weapon, size: "sm" })}
              <div class="ws-main">
                <div class="alt"><span>${w.id === pinnedWeaponId ? "★ " : ""}<b>${esc(w.name_es || w.name)}</b>${w.id === pinnedWeaponId ? " (fijada por ti)" : ""} ${rarTag(w.rarity)}</span>
                <span class="num">daño est. ${esc(w.power)}</span></div>
                <div class="row"><span class="stat">ATQ <b>${esc(w.attack)}</b></span>${elem(w.element, w.element_display, w.element_hidden)}${elem(w.element2, w.element2_display)}
                  <span class="stat ${w.affinity > 0 ? "pos" : w.affinity < 0 ? "neg" : ""}">AFI <b>${w.affinity > 0 ? "+" : ""}${esc(w.affinity)}%</b></span>${slots(w.slots)}
                  ${w.elderseal ? `<span class="stat">Sello de ancianos${w.elderseal_level ? ` (${esc(w.elderseal_level)})` : ""}</span>` : ""}</div>
                ${w.sharpness ? `<div class="row">${sharpness(w.sharpness)}</div>` : ""}
                ${w.sources?.length ? `<div class="phase-note">Procede de: ${w.sources.map((s) => esc(s.name_es || s.name)).join(" · ")}</div>` : ""}
                ${w.craftable ? "" : `<div class="phase-note ws-warn">⚠ Según tu progreso aún no podrías forjarla: requiere ${w.blockers.map(esc).join(", ")}. Puedes fijarla igualmente.</div>`}
              </div></div>
            ${w.id === pinnedWeaponId ? "" : `<button class="pick-weapon" data-weapon-pick="${esc(w.id)}">Usar esta arma y recalcular la build</button>`}
          </div>`).join("")
        : `<div class="phase-note">Sin armas con esos filtros. Prueba con el monstruo del que procede o quita algún filtro.</div>`;
    };
    input.addEventListener("input", () => { wsState.q = input.value; render(); });
    box.querySelectorAll("[data-ws-element]").forEach((c) => c.addEventListener("click", () => {
      wsState.element = c.dataset.wsElement;
      box.querySelectorAll("[data-ws-element]").forEach((x) =>
        x.classList.toggle("active", x.dataset.wsElement === wsState.element));
      render();
    }));
    box.querySelectorAll("[data-ws-toggle]").forEach((c) => c.addEventListener("click", () => {
      wsState[c.dataset.wsToggle] = !wsState[c.dataset.wsToggle];
      c.classList.toggle("active", wsState[c.dataset.wsToggle]);
      render();
    }));
    if (!wsState.list) {
      try {
        const qs = [missingParam(m.game_id), huntedParam(m.game_id)].filter(Boolean).join("&");
        const first = isFirstHunt(m) ? "&first=1" : "&first=0";
        wsState.list = await api(`/api/hunt/${m.id}/weapons?rank=${encodeURIComponent(rank)}&weapon=${encodeURIComponent(weapon)}${myRank ? `&hr=${myRank}` : ""}${qs ? `&${qs}` : ""}${first}`);
      } catch (err) {
        results.innerHTML = `<div class="phase-note">No se pudo cargar el buscador: ${esc(err.message)}</div>`;
        return;
      }
    }
    render();
  };
  // «Mi equipo actual»: su armadura con joyas, arma y cigua, persistente por
  // juego, para compararlo con la recomendada. Selectores buscables por
  // monstruo de origen o nombre, como el de armas.
  const equipKey = `equipment:${m.game_id}`;
  let equip = store.get(equipKey, null) || { weapon_id: null, weapon_decos: [], armor: {}, charm_id: null, charm_decos: [] };
  let equipCatalog = null;
  let equipPicker = null; // {type, kind, owner, slotIndex, size, q, onlyOwned}
  const saveEquip = () => store.set(equipKey, equip);
  const equipComplete = () => equip.weapon_id
    && ["head", "chest", "arms", "waist", "legs"].every((k) => equip.armor[k]?.piece_id);
  const initEquipment = async () => {
    const box = document.getElementById("my-equipment");
    if (!box) return;
    if (!equipCatalog) {
      try {
        const qs = [missingParam(m.game_id), huntedParam(m.game_id)].filter(Boolean).join("&");
        const first = isFirstHunt(m) ? "&first=1" : "&first=0";
        equipCatalog = await api(`/api/hunt/${m.id}/equipment?rank=${encodeURIComponent(rank)}&weapon=${encodeURIComponent(weapon)}${myRank ? `&hr=${myRank}` : ""}${qs ? `&${qs}` : ""}${first}`);
      } catch (err) {
        box.innerHTML = `<div class="missing-panel tex-leather frame-bronze"><div>
          <div class="eyebrow">Mi equipo actual</div><p>No se pudo cargar el catálogo: ${esc(err.message)}</p></div></div>`;
        return;
      }
      // Si cambió de clase de arma, el arma guardada puede no ser de esta clase.
      if (equip.weapon_id && !equipCatalog.weapons.some((w) => w.id === equip.weapon_id)) {
        equip.weapon_id = null; equip.weapon_decos = []; saveEquip();
      }
    }
    const byId = (list, id) => list.find((x) => x.id === id);
    const decoLabel = (id) => byId(equipCatalog.decorations, id)?.label || "Vacío";
    const slotChips = (owner, sizes, decos) => (sizes || []).map((size, i) =>
      `<button class="ws-chip ${decos?.[i] ? "active" : ""}" data-equip-deco="${owner}:${i}:${size}"
        title="Elegir joya para este hueco">◆${size} ${esc(decoLabel(decos?.[i]))}</button>`).join("");
    const row = (label, item, meta, picker, owner, sizes, decos) => `<div class="phase ws-item">
      <div class="ws-head">${item ? iconFrame({ image: item.image, rarity: item.rarity, type: owner === "weapon" ? weapon : null, kind: owner, size: "sm" }) : iconFrame({ kind: owner, size: "sm" })}
        <div class="ws-main">
          <div class="alt"><span><b>${esc(label)}:</b> ${item ? esc(item.name_es || item.name) : "<i>sin elegir</i>"}</span>
            <button class="pick-weapon" data-equip-pick="${picker}">${item ? "Cambiar" : "Elegir"}</button></div>
          ${meta ? `<div class="phase-note">${meta}</div>` : ""}
          ${sizes?.length ? `<div class="ws-filters">${slotChips(owner, sizes, decos)}</div>` : ""}
        </div></div></div>`;
    const wItem = byId(equipCatalog.weapons, equip.weapon_id);
    const charmItem = byId(equipCatalog.charms, equip.charm_id);
    const pieceRow = (kind, label) => {
      const p = byId(equipCatalog.armor, equip.armor[kind]?.piece_id);
      return row(label, p, p ? `${esc(p.set_name_es || p.set_name || "")} · DEF ${esc(p.defense)} · ${p.skills.map((s) => `${esc(s.name_es)} ${s.level}`).join(", ") || "sin habilidades"}` : "",
        `piece:${kind}`, kind, p?.slots, equip.armor[kind]?.decos);
    };
    const preset = m.game_id === "world" ? `<button class="mon-chip" data-equip-preset="1"
      title="Sendero de muerte + Káiser/Velkhana β+ + Cigua salud III">Cargar mi set Káiser/Velkhana β+</button>` : "";
    box.innerHTML = `<div class="missing-panel tex-leather frame-bronze equip-panel">
      <div><div class="eyebrow">Mi equipo actual</div>
        <p>Dile al sistema qué llevas ahora —arma, piezas con sus joyas y cigua— y lo
        compara con la build recomendada contra ${nm(m)}: suelos, daño estimado y
        cambios ordenados por impacto. Se guarda en este navegador.</p>
        <div class="ws-filters">${preset}
          <button class="mon-chip" data-equip-compare="1" ${equipComplete() ? "" : "disabled"}>Comparar con la recomendada</button>
          <button class="mon-chip off" data-equip-clear="1">Limpiar</button></div>
      </div>
      <div class="equip-rows">
        ${row("Arma", wItem, wItem ? `ATQ ${esc(wItem.attack)}${wItem.element ? ` · ${esc(wItem.element_es)} ${esc(wItem.element_display)}` : ""} · AFI ${wItem.affinity > 0 ? "+" : ""}${esc(wItem.affinity)}%` : "",
          "weapon", "weapon", wItem?.slots, equip.weapon_decos)}
        ${pieceRow("head", "Casco")}${pieceRow("chest", "Peto")}${pieceRow("arms", "Brazales")}
        ${pieceRow("waist", "Faja")}${pieceRow("legs", "Grebas")}
        ${row("Cigua", charmItem, charmItem ? charmItem.skills.map((s) => `${esc(s.name_es)} ${s.level}`).join(", ") : "",
          "charm", "charm", charmItem?.slots, equip.charm_decos)}
      </div>
      <div class="equip-picker"></div>
      <div class="equip-compare"></div>
    </div>`;
    const pickerBox = box.querySelector(".equip-picker");
    const renderPicker = () => {
      if (!equipPicker) { pickerBox.innerHTML = ""; return; }
      const p = equipPicker;
      const q = normQ((p.q || "").trim());
      let items = [], renderItem = () => "";
      if (p.type === "weapon") {
        items = equipCatalog.weapons.filter((w) => !q || w.search_text.includes(q));
        renderItem = (w) => `<div class="phase ws-item"><div class="ws-head">
          ${iconFrame({ image: w.image, rarity: w.rarity, type: weapon, size: "sm" })}
          <div class="ws-main"><div class="alt"><span><b>${esc(w.name_es || w.name)}</b> ${rarTag(w.rarity)}</span>
            <span class="num">daño est. ${esc(w.power)}</span></div>
            <div class="row"><span class="stat">ATQ <b>${esc(w.attack)}</b></span>${elem(w.element, w.element_display, w.element_hidden)}${elem(w.element2, w.element2_display)}
              <span class="stat">AFI <b>${w.affinity > 0 ? "+" : ""}${esc(w.affinity)}%</b></span>${slots(w.slots)}</div>
            ${w.sharpness ? `<div class="row">${sharpness(w.sharpness)}</div>` : ""}
            ${w.sources?.length ? `<div class="phase-note">Procede de: ${w.sources.map((s) => esc(s.name_es || s.name)).join(" · ")}</div>` : ""}
            ${w.craftable ? "" : `<div class="phase-note ws-warn">⚠ Requiere ${w.blockers.map(esc).join(", ")} según tu progreso.</div>`}
          </div></div>
          <button class="pick-weapon" data-equip-choose="${w.id}">Esta es mi arma</button></div>`;
      } else if (p.type === "piece") {
        items = equipCatalog.armor.filter((x) => x.kind === p.kind && (!q || x.search_text.includes(q)));
        renderItem = (x) => `<div class="phase ws-item"><div class="ws-head">
          ${iconFrame({ image: x.image, rarity: x.rarity, kind: x.kind, size: "sm" })}
          <div class="ws-main"><div class="alt"><span><b>${esc(x.name_es || x.name)}</b> ${rarTag(x.rarity)}</span>
            <span class="num">DEF ${esc(x.defense)}</span></div>
            <div class="phase-note">${esc(x.set_name_es || x.set_name || "")} · ${x.skills.map((s) => `${esc(s.name_es)} ${s.level}`).join(", ") || "sin habilidades"} · huecos ${x.slots.join("-") || "ninguno"}</div>
            ${x.sources?.length ? `<div class="phase-note">Procede de: ${x.sources.map((s) => esc(s.name_es || s.name)).join(" · ")}</div>` : ""}
          </div></div>
          <button class="pick-weapon" data-equip-choose="${x.id}">Esta es mi pieza</button></div>`;
      } else if (p.type === "charm") {
        items = equipCatalog.charms.filter((x) => !q || x.search_text.includes(q));
        renderItem = (x) => `<div class="phase ws-item"><div class="alt">
          <span><b>${esc(x.name_es || x.name)}</b> ${rarTag(x.rarity)}</span>
          <span class="num">${x.skills.map((s) => `${esc(s.name_es)} ${s.level}`).join(" · ")}</span></div>
          <button class="pick-weapon" data-equip-choose="${x.id}">Esta es mi cigua</button></div>`;
      } else if (p.type === "deco") {
        const owned = getDecos(m.game_id);
        items = equipCatalog.decorations.filter((d) => d.slot <= p.size
          && (d.kind === "any" || d.kind === (p.owner === "weapon" ? "weapon" : "armor"))
          && (!q || d.search_text.includes(q))
          && (!p.onlyOwned || (owned[d.id] || 0) > 0));
        renderItem = (d) => `<div class="phase ws-item"><div class="alt">
          <span><b>${esc(d.label)}</b></span><span class="num">hueco ${esc(d.slot)}${(owned[d.id] || 0) ? ` · tienes ${esc(owned[d.id])}` : ""}</span></div>
          <button class="pick-weapon" data-equip-choose="${d.id}">Engarzar esta joya</button></div>`;
      }
      pickerBox.innerHTML = `<div class="weapon-search">
        <p class="phase-note">${esc(p.title)} — busca por monstruo, habilidad o nombre.</p>
        <input class="search ws-q" type="search" placeholder="Buscar…" aria-label="Buscar en el selector" value="${esc(p.q || "")}">
        ${p.type === "deco" ? `<div class="ws-filters">
          <button class="ws-chip ${p.onlyOwned ? "active" : ""}" data-equip-owned="1">Solo de mi inventario</button>
          <button class="ws-chip" data-equip-choose="0">Dejar el hueco vacío</button></div>` : ""}
        <div class="ws-results">${items.length
          ? `<div class="phase-note">${items.length} opciones${items.length > 30 ? " · 30 primeras" : ""}</div>` + items.slice(0, 30).map(renderItem).join("")
          : `<div class="phase-note">Sin resultados con esa búsqueda.</div>`}</div></div>`;
      const input = pickerBox.querySelector(".ws-q");
      input.addEventListener("input", () => {
        p.q = input.value;
        const pos = input.selectionStart;
        renderPicker();
        const next = pickerBox.querySelector(".ws-q");
        next.focus(); next.setSelectionRange(pos, pos);
      });
      pickerBox.querySelector("[data-equip-owned]")?.addEventListener("click", () => {
        p.onlyOwned = !p.onlyOwned; renderPicker();
      });
      pickerBox.querySelectorAll("[data-equip-choose]").forEach((b) =>
        b.addEventListener("click", () => {
          const id = parseInt(b.dataset.equipChoose, 10) || null;
          if (p.type === "weapon") { equip.weapon_id = id; equip.weapon_decos = []; }
          else if (p.type === "piece") equip.armor[p.kind] = { piece_id: id, decos: [] };
          else if (p.type === "charm") { equip.charm_id = id; equip.charm_decos = []; }
          else if (p.type === "deco") {
            const target = p.owner === "weapon" ? equip.weapon_decos
              : p.owner === "charm" ? equip.charm_decos
              : (equip.armor[p.owner] ||= { piece_id: null, decos: [] }).decos;
            target[p.slotIndex] = id;
          }
          saveEquip(); equipPicker = null; initEquipment();
          if (equipComplete()) runCompare();
        }));
    };
    const runCompare = async () => {
      const out = box.querySelector(".equip-compare");
      if (!equipComplete()) {
        out.innerHTML = `<div class="phase-note">Elige arma y las cinco piezas para comparar.</div>`;
        return;
      }
      out.innerHTML = loader();
      try {
        const qs = new URLSearchParams([missingParam(m.game_id), huntedParam(m.game_id),
          ownedDecosParam(m.game_id), talismansParam(m.game_id)].filter(Boolean).join("&"));
        const resp = await fetch(`/api/hunt/${m.id}/compare`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            rank, weapon, hr: myRank, first: isFirstHunt(m) ? 1 : 0,
            missing: qs.get("missing") || "", hunted: qs.get("hunted") || "",
            owned_decos: qs.get("owned_decos") || "",
            owned_talismans: qs.get("owned_talismans") || "",
            talismans_only: qs.get("talismans_only") === "1",
            pinned_weapon_id: pinnedWeaponId, current: equip,
          }),
        });
        const cmp = await readJson(resp);
        const gains = cmp.skill_diffs.filter((d) => d.delta > 0);
        const losses = cmp.skill_diffs.filter((d) => d.delta < 0);
        out.innerHTML = `<div class="weapon-search">
          <h4>Tu equipo frente a la recomendada</h4>
          <p class="phase-note">Daño estimado: <b>${esc(cmp.current.score)}</b> el tuyo frente a
            <b>${esc(cmp.recommended.score)}</b> la recomendada (${cmp.delta_pct > 0 ? "+" : ""}${esc(cmp.delta_pct)}%),
            con las joyas que has indicado. Afinidad estimada ${esc(cmp.current.affinity)}% frente a
            ${esc(cmp.recommended.affinity)}%. Defensa ${esc(cmp.current.defense)}.</p>
          ${cmp.floors.map((f) => `<div class="alt"><span>${f.met ? "✓" : "⚠"} ${esc(f.skill_es)} ${esc(f.current)}/${esc(f.floor)}</span>
            <span class="num">recomendada ${esc(f.recommended)}</span></div>`).join("")}
          ${cmp.issues.map((i) => `<div class="phase-note ws-warn">${esc(i)}</div>`).join("")}
          ${cmp.invalid.map((i) => `<div class="phase-note ws-warn">${esc(i)}</div>`).join("")}
          ${gains.length ? `<p class="phase-note"><b>Ganarías:</b> ${gains.map((d) => `${esc(d.skill_es)} ${d.current}→${d.recommended}`).join(" · ")}</p>` : ""}
          ${losses.length ? `<p class="phase-note"><b>Perderías:</b> ${losses.map((d) => `${esc(d.skill_es)} ${d.current}→${d.recommended}`).join(" · ")}</p>` : ""}
          <h4>Cambios recomendados, por impacto</h4>
          <ol class="equip-changes">${cmp.changes.map((c) =>
            `<li><span class="ws-chip">${esc({ joya: "Joya", cigua: "Cigua", arma: "Forjar arma", pieza: "Forjar pieza" }[c.kind] || c.kind)}</span> ${esc(c.text)}</li>`).join("")}</ol>
        </div>`;
      } catch (err) {
        out.innerHTML = `<div class="phase-note ws-warn">No se pudo comparar: ${esc(err.message)}</div>`;
      }
    };
    box.querySelectorAll("[data-equip-pick]").forEach((b) => b.addEventListener("click", () => {
      const [type, kind] = b.dataset.equipPick.split(":");
      equipPicker = { type, kind, q: "",
        title: { weapon: "Tu arma", piece: "Tu pieza", charm: "Tu cigua" }[type] };
      renderPicker();
      pickerBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }));
    box.querySelectorAll("[data-equip-deco]").forEach((b) => b.addEventListener("click", () => {
      const [owner, slotIndex, size] = b.dataset.equipDeco.split(":");
      equipPicker = { type: "deco", owner, slotIndex: +slotIndex, size: +size, q: "",
        onlyOwned: isDecoActive(m.game_id), title: `Joya para el hueco de nivel ${size}` };
      renderPicker();
      pickerBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }));
    box.querySelector("[data-equip-compare]")?.addEventListener("click", runCompare);
    box.querySelector("[data-equip-clear]")?.addEventListener("click", () => {
      equip = { weapon_id: null, weapon_decos: [], armor: {}, charm_id: null, charm_decos: [] };
      saveEquip(); equipPicker = null; initEquipment();
    });
    box.querySelector("[data-equip-preset]")?.addEventListener("click", () => {
      const findW = (n) => equipCatalog.weapons.find((w) => w.name === n)?.id || null;
      const findP = (n) => equipCatalog.armor.find((p) => p.name === n)?.id || null;
      const findC = (n) => equipCatalog.charms.find((c) => c.name === n)?.id || null;
      equip = {
        weapon_id: findW("Death Row"), weapon_decos: [],
        armor: {
          head: { piece_id: findP("Kaiser Crown β+"), decos: [] },
          chest: { piece_id: findP("Rimeguard Mail β+"), decos: [] },
          arms: { piece_id: findP("Kaiser Vambraces β+"), decos: [] },
          waist: { piece_id: findP("Kaiser Coil β+"), decos: [] },
          legs: { piece_id: findP("Rimeguard Greaves β+"), decos: [] },
        },
        charm_id: findC("Health Charm III"), charm_decos: [],
      };
      saveEquip(); equipPicker = null; initEquipment().then(runCompare);
    });
    renderPicker();
  };
  const loadDuo = async () => {
    const qs = new URLSearchParams([missingParam(m.game_id), huntedParam(m.game_id),
      ownedDecosParam(m.game_id), talismansParam(m.game_id)].filter(Boolean).join("&"));
    const pWeapon = document.getElementById("duo-partner-weapon")?.value || partnerWeapon;
    const pRankRaw = document.getElementById("duo-partner-rank")?.value;
    const pRank = pRankRaw === "" || pRankRaw == null ? null
      : (parseInt(pRankRaw, 10) || null);
    const safer = document.getElementById("duo-safer")?.value || duoSafer;
    const resp = await fetch(`/api/hunt/${m.id}/duo`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        rank, weapon, partner_weapon: pWeapon, hr: myRank, partner_hr: pRank,
        safer, first: isFirstHunt(m) ? 1 : 0,
        missing: qs.get("missing") || "", hunted: qs.get("hunted") || "",
        owned_decos: qs.get("owned_decos") || "",
        owned_talismans: qs.get("owned_talismans") || "",
        talismans_only: qs.get("talismans_only") === "1",
        partner_hunted: partnerOwnProgress
          ? partnerHunted.map((x) => x.id) : null,
        partner_weapon_id: partnerPinned ? partnerPinned.id : null,
      }),
    });
    const d = await readJson(resp,
      "El servidor tardó demasiado calculando el dúo; inténtalo otra vez, la segunda suele entrar de caché. Tus controles marcados se quedan como están.");
    const hunterCard = (h) => {
      const wt = g.weapon_types.find((t) => t.id === h.weapon_type);
      const role = h.build.duo_role || {};
      const tags = [
        role.status ? `Estado: ${esc((ELEMENTS[role.status] || [role.status])[0])}` : "",
        role.safe ? "Más seguro" : "",
        role.partbreaker ? "Rompe-partes" : "",
        h.parts?.[0] ? `Parte: ${esc(h.parts[0].part_es)}` : "",
        h.who === "partner" && h.pinned_weapon_id ? "Arma fijada por ti" : "",
        h.who === "partner" && h.own_progress ? "Su progreso" : "",
      ].filter(Boolean);
      return `<section class="tier duo-hunter">
        <div class="tier-head tex-leather frame-bronze">
          <div class="tier-rank"><small>${esc(h.label.toUpperCase())}</small><b>${esc(RANK_SHORT[rank])}</b></div>
          <div><h2>${esc(wt?.name || h.weapon_type)}</h2>
            <p>${h.player_rank ? `${rankLbl} ${esc(h.player_rank)}` : "Mejor equipo del rango"}${h.who === "partner" ? " · adornos ideales del rango" : ""}</p>
            ${tags.length ? `<div class="monsters">${tags.map((t) => `<span class="chip">${t}</span>`).join("")}</div>` : ""}
            ${h.who === "partner" && h.pinned_weapon_id
              ? `<p class="duo-pinned">Arma de tu compañero fijada por ti.
                 <button type="button" class="mon-chip off" data-duo-unpin-card>Quitar y usar la recomendada</button></p>` : ""}
          </div>
        </div>${buildHtml(h.build, { duo: true })}</section>`;
    };
    document.getElementById("missing-slot").innerHTML =
      missingPanel(m.game_id, [], d.player.build.assumed_not_hunted || []);
    document.getElementById("hunt-build").innerHTML = `<section class="tier" id="hunt-result">
      <div class="tier-head tex-leather frame-bronze">
        <div class="tier-rank"><small>${gearOnlyTab ? "MISIÓN RA · EQUIPO RM" : esc(RANK_LABEL[rank].toUpperCase())}</small><b>DÚO</b></div>
        <div><h2>Dúo contra ${nm(m)}</h2>${gearOnlyTab
          ? `<p><b>Solo tiene misión de Rango Alto.</b> Las dos builds usan equipo de Rango Maestro para esa misión.</p>` : ""}
          <p>Papeles repartidos: estado, partes, seguridad y mantos complementarios.</p></div>
      </div>
      <div class="hn tex-parchment duo-plan"><h4>Plan de dúo</h4>
        <ul class="why">${d.plan.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul>
        ${d.assumptions.map((a) => `<p class="phase-note">${esc(a)}</p>`).join("")}
      </div>
      <div class="duo-grid">${hunterCard(d.player)}${hunterCard(d.partner)}</div>
    </section>`;
    document.querySelector("[data-duo-unpin-card]")?.addEventListener("click", () => {
      store.set("duo:partnerPinnedWeapon", null);
      viewMonster(gameId, monsterId, rank, weapon);
    });
    document.getElementById("hunt-result").scrollIntoView({ behavior: "smooth" });
  };
  const loadBuild = async () => {
  try {
    if (duoMode) { await loadDuo(); return; }
    const qs = [missingParam(m.game_id), huntedParam(m.game_id), ownedDecosParam(m.game_id), talismansParam(m.game_id)].filter(Boolean).join("&");
    const first = isFirstHunt(m) ? "&first=1" : "&first=0";
    const pinned = pinnedWeaponId ? `&weapon_id=${pinnedWeaponId}` : "";
    const b = await api(`/api/hunt/${m.id}?rank=${encodeURIComponent(rank)}&weapon=${encodeURIComponent(weapon)}${myRank ? `&hr=${myRank}` : ""}${qs ? `&${qs}` : ""}${first}${pinned}`);
    const t = b.tier || {};
    const tierTxt = myRank
      ? (t.too_low ? (gearOnlyTab
          ? `Tu ${rankLbl} ${myRank} no llega al equipo de Rango Maestro (mínimo ${rankLbl} ${t.min_rank_for_quest}): se muestra el equipo de esa etapa.`
          : `Tu ${rankLbl} ${myRank} no llega a ${RANK_LABEL[rank]} (mínimo ${rankLbl} ${t.min_rank_for_quest}): se muestra el equipo de esa etapa.`)
        : `Con ${rankLbl} ${myRank}: equipo hasta rareza ${t.max_rarity} · ${t.tier_title}.`)
      : gearOnlyTab
        ? `Mejor equipo de Rango Maestro para su misión de Rango Alto (rareza ${t.max_rarity ?? "máx."}). Indica tu ${rankLbl} para ajustarla.`
        : `Mejor equipo disponible en ${RANK_LABEL[rank]} (rareza ${t.max_rarity ?? "máx."}). Indica tu ${rankLbl} para ajustarla.`;
    const wt = g.weapon_types.find((t) => t.id === weapon);
    document.getElementById("missing-slot").innerHTML =
      missingPanel(m.game_id, b.blocked_by_missing || [], b.assumed_not_hunted || []);
    document.getElementById("hunt-build").innerHTML = `<section class="tier" id="hunt-result">
      <div class="tier-head tex-leather frame-bronze">
        <div class="tier-rank"><small>${gearOnlyTab ? "MISIÓN RA · EQUIPO RM" : esc(RANK_LABEL[rank].toUpperCase())}</small><b>${esc(RANK_SHORT[rank])}</b></div>
        <div><h2>${esc(wt?.name || weapon)} contra ${nm(m)}</h2>${gearOnlyTab
          ? `<p><b>Solo tiene misión de Rango Alto.</b> Esta es la build con equipo de Rango Maestro para esa misión.</p>` : ""}<p>${esc(tierTxt)}</p></div>
      </div>${buildHtml(b)}</section>`;
    initWeaponSearch();
    document.getElementById("hunt-result").scrollIntoView({ behavior: "smooth" });
  } catch (err) {
    // Los controles (dúo, progreso del compañero, arma fijada) viven fuera
    // de #hunt-build y no se pierden: reintentar es un clic.
    document.getElementById("hunt-build").innerHTML = `<div class="empty-state tex-parchment"><h3>Sin build</h3><p>${esc(err.message)}</p><p><button type="button" class="mon-chip" data-retry-build>Intentarlo otra vez</button></p></div>`;
  }
  };
  document.getElementById("hunt-build").addEventListener("click", (e) => {
    if (e.target.closest("[data-retry-build]")) {
      document.getElementById("hunt-build").innerHTML = loader();
      loadBuild();
      return;
    }
    const pick = e.target.closest("[data-weapon-pick]");
    const unpin = e.target.closest("[data-weapon-unpin]");
    if (!pick && !unpin) return;
    pinnedWeaponId = pick ? parseInt(pick.dataset.weaponPick, 10) : null;
    document.getElementById("hunt-build").innerHTML = loader();
    loadBuild();
  });
  if (!duoMode) initEquipment();
  loadBuild();
}

// ------------------------------------------------------------------ mi progreso
async function viewProgress(gameId) {
  setNav("progreso");
  const gs = (await games()).filter((g) => g.has_data);
  gameId = gs.some((g) => g.id === gameId) ? gameId : gs[0].id;
  setGameTheme(gameId);
  const ms = await api(`/api/monsters?game=${encodeURIComponent(gameId)}`);
  const specials = new Set(SPECIAL_MONSTERS[gameId] || []);
  const sorted = [...ms].sort((a, b) =>
    (specials.has(b.name) - specials.has(a.name)) ||
    (a.name_es || a.name).localeCompare(b.name_es || b.name, "es"));
  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], ["Mi progreso"]])}
    <section class="guild-hero"><div class="eyebrow">Mi progreso</div><h1>¿Qué has cazado ya?</h1>
      <p>Marca de golpe los monstruos que ya has derrotado. Por defecto los especiales
      (Safi'jiiva, Alatreon, Fatalis…) se dan por <b>no cazados</b> y su equipo no se
      recomienda; al marcarlos se desbloquea en cacería y en builds por etapa.
      Se guarda en este navegador.</p></section>
    <div class="toolbar"><div class="tabs">${gs.map((g) => `<a class="tab ${g.id === gameId ? "active" : ""}" href="#/progreso/${g.id}">${esc(g.name.replace("Monster Hunter", "MH").replace(":", ""))}</a>`).join("")}</div>
      <input class="search" id="pq" placeholder="Buscar monstruo…" aria-label="Buscar monstruo"></div>
    <div class="toolbar progress-actions">
      <button class="mon-chip" id="p-story">Marcar historia (sin especiales)</button>
      <button class="mon-chip" id="p-none">Ningún especial</button>
      <button class="mon-chip" id="p-all">Todos</button>
      <span class="progress-count" id="p-count"></span>
    </div>
    <div class="progress-grid" id="p-list"></div>
  </div>`;
  const listEl = document.getElementById("p-list");
  const countEl = document.getElementById("p-count");
  const render = () => {
    const q = document.getElementById("pq").value.toLowerCase();
    const huntedIds = new Set(getHunted(gameId).map((m) => m.id));
    countEl.textContent = `${huntedIds.size} cazados de ${sorted.length}`;
    listEl.innerHTML = sorted
      .filter((m) => !q || `${m.name} ${m.name_es || ""}`.toLowerCase().includes(q))
      .map((m) => `<label class="progress-item tex-leather frame-bronze ${specials.has(m.name) ? "special" : ""}">
        <input type="checkbox" data-progress="${m.id}" ${huntedIds.has(m.id) ? "checked" : ""}>
        ${m.icon ? img(m.icon) : ""}<span>${esc(m.name_es || m.name)}${specials.has(m.name) ? "<small>Especial</small>" : ""}</span>
      </label>`).join("") || '<div class="empty-state tex-parchment"><h3>Sin resultados</h3></div>';
    listEl.querySelectorAll("[data-progress]").forEach((box) => box.addEventListener("change", () => {
      const m = sorted.find((x) => x.id === +box.dataset.progress);
      let hunted = getHunted(gameId).filter((x) => x.id !== m.id);
      if (box.checked) hunted.push({ id: m.id, name: m.name, name_es: m.name_es, icon: m.icon });
      setHunted(gameId, hunted);
      countEl.textContent = `${hunted.length} cazados de ${sorted.length}`;
    }));
  };
  const setAll = (pick) => {
    setHunted(gameId, sorted.filter(pick)
      .map((m) => ({ id: m.id, name: m.name, name_es: m.name_es, icon: m.icon })));
    render();
  };
  document.getElementById("pq").addEventListener("input", render);
  document.getElementById("p-story").addEventListener("click", () => setAll((m) => !specials.has(m.name)));
  document.getElementById("p-none").addEventListener("click", () =>
    setHunted(gameId, getHunted(gameId).filter((m) => !specials.has(m.name))) || render());
  document.getElementById("p-all").addEventListener("click", () => setAll(() => true));
  render();
}


// ------------------------------------------------------------------ mis adornos
async function viewInventory(gameId) {
  setNav("inventario");
  const gs = (await games()).filter((g) => g.has_data);
  gameId = gs.some((g) => g.id === gameId) ? gameId : gs[0].id;
  setGameTheme(gameId);
  const g = gs.find((x) => x.id === gameId);
  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], ["Mis adornos"]])}
    <section class="guild-hero"><div class="eyebrow">Mis adornos</div><h1>¿Qué adornos tienes?</h1>
      <p>Marca en bloque los adornos de tu caja con sus cantidades. Con el inventario
      <b>activo</b>, las builds solo usan adornos que tienes de verdad; sin activar se
      asume un farmeo realista a tu rango. Se guarda en este navegador.</p></section>
    <div class="toolbar"><div class="tabs">${gs.map((x) => `<a class="tab ${x.id === gameId ? "active" : ""}" href="#/inventario/${x.id}">${esc(x.name.replace("Monster Hunter", "MH").replace(":", ""))}</a>`).join("")}</div>
      <input class="search" id="dq" placeholder="Buscar adorno o habilidad…" aria-label="Buscar adorno"></div>
    <div class="toolbar progress-actions">
      <button class="mon-chip" id="d-toggle"></button>
      <button class="mon-chip" id="d-common" title="Adornos comunes de nivel 1-2: 3 copias de nivel 1 y 2 de nivel 2">Común</button>
      <button class="mon-chip" id="d-none" title="Inventario activo sin ningún adorno">Ninguno</button>
      <button class="mon-chip" id="d-clear" title="Borra cantidades y desactiva el inventario">Limpiar</button>
      <label class="deco-filter"><input type="checkbox" id="d-owned"> Solo los que tengo</label>
      <span class="progress-count" id="d-count"></span>
    </div>
    <div class="toolbar progress-actions" id="d-slots">
      ${[0, 1, 2, 3, 4].map((n) => `<button class="mon-chip ${n === 0 ? "" : "off"}" data-slot="${n}">${n === 0 ? "Todos" : `Nivel ${n}`}</button>`).join("")}
    </div>
    <div class="deco-grid" id="d-list">${loader()}</div>
  </div>`;
  const perExp = await Promise.all(g.expansions.map((e) => api(`/api/decorations?expansion=${encodeURIComponent(e.id)}`)));
  const byId = new Map();
  perExp.flat().forEach((d) => byId.set(d.id, d));
  const decos = [...byId.values()].sort((a, b) =>
    a.slot - b.slot || (a.name_es || a.name).localeCompare(b.name_es || b.name, "es"));
  const listEl = document.getElementById("d-list");
  const countEl = document.getElementById("d-count");
  const toggleEl = document.getElementById("d-toggle");
  let slotFilter = 0;
  const refreshHead = () => {
    const { kinds, total } = decoSummary(gameId);
    const active = isDecoActive(gameId);
    countEl.textContent = `${total} adornos · ${kinds} tipos · inventario ${active ? "ACTIVO" : "sin activar"}`;
    toggleEl.textContent = active ? "✓ Usando mi inventario" : "Usar mi inventario";
    toggleEl.classList.toggle("off", !active);
  };
  const render = () => {
    refreshHead();
    const q = document.getElementById("dq").value.toLowerCase();
    const onlyOwned = document.getElementById("d-owned").checked;
    const inv = getDecos(gameId);
    const items = decos.filter((d) =>
      (!slotFilter || d.slot === slotFilter) &&
      (!onlyOwned || (inv[d.id] || 0) > 0) &&
      (!q || [d.name, d.name_es, ...d.skills.flatMap((x) => [x.name, x.name_es])].join(" ").toLowerCase().includes(q)));
    listEl.innerHTML = items.length ? items.slice(0, 600).map((d) => {
      const qty = inv[d.id] || 0;
      return `<div class="deco-item tex-leather frame-bronze ${qty ? "owned" : ""}">
        <i class="slot filled lv${d.slot}" data-lv="${d.slot}" style="--jewel:${jewelColor(d.color)}"></i>
        <div class="deco-info"><div class="pn">${nm(d)} ${d.rarity ? rarTag(d.rarity) : ""}</div>
          <div class="ps">${d.skills.map((x) => `${esc(x.name_es || x.name)} +${x.level}`).join(" · ")}${d.kind !== "any" ? ` · ${d.kind === "weapon" ? "arma" : "armadura"}` : ""}</div></div>
        <div class="qty"><button data-dec="${d.id}" aria-label="Quitar uno">−</button>
          <input type="number" min="0" max="99" inputmode="numeric" value="${qty}" data-qty="${d.id}" aria-label="Cantidad de ${esc(d.name_es || d.name)}">
          <button data-inc="${d.id}" aria-label="Añadir uno">+</button></div>
      </div>`;
    }).join("") : '<div class="empty-state tex-parchment"><h3>Sin resultados</h3></div>';
  };
  const setQty = (id, qty) => {
    const inv = getDecos(gameId);
    qty = Math.max(0, Math.min(99, qty | 0));
    if (qty) inv[id] = qty; else delete inv[id];
    setDecos(gameId, inv);
    if (qty) setDecoActive(gameId, true);
    refreshHead();
  };
  listEl.addEventListener("click", (e) => {
    const inc = e.target.closest("[data-inc]"), dec = e.target.closest("[data-dec]");
    if (!inc && !dec) return;
    const id = +(inc || dec).dataset[inc ? "inc" : "dec"];
    const inv = getDecos(gameId);
    setQty(id, (inv[id] || 0) + (inc ? 1 : -1));
    const input = listEl.querySelector(`[data-qty="${id}"]`);
    if (input) input.value = getDecos(gameId)[id] || 0;
    input?.closest(".deco-item")?.classList.toggle("owned", (getDecos(gameId)[id] || 0) > 0);
  });
  listEl.addEventListener("change", (e) => {
    const input = e.target.closest("[data-qty]");
    if (input) { setQty(+input.dataset.qty, parseInt(input.value, 10) || 0); render(); }
  });
  document.getElementById("dq").addEventListener("input", render);
  document.getElementById("d-owned").addEventListener("change", render);
  document.getElementById("d-slots").addEventListener("click", (e) => {
    const b = e.target.closest("[data-slot]");
    if (!b) return;
    slotFilter = +b.dataset.slot;
    document.querySelectorAll("#d-slots [data-slot]").forEach((x) =>
      x.classList.toggle("off", +x.dataset.slot !== slotFilter));
    render();
  });
  toggleEl.addEventListener("click", () => { setDecoActive(gameId, !isDecoActive(gameId)); refreshHead(); });
  document.getElementById("d-common").addEventListener("click", () => {
    // Supuesto «común»: adornos básicos de nivel 1-2 que cualquiera farmea
    // sin buscar combinados de nivel 4. Editable después uno a uno.
    const inv = {};
    decos.forEach((d) => {
      if (d.slot > 2) return;
      if (gameId === "world" && (d.rarity || 0) > 7) return;
      if (gameId === "wilds" && (d.rarity || 0) > 4) return;
      inv[d.id] = d.slot === 1 ? 3 : 2;
    });
    setDecos(gameId, inv);
    setDecoActive(gameId, true);
    render();
  });
  document.getElementById("d-none").addEventListener("click", () => {
    setDecos(gameId, {});
    setDecoActive(gameId, true);
    render();
  });
  document.getElementById("d-clear").addEventListener("click", () => {
    setDecos(gameId, {});
    setDecoActive(gameId, false);
    render();
  });
  render();
}

// ------------------------------------------------------------------ mis talismanes
async function viewTalismans(gameId) {
  setNav("talismanes");
  const gs = (await games()).filter((g) => g.has_data);
  gameId = gs.some((g) => g.id === gameId) ? gameId : gs[0].id;
  setGameTheme(gameId);
  const world = gameId === "world";
  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], ["Mis talismanes"]])}
    <section class="guild-hero"><div class="eyebrow">Mis talismanes</div>
      <h1>${world ? "¿Fijas tu cigua?" : "¿Qué talismanes te han salido?"}</h1>
      <p>${world
        ? "En World las ciguas son <b>forjables</b> y la build ya elige la mejor de la forja: "
          + "esto solo sirve si quieres fijar una cigua personalizada con tus habilidades y huecos."
        : "Los talismanes son <b>aleatorios</b>: apunta los tuyos tal como te salieron "
          + "(habilidades, niveles y huecos) y las builds competirán con ellos de verdad, "
          + "en vez de asumir un objetivo de farmeo que aún no tienes."}
      Se guarda en este navegador, por juego. Máximo 20.</p></section>
    <div class="toolbar"><div class="tabs">${gs.map((x) => `<a class="tab ${x.id === gameId ? "active" : ""}" href="#/talismanes/${x.id}">${esc(x.name.replace("Monster Hunter", "MH").replace(":", ""))}</a>`).join("")}</div></div>
    <div class="toolbar progress-actions">
      <button class="mon-chip" id="t-only"></button>
      <span class="progress-count" id="t-count"></span>
    </div>
    <p class="section-sub" id="t-only-note"></p>
    <div id="t-list">${loader()}</div>
    <section class="missing-panel tex-leather frame-bronze talisman-form-panel">
      <div>
        <div class="eyebrow" id="t-form-title">Añadir un talismán tuyo</div>
        <p>Nombre opcional (para reconocerlo), hasta 3 habilidades buscadas en español
        y hasta 3 huecos de adorno. Sin habilidades también vale, si solo aporta huecos.</p>
        <div class="talisman-form">
          <input class="search" id="t-name" maxlength="40" placeholder="Nombre (opcional), p. ej. «El de Ojo crítico»" aria-label="Nombre del talismán">
          ${[0, 1, 2].map((i) => `<div class="talisman-skill-row">
            <input class="search t-skill" list="t-skills" placeholder="Habilidad ${i + 1} (busca en español)…" aria-label="Habilidad ${i + 1}">
            <select class="t-level" aria-label="Nivel de la habilidad ${i + 1}"></select>
          </div>`).join("")}
          <datalist id="t-skills"></datalist>
          <div class="talisman-skill-row">
            <span class="talisman-slots-label">Huecos de adorno</span>
            ${[0, 1, 2].map((i) => `<select class="t-slot" aria-label="Hueco ${i + 1}">
              <option value="0">—</option>${[1, 2, 3, 4].map((n) => `<option value="${n}">Nivel ${n}</option>`).join("")}
            </select>`).join("")}
          </div>
          <div class="ws-filters">
            <button class="mon-chip" id="t-save">Añadir talismán</button>
            <button class="mon-chip off" id="t-cancel" hidden>Cancelar edición</button>
          </div>
          <p class="talisman-msg" id="t-msg" role="status"></p>
        </div>
      </div>
    </section>
  </div>`;

  const allSkills = await api(`/api/skills/${encodeURIComponent(gameId)}`);
  const skills = allSkills
    .filter((x) => x.kind === "armor" || x.kind === "weapon")
    .sort((a, b) => (a.name_es || a.name).localeCompare(b.name_es || b.name, "es"));
  const byEs = new Map(skills.map((x) => [(x.name_es || x.name).toLowerCase(), x]));
  document.getElementById("t-skills").innerHTML = skills
    .map((x) => `<option value="${esc(x.name_es || x.name)}" label="${esc(x.name)} · máx. ${esc(x.max_level)}"></option>`).join("");

  let editing = null; // índice en edición o null (añadir)
  const listEl = document.getElementById("t-list");
  const msgEl = document.getElementById("t-msg");
  const onlyEl = document.getElementById("t-only");
  const skillInputs = [...document.querySelectorAll(".t-skill")];
  const levelSelects = [...document.querySelectorAll(".t-level")];
  const slotSelects = [...document.querySelectorAll(".t-slot")];

  const refreshLevels = (i, keep) => {
    const sk = byEs.get(skillInputs[i].value.trim().toLowerCase());
    const max = sk ? (sk.max_level || 1) : 1;
    const cur = keep ?? (parseInt(levelSelects[i].value, 10) || 1);
    levelSelects[i].innerHTML = Array.from({ length: max }, (_, n) =>
      `<option value="${n + 1}" ${n + 1 === Math.min(cur, max) ? "selected" : ""}>Nivel ${n + 1}</option>`).join("");
    levelSelects[i].disabled = !sk;
  };
  skillInputs.forEach((input, i) => {
    refreshLevels(i, 1);
    input.addEventListener("change", () => refreshLevels(i));
    input.addEventListener("input", () => refreshLevels(i));
  });

  const refreshHead = () => {
    const list = getTalismans(gameId);
    const only = isTalismansOnly(gameId);
    document.getElementById("t-count").textContent =
      `${list.length} talismán(es) tuyo(s) en este juego`;
    onlyEl.textContent = only ? "✓ Usar solo mis talismanes" : "Usar solo mis talismanes";
    onlyEl.classList.toggle("off", !only);
    document.getElementById("t-only-note").innerHTML = only
      ? "<b>Solo los tuyos:</b> la build no puede recomendar ningún talismán que no sea tuyo"
        + (gameId === "rise" ? " (nada de objetivos de fusión)."
          : " (en este juego eso excluye también los amuletos/ciguas forjables).")
        + (list.length ? "" : " Como aún no has indicado ninguno, irá sin talismán.")
      : "<b>Compitiendo:</b> tus talismanes se enfrentan al objetivo de farmeo/forja y gana el mejor; "
        + "si gana el objetivo, la build lo dice claramente y no lo presenta como tuyo.";
  };
  const render = () => {
    refreshHead();
    const list = getTalismans(gameId);
    listEl.innerHTML = list.length ? `<div class="deco-grid">${list.map((t, i) => `
      <div class="deco-item owned tex-leather frame-bronze">
        <div class="icon-frame sm r9">${CHARM_ICON}</div>
        <div class="deco-info"><div class="pn">${esc(talismanLabel(t))} ${slots(t.slots || [])}</div>
          <div class="ps">${(t.skills || []).map((x) => `${esc(x.name_es)} ${x.level}`).join(" · ") || "Sin habilidades, solo huecos"}</div></div>
        <div class="qty">
          <button data-t-edit="${i}" title="Editar">✎</button>
          <button data-t-del="${i}" title="Borrar" aria-label="Borrar talismán">×</button>
        </div>
      </div>`).join("")}</div>`
      : `<div class="empty-state tex-parchment"><h3>Aún no has apuntado ninguno</h3>
         <p>${world ? "Y no pasa nada: la cigua forjable se elige sola."
           : "Añade abajo el mejor que te haya salido y la próxima build ya lo tendrá en cuenta."}</p></div>`;
  };
  const resetForm = () => {
    editing = null;
    document.getElementById("t-name").value = "";
    skillInputs.forEach((input, i) => { input.value = ""; refreshLevels(i, 1); });
    slotSelects.forEach((sel) => { sel.value = "0"; });
    document.getElementById("t-save").textContent = "Añadir talismán";
    document.getElementById("t-form-title").textContent = "Añadir un talismán tuyo";
    document.getElementById("t-cancel").hidden = true;
    msgEl.textContent = "";
  };
  listEl.addEventListener("click", (e) => {
    const del = e.target.closest("[data-t-del]");
    const edit = e.target.closest("[data-t-edit]");
    const list = getTalismans(gameId);
    if (del) {
      list.splice(+del.dataset.tDel, 1);
      setTalismans(gameId, list);
      resetForm(); render();
    } else if (edit) {
      const t = list[+edit.dataset.tEdit];
      if (!t) return;
      editing = +edit.dataset.tEdit;
      document.getElementById("t-name").value = t.name || "";
      skillInputs.forEach((input, i) => {
        input.value = t.skills?.[i]?.name_es || "";
        refreshLevels(i, t.skills?.[i]?.level || 1);
      });
      slotSelects.forEach((sel, i) => { sel.value = String(t.slots?.[i] || 0); });
      document.getElementById("t-save").textContent = "Guardar cambios";
      document.getElementById("t-form-title").textContent = "Editar talismán";
      document.getElementById("t-cancel").hidden = false;
      msgEl.textContent = "";
      document.getElementById("t-name").scrollIntoView({ behavior: "smooth", block: "center" });
    }
  });
  document.getElementById("t-cancel").addEventListener("click", resetForm);
  onlyEl.addEventListener("click", () => {
    setTalismansOnly(gameId, !isTalismansOnly(gameId));
    refreshHead();
  });
  document.getElementById("t-save").addEventListener("click", () => {
    const picked = [];
    for (let i = 0; i < 3; i++) {
      const raw = skillInputs[i].value.trim();
      if (!raw) continue;
      const sk = byEs.get(raw.toLowerCase());
      if (!sk) { msgEl.textContent = `«${raw}» no es una habilidad de este juego: elígela de la lista.`; return; }
      if (picked.some((x) => x.id === sk.id)) { msgEl.textContent = "La misma habilidad dos veces no vale: déjala una vez con su nivel total."; return; }
      picked.push({ id: sk.id, name_es: sk.name_es || sk.name,
                    level: Math.min(parseInt(levelSelects[i].value, 10) || 1, sk.max_level || 1) });
    }
    const slotsPicked = slotSelects.map((sel) => parseInt(sel.value, 10) || 0)
      .filter((n) => n > 0).sort((a, b) => b - a);
    if (!picked.length && !slotsPicked.length) {
      msgEl.textContent = "Indica al menos una habilidad o un hueco: un talismán vacío no aporta nada.";
      return;
    }
    const list = getTalismans(gameId);
    if (editing === null && list.length >= 20) {
      msgEl.textContent = "Máximo 20 talismanes por juego: borra los que ya no uses.";
      return;
    }
    const item = { name: document.getElementById("t-name").value.trim().slice(0, 40),
                   skills: picked, slots: slotsPicked };
    if (editing === null) list.push(item); else list[editing] = item;
    setTalismans(gameId, list);
    resetForm(); render();
    msgEl.textContent = "Guardado. La próxima build ya lo tendrá en cuenta.";
  });
  render();
}



// ------------------------------------------------------------------ vitrina
// Tarjeta para lucir tu set y ver el de un amigo buscándolo por nombre o
// por su ID público. Se monta en local sin cuenta; publicar y buscar
// requieren sesión Google y solo se ven vitrinas públicas (opt-in).
const SHOWCASE_KEY = "showcase:local";
const SHOWCASE_GAMES = [
  { id: "world", name: "World / Iceborne", mr: true },
  { id: "rise", name: "Rise / Sunbreak", mr: true },
  { id: "wilds", name: "Wilds", mr: false },
];
const SHOWCASE_SLOTS = [
  ["weapon", "Arma"], ["head", "Casco"], ["chest", "Peto"],
  ["arms", "Brazales"], ["waist", "Faja"], ["legs", "Grebas"],
];
const SHOWCASE_WEAPON_TYPES = [
  ["great-sword", "Espadón"], ["long-sword", "Espada larga"],
  ["sword-and-shield", "Espada y escudo"], ["dual-blades", "Espadas dobles"],
  ["hammer", "Martillo"], ["hunting-horn", "Cornamusa"],
  ["lance", "Lanza"], ["gunlance", "Lanza pistola"],
  ["switch-axe", "Hacha espada"], ["charge-blade", "Hacha cargada"],
  ["insect-glaive", "Glaive insecto"], ["light-bowgun", "Ballesta ligera"],
  ["heavy-bowgun", "Ballesta pesada"], ["bow", "Arco"],
];
const RES_ES = { fire: "Fuego", water: "Agua", thunder: "Rayo", ice: "Hielo", dragon: "Dragón" };

function emptyShowcase() {
  return { game: "world", weapon_type: "dual-blades", weapon_id: null,
           pieces: { head: null, chest: null, arms: null, waist: null, legs: null },
           public_id: null, is_public: false };
}
function sanitizeShowcase(raw) {
  const out = emptyShowcase();
  if (!raw || typeof raw !== "object") return out;
  if (SHOWCASE_GAMES.some((g) => g.id === raw.game)) out.game = raw.game;
  if (SHOWCASE_WEAPON_TYPES.some(([id]) => id === raw.weapon_type)) {
    out.weapon_type = raw.weapon_type;
  }
  const id = (v) => (Number.isInteger(v) && v > 0 && v <= 1000000 ? v : null);
  out.weapon_id = id(raw.weapon_id);
  for (const slot of ["head", "chest", "arms", "waist", "legs"]) {
    out.pieces[slot] = id(raw.pieces?.[slot]);
  }
  out.public_id = typeof raw.public_id === "string" && /^[A-Z2-9]{8}$/.test(raw.public_id)
    ? raw.public_id : null;
  out.is_public = raw.is_public === true;
  return out;
}
const showcaseComplete = (s) => s.weapon_id != null
  && Object.values(s.pieces).every((v) => v != null);

async function showcaseFetch(path, options = {}) {
  const r = await fetch(path, options);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `Error ${r.status}`);
  return data;
}

function showcaseItemHtml(item, slot, label) {
  if (!item) {
    return `<div class="showcase-item empty">${iconFrame({ kind: slot })}
      <div><div class="kind">${esc(label)}</div>
      <div class="ename dim">Sin elegir</div></div></div>`;
  }
  const stats = slot === "weapon"
    ? `<span class="stat">${esc(item.weapon_type_name || "Arma")}</span>
       <span class="stat">Ataque <b>${esc(item.attack_display)}</b></span>
       ${elem(item.element, item.element_display, item.element_hidden)}
       ${elem(item.element2, item.element2_display)}
       ${item.affinity ? `<span class="stat">Afinidad <b>${item.affinity > 0 ? "+" : ""}${esc(item.affinity)}%</b></span>` : ""}
       ${item.defense_bonus ? `<span class="stat">Defensa <b>+${esc(item.defense_bonus)}</b></span>` : ""}`
    : `<span class="stat">DEF <b>${esc(item.defense_max)}</b>${item.defense_base !== item.defense_max ? ` <small>(${esc(item.defense_base)} base)</small>` : ""}</span>
       ${item.set_name ? `<span class="stat">${esc(item.set_name_es || item.set_name)}</span>` : ""}`;
  return `<div class="showcase-item ${rc(item.rarity)}">
    ${iconFrame({ image: item.image, rarity: item.rarity,
                  type: item.weapon_type, kind: slot, size: "lg" })}
    <div><div class="kind">${esc(label)} ${rarTag(item.rarity)}</div>
      <div class="ename">${nm(item)}${item.name_es && item.name_es !== item.name ? ` <small>${esc(item.name)}</small>` : ""}</div>
      <div class="row">${stats}${slots(item.slots)}</div>
      ${item.skills?.length ? `<div class="row">${skillChips(item.skills, () => true)}</div>` : ""}
    </div></div>`;
}

function showcaseCardHtml(card) {
  if (!card) return `<div class="showcase-card tex-leather frame-bronze"><p class="dim">Elige tu equipo para ver la tarjeta.</p></div>`;
  const st = card.stats || {};
  const rankBits = [
    card.ranks?.mr ? `<span>RM <b>${esc(card.ranks.mr)}</b></span>` : "",
    card.ranks?.hr ? `<span>RC <b>${esc(card.ranks.hr)}</b></span>` : "",
  ].filter(Boolean).join("");
  const resistances = Object.entries(st.resistances || {}).map(([el, v]) =>
    `<span class="showcase-res ${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${RES_ES[el]} <b>${v > 0 ? "+" : ""}${esc(v)}</b></span>`).join("");
  return `<article class="showcase-card tex-leather frame-bronze" data-game="${esc(card.game)}"
      aria-label="Vitrina de ${esc(card.display_name)}">
    <header class="showcase-head">
      <div><div class="eyebrow">Vitrina · ${esc(card.game_name)}</div>
        <h3>${esc(card.display_name)}</h3>
        ${rankBits ? `<p class="showcase-ranks">${rankBits}</p>` : ""}</div>
      ${card.public_id ? `<div class="showcase-id"><span>ID de cazador</span><b>${esc(card.public_id)}</b></div>` : ""}
    </header>
    <div class="showcase-weapon">${showcaseItemHtml(card.weapon, "weapon", "Arma")}</div>
    <div class="showcase-armor">
      ${SHOWCASE_SLOTS.slice(1).map(([slot, label]) => showcaseItemHtml(card.armor?.[slot], slot, label)).join("")}
    </div>
    <section class="showcase-stats">
      <div class="showcase-stat-grid">
        <div><span>Defensa mejorada</span><b>${esc(st.defense_max ?? 0)}</b>
          <small>${esc(st.defense_base ?? 0)} base</small></div>
        <div><span>Huecos</span><b>${st.slots?.length ? slots(st.slots) : "—"}</b></div>
      </div>
      <div class="showcase-resistances">${resistances}</div>
      ${st.bonuses?.length ? `<div class="showcase-bonuses">${st.bonuses.map((b) =>
        `<span class="skill key">${esc(b.name_es || b.name)} · ${esc(b.pieces)} pzs → ${esc(b.skill_es || b.skill)}</span>`).join("")}</div>` : ""}
      ${st.skills?.length ? `<div class="showcase-skills">${st.skills.map((s) =>
        `<span class="skill">${esc(s.name_es || s.name)} ${esc(s.level)}${s.max_level ? `/${esc(s.max_level)}` : ""}</span>`).join("")}</div>` : ""}
      <p class="showcase-note">Sin adornos ni talismán en la vitrina: equipo y habilidades de las piezas.</p>
      ${card.missing_items?.length ? `<p class="showcase-note warn">Algún equipo guardado ya no está en los datos y se enseña el hueco vacío.</p>` : ""}
    </section>
  </article>`;
}

function showcaseSectionHtml(auth) {
  return `<section class="showcase-section tex-leather frame-bronze" aria-label="Mi vitrina">
    <div class="showcase-section-head">
      <div><div class="eyebrow">Vitrina de cazador</div>
        <h2>Tu set, para lucirlo</h2>
        <p>Elige juego, arma y las cinco piezas. Se guarda en este perfil aunque no
        inicies sesión. Si la publicas, tu amigo podrá buscarte por tu nombre o
        por tu ID de cazador y ver lo que llevas.</p></div>
      <a class="pf-btn" href="#/vitrina">Buscar cazadores</a>
    </div>
    <div class="showcase-layout">
      <div class="showcase-editor">
        <div class="tabs showcase-game-tabs" role="group" aria-label="Juego de la vitrina">
          ${SHOWCASE_GAMES.map((g) => `<button type="button" class="tab" data-showcase-game="${g.id}">${esc(g.name)}</button>`).join("")}
        </div>
        <label class="showcase-type-label">Clase de arma
          <select id="showcase-weapon-type" class="search">
            ${SHOWCASE_WEAPON_TYPES.map(([id, name]) => `<option value="${id}">${esc(name)}</option>`).join("")}
          </select></label>
        ${SHOWCASE_SLOTS.map(([slot, label]) => `
        <div class="showcase-picker" data-showcase-picker="${slot}">
          <label>${esc(label)}
            <input class="search" type="search" maxlength="60" autocomplete="off"
              data-showcase-q="${slot}" placeholder="Busca por nombre o set/monstruo…"
              aria-label="Buscar ${esc(label.toLowerCase())} para la vitrina"></label>
          <div class="showcase-selected" data-showcase-selected="${slot}"></div>
          <div class="showcase-results" data-showcase-results="${slot}"></div>
        </div>`).join("")}
        <div class="showcase-publish">
          <label class="showcase-toggle">
            <input type="checkbox" id="showcase-public">
            <span><b>Vitrina pública</b><small>Desactivada por defecto. Solo se enseña tu tarjeta: nombre, juego, rangos y equipo. Nada de correo ni perfil completo.</small></span>
          </label>
          <div class="showcase-id-row" id="showcase-id-row" hidden>
            <span>Tu ID de cazador: <b id="showcase-public-id"></b></span>
            <button type="button" class="pf-btn" id="showcase-copy-id">Copiar ID</button>
          </div>
          <div class="showcase-publish-actions">
            <button type="button" class="pf-btn pf-btn-primary" id="showcase-save" hidden>Actualizar vitrina pública</button>
            <button type="button" class="pf-btn" id="showcase-load-server" hidden>Cargar mi vitrina guardada</button>
          </div>
          <p class="showcase-msg" id="showcase-msg" role="status"></p>
          ${auth.enabled
            ? auth.user
              ? "<p class=\"showcase-note\">Publicar y buscar requieren tu sesión iniciada. Tu amigo también necesita iniciar sesión y publicar su vitrina para que puedas ver la suya.</p>"
              : "<p class=\"showcase-note\">Puedes montar tu vitrina en local. Para publicarla y buscar a tu amigo, inicia sesión con Google en la sección Cuenta.</p>"
            : "<p class=\"showcase-note\">El inicio de sesión no está activado en este servidor: la vitrina se queda en local y no se puede publicar ni buscar.</p>"}
        </div>
      </div>
      <div id="showcase-preview" aria-live="polite">${loader()}</div>
    </div>
  </section>`;
}

async function initShowcase(prof, auth) {
  const root = document.querySelector(".showcase-section");
  if (!root) return;
  let state = sanitizeShowcase(store.get(SHOWCASE_KEY, null));
  let serverShowcase = null;
  const msg = document.getElementById("showcase-msg");
  const preview = document.getElementById("showcase-preview");
  const toggle = document.getElementById("showcase-public");
  const saveBtn = document.getElementById("showcase-save");
  const loadBtn = document.getElementById("showcase-load-server");
  const idRow = document.getElementById("showcase-id-row");
  const idText = document.getElementById("showcase-public-id");
  const typeSelect = document.getElementById("showcase-weapon-type");
  let previewSeq = 0;

  const persist = () => store.set(SHOWCASE_KEY, state);
  const payload = (isPublic) => ({
    display_name: prof.card.name || prof.label || "Cazador",
    game: state.game, weapon_id: state.weapon_id, pieces: state.pieces,
    ranks: prof.card.ranks?.[state.game] || {}, is_public: isPublic,
  });
  const syncControls = () => {
    root.querySelectorAll("[data-showcase-game]").forEach((btn) =>
      btn.classList.toggle("active", btn.dataset.showcaseGame === state.game));
    typeSelect.value = state.weapon_type;
    toggle.checked = state.is_public;
    toggle.disabled = !(auth.enabled && auth.user)
      || (!state.is_public && !showcaseComplete(state));
    saveBtn.hidden = !(auth.enabled && auth.user && state.is_public);
    saveBtn.disabled = !showcaseComplete(state);
    idRow.hidden = !state.public_id;
    idText.textContent = state.public_id || "";
    for (const [slot] of SHOWCASE_SLOTS) {
      const selectedId = slot === "weapon" ? state.weapon_id : state.pieces[slot];
      const box = root.querySelector(`[data-showcase-selected="${slot}"]`);
      box.innerHTML = selectedId
        ? `<span>Seleccionado</span><button type="button" data-showcase-clear="${slot}">Quitar</button>`
        : "<span class=\"dim\">Sin elegir</span>";
    }
  };
  const refreshPreview = async () => {
    const seq = ++previewSeq;
    try {
      const card = await showcaseFetch("/api/showcase/preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload(false)),
      });
      if (seq !== previewSeq) return;
      card.public_id = state.public_id;
      preview.innerHTML = showcaseCardHtml(card);
      for (const [slot] of SHOWCASE_SLOTS) {
        const item = slot === "weapon" ? card.weapon : card.armor?.[slot];
        const box = root.querySelector(`[data-showcase-selected="${slot}"]`);
        if (item) {
          box.innerHTML = `<span><b>${nm(item)}</b></span>
            <button type="button" data-showcase-clear="${slot}">Quitar</button>`;
        }
      }
    } catch (err) {
      if (seq === previewSeq) msg.textContent = err.message;
    }
    syncControls();
  };
  const applyServer = (saved, loadSelection) => {
    if (!saved) return;
    serverShowcase = saved;
    state.public_id = saved.public_id;
    state.is_public = saved.is_public;
    if (loadSelection) {
      state = sanitizeShowcase({ ...saved,
        weapon_type: saved.card?.weapon?.weapon_type || state.weapon_type });
    }
    loadBtn.hidden = !serverShowcase;
    persist(); syncControls();
  };

  root.querySelectorAll("[data-showcase-game]").forEach((btn) =>
    btn.addEventListener("click", () => {
      if (state.game === btn.dataset.showcaseGame) return;
      state.game = btn.dataset.showcaseGame;
      state.weapon_id = null;
      state.pieces = emptyShowcase().pieces;
      root.querySelectorAll("[data-showcase-q]").forEach((i) => { i.value = ""; });
      root.querySelectorAll("[data-showcase-results]").forEach((r) => { r.innerHTML = ""; });
      persist(); syncControls(); refreshPreview();
      msg.textContent = "Juego cambiado: elige el equipo de este juego.";
    }));
  typeSelect.addEventListener("change", () => {
    state.weapon_type = typeSelect.value;
    state.weapon_id = null;
    persist(); syncControls(); refreshPreview();
  });
  root.addEventListener("click", (e) => {
    const clear = e.target.closest("[data-showcase-clear]");
    if (clear) {
      const slot = clear.dataset.showcaseClear;
      if (slot === "weapon") state.weapon_id = null; else state.pieces[slot] = null;
      persist(); syncControls(); refreshPreview();
      return;
    }
    const pick = e.target.closest("[data-showcase-pick]");
    if (!pick) return;
    const slot = pick.dataset.showcasePick;
    const itemId = parseInt(pick.dataset.showcaseId, 10);
    if (slot === "weapon") state.weapon_id = itemId; else state.pieces[slot] = itemId;
    root.querySelector(`[data-showcase-results="${slot}"]`).innerHTML = "";
    root.querySelector(`[data-showcase-q="${slot}"]`).value = "";
    persist(); syncControls(); refreshPreview();
  });

  const timers = {};
  root.querySelectorAll("[data-showcase-q]").forEach((input) => {
    const slot = input.dataset.showcaseQ;
    const results = root.querySelector(`[data-showcase-results="${slot}"]`);
    const search = async () => {
      const params = new URLSearchParams({
        game: state.game, slot, q: input.value.trim(), limit: "12",
      });
      if (slot === "weapon") params.set("weapon_type", state.weapon_type);
      results.innerHTML = loader();
      try {
        const items = await showcaseFetch(`/api/showcase/catalog?${params}`);
        results.innerHTML = items.length ? items.map((item) => `
          <button type="button" class="showcase-result"
              data-showcase-pick="${slot}" data-showcase-id="${esc(item.id)}">
            ${iconFrame({ image: item.image, rarity: item.rarity,
                          type: item.weapon_type, kind: slot })}
            <span><b>${nm(item)}</b>
              <small>${slot === "weapon"
                ? `${esc(item.weapon_type_name || "")} · Ataque ${esc(item.attack_display)}`
                : `${esc(item.set_name_es || item.set_name || "")} · DEF ${esc(item.defense_max)}`}
                · Rareza ${esc(item.rarity)}</small>
              ${item.skills?.length ? `<small>${item.skills.map((s) => `${esc(s.name_es || s.name)} ${esc(s.level)}`).join(" · ")}</small>` : ""}
            </span></button>`).join("")
          : "<p class=\"showcase-note\">Sin resultados con ese nombre.</p>";
      } catch (err) {
        results.innerHTML = `<p class="showcase-note warn">${esc(err.message)}</p>`;
      }
    };
    input.addEventListener("focus", () => { if (!results.innerHTML) search(); });
    input.addEventListener("input", () => {
      clearTimeout(timers[slot]);
      timers[slot] = setTimeout(search, 250);
    });
  });

  const publish = async () => {
    if (!showcaseComplete(state)) {
      msg.textContent = "Elige arma y las cinco piezas antes de publicar.";
      toggle.checked = false;
      return;
    }
    toggle.disabled = true; saveBtn.disabled = true;
    try {
      const saved = await showcaseFetch("/api/showcase/me", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload(true)),
      });
      applyServer(saved, false);
      msg.textContent = `Vitrina pública. Pásale a tu amigo tu ID: ${saved.public_id}`;
      refreshPreview();
    } catch (err) {
      msg.textContent = err.message;
      toggle.checked = state.is_public;
    } finally { syncControls(); }
  };
  toggle.addEventListener("change", async () => {
    if (toggle.checked) return publish();
    toggle.disabled = true;
    try {
      const saved = await showcaseFetch("/api/showcase/me/unpublish",
        { method: "POST" });
      state.public_id = saved.public_id;
      state.is_public = false;
      persist();
      msg.textContent = "Vitrina despublicada: ya no sale en la búsqueda.";
      refreshPreview();
    } catch (err) {
      msg.textContent = err.message;
      toggle.checked = state.is_public;
    } finally { syncControls(); }
  });
  saveBtn.addEventListener("click", publish);
  loadBtn.addEventListener("click", () => {
    if (!serverShowcase) return;
    applyServer(serverShowcase, true);
    msg.textContent = "Vitrina guardada cargada en el editor.";
    refreshPreview();
  });
  document.getElementById("showcase-copy-id")?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(state.public_id || "");
      msg.textContent = "ID copiado.";
    } catch {
      msg.textContent = `Tu ID es ${state.public_id}: cópialo a mano.`;
    }
  });

  syncControls();
  await refreshPreview();
  if (auth.enabled && auth.user) {
    try {
      const data = await showcaseFetch("/api/showcase/me");
      if (data.showcase) {
        const localEmpty = !state.weapon_id
          && Object.values(state.pieces).every((v) => v == null);
        applyServer(data.showcase, localEmpty);
        if (localEmpty) await refreshPreview();
      }
    } catch (err) {
      msg.textContent = err.message;
    }
  }
}

async function viewShowcase(publicId) {
  setNav("vitrina");
  setGameTheme(null);
  let auth = { enabled: false, user: null };
  try { auth = await (await fetch("/api/auth/status")).json(); } catch { /* sin cuentas */ }
  const gate = !auth.enabled
    ? "<p>El inicio de sesión con Google no está activado en este servidor, así que no se pueden buscar vitrinas. La tuya puedes montarla en local desde «Mi perfil».</p>"
    : !auth.user
      ? `<p>Buscar cazadores requiere iniciar sesión: así la vitrina es para ver a tu amigo, no un directorio abierto.</p>
         <p><a class="pf-btn pf-btn-primary" href="/auth/google/login">Iniciar sesión con Google</a></p>`
      : "";
  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], ["Vitrina", "#/vitrina"],
              ...(publicId ? [[publicId]] : [])])}
    <section class="guild-hero"><div class="eyebrow">Vitrina de cazadores</div>
      <h1>Busca a tu amigo</h1>
      <p>Por su ID de cazador (exacto) o por su nombre. Solo salen vitrinas
      que su dueño ha marcado públicas; el nombre no es único, el ID manda.</p></section>
    ${gate ? `<section class="showcase-gate tex-leather frame-bronze">${gate}</section>` : `
    <form class="showcase-search tex-leather frame-bronze" id="showcase-search-form">
      <label>Nombre o ID de cazador
        <input class="search" id="showcase-search-q" type="search" maxlength="60"
          autocomplete="off" placeholder="P. ej. AB3DEF7H o el nombre de tu amigo"
          value="${esc(publicId || "")}"></label>
      <button class="pf-btn pf-btn-primary" type="submit">Buscar</button>
      <span class="showcase-msg" id="showcase-search-msg" role="status"></span>
    </form>
    <div id="showcase-search-results"></div>
    <div id="showcase-detail"></div>`}
  </div>`;
  if (gate) return;

  const msg = document.getElementById("showcase-search-msg");
  const results = document.getElementById("showcase-search-results");
  const detail = document.getElementById("showcase-detail");
  const loadDetail = async (id) => {
    detail.innerHTML = loader();
    try {
      const card = await showcaseFetch(
        `/api/showcase/public/${encodeURIComponent(id)}`);
      setGameTheme(card.game);
      detail.innerHTML = showcaseCardHtml(card);
      detail.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      detail.innerHTML = `<div class="empty-state tex-parchment"><h3>Sin vitrina</h3><p>${esc(err.message)}</p></div>`;
    }
  };
  document.getElementById("showcase-search-form")
    .addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = document.getElementById("showcase-search-q").value.trim();
      if (q.length < 3) {
        msg.textContent = "Escribe al menos 3 letras o el ID completo de 8 caracteres.";
        results.innerHTML = "";
        return;
      }
      msg.textContent = "";
      results.innerHTML = loader();
      try {
        const data = await showcaseFetch(
          `/api/showcase/search?q=${encodeURIComponent(q)}`);
        results.innerHTML = data.results.length
          ? `<div class="showcase-results-list">${data.results.map((r) => `
            <a class="showcase-result-card tex-leather frame-bronze"
               href="#/vitrina/${esc(r.public_id)}">
              ${r.weapon ? iconFrame({ image: r.weapon.image,
                rarity: r.weapon.rarity, type: r.weapon.weapon_type, size: "lg" }) : ""}
              <span><b>${esc(r.display_name)}</b>
                <small>${esc(r.game_name)} · ID ${esc(r.public_id)}</small>
                <small>${r.weapon ? nm(r.weapon) : "Sin arma"}${r.ranks?.mr ? ` · RM ${esc(r.ranks.mr)}` : ""}${r.ranks?.hr ? ` · RC ${esc(r.ranks.hr)}` : ""}</small>
              </span></a>`).join("")}</div>`
          : "<div class=\"empty-state tex-parchment\"><h3>Nadie con ese nombre o ID</h3><p>Comprueba el ID o pide a tu amigo que publique su vitrina desde «Mi perfil».</p></div>";
      } catch (err) {
        results.innerHTML = "";
        msg.textContent = err.message;
      }
    });
  if (publicId) loadDetail(publicId);
}


// ------------------------------------------------------------------ perfil de cazador
async function viewProfile() {
  setNav("perfil");
  setGameTheme(null);
  const prof = activeProfile(profilesStore);
  const card = prof.card;
  const hunted = huntedSummary(prof);
  const totalHunted = Object.values(hunted).reduce((a, b) => a + b, 0);
  let auth = { enabled: false, user: null };
  try { auth = await (await fetch("/api/auth/status")).json(); } catch { /* sin servidor de cuentas */ }

  const ranks = card.ranks || {};
  const games = [
    { id: "world", name: "World / Iceborne", accent: "var(--sharpness-green)", mr: true },
    { id: "rise", name: "Rise / Sunbreak", accent: "var(--sharpness-red)", mr: true },
    { id: "wilds", name: "Wilds", accent: "var(--sharpness-orange)", mr: false },
  ];
  const rankField = (g, kind, label) => `
        <label class="pf-rank-field"><span>${label}</span>
          <input name="${g.id}-${kind}" type="number" min="1" max="999" inputmode="numeric"
            placeholder="—" value="${ranks[g.id]?.[kind] ?? ""}"></label>`;
  const gamePanel = (g) => `
        <section class="pf-game" style="--game-accent:${g.accent}">
          <h3>${g.name}</h3>
          <div class="pf-game-ranks">
            ${g.mr ? `<div><span>RM</span><b>${ranks[g.id]?.mr ?? "—"}</b></div>` : ""}
            <div><span>RC</span><b>${ranks[g.id]?.hr ?? "—"}</b></div>
            <div class="pf-game-hunted"><span>Cazados</span><b>${hunted[g.id] ?? 0}</b></div>
          </div>
        </section>`;

  $app.innerHTML = `<div class="page fade-in">
    ${crumbs([["Misiones", "#/"], ["Mi perfil"]])}
    <section class="guild-hero"><div class="eyebrow">Mi perfil</div><h1>Tarjeta de cazador</h1>
      <p>Tu progreso, tus adornos y tus talismanes se guardan en el perfil activo
      de este navegador. Exporta una copia en JSON para llevarla a otro dispositivo
      ${auth.enabled ? "o inicia sesión con Google para guardarla en tu cuenta" : ""}.</p></section>

    <section class="pf-toolbar tex-leather frame-bronze" aria-label="Gestión de perfiles">
      <label class="pf-select-label">Perfil activo
        <select id="pf-select" class="search">
          ${profilesStore.profiles.map((x) => `<option value="${esc(x.id)}" ${x.id === prof.id ? "selected" : ""}>${esc(x.label)}</option>`).join("")}
        </select></label>
      <div class="pf-actions">
        <button class="pf-btn" id="pf-new">Nuevo perfil</button>
        <button class="pf-btn pf-btn-danger" id="pf-delete" ${profilesStore.profiles.length < 2 ? "disabled" : ""}>Borrar perfil</button>
        <span class="pf-actions-sep" aria-hidden="true"></span>
        <button class="pf-btn" id="pf-export">Exportar copia (JSON)</button>
        <label class="pf-btn pf-import">Importar copia<input type="file" id="pf-import" accept="application/json,.json" hidden></label>
      </div>
      <span class="pf-msg" id="pf-msg" role="status"></span>
    </section>

    <div class="profile-layout">
      <article class="hunter-card tex-leather frame-bronze" aria-label="Tarjeta de cazador">
        ${totalHunted ? '<span class="hunt-stamp-mark profile-stamp" aria-hidden="true">CAZADO</span>' : ""}
        <header class="pf-card-head">
          <div class="eyebrow">Tarjeta de cazador</div>
          <h2>${esc(card.name || prof.label)}</h2>
          <p class="pf-card-weapon">${esc(card.weapon || "Arma principal sin indicar")}</p>
        </header>
        <div class="pf-card-total"><span>Monstruos cazados</span><b>${totalHunted}</b></div>
        <div class="pf-games">
          ${games.map(gamePanel).join("")}
          ${hunted.outlanders ? `<section class="pf-game" style="--game-accent:var(--sharpness-blue)"><h3>Outlanders</h3><div class="pf-game-ranks"><div class="pf-game-hunted"><span>Cazados</span><b>${hunted.outlanders}</b></div></div></section>` : ""}
        </div>
        ${totalHunted ? "" : '<p class="pf-card-empty">Aún no has marcado monstruos en «Mi progreso».</p>'}
      </article>

      <form class="profile-edit tex-leather frame-bronze" id="pf-form">
        <h2>Editar tarjeta</h2>
        <label>Nombre de cazador<input name="name" maxlength="40" value="${esc(card.name)}" placeholder="Tu nombre en el juego"></label>
        <label>Arma principal<select name="weapon">
          <option value="">Sin indicar</option>
          ${WEAPONS_ES.map((w) => `<option ${w === card.weapon ? "selected" : ""}>${esc(w)}</option>`).join("")}
        </select></label>
        ${games.map((g) => `
        <fieldset class="pf-fieldset" style="--game-accent:${g.accent}">
          <legend>${g.name}</legend>
          <div class="pf-rank-grid">
            ${g.mr ? rankField(g, "mr", "Rango Maestro (RM)") : ""}
            ${rankField(g, "hr", "Rango de Cazador (RC)")}
          </div>
        </fieldset>`).join("")}
        <button class="pf-btn pf-btn-primary pf-save" type="submit">Guardar tarjeta</button>
      </form>
    </div>

    ${showcaseSectionHtml(auth)}

    <section class="pf-account tex-leather frame-bronze" aria-label="Cuenta">
      <div class="pf-account-text"><div class="eyebrow">Cuenta</div>
      ${auth.enabled
        ? auth.user
          ? `<p>Sesión iniciada como <b>${esc(auth.user.name || "cazador")}</b>. Guarda este perfil en tu cuenta para recuperarlo en cualquier dispositivo; al recuperar se sustituye el estado del perfil activo de este navegador.</p>`
          : "<p>Inicia sesión con Google para guardar tu perfil en tu cuenta y recuperarlo en cualquier dispositivo. Tus perfiles locales no se borran.</p>"
        : "<p>El inicio de sesión con Google no está activado en este servidor; tus perfiles locales funcionan igual. Exporta copias en JSON como respaldo.</p>"}
      </div>
      <div class="pf-account-actions">
        ${auth.enabled && !auth.user ? '<a class="pf-btn pf-btn-primary" href="/auth/google/login">Iniciar sesión con Google</a>' : ""}
        ${auth.enabled && auth.user ? '<button class="pf-btn pf-btn-primary" id="pf-push">Guardar en mi cuenta</button><button class="pf-btn" id="pf-pull">Recuperar de mi cuenta</button><button class="pf-btn pf-btn-ghost" id="pf-logout">Cerrar sesión</button>' : ""}
      </div>
    </section>
  </div>`;

  const msg = document.getElementById("pf-msg");
  document.getElementById("pf-select").addEventListener("change", (e) => {
    profilesStore.activeId = e.target.value;
    persistProfiles(); cache.clear(); route(true);
  });
  document.getElementById("pf-new").addEventListener("click", () => {
    const label = prompt("Nombre del nuevo perfil (p. ej. el de tu amigo del glaive insecto):", "");
    if (!label?.trim()) return;
    const created = newProfile(label.trim().slice(0, 40));
    profilesStore.profiles.push(created);
    profilesStore.activeId = created.id;
    persistProfiles(); cache.clear(); route(true);
  });
  document.getElementById("pf-delete").addEventListener("click", () => {
    if (!confirm(`¿Borrar el perfil «${prof.label}» y todo su estado guardado en este navegador?`)) return;
    profilesStore.profiles = profilesStore.profiles.filter((x) => x.id !== prof.id);
    profilesStore.activeId = profilesStore.profiles[0].id;
    persistProfiles(); cache.clear(); route(true);
  });
  document.getElementById("pf-export").addEventListener("click", () => {
    const blob = new Blob([exportProfile(prof)], { type: "application/json" });
    const a = Object.assign(document.createElement("a"), {
      href: URL.createObjectURL(blob),
      download: `perfil-${(prof.card.name || prof.label || "cazador").replace(/[^\wáéíóúñ-]+/gi, "-")}.json`,
    });
    a.click(); URL.revokeObjectURL(a.href);
    msg.textContent = "Copia exportada.";
  });
  document.getElementById("pf-import").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const imported = importProfile(await file.text());
      profilesStore.profiles.push(imported);
      profilesStore.activeId = imported.id;
      persistProfiles(); cache.clear(); route(true);
    } catch (err) { msg.textContent = `No se pudo importar: ${err.message}`; }
  });
  document.getElementById("pf-form").addEventListener("submit", (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    prof.card = sanitizeCard({ name: fd.get("name"), weapon: fd.get("weapon"), ranks: {
      world: { mr: fd.get("world-mr"), hr: fd.get("world-hr") },
      rise: { mr: fd.get("rise-mr"), hr: fd.get("rise-hr") },
      wilds: { hr: fd.get("wilds-hr") },
    } });
    if (prof.card.name) prof.label = prof.card.name;
    persistProfiles(); route(true);
  });
  const sync = async (path, options, okText) => {
    try {
      const r = await fetch(path, options);
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `Error ${r.status}`);
      msg.textContent = okText;
      return await r.json().catch(() => ({}));
    } catch (err) { msg.textContent = err.message; return null; }
  };
  document.getElementById("pf-push")?.addEventListener("click", () =>
    sync("/api/profile/state", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ profile: prof }) }, "Perfil guardado en tu cuenta."));
  document.getElementById("pf-pull")?.addEventListener("click", async () => {
    const data = await sync("/api/profile/state", {}, "Perfil recuperado de tu cuenta.");
    if (!data?.profile) return;
    const idx = profilesStore.profiles.findIndex((x) => x.id === prof.id);
    profilesStore.profiles[idx] = { ...data.profile, id: prof.id, card: sanitizeCard(data.profile.card) };
    persistProfiles(); cache.clear(); route(true);
  });
  document.getElementById("pf-logout")?.addEventListener("click", async () => {
    await sync("/auth/logout", { method: "POST" }, "Sesión cerrada.");
    route(true);
  });
  await initShowcase(prof, auth);
}

function notFound() {
  $app.innerHTML = `<div class="page"><div class="empty-state tex-parchment"><h3>Rastro perdido</h3><p>Esta página no existe.</p><p><a class="chip key" href="#/">Volver al tablón</a></p></div></div>`;
}

// ------------------------------------------------------------------ router
async function route(keepScroll = false) {
  const y = window.scrollY;
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  if (!keepScroll) window.scrollTo({ top: 0, behavior: "instant" });
  else setTimeout(() => window.scrollTo({ top: y, behavior: "instant" }), 50);
  try {
    switch (parts[0]) {
      case undefined: return await viewHome();
      case "game": return await viewGame(parts[1], parts[2]);
      case "build": return await viewBuilds(parts[1], parts[2]);
      case "arsenal": return await viewArsenal(parts[1], parts[2]);
      case "armeria": return await viewArmeria(parts[1]);
      case "adornos": return await viewAdornos(parts[1]);
      case "caceria": return parts[2] ? await viewMonster(parts[1], +parts[2], parts[3], parts[4]) : await viewHunt(parts[1]);
      case "progreso": return await viewProgress(parts[1]);
      case "inventario": return await viewInventory(parts[1]);
      case "talismanes": return await viewTalismans(parts[1]);
      case "perfil": return await viewProfile();
      case "vitrina": return await viewShowcase(parts[1]);
      default: return notFound();
    }
  } catch (err) {
    $app.innerHTML = `<div class="page"><div class="empty-state tex-parchment"><h3>No se pudo cargar</h3><p>${esc(err.message)}</p></div></div>`;
  }
}
window.addEventListener("hashchange", () => route());
route();

// ------------------------------------------------------------------ brasas de la forja
(function embers() {
  const c = document.getElementById("embers");
  if (!c || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const ctx = c.getContext("2d");
  let w, h;
  const ps = [];
  const resize = () => { w = c.width = innerWidth; h = c.height = innerHeight; };
  resize(); addEventListener("resize", resize);
  for (let i = 0; i < 34; i++) ps.push({ x: Math.random() * innerWidth, y: Math.random() * innerHeight, r: Math.random() * 1.6 + 0.4, v: Math.random() * 0.45 + 0.15, d: Math.random() * Math.PI * 2 });
  (function tick() {
    ctx.clearRect(0, 0, w, h);
    for (const p of ps) {
      p.y -= p.v; p.d += 0.01; p.x += Math.sin(p.d) * 0.3;
      if (p.y < -10) { p.y = h + 10; p.x = Math.random() * w; }
      ctx.beginPath(); ctx.fillStyle = `rgba(244,162,97,${0.3 + 0.3 * Math.sin(p.d * 3)})`;
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fill();
    }
    requestAnimationFrame(tick);
  })();
})();
