# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retirar un spot propio: la política de DELETE que la 0029 no escribió.

## El permiso estaba y la política no, que es la peor de las dos mitades

La 0029 escribió tres políticas sobre `spots` —`spots_lectura`, `spots_alta` y
`spots_edicion`— y ninguna para `DELETE`. El `GRANT`, en cambio, sí estaba: lo
reparte la 0026 con su `ALTER DEFAULT PRIVILEGES` sobre toda tabla nueva.
Medido contra la base local el 2026-08-13 con el rol `aerset_app` y
`app.user_id` puesto al AUTOR del spot::

    DELETE FROM spots WHERE id = '…'   →   DELETE 0

Sin error, sin aviso y con la fila delante. O sea la forma de fallo que este
repositorio lleva escrita siete veces: **una operación permitida por el `GRANT`
y negada por la RLS no falla, contesta cero**. Una ruta de borrado escrita sin
esta migración habría devuelto 204 sin borrar nada.

La cabecera de la 0029 decía «Nada de esto borra: se marca», y eso sigue siendo
cierto para lo que retira la PLATAFORMA: un spot denunciado por peligroso se
oculta (`status`) precisamente para poder mirarlo dentro de seis meses. Lo que
esta migración abre es lo otro, que no existía por ningún camino: **quien lo
subió puede retirarlo**. La frontera es la misma que la de editar, escrita con
la misma expresión, así que no hay una segunda idea de «tuyo».

## Lo que se lleva por delante, medido y no supuesto

Con la política puesta, `DELETE FROM spots` desde el rol de la aplicación deja
esto (mismo ensayo, 2026-08-13, un spot con dos fotos —una de otra persona—, un
track ajeno, una reseña ajena y una denuncia)::

    spot_photos   2 → 0      spot_ratings  1 → 0
    spot_tracks   1 → 0      spot_reports  1 → 0
    point_events  2 → 2      puntos 30 → 30      saldo 30 → 30

Las cuatro primeras son `ON DELETE CASCADE` desde la 0029/0032/0034, y **una
cascada no pasa por la RLS** (medido en la 0039), así que se llevan también lo
que escribió OTRA persona aunque su política de escritura diga lo contrario. Es
lo correcto y hay que decirlo en voz alta: una reseña es sobre un sitio, y una
fila que apunta a un sitio que ya no existe no es un recuerdo, es un puntero
roto. Lo que la cascada NO puede arreglar son los bytes del bucket — las fotos
y los tracks tienen su objeto fuera de la base—, así que quien borra tiene que
recogerlos ANTES y borrarlos DESPUÉS del `commit`, exactamente como
`app_delete_account()` (0069). Eso vive en `routes/spots.py::delete_spot`.

`point_events.spot_id` es `ON DELETE SET NULL` desde la 0029 y **eso es lo que
hace que esta migración no necesite tocar el libro mayor**. La promesa de aquella
cabecera —«un saldo raro siempre se puede explicar sumando»— sobreviviría a
cualquier otra cosa menos a borrar el asiento. Los puntos ya pagados se quedan.

## Y por eso NO hay aquí ningún `UPDATE` sobre `point_events`

La tentación es escribir el nombre del spot borrado en `note` para que el
historial siga diciendo de dónde salieron esos puntos. No se hace, y el motivo
es de permisos y no de gusto: la 0029 hizo `REVOKE INSERT, UPDATE, DELETE ON
point_events FROM aerset_app` porque los puntos son moneda, y `point_events`
no tiene HOY ninguna política de `UPDATE` —ni para el rol de la aplicación ni
para el dueño bajo `FORCE`—, así que reescribir un asiento exigiría inventar un
camino de escritura sobre el libro mayor para poner una etiqueta. El asiento ya
lo dice sin escribir nada: su `kind` cuelga de un spot y su `spot_id` es nulo.
Quien lo traduce a palabras es `PointEventOut.spot_removed`, en la ruta.

## Lo que esto SÍ abre, escrito porque es real

Subir un spot paga 25 puntos con una clave de idempotencia `(user_id, kind,
spot_id)` cuyo índice único es **parcial** (`WHERE spot_id IS NOT NULL`), así
que al poner el `spot_id` a nulo la clave se libera: subir y retirar en bucle
suma puntos sin dejar nada en el mapa. Se acepta a sabiendas, y el argumento no
es nuevo: desde la #77 los puntos **no se canjean por nada** —lo dice la
cabecera de `aerset_domain.spots`, «acumularlos deja de ser rentable y
falsearlos deja de tener premio»—, así que lo único inflable es un nivel en una
página que su dueño enciende. La alternativa —retirar los puntos al borrar— es
justo lo que la 0079 se negó a hacer con los créditos y por el mismo motivo: el
libro mayor es historia. Si algún día un nivel abre una puerta, esto deja de ser
aceptable y la salida es un asiento de cierre como `credits_retired`, nunca un
`DELETE`.

## No es un `TRUNCATE` ni un `NO FORCE`: no hace falta

La 0076 tuvo que levantar `FORCE` para borrar porque borraba ELLA, como dueño y
sin contexto. Aquí no se borra ninguna fila: se añade una política y quien borra
es la aplicación, con su `app.user_id` puesto. `CREATE POLICY` toma un
`ACCESS EXCLUSIVE` sobre `spots` durante lo que tarda en escribirse el catálogo.
"""

from alembic import op

revision = "0081"
down_revision = "0080"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # La MISMA expresión que `spots_edicion`, palabra por palabra. Dos formas de
    # decir «tuyo» sobre la misma tabla se separan el día que una se toque.
    op.execute(
        """
        CREATE POLICY spots_borrado ON spots FOR DELETE
        USING (created_by = app_current_user())
        """
    )


def downgrade() -> None:
    # Bajar deja la ruta de borrado contestando 404 a todo el mundo: el `DELETE`
    # vuelve a llevarse cero filas y `RETURNING` no devuelve ninguna. Ruidoso
    # por el lado bueno — nadie cree haber borrado algo que sigue ahí.
    op.execute("DROP POLICY IF EXISTS spots_borrado ON spots")
