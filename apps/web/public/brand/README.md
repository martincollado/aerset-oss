# Marca Aerset

La identidad de 2026-09-29 (#317), que sustituye a LOWLEVEL (2026-08-03, sistema
Meridian). **Estos ficheros los escribe `scripts/brand_assets.py`**; no se editan
a mano:

    uv run --with "fonttools[woff]" python scripts/brand_assets.py

| Archivo | Para qué |
|---|---|
| `../favicon.svg` | **En uso.** La pestaña del navegador (`Base.astro`, `Marketing.astro`). El panel lleva la misma en `apps/backoffice-web/public/favicon.svg` |
| `logo-mark-square.svg` | Avatares con esquina redondeada: GitHub, Slack, iconos de app |
| `logo-mark-circle.svg` | Avatares circulares: redes sociales |
| `logo-horizontal-dark.svg` | Sobre fondo oscuro. Prensa, README, presentaciones |
| `logo-horizontal-light.svg` | Sobre fondo claro |

## El mark: un visor con cruz

Las cuatro esquinas de un encuadre de cámara y una cruz de mira en el centro: el
plano, desde el aire. Se eligió entre cinco variantes (canvas «Marca Aerset»); la
«A con horizonte» se descartó por parecerse al icono de la App Store. La geometría
vive en `src/components/icons/aerset-mark.tsx` y el script la lee de ahí.

## El wordmark son PATHS, no `<text>`

Un SVG cargado en un `<img>`, o servido como favicon, **no hereda las fuentes de
la página**. Los contornos salen de la JetBrains Mono variable del propio producto
(`packages/brand-fonts/`), a peso 500 y con 0,22 em de espaciado: la misma voz que
las etiquetas del estudio.

## Reglas

- Solo neutros: `#0d0d0d` y `#fafafa`. **Nunca** el lima.
- El logo horizontal lleva el mark delante del wordmark; el mark solo vale para
  avatares y favicons, donde ocho letras a 16 px serían una mancha.
- No estirar, no rotar, no meter degradados. El único relleno especial de la
  marca es `.text-chrome`, y es para titulares en pantalla, no para el logo.
