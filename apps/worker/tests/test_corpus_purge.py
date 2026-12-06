# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retirar del manifiesto ya borra, y solo cuando lo pide una persona (#80).

Contra PostgreSQL de verdad y con las tablas de verdad, con el almacén `local` y
el mismo runner que corre en el clúster — un doble aquí solo comprobaría que un
diccionario de mentira pierde una clave, y lo que hay que afirmar es que
desaparecen filas.

## POR QUÉ ESTE FICHERO SE MONTA SU PROPIO ESQUEMA

Porque la primera versión no lo hacía y **se llevó por delante el corpus local
entero**: llamó a `purge_extra` contra la base compartida con un manifiesto de
dos entradas inventadas, y el purgado hizo exactamente lo que se le pidió —
borrar todo lo que ese manifiesto no declaraba, o sea los 26 documentos y los
3.142 trozos reales. Diez tests en verde y 1,17 s. **El purgado se acota por el
manifiesto y por nada más**, así que un banco de pruebas que comparta base con un
corpus de verdad es un `DELETE` sin `WHERE` esperando a ejecutarse.

El aislamiento es un esquema propio con las tablas creadas por `LIKE` de las
reales —así siguen siendo las columnas, los defectos y los índices de
producción— y un `search_path` que solo ve ese esquema. Se tira al terminar.

## Las seis propiedades, que son las seis formas en que esto se rompe

1. **El estado que había**: `enabled = false` deja el documento y sus trozos EN
   LA BASE. Se comprueba antes de purgar nada, porque si eso dejara de ser
   cierto el purgado sobraría y este fichero pasaría por vacuidad.
2. **El purgado se lleva exactamente eso y nada más**, con los tres números
   contados en la base y no restados a mano.
3. **`corpus_health` deja de ver `extra`** después, y **el estado se conserva**:
   sigue existiendo, se sigue reportando y sigue sin exigir acción.
4. **Los dos frenos**: ni un manifiesto sin entradas `enabled` ni uno que no
   reconoce ninguna fila pueden vaciar el corpus. El segundo es el accidente de
   arriba convertido en aserción.
5. **No lo llama nadie automáticamente**, y eso es textual sobre el árbol de
   trabajos: la garantía de la #172 es que la ingesta la decide una persona, y
   un borrado irreversible con más motivo.
6. **`--only` y `--purge-extra` no se combinan**, porque el filtro acota lo que
   se ingiere y lo sobrante se calcula sobre el manifiesto entero.
"""

import os
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from aerset_worker.corpus.manifest import load_manifest
from aerset_worker.corpus.purge import (
    ManifestMatchesNothing,
    ManifestWithoutEntries,
    find_extra,
    purge_extra,
)
from aerset_worker.corpus.review import EXTRA, NEEDS_ACTION, UP_TO_DATE, review_corpus, tally
from aerset_worker.corpus.store import CorpusStore
from aerset_worker.ingest_corpus import main, run_corpus_ingest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from aerset_domain.embeddings import DevEmbedder
from aerset_domain.persistence.database import build_engine, build_session_factory

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

SOURCE = "TEST-80-PURGA"

#: Dos documentos, para que el purgado tenga algo que NO llevarse. Un banco con
#: un solo documento no puede distinguir «borra lo que sobra» de «borra».
BOTH = f"""
[[document]]
source = "{SOURCE}"
title = "El que se queda"
path = "boe/queda.txt"
vintage = "2026"
enabled = true

[[document]]
source = "{SOURCE}"
title = "El que se retira"
path = "boe/retirado.txt"
vintage = "2026"
enabled = true
"""

#: El mismo manifiesto con la retirada escrita como se escribe de verdad: la
#: entrada SIGUE ahí, con su motivo al lado, y lo único que cambia es la bandera.
RETIRED = BOTH.replace(
    """title = "El que se retira"
path = "boe/retirado.txt"
vintage = "2026"
enabled = true""",
    """title = "El que se retira"
path = "boe/retirado.txt"
vintage = "2026"
enabled = false""",
)

#: Y las dos formas catastróficas: un manifiesto que parsea bien y no declara
#: nada, y uno que declara entradas de OTRO corpus. La segunda es la que se
#: cobró el corpus local el 2026-08-21.
NOTHING_ENABLED = BOTH.replace("enabled = true", "enabled = false")

OTHER_CORPUS = """
[[document]]
source = "OTRO-CORPUS"
title = "Nada de esto está en esta base"
path = "boe/otro.txt"
vintage = "2026"
enabled = true
"""


@pytest_asyncio.fixture
async def factory():
    """Un esquema propio con las tablas de verdad, y NUNCA el corpus compartido.

    `LIKE public.<tabla> INCLUDING ALL` copia columnas, defectos (`uuidv7()`),
    restricciones e índices; lo que no copia son las claves foráneas, así que la
    de `corpus_chunks` se repone a mano — y con su `ON DELETE CASCADE`, porque
    el purgado borra los trozos explícitamente y la cascada es el respaldo que
    tiene que seguir estando.
    """
    schema = f"purga_{uuid.uuid4().hex[:10]}"
    admin = build_engine(ADMIN_URL)
    try:
        async with admin.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.execute(
                text(
                    f'CREATE TABLE "{schema}".corpus_documents '
                    "(LIKE public.corpus_documents INCLUDING ALL)"
                )
            )
            await conn.execute(
                text(
                    f'CREATE TABLE "{schema}".corpus_chunks '
                    "(LIKE public.corpus_chunks INCLUDING ALL)"
                )
            )
            await conn.execute(
                text(
                    f'ALTER TABLE "{schema}".corpus_chunks ADD FOREIGN KEY (document_id) '
                    f'REFERENCES "{schema}".corpus_documents(id) ON DELETE CASCADE'
                )
            )
    except Exception as exc:  # pragma: no cover - environment guard
        await admin.dispose()
        pytest.skip(f"corpus tables not available: {exc}")

    engine = create_async_engine(
        ADMIN_URL,
        pool_pre_ping=True,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    yield build_session_factory(engine)
    await engine.dispose()
    async with admin.begin() as conn:
        await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    await admin.dispose()


@pytest.fixture
def corpus(tmp_path: Path) -> tuple[Path, CorpusStore]:
    files = tmp_path / "files"
    (files / "boe").mkdir(parents=True)
    (files / "boe" / "queda.txt").write_text(
        "Artículo 1.\n\nEsto se queda.\n\nArtículo 2.\n\nY sigue aquí.", encoding="utf-8"
    )
    (files / "boe" / "retirado.txt").write_text(
        "Apunte.\n\nEl plazo es de diez días.\n\nOtro apunte.\n\nY los STS-ES siguen vigentes.",
        encoding="utf-8",
    )
    return tmp_path, CorpusStore("local", local_dir=str(files), bucket="")


def _write(base: Path, body: str) -> Path:
    manifest = base / "manifest.toml"
    manifest.write_text(body, encoding="utf-8")
    return manifest


async def _ingest(factory, manifest: Path, store: CorpusStore) -> None:
    await run_corpus_ingest(
        session_factory=factory, embedder=DevEmbedder(), manifest_path=manifest, store=store
    )


async def _rows(factory) -> dict[str, int]:
    """`{título: nº de trozos}` de TODO lo que hay. Con el esquema aislado, «todo»
    es exactamente lo que este banco escribió, así que las aserciones pueden ser
    de igualdad y no de pertenencia."""
    async with factory() as session:
        return {
            r["title"]: r["chunks"]
            for r in (
                await session.execute(
                    text(
                        "SELECT d.title, (SELECT count(*) FROM corpus_chunks c "
                        "  WHERE c.document_id = d.id) AS chunks "
                        "FROM corpus_documents d"
                    )
                )
            )
            .mappings()
            .all()
        }


async def _reviews(factory, manifest: Path, store: CorpusStore) -> dict[str, str]:
    reviews = await review_corpus(
        session_factory=factory,
        entries=load_manifest(manifest),
        store=store,
        embedder_name="dev",
    )
    return {r.title: r.state for r in reviews}


class TestTheStateThatThereWas:
    """Sin purgado, `enabled = false` no quita NADA. Es lo que costaba la #80."""

    async def test_a_withdrawn_entry_keeps_its_document_and_its_chunks(self, factory, corpus):
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        before = await _rows(factory)
        assert set(before) == {"El que se queda", "El que se retira"}
        assert before["El que se retira"] > 0

        # La retirada, tal cual se escribe en el manifiesto de verdad.
        retired = _write(base, RETIRED)
        await _ingest(factory, retired, store)

        after = await _rows(factory)
        assert after == before, (
            "retirar del manifiesto quitó algo por su cuenta: si eso pasa a ser cierto, "
            "el purgado sobra y todo este fichero pasa por vacuidad"
        )

    async def test_and_health_calls_it_extra_without_asking_for_action(self, factory, corpus):
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        states = await _reviews(factory, _write(base, RETIRED), store)
        assert states == {"El que se queda": UP_TO_DATE, "El que se retira": EXTRA}
        assert EXTRA not in NEEDS_ACTION, (
            "`extra` pasó a exigir acción: con el purgado ya hay remedio, pero es un "
            "borrado irreversible que decide una persona y no algo que despierte a nadie"
        )


class TestThePurgeTakesExactlyWhatIsLeftOver:
    async def test_the_three_numbers_and_the_survivor(self, factory, corpus):
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        before = await _rows(factory)
        retirado = before["El que se retira"]
        stays = before["El que se queda"]

        entries = load_manifest(_write(base, RETIRED))
        report = await purge_extra(factory, entries)

        assert (report.extra_documents, report.chunks_removed) == (1, retirado)
        assert (report.documents_left, report.chunks_left) == (1, stays)
        assert await _rows(factory) == {"El que se queda": stays}
        assert [d.title for d in report.removed] == ["El que se retira"]

    async def test_running_it_twice_takes_nothing_the_second_time(self, factory, corpus):
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        entries = load_manifest(_write(base, RETIRED))
        await purge_extra(factory, entries)

        again = await purge_extra(factory, entries)
        assert (again.extra_documents, again.chunks_removed) == (0, 0)

    async def test_it_enumerates_before_it_deletes(self, factory, corpus):
        """`find_extra` es lo que `corpus_health` ya publica como `extra`: mirar
        antes de borrar no necesita un modo de prueba propio, necesita que las
        dos mitades salgan de la MISMA definición."""
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        entries = load_manifest(_write(base, RETIRED))
        async with factory() as session:
            extra = await find_extra(session, entries)
        assert [d.title for d in extra] == ["El que se retira"]
        assert extra[0].chunks == (await _rows(factory))["El que se retira"]


class TestHealthStopsSeeingItAndKeepsTheState:
    async def test_after_the_purge_there_is_no_extra_left_from_this_bench(self, factory, corpus):
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        retired = _write(base, RETIRED)
        await purge_extra(factory, load_manifest(retired))

        states = await _reviews(factory, retired, store)
        assert states == {"El que se queda": UP_TO_DATE}, (
            "corpus_health sigue viendo el documento retirado: el purgado no llegó a la fila"
        )

    async def test_the_state_still_exists_and_is_still_counted(self, factory, corpus):
        """`extra` se conserva PARA LA PRÓXIMA. Borrarlo del vocabulario dejaría
        `tally` con claves que cambian de una ejecución a otra, que es la lectura
        que la migración 0025 existe para permitir."""
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        retired = _write(base, RETIRED)
        await purge_extra(factory, load_manifest(retired))

        reviews = await review_corpus(
            session_factory=factory,
            entries=load_manifest(retired),
            store=store,
            embedder_name="dev",
        )
        assert EXTRA in tally(reviews), "el estado `extra` desapareció del recuento"


class TestTheTwoBrakes:
    async def test_a_manifest_with_nothing_enabled_does_not_empty_the_corpus(self, factory, corpus):
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        before = await _rows(factory)

        with pytest.raises(ManifestWithoutEntries):
            await purge_extra(factory, load_manifest(_write(base, NOTHING_ENABLED)))

        assert await _rows(factory) == before, "el freno no frenó: se borró con el manifiesto vacío"

    async def test_a_manifest_of_ANOTHER_corpus_does_not_empty_this_one(self, factory, corpus):
        """El accidente del 2026-08-21, convertido en aserción.

        Un manifiesto perfectamente válido que no reconoce ninguna fila de esta
        base: apuntar a otro fichero no da error, da un borrado completo. Es la
        forma en la que este mismo banco de pruebas se llevó los 26 documentos y
        los 3.142 trozos del corpus local.
        """
        base, store = corpus
        await _ingest(factory, _write(base, BOTH), store)
        before = await _rows(factory)

        stranger = _write(base, OTHER_CORPUS)
        with pytest.raises(ManifestMatchesNothing):
            await purge_extra(factory, load_manifest(stranger))

        assert await _rows(factory) == before, (
            "un manifiesto ajeno vació la base: es exactamente el accidente que este "
            "freno existe para impedir"
        )


class TestNobodyCallsItOnASchedule:
    """La #172 decidió que la ingesta la lanza una persona; un borrado
    irreversible con más motivo. La señal es TEXTUAL y sobre el árbol de
    trabajos, que es el único código que corre solo."""

    def test_no_scheduled_job_imports_the_purge(self):
        jobs = Path(__file__).resolve().parents[1] / "src" / "aerset_worker" / "jobs"
        culprits = [
            path.name
            for path in sorted(jobs.glob("*.py"))
            if "corpus.purge" in path.read_text(encoding="utf-8")
            or "purge_extra" in path.read_text(encoding="utf-8")
        ]
        assert not culprits, (
            f"{culprits} llega al purgado del corpus: eso es un borrado irreversible "
            "corriendo solo de madrugada"
        )

    def test_the_flag_is_refused_beside_only(self, monkeypatch):
        """`--only` acota lo que se INGIERE; lo sobrante sale del manifiesto
        entero. Juntarlos lee como «purga solo lo de esta fuente» y hace otra
        cosa, así que lo rechaza el parser y no un párrafo de documentación."""
        monkeypatch.setattr("sys.argv", ["ingest_corpus", "--purge-extra", "--only", "AESA"])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2, "argparse no rechazó la combinación"

    def test_the_scheduler_does_not_either(self):
        worker = Path(__file__).resolve().parents[1] / "src" / "aerset_worker"
        scheduler = (worker / "asyncz_settings.py").read_text(encoding="utf-8")
        scheduler += (worker / "main.py").read_text(encoding="utf-8")
        assert "purge_extra" not in scheduler and "corpus.purge" not in scheduler
