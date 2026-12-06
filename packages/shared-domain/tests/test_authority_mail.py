# SPDX-License-Identifier: AGPL-3.0-or-later
"""The letter a filing needs (#313): complete when the studio knows, honest when not.

The owner wrote the Ucieda letter by hand on 2026-09-28 with every fact already in
LOWLEVEL. These pin that the letter carries those facts, that a fact the studio
does not hold shows up as «[falta: …]» and as a key the screen can act on, and
that no letter pronounces a permission (#223).
"""

from __future__ import annotations

import re
from datetime import date, time

import pytest

from aerset_domain import authority_mail as mail
from aerset_domain.no_promises import FORBIDDEN_BY_LOCALE

PARTY = mail.Party(
    operator_name="Aerial Uno SL",
    aesa_number="ESP-RPAS-0001",
    phone="600 000 000",
    email="ops@example.test",
    pilot_name="Ana Ruiz",
    pilot_certificate="A1/A3 y A2",
    insurer="Aseguradora X",
    insurance_policy="P-123",
    insurance_valid_until=date(2027, 1, 31),
)

OP = mail.Operation(
    project_title="Inicio Curso Aneto",
    scheduled_date=date(2026, 10, 3),
    place_name="Ucieda",
    lat=43.235489,
    lon=-4.219477,
    start_time=time(12, 0),
    end_time=time(18, 0),
    max_height_m=60,
    aircraft=(mail.Aircraft("DJI Mini 3 Pro", weight_g=249, eas_class="C0", serial="3NZ-1"),),
)


def _protected(op=OP, party=PARTY, recipient="dgbiodiversidad@example.test"):
    return mail.protected_area(
        op,
        party,
        spaces=["Saja-Besaya", "Valles altos del Nansa y Saja y Alto Campoo"],
        manager="Gobierno de Cantabria",
        recipient=recipient,
        recipient_name="Dirección General de Biodiversidad",
    )


def test_the_ucieda_letter_carries_every_fact_the_studio_holds():
    draft = _protected()
    for fact in (
        "Aerial Uno SL",
        "ESP-RPAS-0001",
        "Ana Ruiz",
        "600 000 000",
        "ops@example.test",
        "03/10/2026",
        "de 12:00 a 18:00 h",
        "43.235489, -4.219477",
        "60 m",
        "DJI Mini 3 Pro (249 g, clase C0, n.º de serie 3NZ-1)",
        "Saja-Besaya y Valles altos del Nansa y Saja y Alto Campoo",
        "Gobierno de Cantabria",
        "póliza P-123",
        "31/01/2027",
    ):
        assert fact in draft.body, fact
    assert "[falta" not in draft.body
    assert draft.missing == ()
    assert draft.to == "dgbiodiversidad@example.test"
    assert draft.channel is mail.Channel.EMAIL
    assert "Saja-Besaya" in draft.subject and "03/10/2026" in draft.subject


def test_a_fact_the_studio_does_not_hold_is_SAID_and_keyed():
    draft = _protected(party=mail.Party(operator_name="Aerial Uno SL"), recipient=None)
    assert "[falta: número de registro de operador de AESA]" in draft.body
    assert {"aesa_number", "phone", "email", "pilot_name", "recipient"} <= set(draft.missing)
    assert draft.to is None
    # Each key is reported once, however often the letter needs it.
    assert len(draft.missing) == len(set(draft.missing))


def test_no_aircraft_and_no_coordinates_are_said_too():
    op = mail.Operation(
        project_title="P", scheduled_date=date(2026, 10, 3), place_name="Sitio", max_height_m=None
    )
    draft = _protected(op=op)
    assert {"aircraft", "place", "schedule", "max_height"} <= set(draft.missing)


def test_an_aerodrome_letter_goes_to_the_address_enaire_publishes():
    draft = mail.aerodrome(
        OP,
        PARTY,
        aerodrome_name="SANTANDER/Seve Ballesteros-Santander",
        recipient="Seguridad_operacional_SDR@aena.es",
    )
    assert draft.to == "Seguridad_operacional_SDR@aena.es"
    assert "coordinación" in draft.body and "Seve Ballesteros" in draft.subject


def test_a_ctr_is_a_PORTAL_request_not_a_mail():
    draft = mail.controlled_airspace(
        OP, PARTY, zones=["CTR SANTANDER"], portal_url="https://planea.enaire.es/nsf/login"
    )
    assert draft.channel is mail.Channel.PORTAL
    assert draft.to is None and draft.portal_url.startswith("https://planea.enaire.es")
    assert "CTR SANTANDER" in draft.body


@pytest.mark.parametrize(
    "draft",
    [
        _protected(),
        mail.aerodrome(OP, PARTY, aerodrome_name="X", recipient="a@b.example"),
        mail.controlled_airspace(OP, PARTY, zones=["CTR X"], portal_url=None),
    ],
    ids=["protected", "aerodrome", "ctr"],
)
def test_no_letter_pronounces_a_permission(draft):
    """#223: the letter REQUESTS. It never says the flight is allowed or complies."""
    text = f"{draft.subject}\n{draft.body}"
    for name, (pattern, _destination) in FORBIDDEN_BY_LOCALE["es"].items():
        assert not re.search(pattern, text, re.IGNORECASE), name


def test_every_missing_key_has_its_words():
    assert set(mail.MISSING_LABELS) >= {
        "operator_name",
        "aesa_number",
        "phone",
        "email",
        "pilot_name",
        "aircraft",
        "recipient",
    }


# ---------------------------------------------------------------------------
# The recipients, and the twin list the web keeps
# ---------------------------------------------------------------------------

#: The 21 `protected_areas.authority` values MITECO publishes, measured in pro
#: on 2026-09-29. A key outside this set would never match a space.
MITECO_AUTHORITIES = {
    "Junta de Andalucía",
    "Generalitat Valenciana",
    "Generalitat de Cataluña",
    "Junta de Extremadura",
    "Gobierno de Canarias",
    "Gobierno de Aragón",
    "Junta de Castilla y León",
    "Junta de Castilla La Mancha",
    "Gobierno de las Islas Baleares",
    "Gobierno de Navarra",
    "Xunta de Galicia",
    "Principado de Asturias",
    "Gobierno Vasco",
    "Administración General del Estado",
    "Región de Murcia",
    "Gobierno de Cantabria",
    "Comunidad de Madrid",
    "Gobierno de la Rioja",
    "Organismo Autónomo Parques Nacionales",
    "Ciudad Autónoma de Ceuta",
    "Ciudad Autónoma de Melilla",
}


def test_every_contact_is_keyed_by_a_real_authority_and_cites_its_page():
    from aerset_domain.protected_area_contacts import CONTACTS, contact_for

    assert set(CONTACTS) <= MITECO_AUTHORITIES
    for authority, c in CONTACTS.items():
        assert c.source_url.startswith("https://"), authority
        assert c.email or c.form_url, f"{authority}: a contact with no way in"
        if c.email:
            assert re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", c.email), c.email
        if c.form_url:
            assert c.form_url.startswith("https://"), authority
    # The Ucieda case, and a body we deliberately left out.
    assert contact_for(" Gobierno de Cantabria ").email == "dgbiodiversidad@cantabria.es"
    assert contact_for("Gobierno Vasco") is None
    assert contact_for(None) is None


def test_the_web_lists_the_same_draftable_rules():
    from pathlib import Path

    api_ts = (Path(__file__).parents[3] / "apps/web/src/lib/api.ts").read_text()
    block = api_ts.split("export const DRAFTABLE_RULES", 1)[1].split("]);", 1)[0]
    assert set(re.findall(r"'([A-Z_]+)'", block)) == set(mail.DRAFTABLE_RULES)


def test_the_draft_screen_knows_which_gaps_are_the_situation():
    from pathlib import Path

    page = (
        Path(__file__).parents[3] / "apps/web/src/pages/studio/rodajes/[id]/correo.astro"
    ).read_text()
    block = page.split("const SITUATION_KEYS = [", 1)[1].split("]", 1)[0]
    assert set(re.findall(r"'([a-z_]+)'", block)) == set(mail.SITUATION_KEYS)
    assert set(mail.MISSING_LABELS) >= mail.SITUATION_KEYS


def test_an_aerodrome_enaire_does_not_name_is_a_gap_not_the_filings_title():
    draft = mail.aerodrome(OP, PARTY, aerodrome_name=None, recipient=None)
    assert "[falta: aeródromo afectado]" in draft.body
    assert {"aerodrome", "recipient"} <= set(draft.missing)
    assert "Ucieda" in draft.subject and draft.to_name is None
