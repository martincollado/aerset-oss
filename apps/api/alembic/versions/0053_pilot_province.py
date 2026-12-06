# SPDX-License-Identifier: AGPL-3.0-or-later
"""La provincia del piloto, que el MIR pide y nosotros no guardábamos.

## Por qué faltaba y por qué se nota ahora

El bloque de OPERADOR tiene dirección, provincia, localidad y código postal desde
el esquema inicial. El de PILOTO tiene doce campos y **ninguno es una dirección**:
documento, nombre, teléfono, correo, certificados y seguro. Nadie lo echó de menos
mientras el formulario se rellenaba a mano.

Se nota ahora porque la extensión enseña la diferencia: en la pestaña de Actividad,
la Provincia del piloto se queda en `--Seleccionar--` y no hay nada que mandarle,
mientras que la del operador sí tiene dato. Dos huecos con la misma pinta en
pantalla y causas distintas — uno era código sin escribir, este es una columna que
no existe.

## Provincia sí, localidad no

Se añade **solo** la provincia, y no por prisa.

La Localidad del MIR es una **cascada**: su desplegable trae una única opción
—`--Seleccionar--`— hasta que se elige Provincia, y entonces PrimeFaces la puebla
por AJAX. Comprobado en el formulario en vivo (2026-08-10): 53 opciones en
Provincia y 1 en Localidad.

Rellenarla desde la extensión exigiría disparar un `change` sobre Provincia, y ese
evento es justo lo que la extensión evita a conciencia: PrimeFaces responde
repintando el panel del servidor y **borra los campos que se acaban de escribir**.
Ninguno de los dos es obligatorio en el MIR (no llevan asterisco), así que pagar
ese riesgo por un campo opcional no sale a cuenta.

Y una columna que nada escribe es peor que no tenerla: `pil_city` habría quedado
siempre vacía, apareciendo en el formulario del studio como un campo que no sirve
para nada. El día que se resuelva la cascada, se añade entonces.

## Texto libre, como `op_province`, y con una trampa anotada

Es texto libre por coherencia con el campo del operador, que ya lo es. Pero
conviene saber lo que eso cuesta: la extensión casa este valor con el TEXTO de la
opción del formulario del MIR, así que «Cantabria» entra y «Santander» no.

**Y ojo con confundir dos vocabularios que se parecen.** `SPAIN_REGIONS`
(`apps/web/src/lib/forms.ts`) son las **19 comunidades autónomas** en forma larga
del INE, y existe para casar con el desplegable de CC.AA. del MIR, que tiene 19
opciones. El de Provincia tiene **53**, que es otra cosa. Reutilizar aquí esa lista
llenaría el campo de valores que ese desplegable no contiene.

Mientras siga siendo texto libre, un valor que no case tiene que ser VISIBLE: la
extensión avisa de la provincia que no ha podido seleccionar en vez de dejarla en
blanco sin decir nada. Un desplegable con las 53 lo resolvería de raíz, y esa lista
todavía no está en el repositorio.
"""

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Mismo tipo y longitud que `op_province`: es el mismo dato para otra persona,
    # y un `String(120)` aquí contra un `String(100)` allí sería una diferencia sin
    # motivo que alguien tendría que averiguar más adelante.
    op.add_column("tenant_settings", sa.Column("pil_province", sa.String(100)))

    # Sin esta línea la columna es de SOLO LECTURA para la aplicación.
    #
    # `tenant_settings` no tiene UPDATE de tabla para `aerset_app`: solo INSERT,
    # SELECT y DELETE, más una lista cerrada de columnas con UPDATE — treinta
    # ahora mismo. Ese diseño es deliberado, es lo que impide que un fallo en un
    # endpoint de ajustes se ascienda el plan o se reescriba lo de Stripe.
    #
    # Y tiene una consecuencia que ya ha mordido dos veces (0029 → 0037):
    # **una columna nueva NO hereda un permiso por columna.** `GRANT UPDATE (a, b)`
    # es una lista, no una regla. La columna se crea, el ALTER pasa sin una queja,
    # y el fallo aparece más tarde y en otro sitio.
    #
    # Aquí se vio así, en local, guardando el formulario del MIR:
    #
    #     ProgrammingError: InsufficientPrivilegeError:
    #     permission denied for table tenant_settings
    #
    # Y es importante que rompa TODA la sentencia: el UPDATE lleva las demás
    # columnas del bloque, así que sin el GRANT no es que la provincia se pierda
    # —es que deja de guardarse el formulario entero—. Al menos falla a gritos.
    op.execute("GRANT UPDATE (pil_province) ON tenant_settings TO aerset_app")


def downgrade() -> None:
    # El permiso se va con la columna: un GRANT por columna no sobrevive a su
    # `DROP COLUMN`, así que no hace falta revocarlo antes.
    op.drop_column("tenant_settings", "pil_province")
