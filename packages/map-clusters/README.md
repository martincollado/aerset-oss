# `@map-clusters` — cómo se agrupan los spots en los mapas

Un solo sitio para las reglas del agrupado de spots (issue #299) de los cuatro
mapas que pintan una lista: el escaparate de la portada, el mapa de la comunidad
y el de «dónde volar» en `apps/web`, y `/datos` en `apps/backoffice-web`.

## Por qué es un paquete y no dos copias

`clusters.ts` **no importa nada** —ni los tipos de MapLibre—, que es la condición
de `packages/numbers` y `packages/agent-ui` para compartirse por RUTA: un alias
en cada `tsconfig.json` y un `COPY` en cada `Dockerfile`. No podía ir en los
gemelos `maplibre-comun.ts`/`maplibre-panel.ts` porque el escaparate de la
portada no importa `maplibre-comun` a propósito (arrastra la hoja de estilos de
MapLibre al `<head>` de `/`).

## Qué NO entra aquí

- **Los colores.** Cada mapa resuelve `--foreground` y `--background` con su
  lienzo de 1×1 y los pasa; este fichero no escribe ninguno.
- **Las palabras.** El `title` de un clúster lo compone cada isla con su copia.

Las reglas y las trampas están en `CLAUDE.md`, capítulo «Spots agrupados en el
mapa». Los tests corren con `node --test` desde las dos webs (`pnpm test`).
