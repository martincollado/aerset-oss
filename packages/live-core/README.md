# `live-core` — las reglas de «Rodando» que comparten la web y el teléfono

Issue #341. La pantalla en vivo del rodaje existe dos veces —la isla de la web
(`apps/web/src/components/live/RodandoScreen.tsx`) y la del teléfono
(`apps/mobile/app/(app)/studio/rodajes/[id]/rodando.tsx` sobre
`apps/mobile/src/live/useRodando.ts`)— y las DECISIONES viven aquí una sola vez:

- `alerts.ts` — el orden de la cola, la repetición por `alert_policy`, cuándo un
  aviso es nuevo y el tono de cada uno (nunca verde).
- `speech.ts` — cuándo habla la voz: solo en vuelo, parte cada 15 min, calla al
  aterrizar.
- `announcer.ts` (+ `announcer.words.generated.ts`, que GENERA
  `scripts/gen_live_announcer_words.py`) — el locutor, gemelo de
  `aerset_domain/live_announcer.py` atado por su fixture dorada.
- `speaker.ts` — cola → locutor → voz, con las voces enchufables; el altavoz toca
  el earcon del intent antes de que hable cualquier voz.
- `earcons.ts` — cuándo suena el earcon de cada intent y el silencio que lo sigue
  (el sonido es de cada cliente; los ficheros los escribe `scripts/gen_earcons.py`).
- `ask-progress.ts` — «Preguntar» contado en streaming: el lector de
  `/v1/live/voice/ask/stream`, el plegado de los pasos (sobre `agent-ui::applyCall`) y
  qué clave de catálogo nombra cada herramienta del asistente.
- `voice-ui.ts`, `format.ts`, `package.ts` — el estado del indicador, las cifras
  y el paquete sin conexión (la FORMA; dónde se guarda es de cada cliente).

## Por qué un paquete por RUTA y no de pnpm

Igual que `packages/numbers` y `packages/map-clusters`: la web y el teléfono son
dos workspaces de pnpm distintos, así que se importa por ruta relativa con la
extensión `.ts`. Nada de aquí importa React, el DOM ni un SDK; los tipos del cable
son de cada cliente, por eso las funciones son genéricas sobre ellos.

Un fichero nuevo aquí entra en: el `COPY` de `apps/web/Dockerfile`, las rutas de
`release-web.yaml`, los `cambios` de web y mobile en `ci.yaml`, el `include` de
`apps/web/tsconfig.json` y el montaje de `docker-compose.override.yml`. El
teléfono lo empaqueta Metro (su `watchFolders` es la raíz del repositorio) y lo
reexporta UNA puerta: `apps/mobile/src/live/core.ts`.

Las pruebas viven en los dos clientes: `apps/web/src/lib/live-*.test.ts`
(`node --test`) y `apps/mobile/src/live/*.test.ts` (jest).
