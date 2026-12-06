# Material de la ficha de la Chrome Web Store

`screenshot-1.html` es la fuente; el PNG sale de renderizarla:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=1 \
  --window-size=1280,800 --virtual-time-budget=6000 \
  --screenshot=screenshot-1-1280x800.png screenshot-1.html
```

Se renderiza con Chrome y no con una herramienta de SVG a propósito: así el
material de la tienda usa **las tipografías reales de la marca** (Space Grotesk,
DM Sans y JetBrains Mono desde Google Fonts) en vez de la sustituta que hubiera
en la máquina.

## Lo que esta imagen es, y lo que no

Muestra **el panel de la extensión tal y como lo dibuja `content.js`** — mismos
colores, mismos radios, misma tipografía, misma jerarquía. Es nuestra interfaz.

Lo que NO hace, deliberadamente, es recrear el formulario del Ministerio del
Interior con datos de ejemplo detrás. Una imagen que aparente ser una captura de
un formulario oficial relleno es un documento oficial falso, aunque se use para
vender algo honesto. El pie de la imagen dice dónde aparece el panel; el
formulario en sí no se falsifica.

**Si quieres una captura del flujo real**, tiene que salir de la extensión
funcionando de verdad sobre `drones.ses.mir.es`, con una cuenta de prueba y
**sin datos personales reales de nadie** — ni tuyos, ni de un cliente.

## Requisitos de la tienda

- 1280×800 o 640×400
- JPEG o PNG de 24 bits **sin canal alfa**
- mínimo 1, máximo 5
