# SPDX-License-Identifier: AGPL-3.0-or-later
"""What separates a VERIFIED lead time from a CURATED one, pinned with no database.

Issue #35 was not asking for some numbers to change: it asked that it stop being
possible to **read the same way** a lead time checked against the BOE and one
somebody set by eye. That is a property of the list, not of the database, so it is
checked here, which is where the list is in front of you.

Three things fall over on their own if nobody holds them up, and all three have
already happened in this repository in other tables:

1. **A new lead time is born verified without anybody verifying it.** It is the
   shape a promise takes when the default value is the optimistic one.
2. **A lead time is marked verified and does not say against what.** «Lo miré»
   with no quotation is exactly the state we come from.
3. **An unverified lead time keeps quiet**, which is the worst of the three:
   indistinguishable from a good one on the screen of whoever is planning a shoot.

And a fourth one that is of another family and therefore has its own test at the
end: that `lead_time_verified` can be WRITTEN from outside. It asserts something
about OUR verification work, not about the regulation — just like
`equipment.specs_source` (#78) —, so a tenant cannot declare its own rule
verified.
"""

from datetime import date

import pytest

from aerset_api.routes.permits import PermitRuleIn, PermitRuleOut
from aerset_api.scripts.seed import GLOBAL_RULES

#: The BOE is the only source of this catalogue that publishes a lead time. A rule
#: marked verified has to cite a regulation, not a portal or a guide: a guide can
#: explain the procedure and not give the figure, which is exactly what happens
#: with the operational declaration.
NORM_DOMAINS = ("boe.es", "eur-lex.europa.eu")

WITH_A_LEAD_TIME = [r for r in GLOBAL_RULES if r.get("lead_time_days") is not None]
WITHOUT_A_LEAD_TIME = [r for r in GLOBAL_RULES if r.get("lead_time_days") is None]

#: The rules that were verified and came out WITHOUT a lead time. Verifying an
#: absence is verifying: the procedure was looked for in the regulation and does
#: not exist, which is a result and not a hole. Any other rule with no lead time is
#: simply unchecked. `INSURANCE_RC` joined on 2026-09-17 (wave 92): art. 8 of RD
#: 517/2024 says WHO must hold a policy and names nobody to file it with.
AUSENCIA_VERIFICADA = {"NIGHT_OPS", "INSURANCE_RC"}


def test_the_split_is_the_one_that_was_measured() -> None:
    """Ten global rules; six USED TO carry a lead time and five do.

    It is not decoration: issue #35 was sized with six, and the sixth —night ops—
    stopped having one because there was no regulation behind it. A new rule with
    a lead time is one more legal claim that somebody has to sustain.
    """
    assert len(GLOBAL_RULES) == 10
    assert len(WITH_A_LEAD_TIME) == 5
    assert {r["code"] for r in WITHOUT_A_LEAD_TIME} & AUSENCIA_VERIFICADA == AUSENCIA_VERIFICADA


@pytest.mark.parametrize("rule_row", WITH_A_LEAD_TIME, ids=lambda r: r["code"])
def test_every_lead_time_says_whether_it_was_checked_and_against_what(rule_row: dict) -> None:
    """Not one mute lead time: verified or not, always with its reason written."""
    note = rule_row.get("lead_time_note")
    assert note, f"{rule_row['code']} carries a lead time and does not say whether it was checked"
    assert rule_row.get("source_url"), f"{rule_row['code']} carries a lead time and cites nothing"

    if rule_row.get("lead_time_verified"):
        # Verified = there is a regulation behind it that publishes the figure.
        assert any(d in rule_row["source_url"] for d in NORM_DOMAINS), (
            f"{rule_row['code']} claims to be verified citing {rule_row['source_url']}, "
            "which is not a regulation. A guide explaining the procedure does not "
            "publish the lead time."
        )
    else:
        # Unverified = the note has to say so in those words, because it is what
        # the operator ends up reading.
        assert "SIN VERIFICAR" in note, (
            f"{rule_row['code']} is not verified and its note does not say so: "
            "a curated lead time that is not announced as such reads as a fact."
        )


@pytest.mark.parametrize("rule_row", WITHOUT_A_LEAD_TIME, ids=lambda r: r["code"])
def test_a_rule_with_no_lead_time_is_only_declared_verified_if_it_is(rule_row: dict) -> None:
    """Marking as verified what was never looked at is the promise this goes against.

    The three conditions that never had a lead time (registration, DRI and the
    class-marking blocker) have not been contrasted, so they cannot carry the
    flag. Night ops was, and since wave 92 the insurance was too — against
    article 8 — and that is why both are named.
    """
    if rule_row["code"] in AUSENCIA_VERIFICADA:
        assert rule_row.get("lead_time_verified"), (
            f"{rule_row['code']} lost its lead time once it was checked: that is a verified "
            "result and it has to be recorded as one"
        )
        assert rule_row.get("lead_time_note"), (
            f"{rule_row['code']} does not say why it carries no lead time"
        )
    else:
        assert not rule_row.get("lead_time_verified"), (
            f"{rule_row['code']} claims to be verified without anybody having looked at its lead time"
        )


def test_no_rule_still_asks_to_verify_an_already_verified_lead_time() -> None:
    """The copy and the flag cannot say different things.

    The text the operator saw said «Plazo por defecto: N días. VERIFICA». Leaving
    it in place on a rule already contrasted against the BOE turns a datum into a
    doubt; removing it from one that could NOT be contrasted is worse still. So the
    sentence may only survive where `lead_time_verified` is false.
    """
    for rule_row in WITH_A_LEAD_TIME:
        text = rule_row.get("description_md") or ""
        if rule_row.get("lead_time_verified"):
            assert "Plazo por defecto" not in text, (
                f"{rule_row['code']} is verified and its description still "
                "calls it «plazo por defecto»"
            )


def test_the_two_lead_times_from_the_regulation_are_the_month_of_article_43() -> None:
    """ATS coordination and aerodrome coordination are THE SAME procedure.

    It is painted as two rules because the operator arrives by two routes, but the
    lead time comes from the same article 43 of RD 517/2024 and therefore they
    cannot part ways without somebody deciding so: if one day they diverge, it is
    because somebody edited one and forgot the other.
    """
    by_code = {r["code"]: r for r in GLOBAL_RULES}
    ctr = by_code["CTR_COORDINATION"]
    aerodromo = by_code["AERODROME_PROXIMITY"]
    assert ctr["lead_time_days"] == aerodromo["lead_time_days"] == 30
    assert ctr["source_url"] == aerodromo["source_url"]
    assert ctr["lead_time_verified"] and aerodromo["lead_time_verified"]


def test_night_ops_has_no_lead_time_because_there_is_no_procedure() -> None:
    """What was checked was an ABSENCE, and an absence is verified too.

    RD 517/2024 does not mention night flight in any article. Putting a lead time
    back on it requires finding the procedure that justifies it, not remembering
    that there used to be a five.
    """
    nocturno = next(r for r in GLOBAL_RULES if r["code"] == "NIGHT_OPS")
    assert nocturno["lead_time_days"] is None
    assert nocturno["lead_time_verified"]
    assert "no menciona el vuelo nocturno" in nocturno["lead_time_note"]


def test_the_verification_flag_is_not_accepted_from_the_client() -> None:
    """Same frontier as `equipment.specs_source`, and for the same reason.

    `PermitRuleOut` inherits from `PermitRuleIn`, which is how an input constraint
    sneaks into the output (the `PieceOut` trap). Here the danger runs the other
    way: an OUTPUT field that ends up in the input lets a tenant declare verified a
    rule it made up itself.
    """
    assert "lead_time_verified" not in PermitRuleIn.model_fields
    assert "lead_time_note" not in PermitRuleIn.model_fields
    assert "lead_time_verified" in PermitRuleOut.model_fields
    assert "lead_time_note" in PermitRuleOut.model_fields

    # And it is not enough that it is not declared: if the model accepted extras,
    # the body would go through anyway.
    rule = PermitRuleIn.model_validate(
        {
            "code": "MIA",
            "title": "Regla propia",
            "checklist_label": "Hecho",
            "lead_time_days": 3,
            "lead_time_verified": True,
        }
    )
    assert not hasattr(rule, "lead_time_verified")


def test_the_readme_states_the_same_lead_times_as_the_code() -> None:
    """The README table had already parted ways with the code, and silently.

    It said 10 days for `URBAN_INTERIOR` when the rule has seeded 5 from the
    start, and it attributed to it a weight condition the rule does NOT have on
    purpose. Nobody saw it because nothing checks a prose table. Same discipline as
    `test_plan_limits_web.py`: the only place that has both in front of it is a
    test.
    """
    import re
    from pathlib import Path

    readme = (Path(__file__).resolve().parents[3] / "README.md").read_text(encoding="utf-8")
    by_code = {r["code"]: r for r in GLOBAL_RULES}

    rows = dict(re.findall(r"^\| `(\w+)` \|[^|]*\|[^|]*\| ([^|]+?) \|", readme, re.MULTILINE))
    assert set(rows) == set(by_code), (
        f"The README does not list the same rules: extra {sorted(set(rows) - set(by_code))}, "
        f"missing {sorted(set(by_code) - set(rows))}"
    )

    for code, cell in rows.items():
        expected = by_code[code]["lead_time_days"]
        written = re.match(r"(\d+) d", cell.strip())
        if expected is None:
            assert written is None, (
                f"The README gives {cell.strip()} to {code}, which has no lead time"
            )
        else:
            assert written and int(written.group(1)) == expected, (
                f"The README says «{cell.strip()}» for {code} and the code says {expected} d"
            )


def test_the_review_date_is_the_day_the_regulation_was_read() -> None:
    """A datum with an old date lies about its freshness, not about its value."""
    from aerset_api.scripts.seed import REVIEWED

    assert date(2026, 8, 12) == REVIEWED


# --- wave 92: the keys a rule USES are keys the engine KNOWS ---------------------


def test_every_seeded_condition_key_is_one_the_engine_evaluates() -> None:
    """The half that makes `rule_applies`' tolerance safe.

    Since wave 92 the engine no longer raises on an unknown condition key: it
    applies the rule and logs, so the rollout minute between a migration and the
    pods does not 500. What that tolerance must never cover is a key a developer
    seeds against code that does not read it — that rule would fire for everybody,
    for ever, with an ERROR line as its only symptom. This is where it goes red.
    """
    from aerset_domain.permits.engine import KNOWN_CONDITION_KEYS

    for rule in GLOBAL_RULES:
        unknown = set(rule["conditions"]) - KNOWN_CONDITION_KEYS
        assert not unknown, (
            f"{rule['code']} uses condition keys the engine does not read: {unknown}"
        )


def test_the_insurance_rule_is_what_article_8_says_and_the_migration_agrees() -> None:
    """Two copies of one row — the seed for a laptop, migration 0131 for a
    cluster — and the only thing that keeps them one row is this cross."""
    import importlib.util
    from pathlib import Path

    rule = next(r for r in GLOBAL_RULES if r["code"] == "INSURANCE_RC")
    assert rule["conditions"] == {"subcategory": ["A2", "SPECIFIC", "CERTIFIED"]}
    assert "dentro de subcategoría A2" in rule["description_md"]
    assert "quedan excepcionadas" in rule["description_md"]
    assert rule["lead_time_verified"] and rule["lead_time_days"] is None
    assert "boe.es" in rule["source_url"]

    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    [path] = versions.glob("0131_*.py")
    spec = importlib.util.spec_from_file_location("m0131", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    for key, value in module.INSURANCE_RC.items():
        assert rule[key] == value, f"seed.py and 0131 disagree on INSURANCE_RC.{key}"
    assert rule["reviewed_at"] == module.REVIEWED_AT


# --- 2026-10-19: the protected-area rule is a consultation; the CTR rule says 60 m ----


def _boe_text(name: str) -> str:
    """A literal excerpt of the consolidated BOE, cut with `curl` (never summarised)."""
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "packages/shared-domain/tests/boe" / name
    return " ".join(path.read_text(encoding="utf-8").split())


def test_the_protected_area_rule_is_a_consultation_that_quotes_article_54_5() -> None:
    """Option A (the owner, 2026-10-19). ENAIRE publishes every natural space and ZEPA as
    an informative zone («Datos NO AIP») that implies no aeronautical restriction or
    authorisation, so a rule that said «exigen autorización» asserted more than its own
    source. It stays, as a consultation to the manager, and what always rules is quoted
    from the consolidated BOE."""
    rule = next(r for r in GLOBAL_RULES if r["code"] == "PROTECTED_AREA_AUTH")
    text = " ".join(rule["description_md"].split())

    assert rule["title"] == "Consulta al gestor del espacio natural protegido"
    assert rule["checklist_label"] == "Consultado el gestor del espacio"
    assert rule["conditions"] == {"in_protected_area": True}  # it still fires
    assert "BOE-A-2007-21490" in rule["source_url"]  # Ley 42/2007, the norm that always rules
    assert "exigen autorización" not in text

    # Art. 54.5 of Ley 42/2007, word for word, and present in the BOE excerpt.
    article_54_5 = (
        "Queda prohibido dar muerte, dañar, molestar o inquietar intencionadamente a los "
        "animales silvestres, sea cual fuere el método empleado o la fase de su ciclo biológico."
    )
    assert article_54_5 in text
    assert article_54_5 in _boe_text("ley42_2007_articulo_54.txt")

    # ENAIRE's own sentence on those zones (REMARKS_TXT, identical in all 3.135 of them,
    # read on 2026-10-19), in the lower case it takes inside a sentence of ours.
    assert (
        "no implica la restricción o autorización para el sobrevuelo conforme a la "
        "normativa aeronáutica" in text
    )
    # And the three things the owner asked it to say.
    assert "plan rector" in text and "PRUG" in text and "decreto autonómico" in text
    assert "artículo 37 del RD 517/2024" in text

    # The lead time keeps its three states: a cushion, unverified, and it says so.
    assert rule["lead_time_days"] == 30 and rule["lead_time_verified"] is False
    assert "SIN VERIFICAR" in rule["lead_time_note"]
    assert "colchón" in rule["lead_time_note"]


def test_the_ctr_rule_states_the_60_m_vlo_exemption_with_its_literal_quote() -> None:
    """RD 517/2024 art. 42.2.a and 42.3, and what the product does NOT know (VLOS)."""
    rule = next(r for r in GLOBAL_RULES if r["code"] == "CTR_COORDINATION")
    text = " ".join(rule["description_md"].split())
    article = _boe_text("rd517_articulos_41_42.txt")

    clause_a = (
        "con UAS dentro del alcance visual del piloto («VLOS» por sus siglas en inglés de "
        "«Visual Line Of Sight»), a una altura máxima de 60 metros y fuera de las zonas "
        "geográficas de UAS generales por razón de la seguridad operacional en el entorno "
        "de los aeródromos o helipuertos, civiles o militares, establecidas en el "
        "artículo 41"
    )
    exempt = (
        "exentas de la presentación de un plan de vuelo (FPL) y de la previa autorización "
        "del control de tránsito aéreo"
    )
    for quote in (clause_a, exempt):
        assert quote in text
        assert quote in article

    # The product does not know whether the flight is VLOS, and says so.
    assert "no sabe si tu vuelo es VLOS" in text
    assert "BVLOS" in text
    # Still the same lead time, still verified: only the description moved.
    assert rule["lead_time_days"] == 30 and rule["lead_time_verified"] is True
    assert "Sin respuesta afirmativa expresa no se puede volar" in text


def test_migration_0163_carries_the_same_text_as_the_seed() -> None:
    """Two copies of one row (the seed for a laptop, 0163 for a cluster)."""
    import importlib.util
    from pathlib import Path

    by_code = {r["code"]: r for r in GLOBAL_RULES}
    versions = Path(__file__).resolve().parents[1] / "alembic" / "versions"
    [path] = versions.glob("0163_*.py")
    spec = importlib.util.spec_from_file_location("m0163", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    protected = by_code["PROTECTED_AREA_AUTH"]
    assert protected["title"] == module.PA_TITLE
    assert protected["checklist_label"] == module.PA_LABEL
    assert protected["source_url"] == module.PA_SOURCE
    assert protected["description_md"] == module.PA_DESCRIPTION
    assert protected["lead_time_note"] == module.PA_NOTE
    assert by_code["CTR_COORDINATION"]["description_md"] == module.CTR_DESCRIPTION
    assert (
        module.REVIEWED_AT == protected["reviewed_at"] == by_code["CTR_COORDINATION"]["reviewed_at"]
    )
