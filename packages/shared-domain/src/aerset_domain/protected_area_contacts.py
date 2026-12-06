# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where to write about a flight in a protected natural space, by managing body.

Keyed by the `authority` MITECO publishes on each space (`protected_areas.authority`,
e.g. «Gobierno de Cantabria»), which is who manages it. Each entry was READ on
the body's own official site, and carries the page and the date: this is shown
to pilots as the recipient of a letter, so an address that was guessed is worse
than no address — the draft then names the body and says the address is missing.

Only entries that could be verified are here; the rest fall back to «falta:
dirección del destinatario», never to a pattern.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Contact:
    body: str
    email: str | None
    form_url: str | None
    source_url: str
    read_on: date


_READ = date(2026, 9, 29)

#: Filled from the official sites; see the module header for the rule.
#:
#: Keyed by the `authority` MITECO publishes (the 21 values measured in pro on
#: 2026-09-29). Left out on purpose, and each falls back to «[falta: …]»:
#:
#: - «Gobierno Vasco»: the spaces are run by the three Diputaciones Forales and
#:   only Gipuzkoa publishes an address; one of three would be wrong for the
#:   other two.
#: - «Gobierno de Canarias»: each Cabildo authorises its own island.
#: - «Xunta de Galicia»: only the generic registry was found.
#: - «Gobierno de la Rioja», the two autonomous cities, the State and the
#:   national parks body: nothing published for a drone request.
CONTACTS: dict[str, Contact] = {
    "Gobierno de Cantabria": Contact(
        body="Dirección General de Montes y Biodiversidad",
        email="dgbiodiversidad@cantabria.es",
        form_url=(
            "https://aplicacionesweb.cantabria.es/sede/catalogo-de-tramites/tramite/"
            "autorizaciones-en-parques-naturales-y-aneis/1214"
        ),
        source_url=(
            "https://transparencia.cantabria.es/detalle/-/journal_content/"
            "56_INSTANCE_DETALLE/3551375/44451738"
        ),
        read_on=_READ,
    ),
    "Gobierno de Aragón": Contact(
        body="Servicio de Espacios Protegidos del Gobierno de Aragón",
        email="espaciosnaturales@aragon.es",
        form_url=(
            "https://www.aragon.es/tramitador/-/tramite/usos-y-actividades-en-zonas-con-"
            "planes-de-ordenacion-de-recursos-naturales-de-recuperacion-de-especies-con-"
            "planes-de-conservacion-y-red-natura-2000/autorizacion-para-vuelo-de-dron-"
            "sistema-aereo-no-tripulado-uas"
        ),
        source_url="https://www.aragon.es/-/vuelo-drones-espacios-naturales-protegidos",
        read_on=_READ,
    ),
    "Gobierno de las Islas Baleares": Contact(
        body="Dirección General de Medio Natural y Gestión Forestal",
        email="autoritzacions@dgmedinatural.caib.es",
        form_url="https://www.caib.es/seucaib/es/200/persones/tramites/tramite/6292208",
        source_url="https://www.caib.es/sites/xarxanatura/es/uso_de_drones/",
        read_on=_READ,
    ),
    "Junta de Castilla y León": Contact(
        body="Dirección General de Patrimonio Natural y Política Forestal",
        email="espacios.naturales@jcyl.es",
        form_url=None,
        source_url=(
            "https://medioambiente.jcyl.es/web/es/vuelos-dron-resrticciones-requerimientos.html"
        ),
        read_on=_READ,
    ),
    "Junta de Castilla La Mancha": Contact(
        body="Red de Áreas Protegidas de Castilla-La Mancha",
        email="areasprotegidas_clm@jccm.es",
        form_url="https://www.jccm.es/tramites/1002790",
        source_url=(
            "https://medionatural.castillalamancha.es/content/volar-un-dron-en-la-laguna-de-manjavacas"
        ),
        read_on=_READ,
    ),
    "Generalitat Valenciana": Contact(
        body="Servicio de Gestión de Espacios Naturales Protegidos",
        email="espacios_naturales@gva.es",
        form_url="https://sede.gva.es/es/detall-tramit?id_proc=G95565",
        source_url="https://sede.gva.es/es/detall-departament?id_dept=24172",
        read_on=_READ,
    ),
    "Gobierno de Navarra": Contact(
        body="Sección de Espacios Naturales y Especies Protegidas",
        email="espacios.especies@navarra.es",
        form_url=(
            "https://administracionelectronica.navarra.es/RGE2/gestorinstancia.aspx"
            "?idinstancia=2012952&idioma=es"
        ),
        source_url="https://www.navarra.es/es/tramites/on/-/line/autorizacion-para-el-vuelo-de-drones",
        read_on=_READ,
    ),
    # No address published: the filing goes through the regional e-office.
    "Junta de Andalucía": Contact(
        body="Delegación Territorial de Sostenibilidad y Medio Ambiente de la provincia",
        email=None,
        form_url="https://www.juntadeandalucia.es/servicios/sede/tramites/procedimientos/detalle/727.html",
        source_url="https://www.juntadeandalucia.es/servicios/sede/tramites/procedimientos/detalle/727.html",
        read_on=_READ,
    ),
    "Principado de Asturias": Contact(
        body="Servicio de Espacios Protegidos del Principado de Asturias",
        email=None,
        form_url="https://miprincipado.asturias.es/-/dboid-6269000008485291807573",
        source_url="https://miprincipado.asturias.es/-/dboid-6269000008485291807573",
        read_on=_READ,
    ),
    "Generalitat de Cataluña": Contact(
        body="Direcció General de Polítiques Ambientals i Medi Natural",
        email=None,
        form_url=(
            "https://tramits.gencat.cat/en/tramits/tramits-temes/"
            "Autoritzacio-dactivitats-en-espais-naturals-protegits"
        ),
        source_url=(
            "https://tramits.gencat.cat/en/tramits/tramits-temes/"
            "Autoritzacio-dactivitats-en-espais-naturals-protegits"
        ),
        read_on=_READ,
    ),
    "Junta de Extremadura": Contact(
        body="Servicio de Conservación de la Naturaleza y Áreas Protegidas",
        email=None,
        form_url="https://www.juntaex.es/w/3828?inheritRedirect=true",
        source_url="https://www.juntaex.es/w/3828?inheritRedirect=true",
        read_on=_READ,
    ),
    "Comunidad de Madrid": Contact(
        body="Dirección General de Biodiversidad y Gestión Forestal",
        email=None,
        form_url=(
            "https://sede.comunidad.madrid/autorizaciones-licencias-permisos-carnes/"
            "autorizacion-actividades-medio-natural"
        ),
        source_url=(
            "https://sede.comunidad.madrid/autorizaciones-licencias-permisos-carnes/"
            "autorizacion-actividades-medio-natural"
        ),
        read_on=_READ,
    ),
    "Región de Murcia": Contact(
        body="Dirección General de Patrimonio Natural y Acción Climática",
        email=None,
        form_url="https://sede.carm.es/web/pagina?IDCONTENIDO=482&IDTIPO=240&RASTRO=c%24m40288",
        source_url="https://sede.carm.es/web/pagina?IDCONTENIDO=482&IDTIPO=240&RASTRO=c%24m40288",
        read_on=_READ,
    ),
}


def contact_for(authority: str | None) -> Contact | None:
    if not authority:
        return None
    return CONTACTS.get(authority.strip())
