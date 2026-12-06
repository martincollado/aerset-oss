## Qué

<!-- Qué cambia, en una o dos frases. Issue: #NNN -->

## Por qué

<!-- El problema o la decisión que lo motiva. Si sale de una decisión del dueño, enlaza su entrada de docs/decisiones/DECISIONES.md. -->

## Cómo se ha comprobado

<!-- Una fila por comprobación ejecutada, con el comando REAL y su resultado. Una fila sin ejecutar se borra: no se rellena con "OK". Quita las filas que no apliquen y añade las que falten. -->

| Comprobación ejecutada | Resultado |
|---|---|
| `gh pr checks <n>` (CI de este PR) | |
| `uv run pytest <ruta>` de lo tocado (API, worker, dominio) | |
| `pnpm test` en `apps/web` (`node --test`) o en `apps/mobile` (`jest --ci`), según lo tocado | |
| `uv run ruff format --check . && uv run ruff check .` | |
| `pnpm layout:audit -- --only <ruta>` (si hay UI) | |
| Capturas en claro y oscuro, escritorio y móvil, juzgadas como un extraño en 5 s (si hay UI) | |
| `scripts/release_verify.sh <host>` tras el release en stg | |
| Imagen que corre cada pod tras el release, stg y pro: `kubectl -n aerset get pods -o custom-columns=POD:.metadata.name,IMAGE:.spec.containers[*].image` | |

## Riesgo

<!-- Marca todo lo que toque. Si marcas ALGUNA casilla, el PR dice abajo que el advisor o /code-review revisó el diff ENTERO. -->

- [ ] Migración
- [ ] RLS / permisos / roles de base de datos
- [ ] Dinero (Stripe, planes, cupos, precios)
- [ ] Contrato de API
- [ ] IA (prompt, modelo, herramientas del asistente)
- [ ] Varios servicios

**Revisión del diff entero** (obligatoria si hay alguna casilla marcada): <!-- advisor o /code-review, qué dijo y qué se cambió por ello -->
