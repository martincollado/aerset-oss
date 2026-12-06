# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retirar un documento del manifiesto DEJABA de refrescarlo y no borraba nada.

Issue #80, cerrado el 2026-08-21. Hasta hoy la frase que este repositorio tenía
escrita en tres sitios era literal: «el runner solo recorre lo `enabled` y nadie
barre lo que sobra». O sea que poner `enabled = false` en `manifest.toml` —que es
como se retira un documento contaminado— no quitaba ni un trozo de ninguna base:
el documento seguía en `corpus_chunks`, seguía entrando en la ventana de
`retrieve` y seguía citándose, en los tres entornos, para siempre. La única
salida documentada era un `DELETE` a mano con el rol dueño, escrito en el README
del corpus como si fuera un procedimiento.

Esto es ese `DELETE` convertido en acto con nombre, con sus números delante.

## Es un ACTO DE UNA PERSONA y no puede dejar de serlo

No hay ningún trabajo programado que llame aquí, y `jobs/corpus_health.py` sigue
sin poder llamar: ese trabajo REPORTA y no arregla —la decisión de dinero de la
#172— y esta operación es además la única del subsistema que **no se deshace
volviendo a ejecutarla**. Un documento re-ingerido cuesta ~0,12 €; un documento
borrado del que ya no queda el PDF no vuelve por ningún camino.

Por eso vive detrás de una bandera explícita del runner
(`python -m aerset_worker.ingest_corpus --purge-extra`) y por eso la mirada
previa NO se inventa aquí: `corpus_health` ya enumera exactamente estas filas
como `extra` todas las mañanas, con su título y su motivo. Quien quiera ver qué
se llevaría el purgado lee ese informe, que es el que ya existe.

## Lo que define «sobra» está escrito UNA vez

`review.declared_keys`. Este módulo no vuelve a derivar la identidad de un
documento: con dos copias, la del informe y la del borrado se separan y entonces
el purgado se lleva algo que el informe llamaba sano. Ver la cabecera de esa
función.

## LOS DOS FRENOS, y el segundo se escribió porque ya se cobró un corpus

**El primero**: un manifiesto que se cargue **sin ninguna entrada `enabled`**
convierte a TODOS los documentos en sobrantes, así que una sección borrada por
accidente vaciaría el corpus entero con el proceso saliendo en verde.
`load_manifest` ya revienta ante un TOML malformado; lo que queda es el que
parsea bien y no declara nada, y eso se rechaza aquí.

**El segundo**: un manifiesto que declara entradas y **no casa con NINGUNA fila
de esta base**. Ése no lo veía el primero y es el que muerde de verdad, porque el
purgado se acota por el MANIFIESTO y por nada más: apuntar a otro manifiesto
—`--manifest` mal escrito, un fichero de pruebas, el corpus de otro entorno— no
produce un error, produce un borrado completo. Medido el 2026-08-21 y en las
peores condiciones posibles: **la primera versión del banco de pruebas de este
módulo llamó a `purge_extra` contra la base LOCAL de verdad con un manifiesto de
dos entradas inventadas, y se llevó los 26 documentos y los 3.142 trozos del
corpus real** — diez tests en verde, 1,17 s, y ni una línea que dijera nada
raro, porque desde dentro es exactamente la operación que se pidió. Costó una
reingesta entera (~0,12 €) recuperarlo.

Así que se rechaza dejar la tabla a CERO documentos cuando el manifiesto declara
alguno. Es preciso —una base vacía sigue sin tener nada que purgar, y una
retirada legítima siempre deja algo detrás— y su único falso positivo es una
base cuyas filas TODAS tienen otra identidad, que es justo el caso en el que
hace falta una persona mirando.

No hay un tercer freno por porcentaje —«no borres más de la mitad»— a propósito:
sería un número inventado que un día impide una retirada legítima de tres
documentos de cinco, y los dos casos catastróficos ya están cerrados.

**Y la otra mitad de esa lección es del banco de pruebas, no de aquí**: un test
de este módulo no puede compartir base con el corpus real. El de ahora se monta
su propio esquema con las tablas de verdad y lo tira al terminar; ver
`apps/worker/tests/test_corpus_purge.py`.

## `extra` sigue SIN encender la luz roja, y ahora por otro motivo

`jobs/corpus_health.py` explica que un rojo que el remedio documentado no puede
apagar es un rojo que se aprende a ignorar, y por eso `EXTRA` es el único estado
que no exige acción. **Ese argumento cambia de cimiento con este módulo y la
conclusión no cambia**: ahora sí hay un remedio, pero cuesta un borrado
irreversible que decide una persona, no algo que se pueda pedir a gritos a las
tres de la mañana. El estado se conserva tal cual — se sigue reportando, se sigue
contando y se sigue sin alarmar.
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aerset_worker.corpus.manifest import CorpusEntry
from aerset_worker.corpus.review import declared_keys

log = structlog.get_logger(__name__)


class ManifestWithoutEntries(RuntimeError):
    """Primer freno: sin entradas `enabled`, todo el corpus sería sobrante."""


class ManifestMatchesNothing(RuntimeError):
    """Segundo freno: el manifiesto declara entradas y no reconoce ni una fila.

    O sea que el purgado dejaría la tabla a cero. Es la forma que se cobró el
    corpus local el 2026-08-21; ver la cabecera del módulo.
    """


@dataclass(frozen=True)
class ExtraDocument:
    """Una fila de `corpus_documents` que el manifiesto ya no declara `enabled`."""

    id: str
    source: str
    title: str
    url: str | None
    chunks: int


@dataclass(frozen=True)
class PurgeReport:
    """Los TRES números, y el «quedan» partido en dos porque un solo entero ahí
    no dice si lo que quedó fueron documentos o trozos."""

    #: Cuántos documentos sobran (y, tras el borrado, cuántos se han ido).
    extra_documents: int
    #: Cuántos trozos se llevan por delante.
    chunks_removed: int
    #: Lo que queda después, contado en la base y no restado a mano.
    documents_left: int
    chunks_left: int
    #: Qué eran, para que el log del despliegue lo lleve escrito.
    removed: tuple[ExtraDocument, ...] = ()

    @property
    def line(self) -> str:
        return (
            f"sobran {self.extra_documents} documento(s) · se llevan "
            f"{self.chunks_removed} trozo(s) · quedan {self.documents_left} documento(s) "
            f"y {self.chunks_left} trozo(s)"
        )


async def _counts(session: AsyncSession) -> tuple[int, int]:
    docs = (await session.execute(text("SELECT count(*) FROM corpus_documents"))).scalar_one()
    chunks = (await session.execute(text("SELECT count(*) FROM corpus_chunks"))).scalar_one()
    return docs, chunks


async def find_extra(session: AsyncSession, entries: list[CorpusEntry]) -> list[ExtraDocument]:
    """Los documentos en base que el manifiesto no declara `enabled`.

    La comparación se hace en Python y no en SQL a propósito: la identidad de una
    entrada (`origin_url`, con su fragmento `#page=` normalizado) la construye el
    modelo del manifiesto, y reescribirla como una consulta sería la segunda
    copia que `declared_keys` existe para que no haya.
    """
    declared = declared_keys(entries)
    if not declared:
        raise ManifestWithoutEntries(
            "el manifiesto no declara ninguna entrada `enabled`: con ese criterio TODO "
            "el corpus sobra. Se rechaza en vez de vaciarlo."
        )
    rows = (
        (
            await session.execute(
                text(
                    "SELECT d.id, d.source, d.title, d.url, "
                    "  (SELECT count(*) FROM corpus_chunks c WHERE c.document_id = d.id) AS chunks "
                    "FROM corpus_documents d ORDER BY d.source, d.title"
                )
            )
        )
        .mappings()
        .all()
    )
    return [
        ExtraDocument(
            id=str(r["id"]),
            source=r["source"],
            title=r["title"],
            url=r["url"],
            chunks=int(r["chunks"]),
        )
        for r in rows
        if (r["source"], r["url"]) not in declared
    ]


async def purge_extra(
    session_factory: async_sessionmaker[AsyncSession], entries: list[CorpusEntry]
) -> PurgeReport:
    """Borra los documentos sobrantes y devuelve los tres números.

    Los trozos se borran EXPLÍCITAMENTE aunque la clave foránea sea
    `ON DELETE CASCADE`: lo que se quiere afirmar es cuántos se fueron, y un
    recuento derivado de una cascada es un número que nadie ha contado. La
    cascada se queda como el respaldo que ya era.

    Todo en UNA transacción, con los recuentos finales leídos dentro de ella: un
    «quedan N» medido después del `commit` es un número de otro instante, y en
    esta tabla el otro instante puede ser una ingesta corriendo al lado.
    """
    async with session_factory() as session:
        extra = await find_extra(session, entries)
        documents, _ = await _counts(session)
        if extra and len(extra) == documents:
            raise ManifestMatchesNothing(
                f"el manifiesto declara entradas y no casa con ninguno de los {documents} "
                "documentos de esta base: purgar los dejaría a cero. Comprueba a qué "
                "manifiesto y a qué base estás apuntando."
            )
        if not extra:
            docs, chunks = await _counts(session)
            report = PurgeReport(0, 0, docs, chunks)
            log.info("corpus_purge_nothing_to_do", **_fields(report))
            return report

        # `RETURNING id` y no `rowcount`, que es la misma disciplina del correo de
        # caducidad: lo que se cuenta son las filas que de verdad volvieron, no un
        # atributo del driver.
        ids = [d.id for d in extra]
        removed_chunks = len(
            (
                await session.execute(
                    text(
                        "DELETE FROM corpus_chunks WHERE document_id = ANY(CAST(:ids AS uuid[])) "
                        "RETURNING id"
                    ),
                    {"ids": ids},
                )
            )
            .scalars()
            .all()
        )
        removed_docs = len(
            (
                await session.execute(
                    text(
                        "DELETE FROM corpus_documents WHERE id = ANY(CAST(:ids AS uuid[])) "
                        "RETURNING id"
                    ),
                    {"ids": ids},
                )
            )
            .scalars()
            .all()
        )
        docs_left, chunks_left = await _counts(session)
        await session.commit()

    report = PurgeReport(
        extra_documents=removed_docs,
        chunks_removed=removed_chunks,
        documents_left=docs_left,
        chunks_left=chunks_left,
        removed=tuple(extra),
    )
    for document in extra:
        # Una línea por documento y a WARNING: un borrado irreversible tiene que
        # poder buscarse por su título dentro de seis meses, y el resumen agregado
        # no lo permite. Es el vocabulario del informe (`corpus_document_extra`)
        # con el verbo cambiado, para que una búsqueda encuentre las dos mitades.
        log.warning(
            "corpus_document_purged",
            document=document.title,
            source=document.source,
            url=document.url,
            chunks=document.chunks,
        )
    log.info("corpus_purge_done", **_fields(report))
    return report


def _fields(report: PurgeReport) -> dict:
    return {
        "extra_documents": report.extra_documents,
        "chunks_removed": report.chunks_removed,
        "documents_left": report.documents_left,
        "chunks_left": report.chunks_left,
    }
