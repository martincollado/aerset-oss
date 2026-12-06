# SPDX-License-Identifier: AGPL-3.0-or-later
"""The English titles of the permit catalogue and of the house templates, three copies in step.

The owner's decision of 2026-10-31 (issue #521): a permit rule's TITLE is interface and is
translated; its text, checklist line, notes, authority and citations are the regulation and
are not (`test_i18n_frontier.py`). The English lives in three places that cannot import
each other — the seed (what a fresh database gets), migration 0164 (what an existing one
got) and `checklists.HOUSE_TEMPLATES` (the domain's own copy of the templates) — so this
file is what keeps them one fact.
"""

from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path

from test_comment_stripping import ROOT

SEED = ROOT / "apps/api/src/aerset_api/scripts/seed.py"
MIGRATION = next((ROOT / "apps/api/alembic/versions").glob("0164_*.py"))


def _migration():
    spec = importlib.util.spec_from_file_location("m0164", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed_rules() -> list[dict]:
    tree = ast.parse(SEED.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "GLOBAL_RULES"
            and isinstance(node.value, ast.List)
        ):
            rules = []
            for element in node.value.elts:
                assert isinstance(element, ast.Dict)
                rule = {}
                for key, value in zip(element.keys, element.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value in {
                        "code",
                        "title",
                        "title_i18n",
                    }:
                        rule[key.value] = ast.literal_eval(value)
                rules.append(rule)
            return rules
    raise AssertionError("GLOBAL_RULES not found in seed.py")


def test_every_global_rule_has_its_english_title_in_the_seed() -> None:
    rules = _seed_rules()
    assert len(rules) >= 10, "the seed walk stopped finding the catalogue"
    missing = [r["code"] for r in rules if not r.get("title_i18n", {}).get("en")]
    assert not missing, f"global rules with no English title in seed.py: {missing}"


def test_the_seed_and_the_migration_say_the_same_titles() -> None:
    seed = {r["code"]: r["title_i18n"]["en"] for r in _seed_rules()}
    assert seed == _migration().RULE_TITLES_EN


def test_an_english_title_is_not_the_spanish_one() -> None:
    for rule in _seed_rules():
        assert rule["title_i18n"]["en"] != rule["title"], rule["code"]
        # No Spanish accent or inverted mark sneaks into an English title.
        assert not re.search(r"[áéíóúñ¿¡]", rule["title_i18n"]["en"]), rule["code"]


def test_the_templates_agree_with_the_domain_copy() -> None:
    from aerset_domain.checklists import HOUSE_TEMPLATES

    wanted = _migration().TEMPLATES_EN
    assert {t.kind: (t.title_en, t.description_en) for t in HOUSE_TEMPLATES} == wanted
    for t in HOUSE_TEMPLATES:
        assert t.title_en != t.title and t.description_en != t.description


def test_the_spanish_documents_never_read_the_translation() -> None:
    """The PDFs, the flight manual, the engine and the authority mails print `Rule.title`
    or the stored copy: none of them may reach for `title_i18n` or the translating helper."""
    spanish_only = [
        "apps/api/src/aerset_api/dossier.py",
        "apps/api/src/aerset_api/flight_sheet.py",
        "apps/api/src/aerset_api/occurrence_paper.py",
        "apps/api/src/aerset_api/routes/authority_mail.py",
        "apps/api/src/aerset_api/routes/flight_papers.py",
        "packages/shared-domain/src/aerset_domain/authority_mail.py",
        "packages/shared-domain/src/aerset_domain/permits",
    ]
    offenders = []
    for entry in spanish_only:
        path = ROOT / entry
        files = [path] if path.is_file() else sorted(path.rglob("*.py"))
        assert files, f"{entry} moved: the guard would look at nothing"
        for file in files:
            source = file.read_text(encoding="utf-8")
            if "title_i18n" in source or "rule_titles" in source:
                offenders.append(str(Path(file).relative_to(ROOT)))
    assert not offenders, (
        f"these Spanish-only surfaces read the title translation: {offenders}. "
        "A rule's title is translated on the studio's SCREENS only (owner's decision "
        "of 2026-10-31); the PDFs and the authority mails keep the Spanish one"
    )
