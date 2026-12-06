# SPDX-License-Identifier: AGPL-3.0-or-later
"""La comunidad de spots: el mapa que construyen los usuarios.

## Una TERCERA clase de dato

Hasta aquí el esquema tenía dos figuras:

  - **dato de tenant** — `tenant_id` + RLS, aislado hasta la paranoia
  - **dato de referencia** — `permit_rules`, `protected_areas`, `studio_invite`:
    una copia compartida, el rol dueño escribe y `aerset_app` solo lee

Un spot no es ninguna de las dos. Lo **escribe un usuario cualquiera** y lo **lee
todo el mundo**, incluido quien no ha iniciado sesión. Es dato *comunitario*, y
por eso estas tablas no llevan `tenant_id`: colgarlas de un tenant significaría
que el spot que sube alguien desde su cuenta gratuita es invisible para el resto,
que es exactamente lo contrario de lo que las hace valer.

La frontera se mueve del tenant al AUTOR: `app_current_user()` en vez de
`app_current_tenant()`, y las políticas dicen «todos leen lo publicado, cada uno
escribe lo suyo».

## Por qué el veredicto va CONGELADO en la fila

`GET /geo/airspace` pregunta a ENAIRE en vivo por cada punto. Un mapa con
quinientos pines serían quinientas llamadas a un servicio de un tercero cada vez
que alguien mueve el ratón, así que la clasificación se calcula UNA vez —al
crear el spot— y se guarda aquí con su fecha (`classified_at`) y su detalle
(`classification`).

Eso obliga a dos cosas, y las dos son deliberadas:

  1. **La fecha se enseña siempre.** Un spot clasificado hace ocho meses puede
     estar sobre una zona que ya no existe o bajo una que sí. Decir «libre» sin
     decir «según ENAIRE el 4 de agosto de 2026» sería afirmar un hecho legal, y
     este producto no hace eso en ninguna pantalla.
  2. **`desconocido` es un veredicto de primera.** Si ENAIRE no contesta durante
     el alta, la dificultad se queda en `desconocido` y NUNCA en `libre`. Es la
     misma regla fail-closed que `available=False` en el lookup de áreas
     protegidas: un cielo despejado por avería es la única respuesta que no se
     puede dar.

El worker re-clasifica periódicamente, que es justo lo que un dato congelado
necesita para no pudrirse.

## Los puntos son moneda, y se tratan como tal

Los puntos compran créditos del agente, y los créditos cuestan dinero de verdad
en llamadas a Gemini. Así que siguen el precedente de las columnas de plan y
Stripe: **el rol de la aplicación no puede escribirlos**. Ni `point_events` ni
los saldos de `community_profile` admiten DML desde `aerset_app`; el único
camino es `app_award_points()`, SECURITY DEFINER, que apunta el asiento y mueve
el saldo en la misma transacción.

Sin eso, un fallo en el endpoint de alta de spots sería un fallo que reparte
saldo. Con esto, es un fallo que da error.

## Nada de esto borra: se marca

`status` y `verification` en vez de DELETE, igual que `revoked_at` en
`studio_invite`. Un spot retirado por peligroso es precisamente el que querrás
poder mirar dentro de seis meses.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ---------------------------------------------------------------- contexto --
    # El gemelo de `app_current_tenant()` para el dato comunitario. Devuelve NULL
    # cuando no hay sesión, que es el caso NORMAL aquí: el mapa público se sirve
    # sin que nadie haya entrado. Las políticas de abajo están escritas contando
    # con ese NULL.
    op.execute(
        """
        CREATE FUNCTION app_current_user() RETURNS text
        LANGUAGE sql STABLE AS $$
            SELECT nullif(current_setting('app.user_id', true), '')
        $$
        """
    )

    # ------------------------------------------------------------------ spots --
    op.create_table(
        "spots",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        # La URL pública. Se genera del nombre + un sufijo corto, porque dos
        # personas subirán «Puerto de Liencres» y las dos tienen razón.
        sa.Column("slug", sa.Text(), nullable=False, unique=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("notes", sa.Text()),
        # Grados decimales, que es lo que devuelve el mapa y lo que se enseña.
        # La columna espacial de abajo se deriva de estas dos, así que no pueden
        # desincronizarse.
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        # Punto de despegue/aterrizaje, cuando hay uno bueno. NULL = «se puede
        # despegar de muchos puntos», que es una respuesta legítima y no un hueco.
        sa.Column("takeoff_lat", sa.Float()),
        sa.Column("takeoff_lon", sa.Float()),
        sa.Column(
            "takeoff_flags",
            ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("takeoff_notes", sa.Text()),
        sa.Column(
            "created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        # draft · published · hidden · removed. Ver la cabecera: no se borra.
        sa.Column("status", sa.String(16), nullable=False, server_default="published"),
        # unverified · verified · official. Todo nace `unverified` y lo dice en
        # la ficha: la comunidad publica al instante y la revisión va detrás.
        sa.Column("verification", sa.String(16), nullable=False, server_default="unverified"),
        # --- El veredicto congelado (ver cabecera) -------------------------------
        # libre · sencillo · restringido · urbano · desconocido
        sa.Column("difficulty", sa.String(16), nullable=False, server_default="desconocido"),
        sa.Column("classified_at", sa.DateTime(timezone=True)),
        # El detalle que sostiene el veredicto: zonas UAS que contienen el punto,
        # áreas protegidas, aeródromo más cercano y su distancia, elevación. Se
        # guarda entero para poder ENSEÑAR por qué, no solo el color del pin.
        sa.Column("classification", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        # --- Taxonomía (vocabularios en aerset_domain.spots) -------------------
        sa.Column(
            "environment", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        sa.Column(
            "drone_types", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        sa.Column(
            "obstacles", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        sa.Column(
            "cautions", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        sa.Column(
            "best_time", ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")
        ),
        # --- Contadores denormalizados ------------------------------------------
        # La media se recalcula al votar. Sin esto, pintar el mapa exigiría un
        # agregado por cada pin.
        sa.Column("rating_avg", sa.Numeric(3, 2)),
        sa.Column("rating_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    # La columna espacial, DERIVADA de lat/lon y no paralela a ellas.
    #
    # `ST_MakePoint(lon, lat)` — longitud PRIMERO. Es el orden que espera PostGIS
    # y el contrario al que se dice en voz alta. Invertirlo no da error: coloca el
    # punto en otro continente y las consultas por radio devuelven cero filas sin
    # quejarse. Ya pasó una vez con el importador de MITECO (ver 0002 y el test
    # que fija lugares reales con respuesta conocida).
    #
    # `geography` y no `geometry`: ST_DWithin sobre geography mide en METROS, que
    # es como se pregunta «spots a 30 km de mi ciudad». Sobre geometry mediría en
    # grados, y un grado no es una distancia.
    op.execute(
        """
        ALTER TABLE spots ADD COLUMN geog geography(Point, 4326)
        GENERATED ALWAYS AS (
            ST_SetSRID(ST_MakePoint(lon, lat), 4326)::geography
        ) STORED
        """
    )
    op.execute("CREATE INDEX ix_spots_geog ON spots USING GIST (geog)")
    # El mapa pide siempre lo mismo: lo publicado dentro de un rectángulo.
    op.execute("CREATE INDEX ix_spots_publicados ON spots (status) WHERE status = 'published'")
    op.create_index("ix_spots_created_by", "spots", ["created_by"])
    op.execute("CREATE INDEX ix_spots_environment ON spots USING GIN (environment)")
    op.execute("CREATE INDEX ix_spots_drone_types ON spots USING GIN (drone_types)")

    # ------------------------------------------------------------------ fotos --
    op.create_table(
        "spot_photos",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "spot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("spots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # photo · panorama · enaire. La captura de ENAIRE es su propia clase
        # porque documenta el estado del espacio aéreo el día que alguien voló:
        # es prueba, no ilustración.
        sa.Column("kind", sa.String(16), nullable=False, server_default="photo"),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("caption", sa.Text()),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_spot_photos_spot", "spot_photos", ["spot_id", "position"])

    # --------------------------------------------------------------- opiniones --
    op.create_table(
        "spot_ratings",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "spot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("spots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("comment", sa.Text()),
        # Si voló ahí de verdad y cuándo. Una opinión de quien estuvo vale otra
        # cosa que una de quien lo vio en el mapa, y la ficha lo distingue.
        sa.Column("flew_on", sa.Date()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_spot_ratings_rango"),
        sa.UniqueConstraint("spot_id", "user_id", name="uq_spot_ratings_una_por_persona"),
    )

    # -------------------------------------------------------------- denuncias --
    op.create_table(
        "spot_reports",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "spot_id",
            UUID(as_uuid=True),
            sa.ForeignKey("spots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="SET NULL")),
        # peligroso · ilegal · inexacto · duplicado · spam · otro
        sa.Column("reason", sa.String(24), nullable=False),
        sa.Column("detail", sa.Text()),
        # open · resolved · dismissed
        sa.Column("status", sa.String(16), nullable=False, server_default="open"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute(
        "CREATE INDEX ix_spot_reports_abiertas ON spot_reports (spot_id) WHERE status = 'open'"
    )

    # ---------------------------------------------------------------- perfil ---
    # El perfil COMUNITARIO, que no es el perfil de tenant. Una persona con tres
    # organizaciones tiene un solo historial de aportaciones.
    op.create_table(
        "community_profile",
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
        ),
        # Cómo firma sus spots. Separado del nombre de la cuenta a propósito:
        # el nombre real de Google no tiene por qué acabar en un mapa público.
        sa.Column("display_name", sa.Text()),
        sa.Column("points_total", sa.Integer(), nullable=False, server_default="0"),
        # Saldo de créditos del agente ganados aportando. Se gasta preguntando.
        sa.Column("credits_balance", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    # El libro mayor. Cada punto que existe tiene aquí su asiento y su motivo, de
    # modo que un saldo raro siempre se puede explicar sumando.
    op.create_table(
        "point_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True, server_default=sa.text("uuidv7()")),
        sa.Column(
            "user_id", sa.Text(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        # spot_created · spot_verified · rating_given · photo_added · …
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("credits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("spot_id", UUID(as_uuid=True), sa.ForeignKey("spots.id", ondelete="SET NULL")),
        sa.Column("note", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index("ix_point_events_user", "point_events", ["user_id", "created_at"])
    # Idempotencia de los hitos que solo se cobran una vez: «el spot X ya pagó».
    op.execute(
        """
        CREATE UNIQUE INDEX ux_point_events_hito_por_spot
        ON point_events (user_id, kind, spot_id)
        WHERE spot_id IS NOT NULL
        """
    )

    # ------------------------------------------------------------------- RLS ---
    # `spots`: lo publicado lo ve cualquiera —incluido quien no ha entrado, que es
    # el caso normal del mapa público— y cada cual ve además lo suyo aunque esté
    # oculto o en borrador. Escribir, solo lo propio.
    op.execute("ALTER TABLE spots ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE spots FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY spots_lectura ON spots FOR SELECT
        USING (status = 'published' OR created_by = app_current_user())
        """
    )
    op.execute(
        """
        CREATE POLICY spots_alta ON spots FOR INSERT
        WITH CHECK (created_by = app_current_user())
        """
    )
    op.execute(
        """
        CREATE POLICY spots_edicion ON spots FOR UPDATE
        USING (created_by = app_current_user())
        WITH CHECK (created_by = app_current_user())
        """
    )

    for tabla, columna in (("spot_photos", "created_by"), ("spot_ratings", "user_id")):
        op.execute(f"ALTER TABLE {tabla} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {tabla} FORCE ROW LEVEL SECURITY")
        # Se leen junto a la ficha del spot, que ya decide su propia visibilidad.
        op.execute(f"CREATE POLICY {tabla}_lectura ON {tabla} FOR SELECT USING (true)")
        op.execute(
            f"""
            CREATE POLICY {tabla}_escritura ON {tabla} FOR ALL
            USING ({columna} = app_current_user())
            WITH CHECK ({columna} = app_current_user())
            """
        )

    # Las denuncias las escribe cualquiera y NO las lee nadie salvo el rol dueño:
    # quien denuncia un spot no tiene por qué quedar expuesto ante su autor.
    op.execute("ALTER TABLE spot_reports ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE spot_reports FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY spot_reports_alta ON spot_reports FOR INSERT
        WITH CHECK (user_id = app_current_user())
        """
    )
    op.execute(
        """
        CREATE POLICY spot_reports_propias ON spot_reports FOR SELECT
        USING (user_id = app_current_user())
        """
    )

    # El perfil es público en lo que se enseña (quién firma un spot) y solo suyo
    # en lo que se cambia.
    op.execute("ALTER TABLE community_profile ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE community_profile FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY community_profile_lectura ON community_profile FOR SELECT USING (true)"
    )
    op.execute(
        """
        CREATE POLICY community_profile_propio ON community_profile FOR UPDATE
        USING (user_id = app_current_user())
        WITH CHECK (user_id = app_current_user())
        """
    )
    op.execute(
        """
        CREATE POLICY community_profile_alta ON community_profile FOR INSERT
        WITH CHECK (user_id = app_current_user())
        """
    )

    op.execute("ALTER TABLE point_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE point_events FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY point_events_propios ON point_events FOR SELECT
        USING (user_id = app_current_user())
        """
    )

    # ------------------------------------------------------- puntos = moneda ---
    # Ver la cabecera. La 0026 dejó `ALTER DEFAULT PRIVILEGES` dando DML completo
    # sobre toda tabla nueva, así que sin estos REVOKE el endpoint de alta de
    # spots podría repartir saldo con un UPDATE suelto.
    op.execute("REVOKE INSERT, UPDATE, DELETE ON point_events FROM aerset_app")
    # Y aquí va la trampa que costó una prueba de escalada durante el desarrollo.
    #
    # Lo natural es escribir `REVOKE UPDATE (points_total, credits_balance)` y
    # darlo por hecho. **No hace nada.** En PostgreSQL un permiso por columna no
    # RESTA de un permiso de tabla: si el rol tiene UPDATE sobre la tabla entera
    # —y lo tiene, porque la 0026 lo concede por defecto a toda tabla nueva—
    # sigue pudiendo escribir cualquier columna. El REVOKE por columna se ejecuta
    # sin error y sin efecto, que es la peor combinación posible.
    #
    # Medido: con el REVOKE por columna puesto, `UPDATE community_profile SET
    # credits_balance = 999999` desde `aerset_app` devolvía `UPDATE 1`.
    #
    # La forma que sí funciona es la de `tenant_settings` en la 0001: quitar el
    # UPDATE de la tabla y volver a darlo SOLO sobre las columnas inocentes.
    op.execute("REVOKE UPDATE ON community_profile FROM aerset_app")
    op.execute("GRANT UPDATE (display_name, updated_at) ON community_profile TO aerset_app")

    # El único camino. Apunta el asiento y mueve el saldo en la misma
    # transacción, y no hace nada si el hito ya se pagó — el índice único de
    # arriba convierte «premiar dos veces» en `ON CONFLICT DO NOTHING` en vez de
    # en saldo duplicado.
    op.execute(
        """
        CREATE FUNCTION app_award_points(
            p_user_id text,
            p_kind text,
            p_points integer,
            p_credits integer DEFAULT 0,
            p_spot_id uuid DEFAULT NULL,
            p_note text DEFAULT NULL
        ) RETURNS integer
        LANGUAGE plpgsql SECURITY DEFINER AS $$
        DECLARE
            v_insertadas integer;
        BEGIN
            INSERT INTO point_events (user_id, kind, points, credits, spot_id, note)
            VALUES (p_user_id, p_kind, p_points, p_credits, p_spot_id, p_note)
            ON CONFLICT DO NOTHING;

            GET DIAGNOSTICS v_insertadas = ROW_COUNT;
            IF v_insertadas = 0 THEN
                RETURN 0;
            END IF;

            INSERT INTO community_profile (user_id, points_total, credits_balance)
            VALUES (p_user_id, p_points, p_credits)
            ON CONFLICT (user_id) DO UPDATE SET
                points_total = community_profile.points_total + EXCLUDED.points_total,
                credits_balance = community_profile.credits_balance + EXCLUDED.credits_balance,
                updated_at = now();

            RETURN v_insertadas;
        END;
        $$
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION app_award_points TO aerset_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS app_award_points")
    op.drop_table("point_events")
    op.drop_table("community_profile")
    op.drop_table("spot_reports")
    op.drop_table("spot_ratings")
    op.drop_table("spot_photos")
    op.drop_table("spots")
    op.execute("DROP FUNCTION IF EXISTS app_current_user")
