# SPDX-License-Identifier: AGPL-3.0-or-later
# ruff: noqa: F811  (pytest fixtures imported from test_equipment_create)
"""`GET /v1/shoots/{id}/permits/{request_id}/draft` through the real stack (#313).

The shoot is created by the API so the engine files the three requirements the
location's boxes ask for; the two third parties are substituted in ONE name each
(`_spaces_at`, `_zones_at`) with answers shaped like the real ones (MITECO's
Saja-Besaya; ENAIRE's Santander zones as measured on 2026-09-29).
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from test_equipment_create import admin, client, tenant  # noqa: F401

from aerset_api.routes import authority_mail as route

pytestmark = pytest.mark.asyncio

ZONES = [
    {
        "name": "SANTANDER/Seve Ballesteros-Santander",
        "email": "Seguridad_operacional_SDR@aena.es",
        "message": "Coordinar en https://www.aena.es/es/corporativa/seguridad-operacional/tramites/x.html",
    },
    {
        "name": "CTR SANTANDER",
        "email": "",
        "message": "Solicitar en https://planea.enaire.es/nsf/login",
    },
    {"name": "TMA SANTANDER", "email": "", "message": ""},
]


async def _seed(admin, tenant) -> None:
    async with admin.begin() as conn:
        await conn.execute(
            text(
                "UPDATE tenant_settings SET op_legal_name='Aerial Uno SL', "
                "op_registration_number='ESP-RPAS-0001', op_phone='600000000', "
                "pil_first_name='Ana', pil_first_surname='Ruiz', pil_email='ana@example.test' "
                "WHERE tenant_id = :t"
            ),
            {"t": tenant},
        )


async def _shoot(client, admin, tenant) -> dict:
    await _seed(admin, tenant)
    project = (await client.post("/projects", json={"title": "Inicio Curso Aneto"})).json()["id"]
    location = (
        await client.post(
            "/locations",
            json={
                "name": "Ucieda",
                "lat": 43.235489,
                "lon": -4.219477,
                "environment": "RURAL",
                "in_ctr": True,
                "near_aerodrome": True,
                "in_protected_area": True,
            },
        )
    ).json()["id"]
    created = await client.post(
        "/shoots",
        json={
            "project_id": project,
            "location_id": location,
            "scheduled_date": "2031-10-03",
            "start_time": "12:00",
            "end_time": "18:00",
            "max_height_m": 60,
        },
    )
    assert created.status_code in (200, 201), created.text
    return created.json()


def _request(shoot: dict, code: str) -> str:
    return next(p["id"] for p in shoot["permit_requests"] if p["rule_code"] == code)


async def test_the_protected_space_letter_is_written_with_the_studios_facts(
    client, admin, tenant, monkeypatch
):
    async def spaces(_session, _lat, _lon):
        return [("Saja-Besaya", "Gobierno de Cantabria")]

    monkeypatch.setattr(route, "_spaces_at", spaces)
    shoot = await _shoot(client, admin, tenant)
    answer = await client.get(
        f"/shoots/{shoot['id']}/permits/{_request(shoot, 'PROTECTED_AREA_AUTH')}/draft"
    )
    assert answer.status_code == 200, answer.text
    draft = answer.json()
    assert draft["channel"] == "email"
    for fact in ("Aerial Uno SL", "ESP-RPAS-0001", "Ana Ruiz", "Saja-Besaya", "03/10/2031", "60 m"):
        assert fact in draft["body"], fact
    # No aircraft is assigned: the letter says so and names the gap.
    assert "aircraft" in draft["missing"]
    # Cantabria publishes an address and an e-office filing, both read on its
    # own site: the letter goes to the first and offers the second.
    assert draft["to"] == "dgbiodiversidad@cantabria.es"
    assert "recipient" not in draft["missing"]
    assert draft["form_url"].startswith("https://aplicacionesweb.cantabria.es/")
    assert any("transparencia.cantabria.es" in s["url"] for s in draft["sources"])


async def test_a_body_with_no_published_address_says_so_and_offers_its_office(
    client, admin, tenant, monkeypatch
):
    async def spaces(_session, _lat, _lon):
        return [("Sierra de Guadarrama", "Comunidad de Madrid")]

    monkeypatch.setattr(route, "_spaces_at", spaces)
    shoot = await _shoot(client, admin, tenant)
    draft = (
        await client.get(
            f"/shoots/{shoot['id']}/permits/{_request(shoot, 'PROTECTED_AREA_AUTH')}/draft"
        )
    ).json()
    assert draft["to"] is None
    assert "recipient" in draft["missing"]
    assert draft["form_url"].startswith("https://sede.comunidad.madrid/")


async def test_the_aerodrome_letter_goes_to_the_address_enaire_publishes(
    client, admin, tenant, monkeypatch
):
    async def zones(_lat, _lon):
        return ZONES

    monkeypatch.setattr(route, "_zones_at", zones)
    shoot = await _shoot(client, admin, tenant)
    draft = (
        await client.get(
            f"/shoots/{shoot['id']}/permits/{_request(shoot, 'AERODROME_PROXIMITY')}/draft"
        )
    ).json()
    assert draft["to"] == "Seguridad_operacional_SDR@aena.es"
    assert any("aena.es" in s["url"] for s in draft["sources"])


async def test_a_ctr_is_a_portal_request_with_enaires_link(client, admin, tenant, monkeypatch):
    async def zones(_lat, _lon):
        return ZONES

    monkeypatch.setattr(route, "_zones_at", zones)
    shoot = await _shoot(client, admin, tenant)
    draft = (
        await client.get(
            f"/shoots/{shoot['id']}/permits/{_request(shoot, 'CTR_COORDINATION')}/draft"
        )
    ).json()
    assert draft["channel"] == "portal"
    assert draft["to"] is None
    assert draft["portal_url"] == "https://planea.enaire.es/nsf/login"
    assert "CTR SANTANDER" in draft["body"] and "TMA" not in draft["body"]


async def test_another_rule_and_another_studio_are_404(client, admin, tenant):
    shoot = await _shoot(client, admin, tenant)
    other = next(
        p["id"]
        for p in shoot["permit_requests"]
        if p["rule_code"] not in route.mail.DRAFTABLE_RULES
    )
    assert (await client.get(f"/shoots/{shoot['id']}/permits/{other}/draft")).status_code == 404
    assert (
        await client.get(f"/shoots/{shoot['id']}/permits/{uuid.uuid4()}/draft")
    ).status_code == 404


async def test_the_assigned_aircraft_goes_into_the_letter(client, admin, tenant, monkeypatch):
    """The category of a drone is DRONE_STAB/DRONE_FPV, never a word «AIRCRAFT»
    (found driving the screen: a filter on a category that does not exist gave an
    AttributeError the moment a shoot had equipment)."""

    async def spaces(_session, _lat, _lon):
        return [("Saja-Besaya", "Gobierno de Cantabria")]

    monkeypatch.setattr(route, "_spaces_at", spaces)
    shoot = await _shoot(client, admin, tenant)
    drone = await client.post(
        "/equipment",
        json={
            "category": "DRONE_STAB",
            "brand": "DJI",
            "model": "Mini 3 Pro",
            "weight_g": 249,
            "eas_class": "C0",
            "serial": "3NZ-1",
            "class_label_confirmed": True,
        },
    )
    assert drone.status_code in (200, 201), drone.text
    remote = await client.post(
        "/equipment", json={"category": "REMOTE", "brand": "DJI", "model": "RC", "serial": "R-1"}
    )
    ids = [drone.json()["id"], remote.json()["id"]]
    assert (await client.put(f"/shoots/{shoot['id']}/equipment", json=ids)).status_code == 200
    draft = (
        await client.get(
            f"/shoots/{shoot['id']}/permits/{_request(shoot, 'PROTECTED_AREA_AUTH')}/draft"
        )
    ).json()
    assert "DJI Mini 3 Pro (249 g, clase C0, n.º de serie 3NZ-1)" in draft["body"]
    assert "RC" not in draft["body"].split("Aeronave")[1].split("\n")[0]
    assert "aircraft" not in draft["missing"]
