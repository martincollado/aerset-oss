# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sweep of the CATALOG bucket (issue #131).

What is pinned here is not «el trabajo devolvió un diccionario». It is the three
properties it exists for:

1. A catalog orphan —a photo in the bucket no entry points at— is reported
   **without anybody opening that entry**. Before this, the only place in the
   whole system where it was named was a `catalog_image_orphan` the back office
   writes when it fails to delete the previous photo, and which relied on
   somebody reading it.
2. A ghost —an entry that promises a photo that is not there— comes out through
   the SAME place as the document ones and with the SAME word issue #129 gave it
   in the back office.
3. **Nothing is deleted here.** There are no ephemerals in the catalog, so the
   exception in the module's header does not apply: the file is still in its
   place after the sweep, and that is checked.

And a fourth one, which is plumbing but costs the same as the others if it
fails: a store that does not answer cannot leave the other one unswept.

## And since wave 82, THE GARBAGE REPORT (§7.1 of the deletion dossier)

`TestTheGarbageReport` pins the three things that turn this sweep from a nightly
alert into a series somebody can read:

5. **The tally BY CLASS**, per store, whose class comes from the KEY and not from
   `stored_objects.kind` — because an orphan has no row, so the view's column
   cannot name the very thing the report is about.
6. **A ghost closes the row in `error` and an orphan does not**, which is
   `corpus_health`'s written exception for `extra` applied one bucket over: a red
   light whose documented remedy is a person with `gsutil` on a bucket this worker
   cannot delete from is a light people learn to ignore.
7. **Going red does not cost the numbers.** `GhostsFound` carries the tally, and
   `recording.recorded` writes it — measured motivation in
   `test_recording_db.py::TestAJobThatGoesREDWithNumbers`.

## Against a real Postgres, and it skips if there is none

Because half the cross is a query: `equipment_models.image_path`, another table
and different keys from `stored_objects`'. A fake session that returns whatever
it is told cannot assert anything about that query — it is the same lesson as
`test_recording_db.py`.

It connects as the OWNER role because that is how the worker connects.
`equipment_models` has no RLS and the application role only has SELECT (migration
0022), so seeding a test entry could not be done any other way either.
"""

import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from aerset_worker.jobs import storage_sweep
from aerset_worker.settings import Settings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from structlog.testing import capture_logs

from aerset_domain.persistence.storage import KIND_DOSSIER, KIND_LEGACY

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL",
    "postgresql+asyncpg://aerset:aerset@localhost:5433/aerset",
)

pytestmark = pytest.mark.asyncio

#: A JPEG that is not one. The sweep crosses keys and dates; the photo's content
#: takes part in no decision.
PHOTO = b"no-es-una-foto-de-verdad"


@pytest_asyncio.fixture
async def factory():
    engine = create_async_engine(ADMIN_URL)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1 FROM equipment_models LIMIT 1"))
    except Exception as exc:  # pragma: no cover - environment guard
        await engine.dispose()
        pytest.skip(f"base de datos no disponible o sin migrar: {exc}")
    yield async_sessionmaker(bind=engine, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def model(factory):
    """A throwaway entry, with a unique brand so it cannot clash with the seed."""
    brand = f"TEST-{uuid.uuid4().hex[:8]}"
    async with factory() as session:
        model_id = (
            await session.execute(
                text(
                    "INSERT INTO equipment_models (brand, model, category, weight_g, has_camera) "
                    "VALUES (:b, 'Uno', 'DRONE_STAB', 900, true) RETURNING id"
                ),
                {"b": brand},
            )
        ).scalar_one()
        await session.commit()
    yield str(model_id)
    async with factory() as session:
        await session.execute(text("DELETE FROM equipment_models WHERE id = :id"), {"id": model_id})
        await session.commit()


@pytest_asyncio.fixture
async def stores(tmp_path, monkeypatch, factory):
    """The TWO stores on disk, each in its own place and **squared with the
    database in front**.

    Genuinely separate and not two names for the same directory: that they are is
    precisely one of the things that has to be checkable.

    Squaring them is not convenience: the local database is not this test's —the
    seeded catalog already has entries with photos— and without materialising its
    objects in the test directory, **all** of them would come out as ghosts and
    any count below would measure the state of the laptop instead of what the test
    has just built. It starts from clean so the delta is the case's.
    """
    documents = tmp_path / "documentos"
    catalog = tmp_path / "catalogo"
    documents.mkdir()
    catalog.mkdir()
    async with factory() as session:
        # All three object columns (#273 added the two of the 3D model): a row
        # squared on its photo and not on its model would come out as a ghost.
        already_there = (
            await session.execute(
                text(
                    "SELECT image_path, model_source_path, model_path FROM equipment_models "
                    "WHERE image_path IS NOT NULL OR model_source_path IS NOT NULL "
                    "OR model_path IS NOT NULL"
                )
            )
        ).all()
    for row in already_there:
        for key in row:
            if key:
                write_object(catalog, key)
    # The MEDIA store too (ADR-060): its own directory, squared with whatever media
    # rows the database already holds, so the third half of `sweep_storage` does
    # not paint the laptop's state into these counts.
    media = tmp_path / "media"
    media.mkdir()
    async with factory() as session:
        media_rows = (
            await session.execute(
                text(
                    "SELECT object_key FROM app_platform_media_objects() "
                    "WHERE kind <> 'media_upload'"
                )
            )
        ).scalars()
        for key in media_rows:
            write_object(media, key)
    settings = Settings(
        storage_backend="local",
        storage_local_dir=str(documents),
        catalog_local_dir=str(catalog),
        media_local_dir=str(media),
    )
    monkeypatch.setattr(storage_sweep, "get_settings", lambda: settings)
    return documents, catalog, settings


def write_object(root: Path, key: str, *, age: timedelta = timedelta(days=2)) -> Path:
    """An object in the store, with its date. The date decides whether it is an
    orphan or a file being born, so it cannot be left to the clock's."""
    target = root / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(PHOTO)
    when = (datetime.now(UTC) - age).timestamp()
    os.utime(target, (when, when))
    return target


def key_of(model_id: str) -> str:
    """The real shape: `catalog/{model}/{uuid}.ext` (`build_catalog_key`)."""
    return f"catalog/{model_id}/{uuid.uuid4()}.jpg"


async def point_at(factory: async_sessionmaker, model_id: str, key: str | None) -> None:
    async with factory() as session:
        await session.execute(
            text("UPDATE equipment_models SET image_path = :p WHERE id = :id"),
            {"p": key, "id": model_id},
        )
        await session.commit()


async def point_model_at(factory: async_sessionmaker, model_id: str, source: str, web: str) -> None:
    """A 3D model in the shape the panel and the worker leave it (#273):
    `ready`, with its source and its derivative, and no credit (0135)."""
    async with factory() as session:
        await session.execute(
            text(
                "UPDATE equipment_models SET model_source_path = :s, model_path = :w, "
                "model_status = 'ready' WHERE id = :id"
            ),
            {"s": source, "w": web, "id": model_id},
        )
        await session.commit()


def only(lines: list[dict], event: str, store: str | None = None) -> list[dict]:
    return [x for x in lines if x["event"] == event and (store is None or x.get("store") == store)]


class TestTheCleanCase:
    async def test_an_entry_with_its_photo_reports_nothing(self, factory, model, stores):
        _, catalog, _ = stores
        key = key_of(model)
        write_object(catalog, key)
        await point_at(factory, model, key)

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["huerfanos"] == 0
        assert result["fantasmas"] == 0
        assert only(lines, "storage_orphans_found", storage_sweep.CATALOG) == []
        assert only(lines, "storage_ghosts_found", storage_sweep.CATALOG) == []
        assert only(lines, "catalog_image_ghost") == []
        clean = only(lines, "storage_sweep_clean", storage_sweep.CATALOG)
        assert len(clean) == 1
        # And it says what it has looked at: a clean sweep that counts nothing is
        # indistinguishable from one that did not find the store.
        assert clean[0]["files"] == result["en_disco"] >= 1
        assert clean[0]["rows"] == result["en_base"] >= 1


class TestTheOrphan:
    """A photo in the bucket nobody points at any more."""

    async def test_it_is_reported_with_its_key(self, factory, model, stores):
        _, catalog, _ = stores
        live = key_of(model)
        loose = key_of(model)
        write_object(catalog, live)
        write_object(catalog, loose)
        await point_at(factory, model, live)

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["huerfanos"] == 1
        warnings = only(lines, "storage_orphans_found", storage_sweep.CATALOG)
        assert len(warnings) == 1
        # With the key in front: without it the report is of no use for acting.
        assert warnings[0]["keys"] == [loose]
        # It is not noise, it is money paid every month for an ownerless file.
        assert warnings[0]["log_level"] == "error"

    async def test_it_does_NOT_delete_it(self, factory, model, stores):
        """The module's rule, applied to a bucket with no ephemerals: there is
        nothing here this system wrote with a deadline, so there is nothing that
        can be thrown away. A sweep that deletes on its own is one that one day
        gets its criterion wrong."""
        _, catalog, _ = stores
        loose = key_of(model)
        file = write_object(catalog, loose)

        await storage_sweep._sweep_catalog(factory)

        assert file.exists()
        assert file.read_bytes() == PHOTO

    async def test_a_freshly_uploaded_photo_is_not_an_orphan(self, factory, model, stores):
        """The back office uploads the object BEFORE pointing the entry at it, so
        between the two operations the photo is literally an object with no row.
        With no grace margin, every sweep would catch the ones being born."""
        _, catalog, _ = stores
        fresh = key_of(model)
        write_object(catalog, fresh, age=timedelta(minutes=1))

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["huerfanos"] == 0
        assert only(lines, "storage_orphans_found", storage_sweep.CATALOG) == []
        being_born = only(lines, "storage_sweep_in_flight", storage_sweep.CATALOG)
        assert len(being_born) == 1 and being_born[0]["count"] == 1


class TestTheGhost:
    """An entry that promises a photo that is not there. It is the one that SHOWS."""

    async def test_it_comes_out_through_the_same_place_as_documents(self, factory, model, stores):
        lost = key_of(model)
        await point_at(factory, model, lost)  # the row yes, the object no

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["fantasmas"] == 1
        warnings = only(lines, "storage_ghosts_found", storage_sweep.CATALOG)
        assert len(warnings) == 1
        assert warnings[0]["keys"] == [lost]
        assert warnings[0]["log_level"] == "error"

    async def test_and_with_the_same_word_as_the_entry(self, factory, model, stores):
        """`catalog_image_ghost` is the word issue #129 put in the back office for
        this SAME fact discovered through the other path —somebody opens the
        entry—. With the same fields, so that searching for that term finds both:
        the one a visit reported and the one the sweep reported.

        The `model_id` is not decoration: a ghost is fixed on ITS model's screen,
        and with the key alone somebody goes off hunting in the bucket for an
        object that does not exist.
        """
        lost = key_of(model)
        await point_at(factory, model, lost)

        with capture_logs() as lines:
            await storage_sweep._sweep_catalog(factory)

        ghosts = only(lines, "catalog_image_ghost")
        assert len(ghosts) == 1
        assert ghosts[0]["model_id"] == model
        assert ghosts[0]["key"] == lost
        assert ghosts[0]["log_level"] == "error"

    async def test_an_entry_with_no_photo_is_not_a_ghost(self, factory, model, stores):
        """It is the NORMAL state of almost the whole catalog —64 entries out of 69
        on 2026-08-11—. Reporting it sixty times a day is background nobody reads,
        and then the one that matters does not get read either."""
        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["fantasmas"] == 0
        assert only(lines, "catalog_image_ghost") == []


class TestOneStoreCannotLeaveTheOtherUnswept:
    """The property that makes this two sweeps and not one with good luck."""

    async def test_if_the_catalog_does_not_answer_the_documents_are_swept_anyway(
        self, factory, stores, monkeypatch
    ):
        real = storage_sweep.get_settings()

        import aerset_domain.persistence.storage as storage_module

        original = storage_module.get_storage

        def broken(backend, *, local_dir, gcs_bucket):
            if local_dir == real.catalog_local_dir:
                raise RuntimeError("el bucket del catálogo no contesta")
            return original(backend, local_dir=local_dir, gcs_bucket=gcs_bucket)

        monkeypatch.setattr(storage_module, "get_storage", broken)

        with capture_logs() as lines:
            result = await storage_sweep.sweep_storage(factory)

        # The catalog says it has not looked, out loud and without inventing zeros
        # that look like a count.
        assert only(lines, "storage_sweep_unreachable", storage_sweep.CATALOG)
        assert result["catalogo_en_disco"] == 0
        # And the documents, swept: some line of theirs has to have come out.
        assert [x for x in lines if x.get("store") == storage_sweep.DOCUMENTS]

    async def test_if_the_documents_do_not_answer_the_catalog_is_swept_anyway(
        self, factory, model, stores, monkeypatch
    ):
        real = stores[2]
        lost = key_of(model)
        await point_at(factory, model, lost)

        import aerset_domain.persistence.storage as storage_module

        original = storage_module.get_storage

        def broken(backend, *, local_dir, gcs_bucket):
            if local_dir == real.storage_local_dir:
                raise RuntimeError("el bucket de documentos no contesta")
            return original(backend, local_dir=local_dir, gcs_bucket=gcs_bucket)

        monkeypatch.setattr(storage_module, "get_storage", broken)

        with capture_logs() as lines:
            result = await storage_sweep.sweep_storage(factory)

        assert only(lines, "storage_sweep_unreachable", storage_sweep.DOCUMENTS)
        assert result["catalogo_fantasmas"] == 1
        assert only(lines, "catalog_image_ghost")


class TestTheTwoStoresCannotBeTheSAMEOne:
    async def test_it_reports_nothing_and_says_so(self, factory, tmp_path, monkeypatch):
        """With both variables pointing at the same place, each sweep sees the
        other's files with no row backing them and would report them ALL —every
        tenant's documents, with their keys, daily and at ERROR level—. It is
        migration 0052's ending and here it can be checked before looking."""
        one = tmp_path / "unico"
        one.mkdir()
        monkeypatch.setattr(
            storage_sweep,
            "get_settings",
            lambda: Settings(
                storage_backend="local",
                storage_local_dir=str(one),
                catalog_local_dir=str(one),
            ),
        )
        write_object(one, "un-tenant/documentos/algo.pdf")

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result == storage_sweep.CATALOG_NOT_LOOKED_AT
        assert only(lines, "storage_orphans_found", storage_sweep.CATALOG) == []
        assert len(only(lines, "catalog_sweep_same_store")) == 1


@pytest_asyncio.fixture
async def both_squared(stores, factory):
    """The two stores squared with the database, **documents included**.

    `stores` only materialises the CATALOG's objects, which is all the tests above
    need. The garbage report is read per class over BOTH halves, so the documents
    side has to start square too: without it every one of the local database's 21
    stored objects comes out a ghost and the assertions below would be measuring
    the laptop instead of the case.

    Through `app_platform_stored_objects()` and not the view, for the reason the
    sweep itself goes that way: the tables it joins are `FORCE`.
    """
    documents, catalog, settings = stores
    async with factory() as session:
        rows = (
            (await session.execute(text("SELECT storage_key FROM app_platform_stored_objects()")))
            .scalars()
            .all()
        )
    for key in rows:
        write_object(documents, key)
    return documents, catalog, settings


class TestTheGarbageReport:
    """Wave 82, §7.1: the sweep counts by class and the count is a SERIES."""

    async def test_a_class_is_the_key_segment_and_not_the_views_kind(self, factory, both_squared):
        """`community/photos/...` is counted under `photos`, the KEY's word.

        The view calls that row `spot_photos`. Using the view's word would leave
        the screen with a `spot_photos` row that can never hold an orphan —an
        orphan has no row to read a `kind` off— and a `photos` row that can never
        hold a ghost: two half-empty columns for one fact.
        """
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/documentos/huerfano.pdf")
        write_object(documents, "community/photos/un-spot/huerfana.jpg")

        result = await storage_sweep._sweep_documents(factory)

        assert result["clases"]["documentos"]["huerfanos"] == 1
        assert result["clases"]["photos"]["huerfanos"] == 1
        assert "spot_photos" not in result["clases"]

    async def test_an_old_two_segment_key_has_a_class_of_its_own(self, factory, both_squared):
        """`{tenant}/{uuid}`, written before the kind segment existed (2026-08-05).

        `build_key` promises those keys stay valid and nothing recomputes them, so
        without `KIND_LEGACY` their orphans would be filed under whatever the
        report used as a fallback — four of them in the local store.
        """
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/sin-clase.pdf")

        result = await storage_sweep._sweep_documents(factory)

        assert result["clases"][KIND_LEGACY]["huerfanos"] == 1

    async def test_the_classes_add_up_to_the_headline(self, factory, both_squared):
        """A breakdown whose column does not reach its own total gets distrusted
        once and ignored afterwards — the lesson the storage screen next door
        already paid for (`black_box.TenantStorage.total_bytes`)."""
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/documentos/uno.pdf")
        write_object(documents, "un-tenant/storyboard/dos.webp")

        result = await storage_sweep._sweep_documents(factory)

        for field in ("en_disco", "en_base", "huerfanos", "fantasmas", "bytes_en_base"):
            assert result[field] == sum(c[field] for c in result["clases"].values()), field

    async def test_an_ephemeral_that_is_deleted_is_counted_in_its_class(
        self, factory, both_squared
    ):
        """And it is NOT counted as an orphan, which is the older rule this must not
        break: an ephemeral has no row by design."""
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/dossier/viejo.pdf", age=timedelta(days=3))

        result = await storage_sweep._sweep_documents(factory)

        assert result["clases"][KIND_DOSSIER]["efimeros_borrados"] == 1
        assert result["clases"][KIND_DOSSIER]["huerfanos"] == 0
        assert result["huerfanos"] == 0

    async def test_the_catalog_has_ONE_class_and_no_bytes(self, factory, model, both_squared):
        """Its keys are `catalog/{model}/{uuid}`, so the second segment is a MODEL
        id: asking `kind_of_key` there would split the store by model, which is a
        listing of four photos and not a set of classes.

        And its byte cells are `None` and never `0`: the truth over there is
        `equipment_models.image_path`, a column with no size beside it, so a zero
        would read as photos that weigh nothing.
        """
        lost = key_of(model)
        await point_at(factory, model, lost)

        result = await storage_sweep._sweep_catalog(factory)

        assert list(result["clases"]) == [storage_sweep.CATALOG_KIND]
        assert result["clases"][storage_sweep.CATALOG_KIND]["fantasmas"] == 1
        assert result["clases"][storage_sweep.CATALOG_KIND]["bytes_en_base"] is None

    async def test_the_empty_studios_ride_along_through_the_0126_door(self, factory, both_squared):
        """The same `count(*)` `metrics.py` publishes as `growth.empty_studios`, so
        the series and the platform screen cannot disagree about how many there are.

        Through the door and never a query: the tables that answer «does it hold
        anything» are `FORCE`, and asked directly they answer a silent zero.
        """
        result = await storage_sweep.sweep_storage(factory)

        async with factory() as session:
            through_the_door = (
                await session.execute(text("SELECT count(*) FROM app_platform_empty_studios()"))
            ).scalar_one()
        assert result["estudios_vacios"] == through_the_door

    async def test_without_the_door_it_is_minus_one_and_never_zero(
        self, factory, both_squared, monkeypatch
    ):
        """A zero there reads as «no studios nobody is inside», which is the most
        expensive sentence this page can say — §7 bis.1 paid for it once already."""

        # The door pointed at a function that is not there, which is exactly what a
        # database without migration 0126 answers. Asserted against the REAL
        # database and not against a fake session: `undefined_function` is the error
        # this has to survive, and only Postgres raises it.
        monkeypatch.setattr(
            storage_sweep,
            "EMPTY_STUDIOS_SQL",
            "SELECT count(*) FROM app_platform_empty_studios_that_do_not_exist()",
        )

        with capture_logs() as lines:
            counted = await storage_sweep._empty_studios(factory)

        assert counted == storage_sweep.STUDIOS_NOT_COUNTED
        assert counted != 0, "a zero here reads as «no hay estudios vacíos»"
        assert len(only(lines, "storage_sweep_empty_studios_unavailable")) == 1

    async def test_a_ghost_goes_RED_and_keeps_its_numbers(self, factory, model, both_squared):
        """The two halves of §7.1 at once: «cierra en `error` si hay algo que mirar»
        AND the series survives.

        Until wave 82 those were in conflict: every `error` row of `job_runs` had
        `detail` NULL, so a report that went red was a report with no numbers on
        exactly the days its numbers matter.
        """
        lost = key_of(model)
        await point_at(factory, model, lost)

        with pytest.raises(storage_sweep.GhostsFound) as caught:
            await storage_sweep.report_storage(factory)

        assert caught.value.detail["catalogo_fantasmas"] == 1
        assert "storage_ghosts_found" in str(caught.value), (
            "the watchdog quotes this message: it has to say where the keys are"
        )

    async def test_an_ORPHAN_does_NOT_go_red(self, factory, both_squared):
        """`corpus_health`'s own exception for `extra`, one bucket over.

        An orphan costs céntimos, nobody sees it, and its remedy is a person with
        `gsutil` on a bucket this worker deliberately cannot delete from (#130) —
        §6.10 of the dossier records a standing population of them that nothing is
        going to remove. A light the documented remedy cannot turn off is one people
        learn to ignore, and that would cost the ghosts their alarm.

        What answers «¿suben?» is the series, which is what this pass now writes.
        """
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/documentos/huerfano.pdf")

        result = await storage_sweep.report_storage(factory)

        assert result["huerfanos"] == 1
        assert result["fantasmas"] == 0, "this case is about the orphan and nothing else"


class TestTheORPHANKEYSAreWrittenDown:
    """Wave **83a**: the keys themselves, so the panel can NAME one.

    Until this wave `job_runs.detail` carried only counts, so `/almacen` could say
    «four orphans in `legacy`» and not WHICH four — and a screen that cannot name a key
    cannot offer to delete one. This is the half that made the §7 frontier's button
    possible; the button itself is the panel's and it re-checks everything.
    """

    async def test_an_orphan_arrives_with_its_key_under_its_class(self, factory, both_squared):
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/documentos/huerfano.pdf")
        write_object(documents, "un-tenant/sin-clase.pdf")

        result = await storage_sweep._sweep_documents(factory)

        keys = result["huerfanos_claves"]
        assert keys["documentos"]["claves"] == ["un-tenant/documentos/huerfano.pdf"]
        assert keys[KIND_LEGACY]["claves"] == ["un-tenant/sin-clase.pdf"]
        assert keys["documentos"]["omitidas"] == 0

    async def test_the_keys_agree_with_the_COUNT_of_their_own_class(self, factory, both_squared):
        """The two halves of the same pass, crossed.

        A list that does not add up to the number printed beside it is a table that
        gets distrusted once and ignored afterwards — `clases`'s own lesson, and here
        it decides whether a person believes the buttons are all of them.
        """
        documents, _, _ = both_squared
        for n in range(3):
            write_object(documents, f"un-tenant/documentos/h{n}.pdf")

        result = await storage_sweep._sweep_documents(factory)

        for kind, cells in result["clases"].items():
            listed = result["huerfanos_claves"].get(kind, {"claves": [], "omitidas": 0})
            assert cells["huerfanos"] == len(listed["claves"]) + listed["omitidas"], kind

    async def test_a_class_past_the_cap_says_how_many_it_LEFT_OUT(
        self, factory, both_squared, monkeypatch
    ):
        """`omitidas` and not a boolean, and the cap is lowered rather than exceeded.

        Writing two hundred and one objects to assert a cap would make this file the
        slowest in the suite to check arithmetic that does not depend on the number.
        What is asserted is that the cap BITES and that what it drops is counted: a
        `truncated: true` would say the list is short and lose the figure that tells a
        person pressing every button will not empty the class.
        """
        monkeypatch.setattr(storage_sweep, "ORPHAN_KEYS_KEPT", 2)
        documents, _, _ = both_squared
        for n in range(5):
            write_object(documents, f"un-tenant/documentos/h{n}.pdf")

        result = await storage_sweep._sweep_documents(factory)

        listed = result["huerfanos_claves"]["documentos"]
        assert len(listed["claves"]) == 2
        assert listed["omitidas"] == 3
        assert result["clases"]["documentos"]["huerfanos"] == 5, (
            "the cap is on the LIST and never on the count: a capped count would "
            "under-report the very thing the series exists to trend"
        )

    async def test_the_catalog_groups_its_keys_under_its_ONE_class(self, factory, stores):
        """By constant and not by key: over there the second segment is a MODEL id, so
        asking the key would group by model — a listing of four photos and not a set of
        classes (`kind_of_key`'s last paragraph)."""
        _, catalog, _ = stores
        write_object(catalog, key_of("un-modelo-que-nadie-apunta"))

        result = await storage_sweep._sweep_catalog(factory)

        assert list(result["huerfanos_claves"]) == [storage_sweep.CATALOG_KIND]
        assert len(result["huerfanos_claves"][storage_sweep.CATALOG_KIND]["claves"]) == 1

    async def test_a_store_that_could_not_be_LOOKED_at_says_so_with_an_empty_map(
        self, factory, monkeypatch
    ):
        """EMPTY and never absent, `clases`'s reason exactly: the reader paints a list,
        and a missing key would make «no pudimos mirar» look the same as «no hay ningún
        huérfano»."""
        assert "huerfanos_claves" in storage_sweep.CATALOG_NOT_LOOKED_AT
        assert storage_sweep.CATALOG_NOT_LOOKED_AT["huerfanos_claves"] == {}

    async def test_the_TEN_keys_the_series_is_read_through_do_not_move(self, factory, both_squared):
        """82a's series keys stay untouched, which is why this was additive.

        `black_box.read_sweep` and `/almacen`'s thirty-pass series both address this
        `detail` by those names; a rename would have restarted the history on the day
        the history became the point.
        """
        documents, _, _ = both_squared
        write_object(documents, "un-tenant/documentos/huerfano.pdf")

        result = await storage_sweep.sweep_storage(factory)

        for key in (
            "en_disco",
            "en_base",
            "huerfanos",
            "fantasmas",
            "efimeros_borrados",
            "bytes_en_base",
            "bytes_fantasmas",
            "clases",
            "catalogo_huerfanos",
            "estudios_vacios",
        ):
            assert key in result, f"{key} is what the series is read through"
        assert "catalogo_huerfanos_claves" in result, (
            "the catalog's keys travel under the store prefix, like every other flat "
            "key of this detail"
        )


class TestTheModelColumns:
    """The 3D model's two objects (#273) are crossed like the photo: an entry
    whose derivative is gone is a ghost fixed on ITS record, and the line says
    WHICH column — the panel's source and the worker's derivative have two
    different remedies."""

    async def test_a_model_with_both_objects_reports_nothing(self, factory, model, stores):
        _, catalog, _ = stores
        source = f"catalog/{model}/model/source-{uuid.uuid4().hex}.glb"
        web = f"catalog/{model}/model/web-{uuid.uuid4().hex}.glb"
        write_object(catalog, source)
        write_object(catalog, web)
        await point_model_at(factory, model, source, web)

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["fantasmas"] == 0 and result["huerfanos"] == 0
        assert only(lines, "catalog_model_ghost") == []
        assert result["en_base"] >= 2

    async def test_a_lost_derivative_is_a_ghost_naming_the_column(self, factory, model, stores):
        _, catalog, _ = stores
        source = f"catalog/{model}/model/source-{uuid.uuid4().hex}.glb"
        web = f"catalog/{model}/model/web-{uuid.uuid4().hex}.glb"
        write_object(catalog, source)
        await point_model_at(factory, model, source, web)

        with capture_logs() as lines:
            result = await storage_sweep._sweep_catalog(factory)

        assert result["fantasmas"] == 1
        ghosts = only(lines, "catalog_model_ghost")
        assert [(g["model_id"], g["key"], g["column"]) for g in ghosts] == [
            (str(model), web, "model_path")
        ]
        assert ghosts[0]["log_level"] == "error"
        assert only(lines, "catalog_image_ghost") == []
