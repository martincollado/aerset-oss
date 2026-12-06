# SPDX-License-Identifier: AGPL-3.0-or-later
"""Un parte de suceso NO es del estudio: es de quien lo escribe y del gestor (#239).

Fase F1 de la #239, contra las **siete decisiones tomadas el 2026-09-09** que
`docs/decisiones/incidencias-376-dossier.md` deja escritas. Esta migración trae la
tabla `occurrences`, el `DocumentKind` del reglamento interno de cultura justa, las
cuatro columnas de `flights` que pidió la 58b, el índice del libro de vuelo, y la
tabla y la definidora de compartir un vuelo que necesita la 59b.

## LA PREMISA DE LA ISSUE ERA FALSA Y ESO CAMBIA LO QUE ESTA TABLA ES

Corregido el 2026-09-08 con las dos citas delante. **No es `UAS.SPEC.050` quien
obliga**: es el artículo 19, apartado 2, del 2019/947, que remite al 376/2014; y el
alcance lo fija el artículo 3, apartado 2, de ese Reglamento, que **excluye** las
aeronaves no tripuladas sin certificado ni declaración de diseño **salvo** que el
suceso haya causado lesiones mortales o graves **o** haya implicado a otra aeronave.
El anexo VI del 2026/1821 se acota igual en su Observación 2.

O sea: **la obligación se enciende por el RESULTADO y no por el régimen**, y el caso
normal de nuestros clientes queda fuera. Esto no mata la tabla, la reencuadra — deja
de ser una casilla de cumplimiento diario y pasa a ser la herramienta del día malo —
y tiene una consecuencia dura que hay que leer entera:

> Si el suceso queda fuera del ámbito del 376/2014, **las protecciones de sus
> artículos 15 y 16 no le llegan por ese Reglamento**. Lo que protege al notificante
> es (a) lo que el propio operador se autoimponga y (b) **la política de esta
> tabla**. Aquí la protección la da el DISEÑO, no la ley.

Por eso lo que sigue no es celo: es lo único que hay.

## Decisión 1 (opción A): DOS FRONTERAS, y dónde vive cada una

Artículo 16, apartado 2, del 376/2014, literal: los datos personales solo estarán
disponibles para personal distinto de la persona designada del artículo 6.1 «cuando
sea absolutamente necesario»; «la información sin identificación se divulgará dentro
de la organización según proceda».

- **Autor y gestor designado** ven la fila entera.
- **El resto del estudio** ve la fila **sin identificar**: fecha, sitio, tipo,
  gravedad, fase y `narrative_public`. Sin `created_by`, sin `narrative_private`,
  sin nombres.

**Y aquí está el límite que hay que decir en voz alta, porque es lo contrario de lo
que hace la 0076.** Allí la frontera del autor cabía entera en la RLS porque lo que
se protegía era la FILA: una conversación ajena no se ve, punto. Aquí lo que se
protege son COLUMNAS de una fila que el estudio sí tiene que ver, y
**PostgreSQL no tiene RLS por columna**. Las tres salidas se miraron antes de elegir:

1. `REVOKE SELECT (narrative_private, …)` al rol de la aplicación — se cae sola: se
   lo quitaría también al AUTOR, que es quien más derecho tiene a leerlo.
2. **Partir en dos tablas** (la mitad pública y la identificativa, con la política
   del autor sobre la segunda). Es la única que mete la frontera en la base, y es
   una decisión de esquema que las siete de la F0 no tomaron. Queda escrita aquí
   como la salida si algún día esta proyección se demuestra frágil.
3. **La elegida**: la RLS pone la frontera del TENANT y la del autor para ESCRIBIR
   (que sí es por fila y sí es de la base), y la despersonalización de la lectura la
   pone la ruta con una lista de columnas escrita una sola vez
   (`aerset_domain.occurrences.PUBLIC_COLUMNS`).

Lo que compensa la elección 3 no es una promesa, son tres cosas comprobables:
`PUBLIC_COLUMNS` se escribe UNA vez, `apps/api/tests/test_occurrences.py` monta dos
estudios y **tres personas del mismo** y exige que la tercera no reciba
`narrative_private`, ni `created_by`, ni `pilot_name`, y un test recorre
`routes/occurrences.py` prohibiendo un `SELECT *` o un `select(Occurrence)` sobre
esta tabla — que es la única forma en que la proyección se saltaría sin querer.

## Quién es el «gestor designado», y por qué lo contesta la BASE

Artículo 6.1: cada organización designa a una o varias personas para gestionar de
manera independiente las notificaciones. El artículo 6.2 prevé un mecanismo
simplificado para organizaciones pequeñas, que es cada tenant de este producto.

`tenant_settings.occurrence_handler_user_id`, **anulable**, y `NULL` significa «el
owner». La pregunta la contesta `app_occurrence_handler()` y no un `coalesce`
repetido: la MISMA respuesta la necesitan una política de RLS y tres rutas, y dos
copias de una frontera se separan (regla de la 0076, escrita para
`_SESION_VISIBLE`). La función es `STABLE` y **no** es `SECURITY DEFINER`: no
necesita cruzar nada — `tenant_settings` se lee bajo la política del propio tenant y
`member` es de Better Auth y no tiene RLS.

`occurrences.handler_user_id` es OTRA pregunta y por eso es otra columna: quién
gestionó ESTE parte, congelado. El ajuste dice quién es el gestor hoy; un parte
gestionado el año pasado por quien ya no lo es lo gestionó esa persona, y una
columna que siguiera al ajuste reescribiría esa historia cada vez que el ajuste
cambiara.

## Decisión 2 (opción ii): el vuelo vinculado es una FUGA si se enseña entero

`flights.pilot_name` lo ve todo el estudio. Enseñar «el vuelo del 3 de septiembre»
a un equipo de cuatro pone el nombre del piloto a un clic, y **la
despersonalización del parte no vale nada si el enlace la deshace**. Por eso
`flight_id` está en `PRIVATE_COLUMNS`: al resto del equipo la ruta le sirve
`flight_date` y `flight_place` calculados, y nunca el identificador que se puede
seguir.

## Decisión 3: el anexo VI entra PODADO, 74 y no 78

Fuera el §1.5 («operaciones con ocupantes a bordo», 4 sucesos). La lista, su
procedencia, su `vintage` y la Observación 2 están en
`packages/shared-domain/src/aerset_domain/occurrences.py`, y
`packages/shared-domain/tests/test_annex_vi.py` fija 74 **y** fija 74 + 4 = 78, que
es lo que impide que una lista que encogiera a 73 el año que viene siguiera
llamándose «el anexo».

**Y NO hay `CHECK` sobre `occurrence_code` contra los 74**, al revés que sobre
`section` y `occurrence_class`. La razón es la de la 0108 con `TAG_PATTERN` llevada
al otro lado: una migración no importa del dominio, así que el `CHECK` sería una
transcripción de 74 cadenas que envejece con el reglamento — y **el reglamento se
modifica**, que es literalmente lo que el 2026/1821 acaba de hacerle al 2015/1018.
Una fila con un epígrafe de una versión posterior es un dato correcto que la base
rechazaría en producción. Lo valida la RUTA contra la constante, que es lo que se
mueve con la norma.

## Decisión 6: `JUST_CULTURE_POLICY`, y la autorización operacional NO

Artículo 16.11: cada organización adopta, previa consulta a los representantes de su
personal, normas internas de cultura justa. En España la DGAC puede requerir su
revisión antes de su puesta en funcionamiento (RD 1088/2020, art. 3). Es un papel
que el operador tiene que tener y no suele tener. **No respalda ninguna regla del
motor y no debe**, que es lo que permite añadirlo sin tocar `DOCUMENTS_BY_RULE`.

El `CHECK` de la 0066 se rehace aquí entero. **`NOT VALID` y `VALIDATE` en la MISMA
migración**, la forma junta 0066+0070: el primero toma el `ACCESS EXCLUSIVE` solo
para escribir el catálogo y el segundo un `SHARE UPDATE EXCLUSIVE`, que no bloquea
lecturas ni escrituras normales. Y ese reparto es lo que impide que un conteo
mienta: `VALIDATE` es DDL, **no pasa por la RLS**, así que ve las filas que un
`SELECT` bajo `FORCE` esconde.

## Lo que la 58b pidió: los tres huecos honestos de `flight_stats.py`

`travelled_m`, `max_speed_kmh` y el punto de despegue (`home_lat`, `home_lon`) se
MEDÍAN en la importación y se tiraban: los dos primeros viven en la propuesta, que
`app_confirm_flight_import` vacía, y el tercero se recalculaba descomprimiendo el
blob en cada lectura de la reproducción. Las rellena `routes/logbook.py` en el único
sitio que ya escribe la procedencia de un vuelo (`_aplica_log`), así que la misma
línea sirve al CSV y al registro de DJI. Más el índice que faltaba,
`(tenant_id, flown_on)`: la consulta del libro y la de las estadísticas es esa, y
sin él son un recorrido de la tabla entera por estudio.

**`routes/replay.py` sigue calculándolos del track y no se toca en esta oleada.** Su
cabecera dice «`travelled_m` y `max_speed_kmh` no los guarda ninguna migración» y a
partir de aquí eso es falso; el arreglo es de quien tenga ese fichero, y el número
que sirve no cambia — se calcula sobre las MISMAS coordenadas de las que sale la
columna.

## Lo que la 59b necesita: `flight_shares` y su definidora

Un enlace de solo lectura a UN vuelo, para alguien sin cuenta. Dos cosas la hacen
distinta de todo lo demás de esta migración:

- **El token no se guarda, solo su `sha256`.** Un enlace de compartir ES una
  credencial: lo único entre un desconocido y el vuelo de alguien. Regla de
  `auth.hash_token`, aplicada donde más se nota.
- **`app_flight_share_by_token()` se llama SIN contexto de tenant**, porque quien la
  llama es una ruta pública que todavía no sabe de qué estudio es el enlace. Así que
  es la única función de esta migración que **enciende el interruptor de la 0052** y
  lo devuelve — y por eso `flight_shares` lleva su política de plataforma `TO` el
  dueño: sin ella el interruptor no enciende nada (lección de la 0105).

`includes_pilot` e `includes_photos` nacen en `false` y eso es lo que falla cerrado:
son las dos cosas de un vuelo que hablan de una PERSONA y no de una aeronave.

## NINGUNA `SECURITY DEFINER` NOMBRA `occurrences`, y es una decisión

Artículo 15, apartado 2: los datos sobre sucesos se utilizarán **únicamente** para
los fines para los que se recopilaron, y no para determinar culpa ni para ninguna
finalidad distinta de mejorar la seguridad aérea. «Mejorar la seguridad aérea» no
incluye dar soporte, ni entender por qué un tenant se ha ido, ni una estadística de
plataforma.

Así que `occurrences` nace **sin camino de plataforma**, igual que `agent_sessions`
(0076), y como allí eso queda ESCRITO y fijado por un test — una ausencia sin
escribir se lee como olvido y alguien añade una `app_platform_*` en la migración
siguiente. `test_occurrences.py` comprueba lo positivo: **la lista de funciones del
catálogo que nombran `occurrences` es vacía.**

Consecuencia que hay que decir para que nadie la «arregle»: `FORCE` ata también al
dueño, así que `apps/backoffice-api` y `apps/worker` verán **cero filas y ningún
error** sobre esta tabla. Cualquier informe futuro que cuente partes contará cero y
parecerá que nadie notifica nada. **Es lo que se quiere.**

La excepción es el AVISO, y no es una excepción a la regla sino una aplicación de
ella: `app_notify_occurrence_handler()` es `SECURITY DEFINER`, la ejecuta el rol de
la aplicación, y **no nombra `occurrences` en ninguna línea** — recibe el título, el
cuerpo, el enlace y la clave de deduplicación ya compuestos, resuelve el gestor y
delega en `app_platform_notify_user()` (0099), que es el único escritor de
`user_notifications` en toda la base. Lo que no puede hacer es avisar a otro: el
destinatario lo decide ella y el `kind` va clavado dentro.

## QUIÉN LEE LO NUEVO, enumerado antes de encender la RLS

| Quién | Rol | Por dónde |
|---|---|---|
| el AUTOR de un parte, entero | app | `occurrences_read` (tenant) + la proyección completa de la ruta |
| el GESTOR designado, entero | app | lo mismo, cruzando `app_occurrence_handler()` |
| el resto del estudio, sin identificar | app | `occurrences_read` (tenant) + `PUBLIC_COLUMNS` |
| quien EDITA o BORRA un parte | app | `occurrences_write` / `occurrences_delete`: autor o gestor, **en la política** |
| el aviso al gestor | app → dueño | `app_notify_occurrence_handler()` → `app_platform_notify_user()` |
| el borrado de cuenta | dueño | `SET NULL` en `created_by` y `handler_user_id`; **el parte se queda** |
| el borrado del estudio | dueño | cascada de `organization` |
| el panel de plataforma | — | **nada. Ninguna política, ninguna definidora, ninguna vista** |
| un enlace público de vuelo | app | `app_flight_share_by_token()`, que enciende el interruptor y lo apaga |

Revision ID: 0109
Revises: 0108
Create Date: 2026-09-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "0109"
down_revision = "0108"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


#: El rol de la aplicación, escrito y no leído de un ajuste: una migración es la
#: foto del esquema en una fecha. Igual que 0098, 0100, 0102, 0104, 0105, 0107 y 0108.
_APP_ROLE = "aerset_app"

_OCCURRENCES = "occurrences"
_SHARES = "flight_shares"

#: El `CHECK` de `documents.kind`, rehecho entero. **Transcrito y no importado del
#: enum**, por lo que la 0066 escribió y `test_document_kinds.py` comprueba: una
#: migración es la foto del vocabulario el día que corrió, y leerlo del dominio la
#: haría cambiar de sentido cada vez que el dominio cambia.
_DOCUMENT_KIND_CHECK = "ck_documents_kind"
KINDS = (
    "OPERATOR_REGISTRATION",
    "PILOT_TRAINING_A1_A3",
    "PILOT_COMPETENCE_A2",
    "RADIO_OPERATOR",
    "QUALIFICATION",
    "INSURANCE",
    "OPERATIONS_MANUAL",
    "SAFETY_STUDY",
    # #239, decisión 6. El reglamento interno de cultura justa del artículo 16.11.
    # La autorización operacional NO entra: toca el motor de permisos y va como
    # issue propia si un cliente la trae.
    "JUST_CULTURE_POLICY",
    "STS_ES_01",
    "STS_ES_02",
    "STS_EU_01",
    "STS_EU_02",
    "STS_DECLARATION",
    "MIR_REQUEST",
    "EARO",
    "OTHER",
    "UNCLASSIFIED",
)

#: Las ocho secciones del anexo VI. Transcritas por el mismo motivo que los tipos de
#: documento de arriba.
_SECTIONS = (
    "AIR_OPS",
    "TECHNICAL",
    "ATM_ANS",
    "EMERGENCY",
    "ENVIRONMENT",
    "USPACE",
    "OTHER",
    "INFOSEC",
)

#: Las siete clases del atributo 431 de ECCAIRS-ADREP, que la propia norma
#: transcribe por las definiciones del 996/2010. `NOT_DETERMINED` es un valor
#: LEGÍTIMO del estándar y es el defecto: es lo que vale un parte recién escrito, y
#: obligar a elegir otra cosa sería obligar a inventarse una.
_CLASSES = (
    "ACCIDENT",
    "SERIOUS_INCIDENT",
    "INCIDENT",
    "MAJOR_INCIDENT",
    "SIGNIFICANT_INCIDENT",
    "NO_SAFETY_EFFECT",
    "NOT_DETERMINED",
)

#: Las cinco fases. **Derivación NUESTRA y no una lista oficial** — no la hay para
#: UAS —, decisión 5 del 2026-09-09. `occurrences.FlightPhase` lo dice también allí.
_PHASES = ("PLANNING", "TAKEOFF", "IN_FLIGHT", "LANDING", "POST_FLIGHT")

_STATUSES = ("DRAFT", "OPEN", "UNDER_REVIEW", "CLOSED")

#: Lo marca una PERSONA. No lo sabemos y no lo podemos deducir: no hay integración
#: con el sistema de AESA y no la va a haber en esta fase (§4 del dossier).
_REPORTED = (
    "NOT_REPORTED",
    "NOT_REQUIRED",
    "REPORTED_AESA",
    "REPORTED_CIAIAC",
    "REPORTED_BOTH",
)

_DAMAGE = ("NONE", "MINOR", "SUBSTANTIAL", "DESTROYED")
_VLOS = ("VLOS", "EVLOS", "BVLOS")
_CATEGORIES = ("OPEN", "SPECIFIC", "CERTIFIED")

#: Las cuatro operaciones que la 0026 reparte a toda tabla nueva y por tanto las
#: cuatro que la política tiene que cubrir; enumeradas para poder COMPROBARLO al
#: final, que es lo que `test_grants_have_a_policy.py` mira desde fuera.
_OPERATIONS = ("SELECT", "INSERT", "UPDATE", "DELETE")

#: Las cuatro columnas que la 58b pidió. Los nombres son los de
#: `flightlog.FlightLogSummary` y `djilog.DjiFlightSummary`, así que no hay mapeo
#: entre la propuesta y la columna — la regla que `_DJI_FLIGHT_COLUMNS` ya tiene
#: escrita: un renombrado que llegue a un lado y no al otro para el vuelo entero con
#: un `UndefinedColumn` en vez de escribir media fila.
_FLIGHT_COLUMNS = ("travelled_m", "max_speed_kmh", "home_lat", "home_lon")


def _quoted(values: Sequence[str]) -> str:
    return ", ".join(f"'{v}'" for v in values)


# ---------------------------------------------------------------------------
# Las tres funciones
# ---------------------------------------------------------------------------

#: Quién es el gestor designado del artículo 6.1 de ESTE estudio.
#:
#: **No es `SECURITY DEFINER` y no hace falta que lo sea**: `tenant_settings` se lee
#: bajo la política del propio tenant, y `member` es de Better Auth y no tiene RLS.
#: Una definidora aquí sería un privilegio que nadie necesita sobre la tabla que
#: decide quién lee los partes.
#:
#: `STABLE` porque la usa una política de RLS: sin ella el planificador la evalúa por
#: fila. Y `search_path = ''` con todo cualificado, como las demás.
#:
#: El `NULL` del ajuste significa «el owner», y por eso el `coalesce` está AQUÍ y no
#: repetido en tres rutas y una política. El `LIMIT 1` no es adorno: `member` admite
#: más de una fila con rol `owner` y una subconsulta escalar que devolviera dos
#: reventaría la política entera, o sea dejaría a todo el mundo sin leer sus propios
#: partes.
_HANDLER_FUNCTION = """
CREATE FUNCTION app_occurrence_handler() RETURNS text
LANGUAGE sql
STABLE
SET search_path = ''
AS $$
    SELECT coalesce(
        (SELECT s.occurrence_handler_user_id
           FROM public.tenant_settings s
          WHERE s.tenant_id = public.app_current_tenant()),
        (SELECT m."userId"
           FROM public.member m
          WHERE m."organizationId" = public.app_current_tenant()
            AND m.role = 'owner'
          ORDER BY m."createdAt"
          LIMIT 1)
    )
$$
"""

#: El aviso al gestor. **No nombra `occurrences` en ninguna línea**, que es lo que
#: mantiene cierta la afirmación del §3.3 del dossier y lo que comprueba
#: `test_occurrences.py`: recibe el texto ya compuesto y solo sabe A QUIÉN mandarlo.
#:
#: Es `SECURITY DEFINER` porque `user_notifications` le está vedada al rol de la
#: aplicación desde la 0099 —ni `INSERT` ni `DELETE`, y a propósito: una persona no
#: se fabrica sus propios avisos—, así que el único escritor de esa tabla en toda la
#: base sigue siendo `app_platform_notify_user()`. Esta función no escribe: delega.
#:
#: Lo que NO puede hacer, y es lo que la hace estrecha: elegir destinatario (lo
#: decide `app_occurrence_handler()`), elegir `kind` (va clavado) y avisar a alguien
#: de otro estudio (el gestor sale del tenant del contexto, y sin contexto de tenant
#: `app_current_tenant()` es `NULL` y esto devuelve 0 sin escribir nada).
#:
#: Devuelve el recuento de `app_platform_notify_user` (0 o 1) por el mismo motivo que
#: aquella: el 1 es «se escribió» y el 0 es «ya estaba», que el índice único contesta
#: sin que nadie tenga que leer una fila que la RLS del autor no deja ver.
_NOTIFY_FUNCTION = """
CREATE FUNCTION app_notify_occurrence_handler(
    p_title text,
    p_body text,
    p_href text,
    p_dedupe_key text
)
RETURNS integer
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    handler text := public.app_occurrence_handler();
BEGIN
    IF handler IS NULL THEN
        RETURN 0;
    END IF;
    RETURN public.app_platform_notify_user(
        handler, 'OCCURRENCE', 'INFO', p_title, p_body, p_href, p_dedupe_key
    );
END
$$
"""

#: **La puerta pública de un vuelo compartido, y la firma que la 59b tiene que
#: llamar tal cual.** Un token en claro entra, y sale como mucho UNA fila.
#:
#: `SECURITY DEFINER` y con el interruptor de la 0052 porque **se llama sin contexto
#: de tenant**: quien llama es una ruta pública que todavía no sabe de qué estudio es
#: el enlace, así que `app_current_tenant()` vale `NULL`, la política de tenant no
#: casa con nada y un `SELECT` liso devolvería cero filas y NINGÚN error — el fallo
#: más silencioso que puede tener un enlace compartido. Con `FORCE` puesto le pasa
#: igual al dueño, que es por lo que hay política de plataforma `TO` el dueño: sin
#: ella el interruptor no enciende nada (lección de la 0105).
#:
#: **Devuelve CERO FILAS si caducó o se revocó**, y las dos condiciones están
#: escritas dentro y no en la ruta: un enlace caducado que dependiera de que alguien
#: se acuerde de comparar fechas es un enlace que no caduca. `revoked_at` y
#: `expires_at` son dos hechos distintos —una decisión y el reloj— y cualquiera de
#: los dos cierra la puerta.
#:
#: **No enumera**: sin el `sha256` exacto no hay fila, y el `token_hash` es único.
#: Tampoco devuelve el `id` del enlace ni quién lo creó: lo que la ruta pública
#: necesita es de qué vuelo es y qué se puede enseñar de él.
_SHARE_FUNCTION = """
CREATE FUNCTION app_flight_share_by_token(p_token text)
RETURNS TABLE (
    flight_id uuid,
    tenant_id text,
    includes_pilot boolean,
    includes_photos boolean
)
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = ''
AS $$
DECLARE
    prev text := current_setting('app.platform', true);
BEGIN
    PERFORM set_config('app.platform', 'on', true);
    RETURN QUERY
        SELECT s.flight_id, s.tenant_id, s.includes_pilot, s.includes_photos
          FROM public.flight_shares s
         WHERE s.token_hash = encode(sha256(convert_to(p_token, 'UTF8')), 'hex')
           AND s.revoked_at IS NULL
           AND (s.expires_at IS NULL OR s.expires_at > now());
    PERFORM set_config('app.platform', coalesce(prev, ''), true);
END
$$
"""


def upgrade() -> None:
    conn = op.get_bind()

    # --- 1 · El tipo de papel nuevo -----------------------------------------
    #
    # El `CHECK` se rehace entero en vez de ampliarse: PostgreSQL no tiene «añadir
    # un valor a un CHECK», y un segundo `CHECK` sobre la misma columna serían dos
    # sitios diciendo qué se admite, que es como se acaba admitiendo la unión de dos
    # listas que nadie ha leído juntas.
    op.execute(f'ALTER TABLE "documents" DROP CONSTRAINT IF EXISTS {_DOCUMENT_KIND_CHECK}')
    op.execute(
        f'ALTER TABLE "documents" ADD CONSTRAINT {_DOCUMENT_KIND_CHECK} '
        f"CHECK (kind IN ({_quoted(KINDS)})) NOT VALID"
    )
    # Y VALIDADO en la misma migración (forma junta 0066+0070). Aquí no puede
    # violarlo nadie: el vocabulario solo CRECE, así que toda fila que pasaba el
    # anterior pasa este. Si alguna no lo hiciera, `VALIDATE` es DDL, no pasa por la
    # RLS y REVIENTA en voz alta — que es exactamente lo que se quiere, porque
    # `documents` es FORCE y un conteo previo con un rol NOSUPERUSER habría dado 0.
    op.execute(f'ALTER TABLE "documents" VALIDATE CONSTRAINT {_DOCUMENT_KIND_CHECK}')

    # --- 2 · El gestor designado --------------------------------------------
    op.add_column("tenant_settings", sa.Column("occurrence_handler_user_id", sa.Text()))
    # `SET NULL` y jamás `CASCADE`: que el gestor se dé de baja no puede llevarse los
    # ajustes del estudio. Lo que pasa entonces es lo seguro — el gestor vuelve a ser
    # el owner hasta que alguien nombre otro.
    op.create_foreign_key(
        "fk_tenant_settings_occurrence_handler",
        "tenant_settings",
        "user",
        ["occurrence_handler_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    # **Y el `GRANT` POR COLUMNA, que es la trampa que esta migración pisó de
    # verdad.** `tenant_settings` no tiene `UPDATE` de tabla para el rol de la
    # aplicación: la 0026 lo repartió y algo lo revocó después, y hoy hay treinta y
    # una columnas con `UPDATE` concedido una a una. **Un `GRANT` por columna no se
    # estira a una columna que llega después**, así que sin esta línea la pantalla
    # que nombra al gestor contesta `permission denied for table tenant_settings` —
    # y lo hace en la petición de un owner, no aquí. Es exactamente lo que la 0108
    # escribió sobre `flight_import_jobs` y lo que su comprobación 4 buscaba en
    # `flights`; aquí la tabla en ese régimen es esta, y se descubrió porque
    # `test_occurrences.py` puso la ruta en rojo.
    op.execute(f"GRANT UPDATE (occurrence_handler_user_id) ON tenant_settings TO {_APP_ROLE}")
    op.execute(_HANDLER_FUNCTION)

    # --- 3 · La tabla -------------------------------------------------------
    op.create_table(
        _OCCURRENCES,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        # **`NOT NULL` NO**, y es lo contrario de lo que hizo la 0076 con
        # `agent_sessions.created_by`. Allí la columna era el cinturón de un borrado
        # masivo y la fila era de la persona; aquí la fila es del OPERADOR, con tres
        # años de archivo detrás, y tiene que sobrevivir a que su autor se dé de baja.
        # Lo que se borra es de quién era el nombre, no el parte.
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.Column("handler_user_id", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("place", sa.String(200), nullable=False),
        sa.Column("lat", sa.Numeric(9, 6), nullable=True),
        sa.Column("lon", sa.Numeric(9, 6), nullable=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("section", sa.String(20), nullable=False),
        sa.Column("occurrence_code", sa.String(12), nullable=True),
        sa.Column(
            "occurrence_class", sa.String(24), nullable=False, server_default="NOT_DETERMINED"
        ),
        sa.Column("flight_phase", sa.String(20), nullable=True),
        sa.Column("probable_cause", sa.String(40), nullable=True),
        sa.Column("flight_area", sa.String(30), nullable=True),
        sa.Column("vlos", sa.String(8), nullable=True),
        sa.Column("operation_category", sa.String(12), nullable=True),
        sa.Column("weather_relevant", sa.Boolean(), nullable=True),
        sa.Column("weather_notes", sa.String(200), nullable=True),
        sa.Column("airspace_class", sa.String(4), nullable=True),
        sa.Column("uspace_sector", sa.String(80), nullable=True),
        # Las DOS narrativas. La privada es obligatoria porque es la que el autor
        # escribe; la pública es opcional, y vacía significa que el resto del estudio
        # NO ve narrativa — que es correcto y no un hueco. Nada deriva una de la
        # otra: despersonalizar un texto libre automáticamente es exactamente la
        # promesa que este repositorio no hace.
        sa.Column("narrative_private", sa.Text(), nullable=False),
        sa.Column("narrative_public", sa.Text(), nullable=True),
        sa.Column("follow_up", sa.Text(), nullable=True),
        sa.Column("injuries_fatal", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("injuries_serious", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("injuries_minor", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column(
            "other_aircraft_involved",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("aircraft_damage", sa.String(12), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="DRAFT"),
        sa.Column(
            "reported_to_authority", sa.String(20), nullable=False, server_default="NOT_REPORTED"
        ),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("flight_id", UUID(as_uuid=True), nullable=True),
        sa.Column("equipment_id", UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["organization.id"], ondelete="CASCADE", name="fk_occurrences_tenant"
        ),
        # `SET NULL` en las cuatro referencias a personas y cosas, y NINGÚN `CASCADE`
        # que llegue a esta fila salvo el del estudio entero: borrar un vuelo, dar de
        # baja una aeronave o irse del estudio no puede llevarse un parte.
        sa.ForeignKeyConstraint(
            ["created_by"], ["user.id"], ondelete="SET NULL", name="fk_occurrences_author"
        ),
        sa.ForeignKeyConstraint(
            ["handler_user_id"], ["user.id"], ondelete="SET NULL", name="fk_occurrences_handler"
        ),
        # COMPUESTAS las dos, decimoséptima y decimoctava vez: con una simple es
        # escribible un parte del tenant A colgando de un vuelo de B, y el `SET NULL`
        # de un borrado cruzaría la frontera SIN pasar por ninguna política, porque
        # una acción referencial no pasa por la RLS (medido en la 0039).
        #
        # `SET NULL (flight_id)` con la columna entre paréntesis, la trampa que la
        # 0108 midió: sin ella el `SET NULL` pondría a nulo TODAS las columnas
        # referenciadas —`tenant_id` incluida, que es `NOT NULL`— y borrar un vuelo
        # daría un 500. Sintaxis de PostgreSQL 15+; esta base es la 18.
        sa.CheckConstraint(f"section IN ({_quoted(_SECTIONS)})", name="ck_occurrences_section"),
        sa.CheckConstraint(
            f"occurrence_class IN ({_quoted(_CLASSES)})", name="ck_occurrences_class"
        ),
        sa.CheckConstraint(
            f"flight_phase IS NULL OR flight_phase IN ({_quoted(_PHASES)})",
            name="ck_occurrences_phase",
        ),
        sa.CheckConstraint(f"status IN ({_quoted(_STATUSES)})", name="ck_occurrences_status"),
        sa.CheckConstraint(
            f"reported_to_authority IN ({_quoted(_REPORTED)})", name="ck_occurrences_reported"
        ),
        sa.CheckConstraint(
            f"aircraft_damage IS NULL OR aircraft_damage IN ({_quoted(_DAMAGE)})",
            name="ck_occurrences_damage",
        ),
        sa.CheckConstraint(
            f"vlos IS NULL OR vlos IN ({_quoted(_VLOS)})", name="ck_occurrences_vlos"
        ),
        sa.CheckConstraint(
            f"operation_category IS NULL OR operation_category IN ({_quoted(_CATEGORIES)})",
            name="ck_occurrences_category",
        ),
        # Un recuento de heridos negativo no es un dato, es un error de quien llama —
        # y estos tres son los que el artículo 3.2 mira, así que un `-1` que entrara
        # se leería como «no hubo» en cualquier comparación posterior.
        sa.CheckConstraint(
            "injuries_fatal >= 0 AND injuries_serious >= 0 AND injuries_minor >= 0",
            name="ck_occurrences_injuries",
        ),
        # `reported_at` sin `reported_to_authority` es una fecha sin hecho, y al revés
        # es un hecho sin fecha que la pantalla pintaría como «notificado hoy».
        sa.CheckConstraint(
            "(reported_to_authority IN ('NOT_REPORTED', 'NOT_REQUIRED')) = (reported_at IS NULL)",
            name="ck_occurrences_reported_at",
        ),
    )
    op.execute(
        "ALTER TABLE occurrences ADD CONSTRAINT fk_occurrences_flight "
        "FOREIGN KEY (flight_id, tenant_id) REFERENCES flights (id, tenant_id) "
        "ON DELETE SET NULL (flight_id)"
    )
    op.execute(
        "ALTER TABLE occurrences ADD CONSTRAINT fk_occurrences_equipment "
        "FOREIGN KEY (equipment_id, tenant_id) REFERENCES equipment (id, tenant_id) "
        "ON DELETE SET NULL (equipment_id)"
    )
    # La consulta de la pantalla: «los partes de este estudio, del más reciente al
    # más viejo».
    op.create_index(
        "ix_occurrences_tenant_occurred", _OCCURRENCES, ["tenant_id", sa.text("occurred_at DESC")]
    )
    # La de `GET /v1/flights/{id}/occurrences`. Parcial, porque la mayoría de los
    # partes no van a colgar de un vuelo — que es el punto de que `flight_id` sea
    # anulable.
    op.create_index(
        "ix_occurrences_flight",
        _OCCURRENCES,
        ["flight_id"],
        postgresql_where=sa.text("flight_id IS NOT NULL"),
    )
    # La clave foránea del autor necesita su índice o cada baja de cuenta recorre la
    # tabla entera para aplicar el `SET NULL`. Parcial por lo mismo de arriba: una
    # fila cuyo autor ya se fue no hay que volver a buscarla nunca.
    op.create_index(
        "ix_occurrences_author",
        _OCCURRENCES,
        ["created_by"],
        postgresql_where=sa.text("created_by IS NOT NULL"),
    )

    # --- 4 · La frontera ----------------------------------------------------
    op.execute(f"ALTER TABLE {_OCCURRENCES} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_OCCURRENCES} FORCE ROW LEVEL SECURITY")

    # **LEER es del TENANT, y esto es lo que hay que leer despacio.** Es más ancho
    # que `agent_sessions_lectura` a propósito y no por descuido: lo que el resto del
    # estudio tiene derecho a ver por el artículo 16.2 es la fila SIN IDENTIFICAR, y
    # una política que la escondiera entera incumpliría la segunda frase de ese mismo
    # apartado («la información sin identificación se divulgará dentro de la
    # organización según proceda»). Como PostgreSQL no tiene RLS por columna, la
    # despersonalización la pone la ruta con `PUBLIC_COLUMNS`. Ver la cabecera: las
    # tres salidas están medidas y esta es la elegida, con lo que la compensa.
    op.execute(
        f"CREATE POLICY {_OCCURRENCES}_read ON public.{_OCCURRENCES} FOR SELECT "
        "USING (tenant_id = public.app_current_tenant())"
    )
    # `created_by` sale del CONTEXTO y no del cuerpo de la petición, igual que
    # `agent_sessions_alta` y `spots_alta`: un parte no puede nacer a nombre de otro.
    op.execute(
        f"CREATE POLICY {_OCCURRENCES}_insert ON public.{_OCCURRENCES} FOR INSERT "
        "WITH CHECK (tenant_id = public.app_current_tenant() "
        "AND created_by = public.app_current_user())"
    )
    # **ESCRIBIR sí es por fila, y aquí la RLS sí carga el peso.** Autor o gestor
    # designado, nadie más — ni un admin, ni el owner si no es el gestor. El
    # `WITH CHECK` repite la condición, que es lo que impide que un `UPDATE` regale
    # el parte a otra persona o lo mude de estudio.
    #
    # `created_by IS NOT NULL` no es defensivo: cuando el autor se da de baja la
    # columna queda a `NULL`, y sin esa condición `NULL = NULL` no casa —así que la
    # fila quedaría solo del gestor, que es lo correcto— pero **un contexto sin
    # `app.user_id` también da `NULL`**, y sin escribirlo aquí la lectura de esta
    # política dependería de saberse la semántica de `NULL` en SQL. Se escribe.
    #
    # **El gestor son DOS columnas en un `OR` y no una**, y es la corrección que la
    # ruta obligó a escribir aquí: `handler_user_id` es a quién se asignó ESTE parte
    # (congelado) y `app_occurrence_handler()` es quién es el gestor del estudio HOY.
    # Con solo la segunda, asignar un parte a alguien le daba la fila en la
    # proyección y no en la política — o sea el gestor designado de ese parte lo veía
    # entero y no podía escribir en él, y el `UPDATE` se habría llevado cero filas SIN
    # ERROR, que es la familia de fallo que este repositorio lleva contada trece
    # veces. Con solo la primera, un parte recién escrito (que nace con
    # `handler_user_id` a `NULL`) no lo podría tocar nadie más que su autor.
    _own = (
        "tenant_id = public.app_current_tenant() AND ("
        "  (created_by IS NOT NULL AND created_by = public.app_current_user())"
        "  OR (handler_user_id IS NOT NULL"
        "      AND handler_user_id = public.app_current_user())"
        "  OR public.app_occurrence_handler() = public.app_current_user())"
    )
    op.execute(
        f"CREATE POLICY {_OCCURRENCES}_write ON public.{_OCCURRENCES} FOR UPDATE "
        f"USING ({_own}) WITH CHECK ({_own})"
    )
    op.execute(
        f"CREATE POLICY {_OCCURRENCES}_delete ON public.{_OCCURRENCES} FOR DELETE USING ({_own})"
    )

    # Ni un `REVOKE` y NINGUNA política de plataforma, y las dos son decisiones.
    # Las cuatro operaciones que la 0026 reparte a toda tabla nueva son las cuatro
    # que el estudio necesita, y quien las acota es la política y no el privilegio.
    # Lo de fuera del estudio está en la tabla de la cabecera: no hay nada.

    # --- 5 · El aviso al gestor ---------------------------------------------
    op.execute(_NOTIFY_FUNCTION)
    op.execute(
        "REVOKE ALL ON FUNCTION app_notify_occurrence_handler(text, text, text, text) FROM PUBLIC"
    )
    op.execute(
        "GRANT EXECUTE ON FUNCTION app_notify_occurrence_handler(text, text, text, text) "
        f"TO {_APP_ROLE}"
    )

    # --- 6 · Lo que pidió la 58b --------------------------------------------
    op.add_column("flights", sa.Column("travelled_m", sa.Integer(), nullable=True))
    op.add_column("flights", sa.Column("max_speed_kmh", sa.Integer(), nullable=True))
    op.add_column("flights", sa.Column("home_lat", sa.Float(), nullable=True))
    op.add_column("flights", sa.Column("home_lon", sa.Float(), nullable=True))
    # `NOT VALID` + `VALIDATE` acto seguido, la forma de la 0108: las columnas se
    # acaban de crear y valen `NULL` en todas las filas, así que la validación
    # recorre una tabla donde la restricción es trivialmente cierta y toma un
    # `SHARE UPDATE EXCLUSIVE`.
    #
    # Los cuatro rechazan una cifra que ya se ha visto una vez en este producto: un
    # odómetro negativo, una velocidad negativa, y un punto de despegue fuera del
    # planeta —que es lo que un (0, 0) tomado por bueno haría creer que es válido, y
    # por eso el rango se comprueba aunque el (0, 0) lo filtre la ruta—.
    for column, condition in (
        ("travelled_m", "travelled_m >= 0"),
        ("max_speed_kmh", "max_speed_kmh >= 0"),
        ("home_lat", "home_lat BETWEEN -90 AND 90"),
        ("home_lon", "home_lon BETWEEN -180 AND 180"),
    ):
        op.execute(
            f"ALTER TABLE flights ADD CONSTRAINT ck_flights_{column} "
            f"CHECK ({column} IS NULL OR ({condition})) NOT VALID"
        )
        op.execute(f"ALTER TABLE flights VALIDATE CONSTRAINT ck_flights_{column}")
    # El índice que faltaba (58b). `flights` tiene índice por `tenant_id` desde la
    # 0010 y ninguno que lleve la fecha, así que «los vuelos de este estudio en este
    # mes» ordena en memoria después de leerlos todos.
    op.create_index("ix_flights_tenant_flown_on", "flights", ["tenant_id", "flown_on"])

    # --- 7 · Lo que necesita la 59b -----------------------------------------
    op.create_table(
        _SHARES,
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column("tenant_id", sa.Text(), nullable=False),
        sa.Column("flight_id", UUID(as_uuid=True), nullable=False),
        # El `sha256` en hexadecimal, nunca el token. Único: dos enlaces no pueden
        # resolver al mismo sitio, y es además lo que hace que la definidora no pueda
        # enumerar — sin el hash exacto no hay fila.
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("includes_pilot", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("includes_photos", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["organization.id"], ondelete="CASCADE", name="fk_flight_shares_tenant"
        ),
        # Compuesta, y `CASCADE` esta vez: un enlace a un vuelo que ya no existe no es
        # un dato que haya que conservar, es una puerta a un 404. Lo contrario de
        # `occurrences.flight_id`, y la diferencia es de quién es el dato.
        sa.ForeignKeyConstraint(
            ["flight_id", "tenant_id"],
            ["flights.id", "flights.tenant_id"],
            ondelete="CASCADE",
            name="fk_flight_shares_flight",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["user.id"], ondelete="SET NULL", name="fk_flight_shares_author"
        ),
        sa.UniqueConstraint("token_hash", name="uq_flight_shares_token"),
    )
    op.create_index("ix_flight_shares_flight", _SHARES, ["tenant_id", "flight_id"])
    op.execute(f"ALTER TABLE {_SHARES} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {_SHARES} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY {_SHARES}_tenant_isolation ON public.{_SHARES} FOR ALL "
        "USING (tenant_id = public.app_current_tenant()) "
        "WITH CHECK (tenant_id = public.app_current_tenant())"
    )
    # La política de plataforma, `TO` el dueño y solo de `SELECT`: es lo que la
    # definidora enciende, y sin ella el interruptor no abriría nada (0105). De
    # lectura y nada más — nadie tiene que poder ESCRIBIR un enlace sin ser el
    # estudio.
    owner_role = conn.execute(sa.text("SELECT current_user")).scalar_one()
    op.execute(
        f"CREATE POLICY {_SHARES}_platform_read ON public.{_SHARES} FOR SELECT "
        f'TO "{owner_role}" USING (public.app_platform_read())'
    )
    # **`sha256()` del núcleo y NO `pgcrypto.digest()`**, que es lo primero que se
    # escribió. PostgreSQL trae `sha256(bytea)` desde la 11 y esta base es la 18, así
    # que la extensión no aporta nada y sí una dependencia de despliegue: una
    # definidora que necesitara `pgcrypto` fallaría en la PRIMERA llamada —o sea en la
    # petición de un desconocido— en cualquier entorno donde no estuviera instalada.
    # El hash que produce es el mismo que `auth.hash_token`, que es lo que hace que la
    # ruta pueda guardar el suyo en Python y esto encontrarlo.
    #
    # Y va SIN cualificar aunque la función lleve `search_path = ''`: `pg_catalog` se
    # busca siempre, esté o no en el camino, así que `sha256` resuelve y
    # `public.sha256` NO existe — que es como se descubrió, con un
    # `UndefinedFunctionError` en la comprobación 6 de esta misma migración.
    op.execute(_SHARE_FUNCTION)
    op.execute("REVOKE ALL ON FUNCTION app_flight_share_by_token(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION app_flight_share_by_token(text) TO {_APP_ROLE}")

    # --- Lo que se lee DE VUELTA --------------------------------------------
    #
    # Seis comprobaciones porque contestan seis preguntas distintas, y una migración
    # que solo comprueba que no ha levantado no comprueba nada (0095, 0098, 0104,
    # 0105, 0107, 0108).

    # 1 · `FORCE` en las dos tablas nuevas.
    for table in (_OCCURRENCES, _SHARES):
        forced = conn.execute(
            sa.text("SELECT relforcerowsecurity FROM pg_class WHERE relname = :t"), {"t": table}
        ).scalar_one()
        if not forced:
            raise RuntimeError(
                f"{table} no salió FORCE. Sin FORCE el DUEÑO se salta las políticas, y el "
                "dueño es el worker y el panel."
            )

    # 2 · Que la política CUBRA lo que el rol puede intentar (issue #211).
    for table in (_OCCURRENCES, _SHARES):
        for operation in _OPERATIONS:
            has_grant = conn.execute(
                sa.text("SELECT has_any_column_privilege(:r, :t, :op)")
                if operation != "DELETE"
                else sa.text("SELECT has_table_privilege(:r, :t, :op)"),
                {"r": _APP_ROLE, "t": table, "op": operation},
            ).scalar_one()
            applicable = conn.execute(
                sa.text(
                    "SELECT count(*) FROM pg_policies WHERE tablename = :t "
                    "AND permissive = 'PERMISSIVE' AND cmd IN ('ALL', :op)"
                ),
                {"t": table, "op": operation},
            ).scalar_one()
            if has_grant and not applicable:
                raise RuntimeError(
                    f"{_APP_ROLE} tiene {operation} sobre {table} y ninguna política "
                    "permisiva puede casarlo: PostgreSQL contestaría cero filas y ningún "
                    "error, con la fila delante de la consulta (issue #211)."
                )

    # 3 · **Que NINGUNA función del catálogo nombre `occurrences`.** El §3.3 del
    #     dossier lo pide explícitamente y es lo que impide que el panel de
    #     plataforma llegue algún día a un parte. Se comprueba aquí además de en el
    #     test porque una migración posterior podría añadirla sin que nadie corra la
    #     suite antes de desplegar.
    naming = (
        conn.execute(
            sa.text(
                "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'public' AND p.prokind = 'f' "
                "AND pg_get_functiondef(p.oid) ILIKE '%occurrences%' "
                "AND p.proname <> 'app_occurrence_handler'"
            )
        )
        .scalars()
        .all()
    )
    if naming:
        raise RuntimeError(
            f"estas funciones nombran `occurrences`: {naming}. El artículo 15.2 del "
            "376/2014 acota el uso de estos datos a la seguridad aérea, y una definidora "
            "es un camino para pasearse por los partes de un cliente."
        )

    # 4 · Que el rol pueda escribir las CUATRO columnas nuevas de `flights`. La
    #     comprobación de la 0108, por el mismo motivo: la 0105 dejó
    #     `flight_import_jobs` con permisos por COLUMNA, y un `GRANT` por columna no
    #     se estira a una columna que llega después. `flights` no está en ese régimen
    #     y eso es justo lo que hay que comprobar en vez de suponer.
    #     **Y `tenant_settings` SÍ está en ese régimen, medido.** No tiene `UPDATE`
    #     de tabla: tiene treinta y una columnas concedidas una a una. Sin el
    #     `GRANT` de arriba, nombrar al gestor contesta `permission denied` en la
    #     petición de un owner. Por eso las dos tablas se comprueban juntas.
    for table, column in (
        *(("flights", c) for c in _FLIGHT_COLUMNS),
        ("tenant_settings", "occurrence_handler_user_id"),
    ):
        allowed = conn.execute(
            sa.text("SELECT has_column_privilege(:r, :t, :c, 'UPDATE')"),
            {"r": _APP_ROLE, "t": table, "c": column},
        ).scalar_one()
        if not allowed:
            raise RuntimeError(
                f"{_APP_ROLE} no puede UPDATE {table}.{column}. Un GRANT por columna no se "
                "estira a una columna nueva, y el síntoma es un `permission denied` en la "
                "petición de una persona, no en esta migración."
            )

    # 5 · Que los `CHECK` de `occurrences` MUERDAN, y que muerda EL QUE SE ESPERA.
    #
    #     **Y la sonda fija `app.tenant_id` antes de insertar.** Es la trampa que la
    #     0107 midió en stg el 2026-09-09: el rol de migración del clúster es
    #     `NOSUPERUSER NOBYPASSRLS`, la tabla es `FORCE`, y sin contexto de tenant el
    #     `INSERT` rebota contra la POLÍTICA y no contra el `CHECK` — o sea la sonda
    #     pasaría por el motivo equivocado y no comprobaría nada. `set_config(...,
    #     true)` es local a la transacción, así que no se escapa nada.
    #
    #     La política de INSERT exige además `created_by = app_current_user()`, así
    #     que la sonda fija también `app.user_id`. Sin eso el rebote volvería a ser de
    #     la política.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', 'sonda-0109', true)"))
    conn.execute(sa.text("SELECT set_config('app.user_id', 'sonda-0109-user', true)"))
    probes = (
        ("section", "'NO_EXISTE'", "ck_occurrences_section", "con una sección inventada"),
        ("occurrence_class", "'GRAVE'", "ck_occurrences_class", "con una clase inventada"),
        ("flight_phase", "'CRUISE'", "ck_occurrences_phase", "con una fase que no es nuestra"),
        ("injuries_serious", "-1", "ck_occurrences_injuries", "con heridos negativos"),
    )
    base = {
        "tenant_id": "'sonda-0109'",
        "created_by": "'sonda-0109-user'",
        "occurred_at": "now()",
        "place": "'sonda'",
        "title": "'sonda'",
        "section": "'AIR_OPS'",
        "narrative_private": "'sonda'",
    }
    for column, bad, expected, why in probes:
        values = {**base, column: bad}
        try:
            with conn.begin_nested():
                conn.execute(
                    sa.text(
                        f"INSERT INTO {_OCCURRENCES} ({', '.join(values)}) "
                        f"VALUES ({', '.join(values.values())})"
                    )
                )
        except sa.exc.IntegrityError as exc:
            if "row-level security" in str(exc):
                raise RuntimeError(
                    f"la sonda {why} no llegó al CHECK: la rechazó la RLS. Falta el contexto "
                    "de tenant/usuario que se fija justo antes de estas sondas."
                ) from exc
            if expected not in str(exc):
                raise RuntimeError(
                    f"un parte {why} fue rechazado, pero NO por {expected}: {str(exc)[:200]}. "
                    "Una sonda que pasa por el motivo equivocado deja la restricción sin "
                    "comprobar."
                ) from exc
            continue
        raise RuntimeError(f"un parte {why} entró en {_OCCURRENCES}: el CHECK no muerde.")

    # 6 · Que la definidora del enlace conteste NADA a un token que no existe, y que
    #     no reviente al hacerlo. Es la única de las tres funciones que se llama sin
    #     contexto de tenant, así que es la única cuya ausencia de contexto hay que
    #     probar: si `pgcrypto` no estuviera, o si el interruptor no encendiera nada,
    #     esto se ve AQUÍ y no en la primera petición de un desconocido.
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    empty = conn.execute(
        sa.text("SELECT count(*) FROM app_flight_share_by_token('no-existe-0109')")
    ).scalar_one()
    if empty:
        raise RuntimeError(
            "app_flight_share_by_token contestó algo a un token inventado. Sin el hash "
            "exacto no puede haber fila, y que la haya es una puerta abierta."
        )
    left_on = conn.execute(sa.text("SELECT current_setting('app.platform', true)")).scalar_one()
    if left_on == "on":
        raise RuntimeError(
            "app_flight_share_by_token dejó `app.platform` encendido. El interruptor de la "
            "0052 abre todas las políticas de plataforma de la sesión, así que dejarlo "
            "puesto convierte una ruta pública en un pase para el resto de la petición."
        )

    print(
        f"0109 · {_OCCURRENCES} FORCE con 4 políticas (leer=tenant, escribir=autor o gestor) "
        f"y SIN camino de plataforma; {len(KINDS)} tipos de documento con el CHECK validado; "
        f"{_SHARES} FORCE con su definidora por token; flights gana "
        f"{len(_FLIGHT_COLUMNS)} columnas e ix_flights_tenant_flown_on; las cuatro sondas "
        "del CHECK muerden y el token inventado contesta cero filas."
    )


def downgrade() -> None:
    """Deshace la F1. **Los partes se van con la tabla y no vuelven.**

    Escrito aquí y no solo en la cabecera, la honestidad del `downgrade` de la 0076:
    bajar esta migración BORRA los partes de suceso, que es el registro que el
    operador tiene que conservar tres años. No hay copia en ninguna otra tabla.
    """
    op.execute("DROP FUNCTION IF EXISTS app_flight_share_by_token(text)")
    op.execute("DROP FUNCTION IF EXISTS app_notify_occurrence_handler(text, text, text, text)")
    op.drop_table(_SHARES)

    op.drop_index("ix_flights_tenant_flown_on", table_name="flights")
    for column in _FLIGHT_COLUMNS:
        op.execute(f"ALTER TABLE flights DROP CONSTRAINT IF EXISTS ck_flights_{column}")
        op.drop_column("flights", column)

    # La tabla se lleva sus políticas, sus índices y sus `CHECK`.
    op.drop_table(_OCCURRENCES)
    # Y la función DESPUÉS de la tabla: una política la nombra, así que dejarla caer
    # antes daría un error de dependencia.
    op.execute("DROP FUNCTION IF EXISTS app_occurrence_handler()")

    op.drop_constraint(
        "fk_tenant_settings_occurrence_handler", "tenant_settings", type_="foreignkey"
    )
    op.drop_column("tenant_settings", "occurrence_handler_user_id")

    op.execute(f'ALTER TABLE "documents" DROP CONSTRAINT IF EXISTS {_DOCUMENT_KIND_CHECK}')
    op.execute(
        f'ALTER TABLE "documents" ADD CONSTRAINT {_DOCUMENT_KIND_CHECK} '
        f"CHECK (kind IN ({_quoted(tuple(k for k in KINDS if k != 'JUST_CULTURE_POLICY'))})) "
        "NOT VALID"
    )
