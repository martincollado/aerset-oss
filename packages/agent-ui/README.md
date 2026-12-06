# `@agent-ui` — lo que los DOS asistentes enseñan mientras trabajan

Un solo sitio para el cromo de actividad del asistente del estudio
(`apps/web`) y del copiloto de plataforma (`apps/backoffice-web`): el rotor que
gira, la lista de pasos con su cronómetro y el plegado que queda cuando el
turno termina.

## Por qué es un paquete y no dos copias

Porque el dueño pidió (2026-09-17) que los dos chats se sientan iguales — «dale
otra vuelta más grande para esa interactividad en ambos chats» — y dos
implementaciones de «cómo se ve que el agente está trabajando» se separan en la
primera pasada que toque una sola. El precedente de dos copias con guardia es
`maplibre-comun.ts` / `maplibre-panel.ts`, y allí lo que impedía compartir era
un import propio (`maplibre-gl` y su worker con `?worker&url`) que se
resolvería contra el árbol de la otra aplicación. **Aquí eso no pasa**: lo único
que se importa es `react`, que las dos declaran, en la misma mayor, y cuyo
runtime de JSX configura `@astrojs/react` en las dos.

Se comparte **por RUTA**, como `packages/numbers` y `packages/brand-fonts`: un
alias en cada `tsconfig.json` y un `COPY` en cada `Dockerfile`. No es un paquete
de pnpm y no puede serlo — son dos workspaces distintos, con dos locks y sin
workspace raíz.

## Qué NO entra aquí

- **Las palabras.** El estudio es bilingüe y el panel se sirve en castellano, así
  que cada copia pasa las suyas (`copy`) y el mapa nombre-de-herramienta →
  etiqueta (`label`). Un catálogo aquí sería un tercer sitio donde vive la copia
  de dos aplicaciones que no comparten idioma.
- **El transporte.** Quién lee el `text/event-stream` es de cada lado: los dos
  vocabularios (`agent_events`, `copiloto_events`) comparten el `call` y no el
  resto.
- **Tokens de color propios.** Usa los del sistema shadcn que las dos webs ya
  tienen en su `global.css` (`--muted-foreground`, `--ok`, `--destructive`); un
  color escrito a mano aquí sería el hexadecimal muerto de la #127 otra vez.
