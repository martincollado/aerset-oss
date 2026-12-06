# SPDX-License-Identifier: AGPL-3.0-or-later
"""El vocabulario de la difusión dice lo mismo en el dominio y en la migración.

Una migración NO importa del dominio —la regla que la 0108 escribió con
`TAG_PATTERN` y que la 0084 ya paga con el vocabulario de las preguntas de un
clic— así que `AUDIENCES` y las severidades están escritas DOS veces: en
`aerset_domain.announcements` y en el `CHECK` de la 0136. Dos copias de un
vocabulario se separan, y la forma de separarse aquí es de las caras: un público
nuevo en el dominio y no en el `CHECK` es un desplegable que ofrece una opción
que la base rechaza —el fallo exacto que `test_van_westendorp_survey.py` existe
para evitar— y al revés es una rama de la definidora que nadie puede alcanzar.

Se lee la migración con `ast` y no importándola: un fichero de Alembic no es un
módulo que se pueda importar sin su entorno, y lo que hace falta de él son dos
literales.
"""

from __future__ import annotations

import ast
from pathlib import Path

from aerset_domain.announcements import AUDIENCES, NOTICE_KIND, SEVERITIES
from aerset_domain.messages import CATALOGUE
from aerset_domain.notices import MAILED_KINDS, OWN_MAIL_KINDS

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = ROOT / "apps/api/alembic/versions/0136_the_panel_broadcasts_one_announcement.py"


def _literal(name: str) -> tuple[str, ...]:
    """El valor de una asignación de módulo de la 0136, leído del árbol."""
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return tuple(ast.literal_eval(node.value))
    raise AssertionError(f"la 0136 ya no declara {name}")


def test_the_audiences_are_the_same_in_the_domain_and_in_the_check():
    assert set(_literal("_AUDIENCES")) == set(AUDIENCES)


def test_the_severities_are_the_same_in_the_domain_and_in_the_check():
    assert set(_literal("_SEVERITIES")) == set(SEVERITIES)


def test_every_audience_carries_its_reason():
    """Un valor sin motivo es un valor que nadie ha decidido."""
    assert all(reason.strip() for reason in AUDIENCES.values())


def test_the_announcement_kind_leaves_by_mail_and_is_not_one_that_writes_its_own():
    """La clase viaja por los dos canales SIN tocar `notice_mail` ni `notice_push`.

    Los dos trabajos derivan su lista de `MAILED_KINDS`, así que estar aquí es
    literalmente lo que hace que un anuncio salga por correo y por push. Y no
    puede estar además en `OWN_MAIL_KINDS`: las dos listas responden a la misma
    pregunta y una clase en las dos recibiría DOS correos.
    """
    assert NOTICE_KIND in MAILED_KINDS
    assert NOTICE_KIND not in OWN_MAIL_KINDS


def test_the_kind_has_copy_in_every_language():
    """Sin copia, el correo lleva una línea en blanco donde va la frase."""
    field = MAILED_KINDS[NOTICE_KIND]
    for locale, messages in CATALOGUE.items():
        words = getattr(messages.notice_mail.kinds, field)
        assert words.subject.strip(), locale
        assert words.one.strip(), locale
        assert "{count}" in words.many, locale
