# SPDX-License-Identifier: AGPL-3.0-or-later
"""La comisión es de QUIEN TRAJO LA CUENTA: la primera atribución, y con orden.

Issue #198, del barrido de rutas por rol de la #186. `app_attribution_for_customer()`
(0048, corregida por la 0063) cerraba con `LIMIT 1` **y sin `ORDER BY`**.

## Lo que fallaba, y por qué no fallaba antes

La consulta casa `t.tenant_id = ts.tenant_id`. Mientras un tenant era una
persona había como mucho UNA fila de atribución por tenant, así que el `LIMIT 1`
sin orden era inerte por accidente. **Desde las invitaciones (#60) un tenant
tiene varias personas**, y dos miembros que llegaron cada uno por el enlace
`?ref=` de un colaborador distinto dejan **dos filas para el mismo tenant** — el
índice único de la 0045 es `(user_id)`, o sea una por PERSONA, no por tenant.

Con dos filas y sin `ORDER BY`, cuál devuelve el `LIMIT 1` **lo decide el plan
de ejecución**: dinero saliendo hacia la persona equivocada, sin error, y sin
que dos ejecuciones idénticas tengan por qué coincidir. Y se devenga sobre
cobros REALES desde el webhook de Stripe, así que lo que se reparte mal ya se ha
cobrado.

## LO CARO NO ES EL `ORDER BY`: es cuál de las dos atribuciones vale

Elegido: **LA PRIMERA**, o sea quien trajo la cuenta. El orden sale de ahí y no
al revés.

1. **Es la decisión que este subsistema YA tomó un piso más abajo, y la otra la
   contradiría.** `ux_partner_attributions_usuario` + el `ON CONFLICT DO
   NOTHING` de `routes/partners.py` dicen, con su comentario al lado, que «el
   primero que la trajo se la queda»: un segundo enlace no reescribe a quién se
   le debe una PERSONA. Pagar «la última» a nivel de tenant sería exactamente
   esa regla al revés en la misma tabla — el último en tocar se lleva el mérito
   ajeno, solo que ahora hace falta un segundo miembro en vez de un segundo
   clic.
2. **Es lo defendible ante quien reclama.** Lo que se puede enseñar es que la
   cuenta se creó por su enlace. «La última» premia a quien no trajo al cliente
   y crea un incentivo perverso barato: basta con que UN empleado del estudio se
   dé de alta por tu enlace para quedarte la comisión de un cliente ajeno.
3. **Y es lo más común en programas de afiliación**, que es lo que espera quien
   firma el acuerdo sin leer esta migración.

### Por qué NO se reparte

«Repartir» suena justo y no es una variante del `ORDER BY`: es otro sistema.

- **Rompe el tope de 12 meses.** `commission_for` lo cuenta con
  `already_accrued`, que se cuenta POR ATRIBUCIÓN. Con dos, cada colaborador
  llevaría su propia cuenta y el cliente pagaría veinticuatro meses de comisión
  en vez de doce.
- **Rompe el porcentaje del acuerdo.** Dos filas al 20% son un 40% de la base,
  salvo que se invente una regla de división —y su redondeo del céntimo suelto,
  que `commission_for` resuelve hoy a favor de quien cobra porque es UNO—.
- **Y cambia un acuerdo ya firmado, hacia atrás.** Cada miembro nuevo del
  estudio bajaría la comisión de quien trajo la cuenta, sin que él haya hecho
  nada. Eso no es un `ORDER BY`, es renegociar.

Si algún día se reparte, se reparte con su propia migración: `app_settle_commission`
tiene que aceptar varias filas por factura y el tope tiene que pasar a contarse
por CLIENTE. Nada de eso cabe aquí.

## El orden: `landed_at` y `id`, y el `id` no es adorno

`landed_at` lo escribe la ruta con `now()`, que es **la marca de la
TRANSACCIÓN**: dos filas escritas juntas empatan al microsegundo y un empate no
tiene orden — la trampa que ya se cobró el historial del asistente (`CLAUDE.md`,
«`now()` is the TRANSACTION timestamp»). `id` es `uuidv7()`, que se genera por
FILA, así que ordena por inserción real y desempata siempre.

## Lo que NO arregla, escrito porque es real

«La primera atribución del tenant» es la del primer miembro que aterrizó por un
enlace, que **casi siempre** es quien fundó el estudio — pero no tiene por qué:
si el fundador se dio de alta por su cuenta y el primer invitado llegó por un
`?ref=`, la comisión se le paga a un colaborador que no trajo la cuenta. Eso no
es lo que arregla esta migración (allí no hay ambigüedad, hay una sola fila) y
atarlo al fundador exigiría preguntarle a `member` quién creó la organización,
que es un rol que cambia. Queda dicho aquí para que la siguiente persona no lo
descubra desde una reclamación.

## El interruptor sigue, y no se toca sin leer la 0063

La función es `SECURITY DEFINER` y **entra por `tenant_settings`, que es
`FORCE`**. Una definidora corre como el DUEÑO y `FORCE` ata también al dueño, así
que sin `set_config('app.platform','on',true)` esto devuelve **cero filas y
ningún error** allí donde el dueño es un rol ordinario, o sea en stg y en pro —
que es literalmente el fallo que la 0048 existía para evitar y que la 0063
arregló. El cuerpo de aquí es el suyo, con el `ORDER BY` metido delante del
`LIMIT` y nada más.
"""

from alembic import op

revision = "0078"
# La 0076 y la 0077 son de otros agentes de esta misma oleada; la cadena apunta
# ahí igualmente, como hizo la 0063 con la 0062. Comprobado el 2026-08-12 con las
# tres en el árbol: `alembic heads` da **una sola** cabeza, la 0078.
down_revision = "0077"
branch_labels = None
depends_on = None


#: El cuerpo de la 0063 con dos líneas nuevas: el `ORDER BY`. Todo lo demás
#: —`plpgsql`, el interruptor, `search_path = ''` y los nombres cualificados— es
#: suyo y está ahí por lo que explica su cabecera.
_CON_ORDEN = """
CREATE OR REPLACE FUNCTION app_attribution_for_customer(p_customer text)
RETURNS TABLE (
    attribution_id uuid,
    agreement_id uuid,
    rate numeric,
    already_accrued integer
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    RETURN QUERY
        SELECT t.id,
               a.id,
               a.rate,
               (SELECT count(*)::integer FROM public.partner_settlements s
                 WHERE s.attribution_id = t.id AND s.status <> 'reversed')
          FROM public.tenant_settings ts
          JOIN public.partner_attributions t ON t.tenant_id = ts.tenant_id
          JOIN public.partner_agreements a ON a.id = t.agreement_id
         WHERE ts.stripe_customer_id = p_customer
           -- Solo `outbound`: una factura NUESTRA a un cliente solo puede
           -- generar comisión hacia quien nos trajo a ese cliente.
           AND a.direction = 'outbound'
           -- Y solo si el acuerdo está vivo. Uno pausado deja de devengar
           -- desde ya, que es para lo que sirve pausarlo.
           AND a.status = 'active'
         -- LA PRIMERA: quien trajo la cuenta. Ver la cabecera — sin este orden
         -- el `LIMIT 1` lo resuelve el planificador y la comisión se le paga a
         -- quien salga. `t.id` desempata porque `landed_at` es `now()`, o sea
         -- la marca de la transacción, y dos filas escritas juntas empatan.
         ORDER BY t.landed_at, t.id
         LIMIT 1;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""

#: Exactamente el cuerpo de la 0063, sin el `ORDER BY`. Bajar restaura el
#: no-determinismo, que es lo honesto: un `downgrade` que dejara el arreglo
#: puesto mentiría sobre lo que hace.
_SIN_ORDEN = """
CREATE OR REPLACE FUNCTION app_attribution_for_customer(p_customer text)
RETURNS TABLE (
    attribution_id uuid,
    agreement_id uuid,
    rate numeric,
    already_accrued integer
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);

    RETURN QUERY
        SELECT t.id,
               a.id,
               a.rate,
               (SELECT count(*)::integer FROM public.partner_settlements s
                 WHERE s.attribution_id = t.id AND s.status <> 'reversed')
          FROM public.tenant_settings ts
          JOIN public.partner_attributions t ON t.tenant_id = ts.tenant_id
          JOIN public.partner_agreements a ON a.id = t.agreement_id
         WHERE ts.stripe_customer_id = p_customer
           AND a.direction = 'outbound'
           AND a.status = 'active'
         LIMIT 1;

    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    op.execute(_CON_ORDEN)


def downgrade() -> None:
    op.execute(_SIN_ORDEN)
