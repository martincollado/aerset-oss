# ADR-062: Comprobación de tipos en el CI con pyright y ty, como un trinquete

**Fecha**: 2026-10-19 · **Estado**: en el árbol · **Decisión del dueño** (2026-10-19):
«usamos e implementamos pyright y ty» · **Rama**: `chore/type-checking` ·
**Versiones fijadas**: pyright 1.1.414 · ty 0.0.89

## Contexto

El repositorio ha tenido fallos reales que un comprobador de tipos habría señalado el
día que se escribieron: barridos de renombrado que movieron un lado de un cable y no el
otro, argumentos con el nombre viejo, atributos que ya no existen. `CLAUDE.md` ya
recomendaba «pyright sobre el árbol tocado» tras un barrido —pero a mano, sin
herramienta en el lockfile y sin que nada lo ejecutara—, o sea una frase y no un
guardia.

Se midió antes de decidir nada. Sin configuración propia, sobre los 1.081 ficheros del
espacio de trabajo: **pyright 1.258 errores, ty 1.719**. Con la configuración final
(plataforma fijada, ayudantes de test resueltos, migraciones fuera, `# type: ignore` ya
no honrado) el punto de partida sobre `main` es **pyright 1.497 · ty 1.668**, y el de
llegada de este PR **pyright 1.154 · ty 1.160** (tabla en el PR). Ningún paquete está
cerca de cero y dos tercios del ruido viven en `tests/`: dobles de prueba que no cumplen
el tipo de lo que sustituyen (los `_Principal` de las pruebas de ruta suman por sí solos
109).

## Decisión

1. **Los dos, no uno.** pyright es el maduro y el preciso (1.1.x, miles de reglas
   estables, buen manejo de SQLAlchemy y Pydantic); ty es de Astral, como `ruff` y `uv`
   —ya mandan en el formato y el lockfile—, tarda **1,5 s** en todo el árbol contra
   ~35 s y es hacia donde va el ecosistema. Son dos opiniones distintas sobre el mismo
   código y, medido, no discrepan poco (pyright encuentra `reportOptionalMemberAccess`
   donde ty ve `unresolved-attribute`, y cada uno ve cosas que el otro no).
2. **Versiones EXACTAS**: `pyright[nodejs]==1.1.414` y `ty==0.0.89` en el grupo `dev`
   (`uv.lock` los fija). ty es anterior a la 1.0, así que un cambio de versión menor
   mueve diagnósticos sin que nadie toque el código: subirlo es un PR que regenera las
   dos líneas base y dice por qué cambiaron los números. El extra `nodejs` trae el Node
   (y su `npm`) dentro de una rueda: el CI **no depende del `npm` del sistema**, que en
   la VM está roto desde el 2026-09-12 (ver `ci.yaml`, job `web`). pyright baja su
   paquete de npm la primera vez (queda en la caché del usuario del runner).
3. **Configuración solo en `pyproject.toml`** (`[tool.pyright]`, `[tool.ty.*]`), sin
   `pyrightconfig.json` ni `ty.toml`. Python 3.14. **Plataforma fijada a Linux** en las
   dos: el runner `aerset-ci` es la VM Ubuntu o el Mac, y un diagnóstico que depende de
   `sys.platform` haría que la línea base escrita en un portátil difiriera de la del CI.
   pyright en modo **`standard`** (no `strict`: strict sobre este árbol serían decenas de
   miles de hallazgos y ninguno sería accionable hoy). ty con sus reglas por defecto más
   `unused-ignore-comment = "error"`.
4. **Qué se comprueba**: `apps/`, `packages/`, `scripts/` y el `conftest.py` raíz, tests
   incluidos (un test con un atributo mal escrito es un test que no prueba lo que dice).
   **Qué no, y por qué**:
   - `apps/web`, `apps/backoffice-web`, `apps/mobile` y `apps/extension`: no son Python.
   - `apps/api/alembic/versions/`: las migraciones son historia ya aplicada y su
     contenido no se edita nunca (varias lo dicen en su cabecera). 30 de sus hallazgos son
     `sa.exc` sin importar `sqlalchemy.exc`, que funciona en ejecución porque SQLAlchemy lo
     importa por dentro; arreglarlo es tocar migraciones por contentar a una herramienta.
     `alembic/env.py` sí se comprueba.
   - Tres guiones con dependencias que **no** están en el entorno a propósito
     (`brand_assets.py`, `brand_rasters.py`: `uv run --with "fonttools[woff]"`;
     `graphify_rebuild.py`: `uv tool run --from graphifyy`). Cada uno lo dice en su
     docstring: meter la dependencia en el lock para que un comprobador resuelva un import
     es lo que ese docstring prohíbe.
5. **Línea base con trinquete, sin supresiones globales** (`scripts/type_ratchet.py`).
   Ni pyright ni ty traen línea base propia —`--writebaseline` es de **basedpyright** y
   de Pylance; probado en 1.1.414: «Unexpected option»—, y los dos salen con código 1
   ante cualquier diagnóstico, así que conectarlos tal cual al CI o lo ponía en rojo por
   ~2.400 hallazgos preexistentes o obligaba a apagar reglas enteras. El guion ejecuta la
   herramienta (JSON de pyright, formato `gitlab` de ty), cuenta los diagnósticos por
   **(fichero, regla)** —sin números de línea, para que mover código no mueva la línea
   base— y los compara con `.typecheck/pyright.json` y `.typecheck/ty.json`:
   - un par que **no está** en la línea base, o un recuento que **sube**: rojo;
   - un recuento que **baja**: también rojo, con «ejecuta `--update`», porque si un arreglo
     no encoge el fichero alguien puede volver a subir los errores hasta el número viejo
     sin que se note;
   - la herramienta que se cae, el tiempo máximo agotado o una salida que no parsea:
     rojo duro. Decide el guion, no el código de salida; un comprobador mal configurado que
     imprime nada no puede parecer «0 errores, la línea base ha encogido» (el guion
     además se niega si pyright analiza menos de 500 ficheros).
   Los avisos (`warning`) de ty cuentan igual que los errores: `deprecated` y
   `redundant-condition` son señal.
6. **Decisión sobre ty, por medición**: la alternativa era «ty obligatorio solo en los
   paquetes que ya están a cero». Medido el 2026-10-19: ninguno lo está (`apps/mcp` 3,
   `apps/agent-admin` 9, el resto cientos), así que esa vía no cubría nada. Con el mismo
   trinquete que pyright, ty queda como puerta del 100 % del árbol, cuesta 1,5 s y se
   puede ir estrechando por paquete cuando uno llegue a cero.
7. **Los guardias de la línea base** (`packages/shared-domain/tests/test_type_check_baseline.py`):
   - cada línea base tiene un **techo escrito** en el test, que solo puede bajar, y el
     test exige igualdad (una línea base por debajo de su techo es una mejora sin fijar);
   - si `origin/main` es alcanzable, la línea base no puede ser mayor que la de main (el
     job `python` hace `fetch-depth: 0` precisamente para esto; sin `origin/main` en el CI
     el test **falla**, no se salta);
   - **ningún comentario puede silenciar un comprobador sin nombrar la regla**:
     `# type: ignore` en cualquier forma (ninguna de las dos herramientas lo honra aquí:
     `enableTypeIgnoreComments = false`, `respect-type-ignore-comments = false`) y
     `# pyright: ignore` / `# ty: ignore` sin `[regla]` son rojo. Se leen COMENTARIOS
     reales (`tokenize`), así que un docstring que explica la trampa no se acusa a sí
     mismo, y el detector lleva su sonda.
8. **Qué se hizo con lo que ya había**: 119 comentarios `# type: ignore[…]` de mypy
   (que ninguna de las dos herramientas lee aquí) se convirtieron a
   `# pyright: ignore[regla]` y `# ty: ignore[regla]` **solo donde esa herramienta se
   queja de verdad en esa línea**; 15 no tapaban nada (obsoletos) y se quitaron.
   `reportUnnecessaryTypeIgnoreComment = "error"` y `unused-ignore-comment` los
   mantienen honestos desde ahora: un ignore que deja de hacer falta es rojo.

## Cómo se arregla y cómo se suprime

- **Arreglar es lo primero**, y un arreglo que encoge la línea base se anota con
  `uv run python scripts/type_ratchet.py <pyright|ty> --update` y bajando el techo en
  `test_type_check_baseline.py` en el mismo commit.
- **Un falso positivo** se suprime con el comentario de la herramienta que se queja y el
  nombre de la regla, en la línea del diagnóstico, y con una palabra de por qué si no es
  evidente: `# pyright: ignore[reportAttributeAccessIssue]  # ty: ignore[unresolved-import]`.
  Si una de las dos no se queja ahí, ese ignore sobra y la propia herramienta lo dice.
- **Nunca** se amplía la línea base para pasar el CI. Un error nuevo de este PR se arregla
  o se suprime con regla; el trinquete lo ve de las dos maneras (el ignore con regla no
  cuenta; el error sin ignore sí).
- **No se cambia comportamiento para contentar a un tipo.** Lo que habría cambiado
  comportamiento se queda en la línea base: p. ej. el `item` posiblemente sin ligar de
  `routes/equipment.py` (el bucle `range(CODE_DRAWS)` siempre entra) o el `isinstance` que
  falta en `extract.py` (`pymupdf4llm.to_markdown` con `page_chunks=False` devuelve `str`).

## Lo que se encontró (los hallazgos reales)

- **`aerset_backoffice.invites.InvalidEmail` era un `ValueError` pelado y `normalise` lo
  lanza con `code=`**: `ValueError` no admite argumentos con nombre, así que una
  dirección mal escrita en `POST /v1/invites` o `DELETE /v1/invites/{email}` era un
  `TypeError`, o sea un **500**, y nunca llegaba al `except InvalidEmail` que contesta
  el 422. El hermano de `aerset_domain.waitlist` sí era `Coded`; el barrido que añadió
  `code=` al `raise` no llegó a la clase. Corregido (`Coded, ValueError`) con su test.
- El resto de los hallazgos de «atributo inexistente / argumento sin ese nombre» eran
  falsos positivos de la tipificación (Stripe como `dict[bytes, …]`, `Result.rowcount`,
  dobles de test). Quedan en la línea base, desglosados por regla en el PR.

## Descartado

- **basedpyright**: es la herramienta que trae `--writebaseline`, pero es otra: el
  dueño dijo pyright. Se escribió el trinquete en su lugar; si algún día se prefiere el
  fork (mismo motor, línea base nativa) el cambio es de dependencia y no de diseño.
- **`ty check --add-ignore`**: añadiría ~1.700 `# ty: ignore` en el código, que es la
  supresión masiva que esta decisión prohíbe.
- **Subir a `strict` ya**: ver 3.
- **Desactivar reglas enteras** (`reportArgumentType = false`): serían 785 hallazgos
  tapados hoy y todos los futuros; el trinquete cuenta cada uno.
- **mypy**: no era la decisión.

## Puntos ciegos, escritos

- La clave **no tiene números de línea**: un error arreglado y otro introducido en el
  mismo fichero y la misma regla se cancelan. La revisión y el techo del test cubren el
  caso; llevar la línea haría que cada edición moviera la línea base.
- La línea base depende de **qué paquetes hay instalados** (`uv.lock`): subir una
  dependencia puede mover diagnósticos y es otro PR que regenera.
- pyright baja su paquete de npm en la primera ejecución de cada usuario del runner; si
  el registro no contesta, el job dice «pyright crashed» (la puerta es dura), no
  «0 errores».
