# SPDX-License-Identifier: AGPL-3.0-or-later
"""Mobile coverage, phase 1 (#305): the vocabulary in three places, the map address, and privacy.

What this file pins, none of which needs a database:

1. **One vocabulary, three copies, crossed.** The domain enums, the literals of
   migration 0145's CHECKs (read with `ast`, never imported: a migration must not
   import the domain) and the web's `lib/mobile-coverage.ts` (read as text). A
   need added to one and not the others is a red test here instead of a checkbox
   the database refuses, or a stored value no screen can paint.
2. **The ministry's map address**, which was MEASURED in a browser: the page
   names, the widget ids and Experience Builder's encoding rule (commas inside the
   value encoded, the one between parameters not). And the fallback: without a
   point, the national view — never a centre at 0,0, which is in the Gulf of
   Guinea.
3. **The note stays in the studio.** Dossier #291's decision 5 — whether it can
   ever become community data — is PENDING, so nothing outside the tenant's own
   API may read it: not the panel, not the worker, not the public MCP, and no
   `app_platform_*` function may return a whole `shoots` row.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from aerset_domain import mobile_coverage as mc
from aerset_domain.mobile_coverage import ConnectivityNeed, CoverageObserved

ROOT = Path(__file__).resolve().parents[3]
MIGRATION = next((ROOT / "apps/api/alembic/versions").glob("0145_*.py"))
WEB_VOCABULARY = ROOT / "apps/web/src/lib/mobile-coverage.ts"


def _migration_literal(name: str):
    tree = ast.parse(MIGRATION.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return ast.literal_eval(node.value)
    raise AssertionError(f"{MIGRATION.name} no longer assigns `{name}`")


def _web_array(name: str) -> list[str]:
    source = WEB_VOCABULARY.read_text(encoding="utf-8")
    match = re.search(rf"export const {name} = \[(.*?)\] as const", source, re.S)
    assert match, f"`{name}` not found in {WEB_VOCABULARY.name}"
    return re.findall(r"'([a-z_]+)'", match.group(1))


class TestTheVocabularyIsOneInThreePlaces:
    def test_the_needs_match_in_order(self):
        domain = [n.value for n in ConnectivityNeed]
        assert list(_migration_literal("_NEEDS")) == domain
        assert _web_array("CONNECTIVITY_NEEDS") == domain

    def test_the_observations_match_in_order(self):
        domain = [o.value for o in CoverageObserved]
        assert list(_migration_literal("_OBSERVED")) == domain
        assert _web_array("COVERAGE_OBSERVED") == domain

    def test_the_note_width_matches(self):
        assert _migration_literal("_NOTE_MAX_CHARS") == mc.NOTE_MAX_CHARS
        source = WEB_VOCABULARY.read_text(encoding="utf-8")
        assert f"NOTE_MAX_CHARS = {mc.NOTE_MAX_CHARS};" in source

    def test_the_web_module_imports_nothing(self):
        """So a test runner and any page can read it — the `packages/numbers` rule."""
        assert "import " not in WEB_VOCABULARY.read_text(encoding="utf-8")

    def test_the_probe_would_see_a_drift(self):
        """Anti-vacuity: the regex reads the real array, so a missing value shows."""
        assert _web_array("CONNECTIVITY_NEEDS")[0] == "network_rtk"
        assert len(_web_array("CONNECTIVITY_NEEDS")) == len(ConnectivityNeed)


class TestCanonicalNeeds:
    def test_repeats_fold_and_the_order_is_the_enums(self):
        got = mc.canonical_needs(["telemetry", "network_rtk", "telemetry"])
        assert got == [ConnectivityNeed.NETWORK_RTK, ConnectivityNeed.TELEMETRY]

    def test_empty_is_empty(self):
        assert mc.canonical_needs([]) == []

    def test_an_unknown_value_is_a_loud_error(self):
        with pytest.raises(ValueError):
            mc.canonical_needs(["satellite"])


class TestTheMinistryMapAddress:
    def test_centred_on_santander_as_measured(self):
        links = mc.map_links(43.4623, -3.8044)
        assert [link.technology for link in links] == ["5G", "4G"]
        base = "https://experience.arcgis.com/experience/ef9f55c81f304e5185fcdd7cecf98e7f"
        assert links[0].url == (
            f"{base}/page/5G#widget_683=center:-3.80440%2C43.46230%2C4326,scale:25000"
        )
        assert links[1].url == (
            f"{base}/page/4G#widget_756=center:-3.80440%2C43.46230%2C4326,scale:25000"
        )

    def test_the_commas_inside_the_value_are_encoded_and_the_separator_is_not(self):
        url = mc.map_links(28.1, -15.4)[0].url
        fragment = url.split("#", 1)[1]
        value = fragment.split("=", 1)[1]
        assert value.count(",") == 1, "exactly the separator between center and scale"
        assert "%2C" in value

    @pytest.mark.parametrize(
        ("lat", "lon"), [(None, None), (None, -3.8), (43.4, None), (95.0, 0.0), (0.0, 200.0)]
    )
    def test_without_a_usable_point_it_is_the_national_view(self, lat, lon):
        for link in mc.map_links(lat, lon):
            assert "#" not in link.url
            assert link.url.endswith(("/page/5G", "/page/4G"))

    def test_the_facts_to_cite_it(self):
        assert mc.MINISTRY_MAP.name == "Mapa de Servicios de Banda Ancha Móvil 2024"
        assert mc.MINISTRY_MAP.data_as_of.isoformat() == "2024-06-30"
        assert mc.MINISTRY_MAP.source_page.startswith("https://digital.gob.es/")


#: The trees that must never read the pilot's note. The tenant's own API is the
#: one reader; the agent reads shoots through explicit column lists.
OUTSIDE_THE_STUDIO = (
    ROOT / "apps/worker/src",
    ROOT / "apps/mcp/src",
    ROOT / "apps/agent/src",
)


class TestTheNoteStaysInTheStudio:
    @pytest.mark.parametrize("tree", OUTSIDE_THE_STUDIO, ids=lambda p: p.parent.name)
    def test_no_reader_outside_the_studio_names_the_columns(self, tree):
        if not tree.exists():
            pytest.skip(f"{tree} is not in this checkout")
        offenders = [
            str(path.relative_to(ROOT))
            for path in tree.rglob("*")
            if path.suffix in {".py", ".ts", ".tsx", ".astro"}
            and re.search(r"mobile_coverage_(note|observed)", path.read_text(encoding="utf-8"))
        ]
        assert offenders == [], (
            "The pilot's coverage note is tenant data and dossier #291's decision 5 "
            f"(community data) is pending; these read it from outside the studio: {offenders}"
        )

    def test_the_sweep_sees_the_one_reader_it_allows(self):
        """Anti-vacuity: the same regex finds the tenant's own API, so a sweep that
        reports nothing outside is a sweep that can see."""
        shoots = ROOT / "apps/api/src/aerset_api/routes/shoots.py"
        assert re.search(r"mobile_coverage_(note|observed)", shoots.read_text(encoding="utf-8"))

    def test_no_platform_function_returns_whole_shoot_rows(self):
        versions = ROOT / "apps/api/alembic/versions"
        offenders = [
            path.name
            for path in versions.glob("*.py")
            if re.search(
                r"RETURNS\s+SETOF\s+(public\.)?shoots\b", path.read_text(encoding="utf-8"), re.I
            )
        ]
        assert offenders == [], offenders
