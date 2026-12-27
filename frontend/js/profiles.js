// Perfiles de cazador locales (v1).
//
// Antes el estado vivía en claves sueltas de localStorage por juego
// (hunted:<juego>, decos:<juego>, talismans:<juego>, rank:<expansión>,
// equipment:<juego>, missing:<juego>, decosActive:<juego>,
// talismansOnly:<juego>): un solo «perfil» implícito por navegador, sin
// copia de seguridad y sin forma de separar, p. ej., tu cazador del de tu
// amigo del glaive insecto.
//
// Ahora todo ese estado vive dentro del perfil activo, guardado en una sola
// clave `mh:profiles:v1`. La primera vez se migran las claves antiguas al
// primer perfil SIN borrarlas (quedan como copia de seguridad en el
// navegador); a partir de ahí manda el perfil. Exportar/importar JSON es la
// copia portable entre dispositivos mientras no haya cuenta en servidor.

export const PROFILES_KEY = "mh:profiles:v1";
export const LEGACY_PREFIXES = [
  "missing:", "hunted:", "decos:", "decosActive:",
  "talismans:", "talismansOnly:", "rank:", "equipment:", "showcase:", "duo:",
];
export const WEAPONS_ES = [
  "Espada larga", "Espada y escudo", "Espadas dobles", "Espadón", "Martillo",
  "Cornamusa", "Lanza", "Lanza pistola", "Hacha espada", "Hacha cargada",
  "Glaive insecto", "Ballesta ligera", "Ballesta pesada", "Arco",
];

const uid = () =>
  (globalThis.crypto?.randomUUID?.() ||
    `p-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`);

export function emptyRanks() {
  return {
    world: { mr: null, hr: null },
    rise: { mr: null, hr: null },
    wilds: { hr: null },
  };
}

export function emptyCard() {
  return { name: "", weapon: "", mr: null, hr: null, ranks: emptyRanks() };
}

export function newProfile(name = "Mi cazador", state = {}) {
  return {
    id: uid(),
    created_at: new Date().toISOString(),
    card: { ...emptyCard(), name: name === "Mi cazador" ? "" : name },
    label: name,
    state: { ...state },
  };
}

const isPlainObject = (v) => v !== null && typeof v === "object" && !Array.isArray(v);

export function sanitizeCard(card) {
  const c = isPlainObject(card) ? card : {};
  const rank = (v) => {
    const n = parseInt(v, 10);
    return Number.isFinite(n) && n > 0 && n <= 999 ? n : null;
  };
  // Rangos por juego. Migración: las tarjetas antiguas solo traían mr/hr
  // (eran los de World/Iceborne); pasan a ranks.world. mr/hr se siguen
  // devolviendo como espejo de world para compatibilidad con exportaciones
  // y guardados de servidor anteriores.
  const r = isPlainObject(c.ranks) ? c.ranks : null;
  const game = (g, withMr) => {
    const src = r && isPlainObject(r[g]) ? r[g] : {};
    const out = {};
    if (withMr) out.mr = rank(src.mr ?? (g === "world" && !r ? c.mr : null));
    out.hr = rank(src.hr ?? (g === "world" && !r ? c.hr : null));
    return out;
  };
  const ranks = { world: game("world", true), rise: game("rise", true), wilds: game("wilds", false) };
  return {
    name: String(c.name || "").slice(0, 40),
    weapon: WEAPONS_ES.includes(c.weapon) ? c.weapon : "",
    mr: ranks.world.mr,
    hr: ranks.world.hr,
    ranks,
  };
}

export function sanitizeProfile(p) {
  if (!isPlainObject(p)) return null;
  const state = {};
  if (isPlainObject(p.state)) {
    for (const [k, v] of Object.entries(p.state)) {
      // Solo claves de estado conocidas: un JSON importado no puede meter
      // claves arbitrarias en el navegador de quien lo importa.
      if (LEGACY_PREFIXES.some((pre) => k.startsWith(pre))) state[k] = v;
    }
  }
  return {
    id: typeof p.id === "string" && p.id ? p.id.slice(0, 80) : uid(),
    created_at: typeof p.created_at === "string" ? p.created_at : new Date().toISOString(),
    label: String(p.label || p.card?.name || "Mi cazador").slice(0, 40),
    card: sanitizeCard(p.card),
    state,
  };
}

export function sanitizeStore(raw) {
  if (!isPlainObject(raw) || !Array.isArray(raw.profiles)) return null;
  const profiles = raw.profiles.map(sanitizeProfile).filter(Boolean);
  if (!profiles.length) return null;
  const activeId = profiles.some((p) => p.id === raw.activeId) ? raw.activeId : profiles[0].id;
  return { version: 1, activeId, profiles };
}

// Recoge el estado antiguo (claves sueltas) de un objeto tipo localStorage.
export function collectLegacyState(storage) {
  const state = {};
  for (let i = 0; i < storage.length; i++) {
    const k = storage.key(i);
    if (!k || !LEGACY_PREFIXES.some((pre) => k.startsWith(pre))) continue;
    try {
      const v = JSON.parse(storage.getItem(k));
      if (v !== null && v !== undefined) state[k] = v;
    } catch { /* clave corrupta: se ignora, no se pierde el resto */ }
  }
  return state;
}

// Carga el almacén de perfiles; si no existe, migra el estado antiguo al
// primer perfil. Nunca borra las claves antiguas.
export function loadProfiles(storage) {
  try {
    const parsed = sanitizeStore(JSON.parse(storage.getItem(PROFILES_KEY) || "null"));
    if (parsed) return parsed;
  } catch { /* se recrea desde el estado antiguo */ }
  const first = newProfile("Mi cazador", collectLegacyState(storage));
  return { version: 1, activeId: first.id, profiles: [first] };
}

export function activeProfile(store) {
  return store.profiles.find((p) => p.id === store.activeId) || store.profiles[0];
}

export function exportProfile(profile) {
  return JSON.stringify(
    { format: "mh-builder-profile", version: 1, exported_at: new Date().toISOString(), profile },
    null, 2);
}

export function importProfile(text) {
  const data = JSON.parse(text); // lanza si no es JSON: lo captura la vista
  const candidate = isPlainObject(data?.profile) ? data.profile : data;
  const profile = sanitizeProfile(candidate);
  if (!profile) throw new Error("El archivo no contiene un perfil válido.");
  profile.id = uid(); // importar nunca pisa un perfil existente
  return profile;
}

// Resumen para la tarjeta: monstruos cazados por juego desde el estado.
export function huntedSummary(profile) {
  const out = {};
  for (const [k, v] of Object.entries(profile.state || {})) {
    if (k.startsWith("hunted:") && Array.isArray(v)) out[k.slice(7)] = v.length;
  }
  return out;
}
