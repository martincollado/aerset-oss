// SPDX-License-Identifier: AGPL-3.0-or-later
// The pages the layout sweep (ADR-058) walks, and at which sizes.
//
// Every page of the two surfaces: the public web and the studio (with the data
// `seed_local.py` writes); the platform panel lives in martincollado/backoffice. A dynamic segment is written
// `{name}` and resolved once per run from the local API (`resolvers` below), so
// the list never carries an id that only existed on one laptop.
//
// `fixed: true` declares a FIXED-SIZE screen: at the tablet size it has to fit
// without scrolling (rule e). Today that is Rodando, the field screen the owner
// uses on an iPad in landscape.
//
// `representative: true` marks the subset `--ci` runs.
//
// `open: '<selector>'` clicks that element once the page has settled and measures
// what it opened, under `variant` in the report. It exists for the islands that
// are CLOSED on load: the studio assistant sat outside every sweep, and on a phone
// its question field was one letter wide (2026-10-31).

/** The four widths of the sweep. The tablet one is a real device (iPad 11", landscape). */
export const VIEWPORTS = [
  { name: '375', width: 375, height: 812, mobile: true },
  { name: '768', width: 768, height: 1024, mobile: true },
  { name: '1194x834', width: 1194, height: 834, mobile: false, tablet: true },
  { name: '1440', width: 1440, height: 900, mobile: false },
];

const web = (path, extra = {}) => ({ surface: 'web', path, ...extra });
const studio = (path, extra = {}) => ({ surface: 'studio', path, ...extra });

export const ROUTES = [
  // --- public web --------------------------------------------------------
  web('/', { representative: true }),
  web('/precios', { representative: true }),
  web('/producto'),
  web('/contacto'),
  web('/lista-de-espera'),
  web('/normativa'),
  web('/normativa/{rule}'),
  web('/spots'),
  web('/blog'),
  web('/login', { representative: true }),
  web('/signup'),
  web('/extension'),
  web('/extension/privacidad'),
  web('/legal/privacidad'),
  web('/legal/condiciones'),
  web('/legal/cookies'),
  web('/legal/aviso'),
  web('/acceso-limitado'),
  web('/p/{portfolio}'),
  web('/en'),
  web('/en/precios'),
  web('/en/producto'),

  // --- studio ------------------------------------------------------------
  studio('/studio', { representative: true }),
  studio('/studio', { open: '[data-agent-launcher]', variant: 'asistente', representative: true }),
  studio('/studio/proyectos'),
  studio('/studio/proyectos/{project}'),
  studio('/studio/proyectos/{project}/storyboard'),
  studio('/studio/rodajes', { representative: true }),
  studio('/studio/rodajes/{shoot}', { representative: true }),
  studio('/studio/rodajes/{shoot}/operaciones'),
  studio('/studio/rodajes/{shoot}/checklists'),
  studio('/studio/rodajes/{shoot}/meteo'),
  studio('/studio/rodajes/{shoot}/edificios'),
  studio('/studio/rodajes/{shoot}/equipo'),
  studio('/studio/rodajes/{shoot}/sitio'),
  studio('/studio/rodajes/{shoot}/correo'),
  studio('/studio/rodajes/{shoot}/3d'),
  studio('/studio/rodajes/{shoot}/rodando?fixture=before', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying', { fixed: true, representative: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=traffic', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=offline', { fixed: true }),
  // «Preguntar» streamed: the card while the answer is being made, and with the
  // text printed while the voice is still coming.
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&voz=trabajando', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&voz=preparando', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=off'),
  // The pre-flight video of the site (#370): the bar under the map, the reading
  // over it on a tablet, the card under the checklist on a phone.
  studio('/studio/rodajes/{shoot}/rodando?fixture=before&video=vacio', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=before&video=grabando', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=before&video=subiendo', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=before&video=analizando', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=before&video=lectura', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=before&video=fallo', { fixed: true }),
  // The tower (#372): the tablet's tab, a call commanding the card, the phone's sheet,
  // push-to-talk held, the polling fallback and an empty tower.
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=abierta', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=aviso', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=hoja', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=grabando', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=sondeo', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=vacia', { fixed: true }),
  // A «Preguntar» answer shared with the crew (migration 0160): the button on the
  // asker's card, the two shared answers in the tower's log, and the card once shared.
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&voz=respondiendo', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&torre=compartida', { fixed: true }),
  studio('/studio/rodajes/{shoot}/rodando?fixture=flying&voz=respondiendo&torre=compartida', {
    fixed: true,
  }),
  studio('/studio/localizaciones'),
  studio('/studio/localizaciones/{location}'),
  studio('/studio/clientes'),
  studio('/studio/clientes/{client}'),
  studio('/studio/tripulacion'),
  studio('/studio/tripulacion/{crew}'),
  studio('/studio/equipo', { representative: true }),
  studio('/studio/equipo/etiquetas'),
  studio('/studio/equipo/proponer'),
  studio('/studio/equipo/reparaciones'),
  studio('/studio/catalogo'),
  studio('/studio/catalogo/{model}'),
  studio('/studio/catalogo/{model}/anadir'),
  studio('/studio/vuelos'),
  // /studio/vuelos/libro is NOT a page: it is the HTML fragment the logbook
  // swaps in place (libro.astro), with no layout around it.
  studio('/studio/vuelos/importar'),
  studio('/studio/vuelos/{flight}/analisis'),
  studio('/studio/vuelos/{flight}/reproducir'),
  studio('/studio/documentos', { representative: true }),
  studio('/studio/biblioteca'),
  studio('/studio/normativa'),
  studio('/studio/mir'),
  studio('/studio/incidencias'),
  studio('/studio/incidencias/nuevo'),
  studio('/studio/piezas'),
  studio('/studio/storyboards'),
  studio('/studio/spots'),
  studio('/studio/spots/mapa'),
  studio('/studio/spots/nuevo'),
  studio('/studio/spots/{slug}'),
  studio('/studio/spots/{slug}/editar'),
  studio('/studio/volar'),
  studio('/studio/bolsa'),
  studio('/studio/bolsa/anuncios'),
  studio('/studio/bolsa/candidaturas'),
  studio('/studio/formacion'),
  studio('/studio/extension'),
  studio('/studio/notificaciones'),
  studio('/studio/soporte'),
  studio('/studio/ajustes', { representative: true }),
  studio('/studio/cuenta'),
  studio('/studio/perfil'),
];

/**
 * How each `{name}` is found, asked to the local API as the dev tenant.
 * A resolver that finds nothing drops its routes with a line in the report —
 * never a silent skip, never an invented id.
 */
export const resolvers = {
  shoot: async (api) => (await api('/v1/shoots'))[0]?.id,
  project: async (api) => (await api('/v1/projects'))[0]?.id,
  location: async (api) => (await api('/v1/locations'))[0]?.id,
  client: async (api) => (await api('/v1/clients'))[0]?.id,
  crew: async (api) => (await api('/v1/crew'))[0]?.id,
  model: async (api) => (await api('/v1/equipment'))[0]?.catalog_model_id,
  flight: async (api) => (await api('/v1/flights'))[0]?.id,
  rule: async (api) => (await api('/v1/permit-rules'))?.find?.((r) => r.code)?.code,
  slug: async (api) => {
    const map = await api('/v1/public/spots/map?north=44&south=35&east=5&west=-10');
    const at = map?.columns?.indexOf('slug');
    return at >= 0 ? map.rows?.[0]?.[at] : undefined;
  },
  user: async () => 'dev-user',
  // The dev tenant's portfolio slug, written by `seed.py`.
  portfolio: async () => 'aerset',
};
