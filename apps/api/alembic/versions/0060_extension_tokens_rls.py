# SPDX-License-Identifier: AGPL-3.0-or-later
"""`extension_tokens` deja de ser la única tabla de tenant sin red debajo.

## Lo que había

`extension_tokens` lleva `tenant_id`, y hasta aquí no tenía RLS: `relrowsecurity
= false`, cero políticas y `SELECT, INSERT, UPDATE, DELETE` para `aerset_app`
(0014 la crea, 0026 le da el DML). Medido en producción el 2026-08-11 como
`postgres`: 23 filas, **de un solo tenant**, 1 sin revocar. En stg, 0 filas.

**El motivo de que no la tuviera era correcto y no se toca**: la consulta que
valida un token es la que *establece* el contexto de tenant, así que una política
sobre `app_current_tenant()` se evalúa antes de que haya contexto y lee TODO
token como inválido. Encender la RLS a secas rompe la extensión entera.

**Lo que no era correcto es que fuera invisible.** En cualquier otra tabla del
producto un `WHERE tenant_id` olvidado devuelve cero filas; en esta devolvía las
de todos, y el único aislamiento era un `.where()` en `routes/extension.py` que
nada obligaba a escribir. Hoy el daño posible es cero porque solo hay un tenant
con credenciales; el segundo cliente que conecte la extensión convierte eso en
una fuga a la espera de una consulta nueva.

## El arreglo: separar las dos preguntas, que nunca fueron la misma

La tabla se lee por dos motivos y solo uno necesita saltarse el contexto:

| Pregunta | Quién | Contexto | Camino |
|---|---|---|---|
| «¿de quién es ESTE hash?» | validar la credencial | **no lo hay todavía** | `app_use_extension_token()` |
| «¿qué credenciales tiene MI tenant?» | listar, conceder, revocar | ya está puesto | la tabla, bajo política |
| «¿cuáles lleva nadie usando 90 días?» | barrido del worker | entre tenants a propósito | la tabla, como dueño |

Así que:

1. **RLS `ENABLE` con la política de siempre** (`tenant_id = app_current_tenant()`).
   Las tres rutas de gestión pasan por ahí sin tocar una línea: el principal ya
   está resuelto cuando corren, así que el contexto ya está fijado. Un
   `WHERE tenant_id` olvidado a partir de aquí devuelve **cero**, que es la
   única frase que esta migración existe para poder escribir.
2. **`app_use_extension_token(hash, dias_de_desuso)`**, `SECURITY DEFINER`, la
   ÚNICA puerta de validación. Recibe el hash, comprueba en la MISMA sentencia
   que no esté revocado ni pasado de plazo, marca `last_used_at` y devuelve solo
   `(user_id, tenant_id)`. No enumera: para sacarle una fila hay que traer ya el
   sha256 de un token vivo, o sea el token. Es estrictamente menos de lo que el
   rol de la aplicación podía hacer antes, que era `SELECT *` sobre la tabla
   entera.
3. **`REVOKE DELETE`** al rol de la aplicación. Revocar una credencial es un
   `UPDATE revoked_at` (la fila es la traza de lo que se concedió) y el borrado
   de verdad lo hace el barrido del worker como dueño: la aplicación no tenía
   ningún camino que usara ese permiso. Lo que no se usa no se concede.

## `ENABLE` y NO `FORCE`, y esta vez es la decisión y no el olvido

`FORCE` ata también al DUEÑO, y aquí el dueño es exactamente quien tiene que ver
la tabla entera: el barrido de `apps/worker/.../token_sweep.py` (que revoca por
desuso y purga lo revocado, entre tenants por definición) y esta misma función,
que corre como dueño precisamente para poder validar sin contexto. Con `FORCE`
las dos devolverían **cero sin error** —la trampa que este repositorio lleva
documentada cuatro veces— y arreglarlo pediría el aparato completo de la 0052
(interruptor `app_platform_read()`, políticas `TO <dueño>` y dos funciones más)
para proteger a nadie: `FORCE` no cambia absolutamente nada para `aerset_app`,
que no es el dueño ni miembro suyo (comprobado en pro: `pg_auth_members` vacío
para los dos roles). Se paga ceremonia y no se compra aislamiento.

Queda escrito en `NO_FORCE_WITH_REASON` de `test_tenant_isolation.py`, que es
donde se mira, junto a `permit_rules` — misma forma: el dueño mantiene lo que
cruza tenants, el tenant solo ve lo suyo.

La contrapartida honesta: el rol dueño puede leer todos los hashes. Ya podía, y
un hash no es un token. Lo que cambia es que ahora hace falta *ser el dueño*.

## La ventana de desuso viaja como PARÁMETRO, no horneada

`EXTENSION_TOKEN_IDLE_DAYS` vive en `aerset_domain/tokens.py` y lo aplican dos
sitios. Si el número entrara en el cuerpo de esta función, cambiarlo allí dejaría
de cambiar la validación y nadie se enteraría: la migración ya está aplicada. Por
eso la función lo recibe, y `test_extension_token_idle.py` compara lo que acepta
la función con lo que acepta `idle_cutoff_sql()` sobre las mismas filas, para que
las dos expresiones de «caducado» no se separen en silencio.

## Validar y marcar, en una sola sentencia

El `UPDATE ... RETURNING` hace las dos cosas a la vez a propósito: `WHERE` se
evalúa contra el `last_used_at` viejo y `SET` escribe el nuevo, así que no hay
ventana entre comprobar y marcar, y un token que no pasa el filtro no se toca —
igual que antes, cuando eran dos sentencias.

Revision ID: 0060
Revises: 0059
Create Date: 2026-08-11
"""

from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


#: La puerta de validación. `SECURITY DEFINER` y no `SECURITY INVOKER` porque
#: corre ANTES de que exista contexto de tenant: el definidor es el dueño de la
#: tabla —Alembic crea las dos con el mismo rol, así que lo es por construcción—
#: y sin `FORCE` el dueño no pasa por la política.
#:
#: `search_path = ''` y todo cualificado: una `SECURITY DEFINER` con el camino
#: abierto se puede secuestrar plantando una tabla en un esquema propio.
_USE_TOKEN = """
CREATE FUNCTION app_use_extension_token(p_hash text, p_idle_days integer)
RETURNS TABLE (user_id text, tenant_id text)
LANGUAGE sql
SECURITY DEFINER
SET search_path = ''
AS $$
    UPDATE public.extension_tokens et
       SET last_used_at = now()
     WHERE et.token_hash = p_hash
       AND et.revoked_at IS NULL
       AND coalesce(et.last_used_at, et.created_at) > now() - make_interval(days => p_idle_days)
    RETURNING et.user_id, et.tenant_id
$$
"""

_POLICY = """
CREATE POLICY extension_tokens_isolation ON extension_tokens
USING (tenant_id = app_current_tenant())
WITH CHECK (tenant_id = app_current_tenant())
"""


def upgrade() -> None:
    op.execute(_USE_TOKEN)
    # PostgreSQL da EXECUTE a PUBLIC por defecto. Una `SECURITY DEFINER` abierta
    # a PUBLIC sobre la tabla de credenciales es peor que no haber puesto la RLS.
    op.execute("REVOKE ALL ON FUNCTION app_use_extension_token(text, integer) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION app_use_extension_token(text, integer) TO aerset_app")

    op.execute("ALTER TABLE extension_tokens ENABLE ROW LEVEL SECURITY")
    op.execute(_POLICY)

    # La aplicación no borra credenciales: revocar es escribir `revoked_at`, y la
    # purga la hace el worker como dueño. Ver la cabecera.
    op.execute("REVOKE DELETE ON extension_tokens FROM aerset_app")


def downgrade() -> None:
    op.execute("GRANT DELETE ON extension_tokens TO aerset_app")
    op.execute("DROP POLICY IF EXISTS extension_tokens_isolation ON extension_tokens")
    op.execute("ALTER TABLE extension_tokens DISABLE ROW LEVEL SECURITY")
    op.execute("DROP FUNCTION IF EXISTS app_use_extension_token(text, integer)")
