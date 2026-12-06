# SPDX-License-Identifier: AGPL-3.0-or-later
"""Castellano — the language the product is WRITTEN in.

Issue **#226**. **Not one of these strings is new.** Every one of them was cut
from the `build_*_email` that used to hold it, character for character, accents
and missing accents included: this file is a move and never a rewrite, which is
what lets the wave assert that the Spanish mails did not change a single byte
(`scripts/mail_preview.py` diffed against the baseline of the previous state).

Two things that look like mistakes and are not:

  - **The plain-text parts have no accents in six of the nine mails.** Each of
    those builders says why in its own comment — it is what a text client and a
    spam filter read and there is nothing to gain by risking the encoding — and
    the two billing ones do carry them. The inconsistency is older than this
    catalogue and is preserved deliberately; a translation diff is not the place
    to fix copy (appendix E3 of the dossier, the «cuenta de google» rule).
  - **`notice_soon` says «en 1 días» when a document expires tomorrow.** That is
    the sentence the job has been writing into `notifications` all along, so it
    is what a person has already been reading, and correcting it here would
    change the panel's text inside a diff nobody reviewed as copy. The English
    one below is written properly from the start — see the note there.
"""

from __future__ import annotations

from aerset_domain.messages.shapes import (
    AgentFlightMessages,
    BatteryHealthMessages,
    BetaInviteMessages,
    ConsentMessages,
    ContactReplyMessages,
    ContactSummaryMessages,
    EquipmentWarningMessages,
    ExpiryMessages,
    FixedLines,
    FleetAlertMessages,
    FlightConditionMessages,
    FlightContextMessages,
    FlightExportMessages,
    FlightImportMessages,
    FlightPapersMessages,
    FlightStatsMessages,
    JobAlertMessages,
    JobBoardMessages,
    JobMatchMessages,
    LiveAlertMessages,
    MailMessages,
    MoneyMessages,
    NotamMessages,
    NotFoundMessages,
    NoticeKindMessages,
    NoticeKinds,
    NoticeMailMessages,
    OccurrenceMessages,
    PaymentFailedMessages,
    PreflightVideoMessages,
    QuotaMessages,
    RecordedTrackMessages,
    RefusalMessages,
    ShellMessages,
    SpotSuggestionMessages,
    SupportReplyMessages,
    TeamInviteMessages,
    TrainingMessages,
    TrialEndMessages,
    ViabilityMessages,
    WaitlistConfirmMessages,
)

_SIGNATURE = "--\nAerset · Gestión de rodaje aéreo\nNo es asesoramiento legal.\n"
_SIGNATURE_ASCII = "--\nAerset - Gestion de rodaje aereo\nNo es asesoramiento legal.\n"

MESSAGES = MailMessages(
    shell=ShellMessages(
        footer_tagline="Gestión de rodaje aéreo",
        footer_disclaimer="No es asesoramiento legal",
        plain_signature=_SIGNATURE,
        plain_signature_ascii=_SIGNATURE_ASCII,
    ),
    money=MoneyMessages(
        period_month="al mes",
        period_year="al año",
        period_week="a la semana",
        period_day="al día",
        every_n_months="cada {count} meses",
        every_n_years="cada {count} años",
        every_n_weeks="cada {count} semanas",
        every_n_days="cada {count} días",
        tax_exclusive=", más IVA",
        tax_inclusive=", IVA incluido",
    ),
    beta_invite=BetaInviteMessages(
        subject="Tu acceso a Aerset",
        preheader="Tu dirección ya está en la lista. Se entra con Google.",
        kicker="Invitación",
        title="Tienes acceso a Aerset",
        plain_body="""\
Tienes acceso a Aerset.

Estamos en pruebas cerradas con un grupo pequeño de operadores, y tu direccion
({to}) ya esta dentro.

Entra aqui: {login}

Se entra con Google, con esta misma direccion. No hay contrasena que crear.

Dentro tienes tus proyectos y rodajes, el catalogo de aeronaves con lo que exige
cada una para volar en ciudad y en campo, tu libro de vuelo y el control de
caducidades de la documentacion.

{closing}{signature}""",
        plain_closing_reply=(
            "Si algo no encaja o se te ocurre que falta, responde a este correo: para eso te\n"
            "hemos invitado.\n\n"
        ),
        html_intro=(
            "Estamos en pruebas cerradas con un grupo pequeño de operadores, y tu "
            "dirección (<strong>{to}</strong>) ya está dentro."
        ),
        button="Entrar al estudio",
        html_google="Se entra con Google, con esta misma dirección. No hay contraseña que crear.",
        html_inside=(
            "Dentro tienes tus proyectos y rodajes, el catálogo de aeronaves con lo que "
            "exige cada una para volar en ciudad y en campo, tu libro de vuelo y el "
            "control de caducidades de la documentación."
        ),
        note_reply=(
            "Si algo no encaja o se te ocurre que falta, responde a este correo: para eso "
            "te hemos invitado."
        ),
    ),
    expiry=ExpiryMessages(
        notice_clash=(
            "Caduca el {expires} y no cubre el rodaje del {clash}. "
            "Renuévalo antes o el rodaje se queda sin cobertura."
        ),
        notice_expired="Caducó el {expires}.",
        # Both the same, and see the field's note in `shapes.py`: this is the
        # sentence already stored in `notifications`, «en 1 días» included.
        notice_soon_one="Caduca el {expires}, en {days} días.",
        notice_soon_many="Caduca el {expires}, en {days} días.",
        term_overdue_one="Caducó hace {days} día",
        term_overdue_many="Caducó hace {days} días",
        term_today="Caduca hoy",
        term_left_one="{days} día",
        term_left_many="{days} días",
        subject_one="Aerset · {verb} «{title}» el {date}",
        subject_verb_expired="Caducó",
        subject_verb_expires="Caduca",
        subject_many="Aerset · {count} documentos tuyos caducan pronto",
        plain_opening_one="Tienes un documento con la caducidad encima.",
        plain_opening_many="Tienes {count} documentos con la caducidad encima.",
        plain_line="- {title}: {body}",
        renew_one="Renuévalo",
        renew_many="Renuévalos",
        plain_closing_link="{verb} y actualiza la fecha aquí: {link}\n",
        plain_closing_no_link="{verb} y actualiza la fecha en Documentos, dentro del estudio.\n",
        plain_panel_note=(
            "Este aviso también está esperándote en el panel del estudio: si el correo\n"
            "se pierde, la notificación no.\n\n"
        ),
        callout_uncovered_title="Hay rodajes sin cubrir",
        callout_overdue_title="Alguno ya está fuera de plazo",
        callout_uncovered_many=(
            "{count} de estos documentos no cubren un rodaje que ya tienes reservado."
        ),
        callout_uncovered_one=(
            "Uno de estos documentos no cubre un rodaje que ya tienes reservado."
        ),
        callout_some_expired="Alguno de estos documentos ya ha caducado.",
        callout_single_clash_title="No cubre un rodaje reservado",
        callout_single_clash_text=(
            "Renuévalo antes o el rodaje del {date} se queda sin cobertura."
        ),
        callout_single_expired_title="Fuera de plazo",
        callout_single_expired_text=(
            "Este documento ya ha caducado. Renuévalo y actualiza la fecha."
        ),
        html_paragraph_many="Tienes <strong>{count} documentos</strong> con la caducidad encima.",
        html_paragraph_one="Tienes un documento con la caducidad encima.",
        html_bullet="{title} — {body}",
        row_document="Documento",
        row_expires_on="Caduca el",
        row_term="Plazo",
        button="Abrir Documentos",
        note=(
            "Este aviso también está esperándote en el panel del estudio: si el correo se "
            "pierde, la notificación no."
        ),
        kicker="Caducidades",
        title_one="Un documento a punto de caducar",
        title_many="Documentación a punto de caducar",
    ),
    trial_end=TrialEndMessages(
        title_no_card="Tu prueba de {plan} acaba sin método de pago",
        title_ending="Tu prueba de {plan} acaba pronto",
        body_no_card_dated="Acaba el {when} y no tenemos tarjeta. ",
        body_no_card_undated="No tenemos tarjeta. ",
        body_no_card_tail=(
            "Si no añades una, la suscripción se cancelará y volverás al plan {free_plan}. "
            "Tus datos y tus rodajes siguen ahí; solo dejarán de estar las funciones "
            "de pago."
        ),
        after_back_to_free="Vuelta al plan {free_plan}",
        when_prefix_dated="El {when}, si nada cambia, ",
        when_prefix_undated="Cuando acabe, ",
        body_unknown_amount=(
            "la suscripción continúa. Tienes el importe exacto —con tu precio y "
            "tus descuentos aplicados— en el portal de suscripción."
        ),
        after_check_portal="Consúltalo en el portal",
        body_free_with_discount=(
            "la suscripción continúa y no te cobraremos nada: tu descuento cubre el importe "
            "completo."
        ),
        body_free="la suscripción continúa y no te cobraremos nada.",
        body_discount_ends_suffix=" Cuando el descuento termine pasarás a pagar {list_price}.",
        body_will_charge="empezaremos a cobrar {charge}.",
        body_discounted_expiring_suffix=(
            " Es tu precio con el descuento aplicado; cuando termine pasarás a {list_price}."
        ),
        body_discounted_suffix=" Es tu precio con el descuento aplicado.",
        kicker_section="Suscripción",
        callout_no_card_title="No tenemos tarjeta",
        row_plan="Plan",
        row_ends_on="Acaba el",
        row_after="Después",
        button="Gestionar la suscripción",
        note="Este aviso también está esperándote en el panel del estudio.",
        plain_body=(
            "{title}.\n\n"
            "{body}\n\n"
            "Gestiona tu suscripción aquí: {url}\n\n"
            "Este aviso también está en el panel del estudio.\n\n"
            "{signature}"
        ),
    ),
    payment_failed=PaymentFailedMessages(
        title="No hemos podido cobrar tu plan {plan}",
        body=(
            "El último recibo ha vuelto rechazado. Lo volveremos a intentar en los "
            "próximos días; mientras tanto tu estudio sigue funcionando igual y no "
            "pierdes nada de lo que tienes guardado. Revisa la tarjeta en el portal "
            "de suscripción para que no se cancele."
        ),
        kicker_section="Suscripción",
        callout_title="Recibo devuelto",
        row_plan="Plan",
        row_subscription="Tu suscripción",
        button="Actualizar el método de pago",
        note="Este aviso también está esperándote en el panel del estudio.",
        plain_body=(
            "{title}.\n\n"
            "{body}\n\n"
            "Actualiza la tarjeta aquí: {url}\n\n"
            "Este aviso también está en el panel del estudio.\n\n"
            "{signature}"
        ),
    ),
    support_reply=SupportReplyMessages(
        subject="Aerset · Respuesta a «{subject}»",
        preheader="Hemos respondido a lo que nos contaste.",
        kicker="Soporte",
        title="Te hemos contestado",
        plain_body="""\
Te hemos contestado en «{subject}».

{reply}

Sigue el hilo aqui: {thread}

{closing}{signature}""",
        plain_closing_reply=(
            "Si con esto no basta, responde a este correo o sigue el hilo desde el estudio.\n\n"
        ),
        plain_closing_no_reply="Si con esto no basta, sigue el hilo desde el estudio.\n\n",
        html_intro="Te hemos contestado en <strong>{subject}</strong>.",
        button="Seguir el hilo",
        note_reply="Si con esto no basta, responde a este correo y seguimos.",
        note_no_reply="Si con esto no basta, escríbenos desde el hilo en el estudio.",
    ),
    waitlist_confirm=WaitlistConfirmMessages(
        subject="Confirma tu dirección para la lista de espera de Aerset",
        preheader="Confírmalo y te avisamos cuando haya sitio. Si no has sido tú, dilo aquí.",
        kicker="Lista de espera",
        title="¿Es tuya esta dirección?",
        plain_body="""\
Alguien —esperamos que tu— ha pedido que te avisemos cuando abramos plazas en la
beta de Aerset, con esta direccion: {to}

Confirmalo aqui: {confirm}

Hasta que no lo confirmes no guardamos nada mas que esta direccion, y si no
haces nada se borra sola en unos dias.

Te escribiremos UNA vez, cuando haya sitio. Ni boletin, ni novedades, ni nada
mas.

Si no has sido tu, no hace falta que hagas nada — pero si prefieres que no
volvamos a escribirte nunca a esta direccion, dilo aqui y listo:
{unsubscribe}

{signature}""",
        html_intro=(
            "Alguien —esperamos que tú— ha pedido que te avisemos cuando abramos plazas "
            "en la beta de Aerset, con esta dirección: <strong>{to}</strong>."
        ),
        button="Sí, avisadme",
        html_nothing_kept=(
            "Hasta que no lo confirmes no guardamos nada más que esta dirección, y si no "
            "haces nada se borra sola en unos días."
        ),
        html_once=(
            "Te escribiremos <strong>una vez</strong>, cuando haya sitio. Ni boletín, ni "
            "novedades, ni nada más."
        ),
        note=(
            "Si no has sido tú, no hace falta que hagas nada — pero si prefieres que no "
            'volvamos a escribirte nunca a esta dirección, <a href="{unsubscribe}">dilo aquí'
            "</a> y listo."
        ),
    ),
    team_invite=TeamInviteMessages(
        role_owner="Titular del estudio",
        role_admin="Administración",
        role_member="Equipo",
        studio_fallback="Un estudio",
        subject="Aerset · {studio} te invita a su estudio",
        preheader="{studio} te invita a su estudio en Aerset.",
        kicker="Invitación de equipo",
        title="{studio} te invita a su estudio",
        plain_body="""\
{studio} te ha invitado a trabajar en su estudio de Aerset.

Aerset es donde ese estudio lleva sus proyectos y rodajes, el papeleo que
exige cada vuelo y las caducidades de su documentacion. Entrando trabajas
dentro de SU estudio: lo que hay ahi es suyo, no tuyo.

Tu papel seria: {role}

Acepta aqui: {accept}

Se entra con Google, con esta misma direccion ({to}). No hay
contrasena que crear.

{expiry}{inviter}{closing}{signature}""",
        plain_expiry_line="El enlace caduca el {expires}.\n\n",
        plain_inviter_line="Te invita: {inviter}\n\n",
        plain_closing_reply=(
            "Si no sabes de que va esto, responde a este correo: llega a quien te ha\ninvitado.\n\n"
        ),
        plain_closing_no_reply=(
            "Si no esperabas esto, no hagas nada: sin aceptar no entras en ningun\nsitio.\n\n"
        ),
        html_intro=(
            "<strong>{studio}</strong> te ha invitado a trabajar en su estudio de "
            "Aerset: sus proyectos y rodajes, el papeleo que exige cada vuelo y las "
            "caducidades de su documentación."
        ),
        row_studio="Estudio",
        row_role="Tu papel",
        row_expires="El enlace caduca",
        row_inviter="Te invita",
        button="Aceptar la invitación",
        html_google=(
            "Se entra con Google, con esta misma dirección "
            "(<strong>{to}</strong>). No hay contraseña que crear."
        ),
        note_reply=(
            "Si no sabes de qué va esto, responde a este correo: llega a quien te ha invitado."
        ),
        note_no_reply="Si no esperabas esto, no hagas nada: sin aceptar no entras en ningún sitio.",
    ),
    contact_summary=ContactSummaryMessages(
        subject="Aerset · Valida el mensaje que acabas de escribirnos",
        preheader="Valida que esta dirección es tuya y lo leemos. Si no has sido tú, ignóralo.",
        kicker="Contacto",
        title="¿Nos has escrito tú?",
        plain_body="""\
Alguien —esperamos que tu— nos ha escrito desde la pagina de contacto de
Aerset con esta direccion: {to}

Esto es lo que puso:

{message}

Para que lo leamos, valida que la direccion es tuya aqui:
{validate}

Hasta que no lo valides nadie lo lee, y si no haces nada se borra solo en unos
dias.

Si no has sido tu, no hace falta que hagas nada: sin esa validacion el mensaje
no llega a ninguna parte y caduca solo.

{signature}""",
        html_intro=(
            "Alguien —esperamos que tú— nos ha escrito desde la página de contacto de "
            "Aerset con esta dirección: <strong>{to}</strong>."
        ),
        html_wrote="Esto es lo que puso <strong>{name}</strong>:",
        button="Sí, es mío: leedlo",
        html_nothing_read=(
            "Hasta que no lo valides <strong>nadie lo lee</strong>, y si no haces nada se "
            "borra solo en unos días."
        ),
        note=(
            "Si no has sido tú, no hace falta que hagas nada: sin esa validación el "
            "mensaje no llega a ninguna parte y caduca solo."
        ),
    ),
    contact_reply=ContactReplyMessages(
        subject="Aerset · Respuesta a tu mensaje",
        preheader="Hemos contestado a lo que nos escribiste.",
        kicker="Contacto",
        title="Te contestamos",
        greeting_fallback="Hola",
        plain_body="""\
Hola {greeting}:

{reply}

--- Lo que nos escribiste ---

{message}

{closing}{signature}""",
        plain_closing_reply="Si con esto no basta, responde a este correo y seguimos.\n\n",
        plain_closing_no_reply=(
            "Si con esto no basta, vuelve a escribirnos desde la pagina de contacto.\n\n"
        ),
        html_greeting="Hola <strong>{greeting}</strong>:",
        note_quoted=(
            "<strong>Lo que nos escribiste</strong><br /><br />{message}<br /><br />{closing}"
        ),
        note_closing_reply="Si con esto no basta, responde a este correo y seguimos.",
        note_closing_no_reply=(
            "Si con esto no basta, vuelve a escribirnos desde la página de contacto."
        ),
    ),
    job_alert=JobAlertMessages(
        kicker="Bolsa de empleo",
        # An OFFER, never a verdict (#223): «un estudio busca», never «puedes».
        notice_title="Nuevo rodaje en {region}",
        notice_body="Un estudio busca piloto para un trabajo el {date} en {region}.",
        subject_one="Aerset · Nuevo rodaje en {region}",
        subject_many="Aerset · {count} rodajes nuevos que encajan con tu alerta",
        title_one="Un rodaje que encaja con tu alerta",
        title_many="Rodajes que encajan con tu alerta",
        html_paragraph_many=(
            "Hay <strong>{count} rodajes nuevos</strong> que encajan con lo que "
            "pediste en tu alerta."
        ),
        html_paragraph_one="Hay un rodaje nuevo que encaja con lo que pediste en tu alerta.",
        html_bullet="{body}",
        row_region="Zona",
        row_date="Fecha del rodaje",
        plain_opening_one="Hay un rodaje nuevo que encaja con tu alerta.",
        plain_opening_many="Hay {count} rodajes nuevos que encajan con tu alerta.",
        plain_line="- {body}",
        plain_closing_link="Míralos en el tablón de la bolsa: {link}\n",
        plain_closing_no_link="Míralos en el tablón de la bolsa, dentro del estudio.\n",
        plain_panel_note=(
            "Este aviso también está esperándote en la campana del estudio: si el correo\n"
            "se pierde, la notificación no.\n\n"
        ),
        button="Ver el tablón",
        note=(
            "Recibes esto porque tienes una alerta de empleo activa; ajústala o "
            "apágala cuando quieras en tu cuenta."
        ),
    ),
    notice_mail=NoticeMailMessages(
        kicker="Avisos",
        kinds=NoticeKinds(
            announcement=NoticeKindMessages(
                subject="Aerset · Un aviso de la plataforma",
                one="Hay un aviso de la plataforma esperándote en el estudio.",
                many="Hay {count} avisos de la plataforma esperándote en el estudio.",
            ),
            flight_import=NoticeKindMessages(
                subject="Aerset · Una importación de vuelos ha terminado",
                one="Una importación de vuelos ha terminado.",
                many="{count} importaciones de vuelos han terminado.",
            ),
            history_export=NoticeKindMessages(
                subject="Aerset · Un archivo del libro de vuelo está listo",
                one="Un archivo del libro de vuelo está listo.",
                many="{count} archivos del libro de vuelo están listos.",
            ),
            occurrence=NoticeKindMessages(
                subject="Aerset · Un parte de suceso te espera",
                one="Hay un parte de suceso esperándote en el estudio.",
                many="Hay {count} partes de suceso esperándote en el estudio.",
            ),
            fleet_alert=NoticeKindMessages(
                subject="Aerset · Un aviso nuevo sobre tu equipo",
                one="Hay un aviso nuevo sobre tu equipo.",
                many="Hay {count} avisos nuevos sobre tu equipo.",
            ),
            battery_health=NoticeKindMessages(
                subject="Aerset · Un aviso nuevo sobre tus baterías",
                one="Hay un aviso nuevo sobre tus baterías.",
                many="Hay {count} avisos nuevos sobre tus baterías.",
            ),
            training_currency=NoticeKindMessages(
                subject="Aerset · Un aviso nuevo sobre la formación",
                one="Hay un aviso nuevo sobre la formación de vuelo.",
                many="Hay {count} avisos nuevos sobre la formación de vuelo.",
            ),
            spot_suggestion=NoticeKindMessages(
                subject="Aerset · Un punto sugerido te espera",
                one="Hay un punto sugerido esperándote en la comunidad.",
                many="Hay {count} puntos sugeridos esperándote en la comunidad.",
            ),
        ),
        subject_many="Aerset · {count} avisos nuevos en tu campana",
        title_one="Un aviso nuevo",
        title_many="Avisos nuevos",
        html_paragraph_one="Tienes un aviso nuevo esperándote en la campana.",
        html_paragraph_many=(
            "Tienes <strong>{count} avisos nuevos</strong> esperándote en la campana."
        ),
        html_bullet="{body}",
        plain_opening_one="Tienes un aviso nuevo esperandote en la campana.",
        plain_opening_many="Tienes {count} avisos nuevos esperandote en la campana.",
        plain_line="- {body}",
        plain_closing_link="Lo que dice cada uno se lee dentro: {link}\n",
        plain_closing_no_link="Lo que dice cada uno se lee dentro, en el estudio.\n",
        plain_panel_note=(
            "Este correo no repite lo que dice el aviso: eso se lee dentro, con tu\n"
            "sesion. Aqui solo va cuantos hay y de que.\n\n"
        ),
        button="Abrir la campana",
        note="Recibes esto porque tienes encendido el correo de los avisos en tu cuenta.",
        unsubscribe_note=(
            "Puedes apagarlo en tu cuenta o "
            '<a href="{link}" style="color:inherit;">aqui mismo, sin entrar</a>.'
        ),
        unsubscribe_note_no_link=(
            "Puedes apagarlo en tu cuenta, en «Recibir los avisos también por correo»."
        ),
        plain_unsubscribe="Para dejar de recibirlos: {link}\n",
        plain_unsubscribe_no_link=(
            "Para dejar de recibirlos, apaga «Recibir los avisos tambien por correo»\n"
            "en tu cuenta.\n"
        ),
    ),
)

#: The consent sentences, which are NOT interface copy and are not translated here.
#:
#: The Spanish is the ORIGINAL, and it lives beside the row it is stored with
#: (`aerset_domain.waitlist.CONSENTIMIENTO` and
#: `aerset_domain.contacto.CONSENTIMIENTO`). It is written out again here so
#: that the gap for a second language is a hole with a shape rather than an
#: absence, and `test_message_catalogue.py` crosses the two copies word for word
#: — the shape of the 0084 test. **A second language is not added here by
#: translating this**: it is added by the owner signing a sentence, which is what
#: happened on 2026-08-21 for English. See `en.CONSENT` and
#: `shapes.ConsentMessages`.
CONSENT = ConsentMessages(
    waitlist=(
        "Doy mi consentimiento para que Aerset guarde mi dirección con un único fin: "
        "avisarme cuando abráis plazas en la beta. Recibiré un correo para confirmarla "
        "y otro cuando haya sitio. Puedo darme de baja con un clic en cualquiera de los dos."
    ),
    waitlist_purpose="avisarme cuando abráis plazas en la beta",
    contact_form=(
        "Al enviar, Aerset guarda tu nombre, tu dirección y tu mensaje con un único fin: "
        "leer tu mensaje y contestarte. Te mandaremos un correo para que valides que la "
        "dirección es tuya; hasta que lo pulses, nadie lee el mensaje. Si no lo validas, "
        "se borra solo."
    ),
    contact_form_purpose="leer tu mensaje y contestarte",
)
#: The eight sentences of a 402. Issue **#226**, appendix F5.
#:
#: **Not one of these strings is new**, exactly as with the mails above: each was
#: cut character for character out of the `raise QuotaExceeded(...)` that used to
#: hold it — `entitlements.check_quota` and `check_feature`,
#: `tenancy.enforce_storyboard` and `enforce_agent_query`, and
#: `job_board.CANNOT_PUBLISH_YET`. `test_quota_messages.py` pins the eight
#: against a baseline written down before the move, so «the Spanish did not
#: change» is asserted and not claimed.
#:
#: **Two of them interpolate the figure RAW and two run it through the thousands
#: separator, and that inconsistency is preserved on purpose.** It is older than
#: this catalogue — the thousands helper was only ever applied to the two ceiling
#: sentences — and correcting it here would move Spanish bytes in a translation diff,
#: which is the rule appendix E3 wrote for «cuenta de google». The English
#: mirrors the same split for the same reason: so the two languages differ in
#: nothing but their words.
QUOTA = QuotaMessages(
    thousands_separator=".",
    quota_reached=("El plan {plan} permite {limit} {resource}. Mejora de plan para añadir más."),
    feature_not_included="El plan {plan} no incluye {feature}.",
    instance_cap_reached="Esta instancia permite {limit} {resource}.",
    instance_feature_off="Esta instancia no incluye {feature}.",
    resource_names={
        "projects": ("proyecto", "proyectos"),
        "shoots_per_month": ("rodaje al mes", "rodajes al mes"),
        "locations": ("localización", "localizaciones"),
        "equipment": ("equipo", "equipos"),
        "portfolio_pieces": ("pieza en el portfolio", "piezas en el portfolio"),
        "clients": ("cliente", "clientes"),
        "members": ("persona en el estudio", "personas en el estudio"),
        "agent_queries_per_month": (
            "consulta al asistente al mes",
            "consultas al asistente al mes",
        ),
        "drone_briefings_per_month": (
            "briefing por clave de API al mes",
            "briefings por clave de API al mes",
        ),
        "storyboard_generations_per_month": ("boceto al mes", "bocetos al mes"),
        "custom_permit_rules": ("las reglas de permiso propias", "las reglas de permiso propias"),
        "agent": ("el asistente", "el asistente"),
        "storyboards": ("el storyboard", "el storyboard"),
        "unbranded_storyboards": ("el storyboard sin marca", "el storyboard sin marca"),
        "document_ocr": ("la lectura de documentos", "la lectura de documentos"),
        "document_ocr_per_month": ("documento leído al mes", "documentos leídos al mes"),
        "premium_voice_minutes_per_month": (
            "minuto de voz premium al mes",
            "minutos de voz premium al mes",
        ),
        # The media library (ADR-060): byte counters; their 402s word their own
        # sentences (`storage.*`), so these names are the fallback the test asks for.
        "media_storage_bytes": (
            "byte de almacenamiento de media",
            "bytes de almacenamiento de media",
        ),
        "media_download_bytes_per_month": (
            "byte descargado este mes",
            "bytes descargados este mes",
        ),
        "extended_forecast": ("la previsión ampliada", "la previsión ampliada"),
        "job_postings": ("anuncio en la bolsa", "anuncios en la bolsa"),
        # The September split (#306): five deferred gates.
        "advanced_weather": ("la meteo ampliada", "la meteo ampliada"),
        "flight_3d": ("el vuelo en 3D del análisis", "el vuelo en 3D del análisis"),
        "gnss_terrain": ("el GNSS con relieve", "el GNSS con relieve"),
        "cadastre_heights": ("las alturas del Catastro en 3D", "las alturas del Catastro en 3D"),
        "equipment_labels": ("las etiquetas QR de la flota", "las etiquetas QR de la flota"),
    },
    job_posting_not_in_plan=(
        "Publicar en la bolsa entra en los planes Estudio y Productora. Postularte a "
        "cualquier anuncio es gratis en los cuatro planes, incluido Gratis."
    ),
    storyboard_no_sketches=(
        "Tu plan incluye el storyboard, pero no la generación de bocetos. "
        "Mejora de plan para dibujarlos."
    ),
    storyboard_ceiling=(
        "Has usado los {count} bocetos de este mes, que es el techo del plan "
        "{plan}. El contador se reinicia el día 1; si necesitas "
        "más de forma habitual, escríbenos."
    ),
    storyboard_exhausted=(
        "Has usado los {count} bocetos de este mes. El contador se reinicia el día 1, "
        "y puedes mejorar de plan para tener más."
    ),
    agent_ceiling=(
        "Has usado las {count} consultas al asistente de este mes, que es el techo "
        "del plan {plan}. No es un tope comercial —no hay plan por "
        "encima—: está para que un uso automatizado no se dispare sin que nadie lo vea. "
        "El contador se reinicia el día 1; si tu equipo necesita más de forma habitual, "
        "escríbenos y lo subimos."
    ),
    agent_exhausted=(
        "Has usado las {count} consultas al asistente de este mes. "
        "El contador se reinicia el día 1, o puedes mejorar de plan."
    ),
)

#: The kit a shoot should not leave with, unlooked at (issue **#113**).
#:
#: **Not one of these strings is new**: each was cut character for character out
#: of `routes/shoots.py::_equipment_warnings` and `_STATUS_THAT_WARNS`, and
#: `test_equipment_warnings.py` holds the eight rendered sentences against a
#: baseline written down before the move — comparing the catalogue with itself
#: would have passed whatever it said.
EQUIPMENT_WARNINGS = EquipmentWarningMessages(
    open_repairs_one="tiene una reparación abierta",
    open_repairs_many="tiene {count} reparaciones abiertas",
    status_maintenance="está marcado como en mantenimiento",
    status_retired="está marcado como retirado",
    joiner=" y ",
    sentence="{name} {reasons}.",
)

#: What a 422 says, by the key it already carries. Issue **#226**, appendices F5
#: and H4, and the bite those two kept naming as «the next one».
#:
#: **Not one of these strings is new either.** Every template below was cut out
#: of the `raise` that used to hold it, character for character, and the only
#: thing that changed shape is the placeholder: `{campo}` became `{field}`
#: because the label is a KEY now and no longer a Spanish noun passed in by hand.
#: `test_refusal_catalogue.py` pins the rendered sentences against a baseline
#: transcribed from the previous state.
#:
#: **The article travels with the noun and not with the template.** «El peso» /
#: «La marca»: Spanish agrees the article with the noun, so a template that said
#: «El {field}» would be right for half of these and wrong for the other half,
#: and a `{article}` hole would be one language's grammar spilled into every
#: other one's sentence.
REFUSALS = RefusalMessages(
    fields={
        "brand": "La marca",
        "model": "El modelo",
        "weight": "El peso",
        "eas_class": "La clase",
        "source_url": "La fuente",
        "max_speed": "La velocidad",
        "flight_time": "La autonomía",
        "year_released": "El año",
        "notes": "Las notas",
        "subject": "El asunto",
        "body": "El mensaje",
        "path": "La ruta",
        # The portfolio piece's video field (issue #226, class (a) of F5). It
        # arrived as the Spanish noun «Vídeo» until 2026-08-25 — a label passed
        # in by hand, which is what F5 called the half-Spanish entry.
        "video": "Vídeo",
    },
    refusals={
        # --- proposal · the community's catalogue form -----------------------
        "proposal.too_long": "{field} no puede pasar de {limit} caracteres",
        "proposal.not_an_integer": "{field} tiene que ser un número entero",
        "proposal.out_of_range": "{field} está fuera de lo posible ({min} a {max})",
        "proposal.brand_required": "Hace falta la marca",
        "proposal.model_required": "Hace falta el modelo",
        "proposal.unknown_category": "Esa categoría no existe",
        "proposal.weight_required": "Hace falta el peso en gramos",
        "proposal.unknown_class": "La clase tiene que ser de C0 a C6, o quedar vacía",
        "proposal.class_on_a_non_drone": "Solo los drones llevan clase EASA",
        "proposal.source_required": "Hace falta el enlace de dónde has sacado los datos",
        "proposal.source_not_a_link": "La fuente tiene que ser un enlace que empiece por http",
        # --- ticket · the support form ---------------------------------------
        "ticket.single_line_too_long": "{field} no puede pasar de {limit} caracteres",
        "ticket.multi_line_too_long": "{field} no puede pasar de {limit} caracteres",
        "ticket.subject_required": "Hace falta un asunto",
        "ticket.body_required": "Cuéntanos qué pasa: sin mensaje no podemos hacer nada",
        "ticket.kind_required": "Elige de qué va: un problema, una mejora o una duda",
        "ticket.reply_empty": "El mensaje está vacío",
        # --- contact_form · `/contacto`, and `/en/contacto` since 2026-08-21 --
        "contact_form.not_verified": (
            "No hemos podido comprobar que eres una persona. Vuelve a intentarlo o escríbenos a info@aerset.com."
        ),
        "contact_form.name_required": "Dinos cómo te llamas para poder contestarte.",
        "contact_form.message_required": "Escribe el mensaje: sin él no hay nada que contestar.",
        "contact_form.not_an_address": "Eso no parece una dirección de correo.",
        "contact_form.daily_cap": (
            "Hoy no podemos recoger más mensajes. Vuelve mañana o escríbenos a info@aerset.com."
        ),
        # --- waitlist_form · `/lista-de-espera` and `/en/lista-de-espera` -----
        "waitlist_form.not_verified": (
            "No hemos podido comprobar que eres una persona. Vuelve a intentarlo o escríbenos a info@aerset.com."
        ),
        "waitlist_form.closed": (
            "Ahora mismo no podemos apuntar direcciones. Escríbenos y te apuntamos a mano."
        ),
        "waitlist_form.consent_required": "Marca la casilla para que podamos escribirte.",
        "waitlist_form.not_an_address": "Eso no parece una dirección de correo.",
        "waitlist_form.daily_cap": (
            "Hoy no podemos apuntar más direcciones. Escríbenos y te apuntamos a mano."
        ),
        # --- answer · the one-click question's FRAME, never the question -----
        #
        # The question, its options and its values are an INSTRUMENT (#177) and
        # are not translated — `test_one_click_questions.py` crosses them against
        # migration 0084 in both directions and translating one changes what is
        # being measured. These three sentences are not the instrument: they say
        # that what arrived does not fit, and they are read on `/studio/ajustes`,
        # which has been served in English since 2026-08-21.
        "answer.unknown_question": "Esa pregunta no existe",
        "answer.option_not_of_this_question": "Esa opción no es de esta pregunta",
        "answer.comment_too_long": "El comentario no puede pasar de {limit} caracteres",
        # --- profile · the community signature (`spots.py`) -------------------
        #
        # Read on `/studio/spots`, which is served in English since phase 3 of
        # the studio — that is what made them eligible: until then nobody could
        # reach these sentences from an English page, which is the criterion
        # `NOT_YET_WITH_REASON` held them under. The measurement is in the wave's
        # report: the twelve are raised by `clean_display_name`, `clean_handle`
        # and `clean_bio`, whose ONLY caller is `PATCH /v1/spots/me/profile`,
        # whose only caller is that screen.
        "profile.name_too_short": "El nombre necesita al menos {min} caracteres",
        "profile.name_too_long": "El nombre no puede pasar de {limit} caracteres",
        "profile.name_carries_a_link": "El nombre no puede llevar enlaces",
        "profile.handle_too_short": "La dirección necesita al menos {min} caracteres",
        "profile.handle_too_long": "La dirección no puede pasar de {limit} caracteres",
        "profile.handle_bad_shape": (
            "La dirección solo admite letras sin acentos, números y guiones entre medias"
        ),
        "profile.handle_reserved": "Esa dirección está reservada",
        # The three impersonation refusals. Aerset is the wordmark and stays
        # (identity, like the `// NN` numeral); what «organismo oficial» names is
        # not any particular authority, on purpose — naming AESA here would put a
        # regulator's name in a catalogue the frontier keeps them out of.
        "profile.handle_impersonates_us": (
            "Esa dirección lleva nuestro nombre y se leería como si la firmáramos nosotros"
        ),
        "profile.handle_impersonates_an_authority": (
            "Esa dirección lleva el nombre de un organismo oficial y se leería como suyo"
        ),
        "profile.handle_implies_a_role": (
            "Esa dirección da a entender un cargo dentro de Aerset, así que está reservada"
        ),
        "profile.bio_too_long": "La descripción no puede pasar de {limit} caracteres",
        "profile.bio_carries_a_link": "La descripción no puede llevar enlaces",
        # --- flight_log · the CSV import (`flightlog.py`) ----------------------
        #
        # Read on `/studio/vuelos`, English since phase 3 as well. It is the
        # family with the most interpolation of the six, and every hole is a
        # DATUM the sentence exists for: the file's own date, the line number,
        # the coordinates it carries. A translation that drops one reads
        # perfectly and has lost the thing that makes it actionable, which is
        # what the placeholder cross is for.
        # --- flight_tag · las etiquetas de un vuelo (0108, #245) --------------
        #
        # Las CLAVES de las etiquetas son identificadores ingleses a propósito
        # (viajan en `?tag=`, o sea en una URL, y una palabra que cambia con el
        # idioma cambiaría lo que encuentra un filtro guardado). Estas frases son
        # lo otro: por qué no se guarda la que acaba de llegar.
        "flight_tag.invalid": (
            "«{tag}» no vale como etiqueta: en minúsculas, sin espacios y hasta 40 "
            "caracteres (letras, números, guion, guion bajo y punto)."
        ),
        "flight_tag.reserved": (
            "«{tag}» la escribe el propio registro al importarlo, así que no se puede "
            "poner a mano: la siguiente importación la volvería a escribir."
        ),
        "flight_tag.too_many": "Un vuelo admite hasta {max} etiquetas",
        "flight_log.not_text": "El fichero no es un CSV: contiene datos binarios",
        # Named by the exporter on purpose: «no reconocemos este fichero» in
        # front of a Litchi CSV reads as a failure of ours. «Flight Logs» is the
        # label of a button in somebody else's app and is not translated.
        "flight_log.litchi_waypoint_mission": (
            "Esto es una misión de waypoints de Litchi, no un registro de vuelo. "
            "El registro se exporta desde «Flight Logs» en la aplicación."
        ),
        "flight_log.unknown_format": (
            "No reconocemos este CSV como un registro de vuelo. Aceptamos el CSV de "
            "Litchi y el de Airdata; el log de DJI (.txt) todavía no."
        ),
        # `{text}` is the cell as the file wrote it, and it is DATA: it is what
        # lets somebody find the column that is wrong. AAAA-MM-DD is the pattern
        # spelled in the language of the reader — «A» for «año» here, «Y» for
        # «year» in English — because it is an instruction and not a format code.
        "flight_log.ambiguous_date": (
            "No podemos saber qué fecha es «{text}»: con barras, {first}/{second} puede "
            "ser día/mes o mes/día. Vuelve a exportar el registro con la fecha en "
            "formato AAAA-MM-DD."
        ),
        "flight_log.too_big": "El fichero supera {limit} MB",
        "flight_log.too_many_files": (
            "Sube como mucho {max} ficheros por vez. No es un cupo: es lo que una "
            "petición puede leer de golpe, y es igual en todos los planes."
        ),
        # Las dos preguntas que una importación masiva hace SIN subir nada: cómo
        # van las lecturas y si estos ficheros ya se enviaron. Son dos claves y no
        # una porque son dos condiciones —dos preguntas distintas, con dos
        # remedios distintos en la pantalla— y una clave para dos sitios es lo
        # mismo que ninguna clave, una indirección más allá.
        "flight_log.too_many_jobs": (
            "Pregunta por como mucho {max} lecturas a la vez. No es un cupo: es lo "
            "que cabe en una pregunta, y es igual en todos los planes."
        ),
        "flight_log.too_many_hashes": (
            "Pregunta por como mucho {max} ficheros a la vez. No es un cupo: es lo "
            "que cabe en una pregunta, y es igual en todos los planes."
        ),
        # Two codes and one Spanish sentence, deliberately: a file that arrives
        # empty and one that decodes to nothing are two different findings, and
        # two forms can want two different words tomorrow. Same shape as the two
        # `not_an_address`.
        "flight_log.empty": "El fichero está vacío",
        "flight_log.empty_after_decoding": "El fichero está vacío",
        "flight_log.too_many_samples": (
            "El registro tiene más de {max} muestras. "
            "Parece un fichero de varios vuelos, no de uno."
        ),
        "flight_log.coordinates_out_of_range": (
            "La línea {line} trae coordenadas fuera de rango ({lat}, {lon}). "
            "El fichero está corrupto o las columnas no son las que dice la cabecera."
        ),
        "flight_log.not_enough_samples": (
            "El registro no tiene muestras suficientes: hacen falta al menos dos."
        ),
        "flight_log.more_than_one_flight": (
            "El registro abarca {hours} horas, así que contiene más de un vuelo. "
            "Súbelos por separado: el libro de vuelo cuenta uno por línea y sus "
            "minutos van al mantenimiento de la aeronave."
        ),
        "flight_log.impossible_altitude": (
            "La altura máxima del registro sale {metres} m sobre el despegue, que no "
            "puede ser. Revisa el fichero."
        ),
        # --- dji · the DJI `.txt` import (`djilog.py`, `jobs/dji_import.py`) ---
        #
        # A family apart from `flight_log` on purpose, and the reason is in
        # `djilog.InvalidDjiLog`: the other one refuses A FILE somebody uploaded,
        # this one refuses a DEPENDENCY. The first two sentences below are the
        # ones that matter, because they are the ones a pilot meets on a day
        # nothing is wrong with their record:
        #
        #   - **`unavailable`** says WHOSE failure it is and what still works.
        #     DJI can revoke the key «in DJI's sole discretion at any time»
        #     (issue #242's reading of their agreement), so this sentence is not
        #     an edge case, it is the state the product has to survive: the
        #     logbook is still typed by hand and Litchi and Airdata still import.
        #   - **`unsupported_version`** names the version, because that number is
        #     the only thing that lets us tell «a format we do not read yet» from
        #     «a broken file» when somebody writes in.
        # The three below are refused by the API in the request itself
        # (`refusals.InvalidDjiImport`), never by the worker, and that is the whole
        # difference between the two classes of this one family.
        #
        # **There WAS a fourth, `consent_required`, and it was RETIRED on
        # 2026-09-09 (ADR-026's amendment 3).** The owner decided that uploading a
        # DJI record asks for nothing: you upload and we read. The claim that
        # sentence carried — what reaches DJI is the encrypted key material the
        # record carries inside it, and the record is decrypted on our server and
        # does not leave it — is NOT lost: it moved to the privacy policy
        # (`/legal/privacidad`), which is where a notice belongs. Retiring a key
        # here is retiring its raise site, its two translations and its line of
        # `test_refusal_catalogue.SPANISH_BASELINE`, because the catalogue may
        # carry nothing nobody raises and the baseline must cover every translated
        # code — the two guards that make a retirement a decision instead of a
        # leftover.
        # These three are about the JOB and not about the file, so they say what to
        # do next rather than what is wrong with anything.
        "dji.import_not_finished": (
            "Ese registro todavía se está leyendo. Espera a que termine y vuelve a crear el vuelo."
        ),
        "dji.import_failed": (
            "Esa importación falló, así que no hay nada que confirmar. Sube el registro "
            "otra vez o apunta el vuelo a mano."
        ),
        "dji.import_already_confirmed": (
            "Ya creaste el vuelo de esa importación. Búscalo en el libro de vuelo."
        ),
        "dji.import_is_a_duplicate": (
            "Ese registro ya lo habías subido, así que no hay nada nuevo que confirmar. "
            "Busca el vuelo en el libro de vuelo, o la propuesta que dejaste sin "
            "confirmar: no le hemos vuelto a pedir nada a DJI."
        ),
        "dji.unavailable": (
            "DJI no ha podido darnos las claves para descifrar este registro, así que "
            "no podemos leerlo ahora mismo. No es culpa de tu fichero: vuelve a "
            "intentarlo más tarde. Mientras tanto puedes apuntar el vuelo a mano o "
            "importar un CSV de Litchi o de Airdata."
        ),
        "dji.unsupported_version": (
            "Este registro es de la versión {version} del formato de DJI y todavía no "
            "sabemos leerla. Apunta el vuelo a mano y escríbenos: con el fichero "
            "delante podemos añadirla."
        ),
        # The reading itself went wrong. It is not the pilot's file and it is not
        # DJI either — it is our own side — so it says so instead of blaming
        # either.
        "dji.unreadable_output": (
            "Hemos descifrado el registro y no hemos sabido interpretarlo. Escríbenos "
            "y lo miramos con el fichero delante."
        ),
        # **Nuestro almacén, y NO el descifrado.** El 2026-09-08 un trabajo real
        # de stg acabó en `failed` con `dji.unreadable_output` porque el worker no
        # tenía permiso de lectura en el bucket donde la API deja el `.txt`: un 403
        # de GCS. El código degradó bien y la clave mintió dos veces — dice que
        # desciframos algo (no llegamos a bajar el fichero) y nombra a DJI (DJI no
        # intervino). Por eso esta clave existe: la frase no menciona el registro
        # como ilegible, dice que el fichero no llegó a nuestras manos, y dice que
        # lo que el piloto tiene sigue estando entero.
        "dji.storage_unavailable": (
            "No hemos podido leer el fichero que subiste; no es cosa de DJI, ni suya "
            "ni de tu registro. El registro no se ha perdido: el que tienes en la "
            "tarjeta o en el móvil sigue igual. Vuelve a subirlo, y si se repite "
            "escríbenos."
        ),
        "dji.not_enough_samples": (
            "El registro no tiene muestras suficientes: hacen falta al menos dos."
        ),
        "dji.no_track": (
            "El registro no tiene ninguna posición: el dron no llegó a fijar el GPS "
            "antes de que el vuelo se abortara, así que no hay vuelo que guardar. Si "
            "despegó de verdad, el vuelo está en el registro siguiente."
        ),
        "dji.too_many_samples": (
            "El registro tiene más de {max} muestras. "
            "Parece un fichero de varios vuelos, no de uno."
        ),
        "dji.coordinates_out_of_range": (
            "El registro trae coordenadas fuera de rango ({lat}, {lon}). El fichero está corrupto."
        ),
        "dji.impossible_altitude": (
            "La altura máxima del registro sale {metres} m sobre el despegue, que no "
            "puede ser. Revisa el fichero."
        ),
        "dji.more_than_one_flight": (
            "El registro abarca {hours} horas, así que contiene más de un vuelo. "
            "Súbelos por separado: el libro de vuelo cuenta uno por línea y sus "
            "minutos van al mantenimiento de la aeronave."
        ),
        # --- flight_export · getting a flight, or the whole book, OUT (#248) ---
        #
        # ANCHORED HERE, right after `dji.*` and before `track.*`, and the order is
        # the reading order of the black box: `dji` refuses a record on the way IN,
        # this refuses one on the way OUT, and `track` is another surface
        # altogether. A key filed alphabetically would put the two halves of one
        # feature at opposite ends of a 1.700-line file.
        #
        # **Not one of these is a 402 and none of them names a plan.** The way out
        # of a logbook carries no gate (`entitlements.py`), so every sentence here
        # says what to do and never what to buy.
        "flight_export.unknown_format": (
            "No sabemos escribir ese formato. Los que hay son: {formats}."
        ),
        "flight_export.nothing_to_export": (
            "Tu libro de vuelo está vacío, así que no hay nada que empaquetar. "
            "Apunta un vuelo o importa un registro y vuelve a pedirlo."
        ),
        # La MISMA carencia por otra causa, y son dos frases porque mandan a dos
        # sitios distintos: un libro vacío se arregla anotando un vuelo, y un
        # filtro que no pilla nada se arregla ensanchándolo. Una sola redacción le
        # diría a quien tiene cuarenta vuelos apuntados que su libro está vacío.
        "flight_export.nothing_matches": (
            "Con esos filtros no queda ningún vuelo, así que no hay nada que "
            "empaquetar. Ensancha las fechas, quita el piloto o quita la aeronave y "
            "vuelve a pedirlo."
        ),
        "flight_export.backwards_range": (
            "La fecha de inicio es posterior a la de fin, así que ese rango no "
            "contiene ningún día. Cámbialas de orden y vuelve a pedirlo."
        ),
        "flight_export.unknown_pilot": (
            "En tu libro de vuelo no hay ningún vuelo a nombre de «{pilot}». El "
            "nombre del piloto se escribe a mano en cada vuelo, así que compruébalo "
            "tal y como está anotado."
        ),
        "flight_export.unknown_aircraft": (
            "Esa aeronave no está en tu inventario. Elige una de las tuyas y vuelve a pedirlo."
        ),
        # A REFUSAL and not a second job on purpose: two archives of one book are
        # two passes over the same telemetry, and the first is still being written.
        # It names what to do so the screen can point at the one already running.
        "flight_export.already_running": (
            "Ya estamos preparando una exportación de tu histórico. Espera a que "
            "termine —te avisamos— y descárgala; si la quieres más reciente, pídela "
            "otra vez cuando esa esté lista."
        ),
        "flight_export.not_finished": (
            "Esa exportación todavía se está preparando. Te avisamos en cuanto esté."
        ),
        "flight_export.failed": (
            "Esa exportación no llegó a terminar, así que no hay nada que descargar. "
            "Vuelve a pedirla; si se repite, escríbenos."
        ),
        # The archive is EPHEMERAL by design (`storage_sweep`), so this is not a
        # fault: it says the file was taken away on purpose and that asking again
        # costs nothing.
        "flight_export.expired": (
            "Ese fichero ya no está: las exportaciones se guardan {days} días y "
            "luego se borran. Pide otra y la tienes en unos minutos."
        ),
        # --- flight_share · enseñar UNA reproducción a quien no tiene cuenta ----
        #
        # ANCHORED beside `flight_export.*`: same issue, same screen. **What is NOT
        # here is the link that does not resolve** — an expired, revoked or invented
        # token answers 404 with a noun and never with a sentence, because explaining
        # that the link USED to work already confirms the flight exists, which is
        # exactly what a shared link protects.
        # --- flight_media · the photos and videos of the CARD (0155) ----------
        #
        # The browser reads each file's capture time and matches it to the record;
        # what reaches the API is a small thumbnail and a moment. The file NAME is
        # never in a sentence: it is the person's, and it would travel into logs.
        "flight_media.no_telemetry": (
            "Ese vuelo no tiene caja negra, así que no hay reloj con el que casar "
            "fotos ni vídeos. Importa antes su registro de DJI."
        ),
        "flight_media.not_a_card_file": (
            "Ese fichero no es una foto (JPG o DNG) ni un vídeo (MP4 o MOV) de la tarjeta del dron."
        ),
        "flight_media.outside_the_flight": (
            "Ese fichero es de otro vuelo: su hora cae fuera de este registro."
        ),
        "flight_media.bad_moment": (
            "El instante o la posición que acompañan al fichero no tienen sentido. "
            "Vuelve a añadirlo desde la pantalla del vuelo."
        ),
        "flight_media.thumbnail_too_big": (
            "La miniatura pesa más de {max_kb} KB. Guardamos solo una miniatura "
            "pequeña, nunca el original."
        ),
        "flight_media.thumbnail_not_an_image": (
            "La miniatura no es una imagen WebP o JPEG de como mucho {max_px} px de "
            "lado. Guardamos solo una miniatura pequeña, nunca el original."
        ),
        "flight_media.too_many": (
            "Ese vuelo ya tiene {max} fotos y vídeos asociados. Quita alguno antes de añadir más."
        ),
        "flight_media.already_matched": (
            "Ese fichero ya está asociado a este vuelo. Quítalo antes si quieres "
            "volver a asociarlo."
        ),
        "flight_share.window_too_long": (
            "Un enlace compartido dura como mucho {max} días. Pon menos y, si hace "
            "falta más, vuelve a crearlo: un enlace que no caduca es un enlace que "
            "nadie retira."
        ),
        "flight_share.no_telemetry": (
            "Ese vuelo no tiene telemetría, así que no hay reproducción que enseñar. "
            "Los vuelos apuntados a mano y los que vienen de un CSV no traen traza."
        ),
        "flight_share.too_many": (
            "Ese vuelo ya tiene {max} enlaces vivos. Revoca alguno antes de crear "
            "otro: un puñado de enlaces que nadie recuerda haber creado es lo mismo "
            "que un vuelo público."
        ),
        # --- track · the community GPX upload (`community/tracks.py`) ----------
        #
        # Read on `/studio/spots`, English since phase 3 of the studio, which is
        # what made it eligible (issue #226, class (a) of F5). Every hole is a
        # DATUM: the size cap and the point cap the file blew past. The point cap
        # goes through `thousands(...)`, so `20.000` for a Spanish reader and
        # `20,000` for an English one — a figure a person compares against their
        # own file, unlike the euro amount, which does not move its separators.
        "track.too_big": "El fichero supera {limit} MB",
        "track.empty": "El fichero está vacío",
        "track.has_a_dtd": (
            "El GPX declara un DTD y no se acepta. Un track exportado por un "
            "reloj, un móvil o un GPS no lleva ninguno: vuelve a exportarlo."
        ),
        "track.unreadable_xml": "No es un GPX válido: el XML no se puede leer",
        "track.root_not_gpx": "No es un GPX: la raíz del fichero no es <gpx>",
        "track.point_without_coordinates": "El GPX tiene puntos sin coordenadas válidas",
        "track.too_many_points": (
            "El track tiene más de {max} puntos. Recorta la ruta a la aproximación al spot."
        ),
        "track.not_enough_points": "El GPX no contiene ninguna ruta con puntos suficientes",
        # --- recorded_track · la ruta GRABADA con el teléfono (`community/recorded.py`)
        #
        # Familia APARTE de `track.*` y no un ensanchamiento suyo, por la regla que
        # `refusals.py` escribe en cada clase: `track` rechaza un FICHERO que
        # alguien subió —lo exportó mal, trae un DTD, no es un GPX— y esta rechaza
        # una GRABACIÓN, que no es un fichero de nadie: el GPX lo compone el
        # servidor. La salida es distinta en las dos (vuelve a exportarlo contra
        # vuelve a grabarlo) y el sitio donde se lee también.
        #
        # Ninguna interpola una etiqueta de campo: lo que llevan es el DATO contra
        # el que la persona puede comparar su grabación —el mínimo de puntos, los
        # metros de precisión, cuántos puntos se tiraron—.
        "recorded_track.not_enough_points": (
            "Una ruta necesita al menos {min} puntos y esa grabación no llega. "
            "Vuelve a grabarla andando el tramo entero."
        ),
        "recorded_track.coordinates_out_of_range": (
            "Esa grabación trae coordenadas imposibles. Vuelve a grabarla con el GPS activo."
        ),
        "recorded_track.time_goes_backwards": (
            "En esa grabación el tiempo va hacia atrás, así que no se puede saber por dónde "
            "se entra. Vuelve a grabarla sin cambiar la hora del teléfono."
        ),
        # La ÚNICA de la familia que no es culpa de quien anduvo: los tramos son
        # los que el teléfono abre al pausar y reanudar, así que unos tramos
        # desordenados son una app que armó mal el cuerpo. Por eso no dice
        # «vuelve a grabarla» —volver a andar el monte no arregla nada— sino que
        # apunta a la actualización.
        "recorded_track.legs_out_of_order": (
            "Los tramos de esa grabación llegan desordenados, así que no se puede saber "
            "dónde se paró y dónde se siguió. Actualiza la app y vuelve a enviarla."
        ),
        "recorded_track.longer_than_a_day": (
            "Una aproximación no dura más de un día. Graba solo el tramo desde donde se "
            "aparca hasta el punto de despegue."
        ),
        "recorded_track.no_fix": (
            "Esa grabación no llegó a enganchar el GPS: todos sus puntos están en el mismo "
            "sitio de la nada. Espera a que el teléfono fije posición y vuelve a grabarla."
        ),
        "recorded_track.too_inaccurate": (
            "De esa grabación no queda ni un tramo fiable: sus puntos tienen más de "
            "{accuracy} m de error. Suele pasar bajo cubierta densa o en un desfiladero; "
            "vuelve a intentarlo a cielo abierto."
        ),
        # --- image · the community photo AND video upload (`community/media.py`)
        #
        # The photo sites and the spot's video field land on `/studio/spots`,
        # English since phase 3 of the studio (issue #226, class (a) of F5). The
        # `{field}` of the two video refusals is the form field's name, passed by
        # the caller; the `{shape}` is one half of the id-shape rule and is worded
        # in `media.py` beside the `fits` lambda, not here.
        "image.too_big": "La imagen supera {limit} MB. Recórtala o bájale calidad.",
        "image.empty_or_not_an_image": "El fichero está vacío o no es una imagen",
        "image.heic": (
            "Las fotos HEIC del iPhone no se ven en la mayoría de navegadores. "
            "En Ajustes > Cámara > Formatos elige «Más compatible», o expórtala como JPEG."
        ),
        "image.not_a_supported_image": "El fichero no es una imagen JPEG, PNG o WebP",
        "image.video_link_unreadable": "Ese enlace de vídeo no se entiende",
        "image.only_youtube_or_vimeo": (
            "Solo admitimos vídeos de YouTube o Vimeo. Pega el enlace del vídeo."
        ),
        "image.wrong_provider": (
            "«{field}» dice {provider} y ese enlace es de {derived}. "
            "Elige el proveedor que toca o pega el otro enlace."
        ),
        "image.not_an_id": (
            "«{field}» no es un identificador de {provider}: son {shape}, y hemos "
            "leído «{text}». Pega el enlace del vídeo o solo su identificador."
        ),
        "image.decompression_bomb": (
            "Esa imagen declara un tamaño desproporcionado y no se puede procesar."
        ),
        # The missing accent on «esta» is the baseline transcribed from HEAD, not
        # a typo added here — the Spanish does not move a byte.
        "image.corrupt": "La imagen esta incompleta o dañada. Prueba a subirla otra vez.",
        # ── The studio's own surfaces · class (a) of F5, finished 2026-08-25 ──
        #
        # Not one of these strings is new either: each was cut out of the `raise`
        # that used to hold it, character for character. What changed shape is
        # what used to be an f-string hole — a count, a title, a size — which is
        # a named parameter now, plus the two places where an inline Spanish
        # fragment was doing a template's work: the plural of a noun, and the
        # «más de» of a thumbnail measured through its header. Those are two
        # entries each rather than one with a hole, because a hole holding
        # «proyectos» is a hole holding one language's grammar.
        #
        # --- account · deleting an account that cannot be deleted yet ---------
        "account.sole_owner_with_members": (
            "Eres la única persona propietaria de una organización con más miembros. "
            "Nombra a otra propietaria antes de borrar tu cuenta."
        ),
        "account.subscription_cannot_be_cancelled": (
            "No se puede cancelar la suscripción ahora mismo. Escríbenos y lo resolvemos."
        ),
        "account.subscription_cancel_failed": (
            "No se pudo cancelar tu suscripción. No hemos borrado nada; "
            "inténtalo de nuevo en un momento."
        ),
        # --- assistant · a turn that cannot be started ------------------------
        "assistant.question_required": "Escribe una pregunta",
        "assistant.no_such_conversation": "Esa conversación no existe",
        # --- billing · the checkout, before Stripe is ever called -------------
        "billing.unknown_interval": "Periodo de facturación no válido",
        "billing.unknown_plan": "Plan desconocido",
        "billing.plan_not_for_sale": "Ese plan no se compra",
        # El almacenamiento extra (F3 de #383): los paquetes de 50 GB.
        "billing.storage_addon_needs_a_plan": (
            "El almacenamiento extra se añade a un plan de pago en curso (Piloto, Estudio o "
            "Productora). Elige primero un plan."
        ),
        "billing.storage_addon_in_trial": (
            "Durante la prueba no se puede añadir almacenamiento extra: los paquetes se cobran "
            "desde el primer día. Podrás añadirlos cuando empiece la suscripción."
        ),
        "billing.storage_addon_discounted": (
            "Tu suscripción lleva un descuento que también se aplicaría al almacenamiento extra, "
            "y los paquetes no se venden con descuento. Escríbenos desde Soporte y lo resolvemos."
        ),
        "billing.storage_addon_not_charged": (
            "El cobro de los paquetes no se ha completado, así que no se ha añadido nada. Revisa "
            "la tarjeta desde «Gestionar suscripción» y vuelve a intentarlo."
        ),
        # --- checklist · a tenant's own template ------------------------------
        "checklist.template_needs_an_item": "Una plantilla necesita al menos un ítem",
        # A line with no text can still be ticked, and then the screen says «1 de
        # 2 marcados» over a row nobody can read (review #166). What a checklist
        # is FOR is being able to reread what you promised to check, so a blank
        # one is not a small mistake: it is the whole point of the line missing.
        "checklist.item_needs_a_label": (
            "Escribe qué hay que comprobar. Un punto en blanco se puede marcar, "
            "pero luego no dice qué se marcó."
        ),
        # --- client · the address book (migration 0065) -----------------------
        #
        # `duplicate_name` and `duplicate_tax_id` are each raised twice on
        # purpose —the prior check and the unique index— and that is written down
        # in `SHARED_ON_PURPOSE`.
        "client.duplicate_name": (
            "Ya tienes un cliente con ese nombre. Ábrelo en vez de crear otro: "
            "la gracia de la ficha es que todo el trabajo de un cliente esté junto."
        ),
        "client.duplicate_tax_id": (
            "Ya tienes un cliente con ese CIF/NIF, aunque el nombre sea distinto. "
            "Dos fichas con el mismo identificador fiscal son la misma entidad."
        ),
        "client.clash": "No se ha podido guardar el cliente: choca con otro que ya existe.",
        "client.not_in_your_book": "Ese cliente no existe en tu cartera.",
        "client.has_projects_one": (
            "{name} tiene {count} proyecto asociado. Borrar la ficha no borra el trabajo: elige "
            "desasociarlos y se quedarán sin cliente, o cámbialos de cliente primero."
        ),
        "client.has_projects_many": (
            "{name} tiene {count} proyectos asociados. Borrar la ficha no borra el trabajo: elige "
            "desasociarlos y se quedarán sin cliente, o cámbialos de cliente primero."
        ),
        # --- crew · the people a studio flies with ----------------------------
        #
        # «Documentos» is the studio's own screen and is not translated, the same
        # line the mails already draw: a button that said «Documents» would send
        # somebody looking for something that is not called that.
        "crew.duplicate_document": (
            "Ya tienes una ficha con ese documento. Ábrela en vez de crear otra: dos fichas "
            "con el mismo documento son la misma persona, y sus títulos acabarían repartidos "
            "entre las dos."
        ),
        "crew.account_already_has_a_card": (
            "Esa cuenta ya tiene ficha en tu estudio. Una cuenta, una persona."
        ),
        "crew.clash": "No se ha podido guardar: choca con algo que ya existe.",
        "crew.has_documents_one": (
            "{name} tiene {count} documento archivado a su nombre. Son datos personales "
            "suyos: bórralos o reasígnalos en Documentos antes de quitar la ficha."
        ),
        "crew.has_documents_many": (
            "{name} tiene {count} documentos archivados a su nombre. Son datos personales "
            "suyos: bórralos o reasígnalos en Documentos antes de quitar la ficha."
        ),
        "crew.did_repairs_one": (
            "{name} consta como quien hizo {count} reparación. Quitar la ficha deja esas "
            "averías sin nombre; si es lo que quieres, confírmalo."
        ),
        "crew.did_repairs_many": (
            "{name} consta como quien hizo {count} reparaciones. Quitar la ficha deja esas "
            "averías sin nombre; si es lo que quieres, confírmalo."
        ),
        # «Consta en» and not «está asignada a» (review #166, C2): the sentence
        # carries a name it knows nothing about, and the feminine agreement was
        # written into it — «Bruno Sáez está asignada a 1 rodaje», measured. Its
        # two siblings above already avoid the trap by talking about the RECORD
        # («consta como quien hizo»), which is also the more accurate thing to
        # say: what stops the deletion is the record, not the assignment.
        "crew.assigned_to_shoots_one": (
            "{name} consta en {count} rodaje. "
            "Quitar la ficha borra la constancia de que estuvo allí; si es lo que quieres, "
            "confírmalo."
        ),
        "crew.assigned_to_shoots_many": (
            "{name} consta en {count} rodajes. "
            "Quitar la ficha borra la constancia de que estuvo allí; si es lo que quieres, "
            "confírmalo."
        ),
        # --- location · a place some shoot is still planned at ---------------
        "location.used_by_shoots_one": (
            "{name} es la localización de {count} rodaje. "
            "Cámbiale la localización o bórralo antes de quitarla."
        ),
        "location.used_by_shoots_many": (
            "{name} es la localización de {count} rodajes. "
            "Cámbiales la localización o bórralos antes de quitarla."
        ),
        # --- document · the folder, the kind and the bytes --------------------
        "document.unknown_folder": "Carpeta desconocida: {category}",
        "document.unknown_kind": "Tipo de documento desconocido: {kind}",
        "document.kind_not_in_that_folder": "El tipo {kind} no pertenece a esa carpeta",
        "document.empty": "El fichero está vacío",
        "document.too_big": "El fichero supera {limit} MB",
        # Issue #281: only a policy NAMES kit, and the sentence says how to get
        # there instead of only refusing.
        "document.coverage_needs_an_insurance": (
            "Solo una póliza de seguro puede nombrar aeronaves o equipo. Cambia el tipo "
            "de este documento a «Seguro» antes de marcar qué nombra."
        ),
        # --- equipment · the inventory and the tree it hangs from -------------
        #
        # «Reparaciones» is the studio's screen and stays, like «Documentos».
        "equipment.class_label_unconfirmed": (
            "El marcado de clase es de tu aparato, no del modelo: la misma referencia "
            "se vendió antes y después de la certificación. Confirma que tu unidad "
            "lleva físicamente la etiqueta de clase, o guárdalo sin marcado."
        ),
        "equipment.confirmed_without_a_class": (
            "Has confirmado la etiqueta de clase pero el aparato consta sin marcado. "
            "Elige la clase que lleva la etiqueta, o retira la confirmación."
        ),
        # Issue #276: la fecha de compra es opcional, pero no puede ser un día
        # que aún no ha llegado.
        "equipment.purchased_in_the_future": (
            "La fecha de compra no puede ser posterior a hoy. "
            "Pon la que figura en la factura, o déjala en blanco."
        ),
        "equipment.cannot_belong_to_itself": "Un equipo no puede pertenecer a sí mismo",
        "equipment.parent_already_belongs": (
            "El equipo elegido ya pertenece a otro: solo se admite un nivel"
        ),
        "equipment.already_has_accessories": (
            "Este equipo ya tiene accesorios asociados: no puede pertenecer a otro"
        ),
        "equipment.used_as_a_replaced_part_one": (
            "Este equipo consta como pieza sustituida en {count} reparación. "
            "Quita esa línea en Reparaciones antes de borrarlo del inventario."
        ),
        "equipment.used_as_a_replaced_part_many": (
            "Este equipo consta como pieza sustituida en {count} reparaciones. "
            "Quita esa línea en Reparaciones antes de borrarlo del inventario."
        ),
        # --- invitation · one that can no longer be answered ------------------
        "invitation.not_pending": "Esa invitación ya no está pendiente.",
        "invitation.expired": "Esa invitación ha caducado. Vuelve a invitar a esa dirección.",
        # --- job_board · el tablón de la comunidad y las alertas de una PERSONA
        #
        # Una familia y no dos: la frontera es el vocabulario del tablón —zonas,
        # tipos de operación, papeles pedibles, bandas de horas—, y es el MISMO
        # a los dos lados a propósito. Las razones sí separan anuncio y alerta
        # allí donde la frase las separa.
        # Lo que se le pide al mapa (#236, el ultimo resto). Las dos frases estan
        # transcritas de los `ValidationFailed` pelados que sustituyen, byte a
        # byte: dar clave a un rechazo no puede reescribirlo.
        "map_query.coordinates_out_of_range": "Coordenadas fuera de rango",
        "map_query.area_too_wide": "Acerca el mapa para ver las zonas",
        "job_board.unknown_operated_by": (
            "«{value}» no dice bajo qué registro de operador va el vuelo."
        ),
        "job_board.platform_is_not_an_operator": (
            "Aerset no está dada de alta como operadora de UAS, así que no puede figurar "
            "como operador de un vuelo. Elige quién responde ante la autoridad: la productora "
            "que publica, o el piloto con su propio registro de operador."
        ),
        "job_board.unknown_operation_type": (
            "«{value}» no es un tipo de operación (VLOS, EVLOS o BVLOS)."
        ),
        "job_board.unknown_environment": "«{value}» no es un entorno de rodaje conocido.",
        "job_board.unknown_region": (
            "«{value}» no es una comunidad autónoma. La zona de un anuncio es la "
            "comunidad y nada más fino: el punto exacto solo lo ve quien resulte elegido."
        ),
        "job_board.unknown_required_slot": (
            "«{value}» no es un requisito que se pueda pedir en un anuncio."
        ),
        "job_board.unknown_declared_hours": "«{value}» no es una banda de horas declarables.",
        "job_board.unknown_alert_region": (
            "«{value}» no es una comunidad autónoma. Una alerta se filtra por "
            "las mismas zonas que publica el tablón: la comunidad y nada más fino."
        ),
        "job_board.unknown_alert_operation_type": (
            "«{value}» no es un tipo de operación (VLOS, EVLOS o BVLOS)."
        ),
        "job_board.negative_min_notice": (
            "Los días de antelación no pueden ser negativos: es cuánto margen "
            "quieres antes del rodaje, no una fecha pasada."
        ),
        "job_board.hours_shared_without_a_band": (
            "Para compartir tus horas hace falta declarar una banda: no se puede "
            "compartir un dato que no has dicho."
        ),
        # --- maintenance · a service entry of the maintenance log -------------
        "maintenance.repair_of_another_aircraft": "Esa reparación es de otro aparato.",
        # --- operator · the registration a flight went out under --------------
        #
        # Its own family and not `crew`, although both are refused in
        # `routes/crew.py`: a crew member is a person and an operator is who
        # answers to the authority. AESA is named because that is where an
        # operator's number is registered — a fact about the number, not a rule
        # quoted from anywhere.
        "operator.duplicate_registration": (
            "Ya tienes un operador con ese número de registro. El número es lo que identifica "
            "a un operador ante AESA, así que dos fichas con el mismo son el mismo."
        ),
        "operator.clash": "No se ha podido guardar: choca con algo que ya existe.",
        "operator.declared_in_shoots_one": (
            "{name} está declarado en {count} rodaje. "
            "Cámbialo en esos rodajes antes de quitarlo: "
            "el manual de vuelo tiene que poder decir bajo qué operador se voló."
        ),
        "operator.declared_in_shoots_many": (
            "{name} está declarado en {count} rodajes. "
            "Cámbialo en esos rodajes antes de quitarlo: "
            "el manual de vuelo tiene que poder decir bajo qué operador se voló."
        ),
        # --- occurrence · an occurrence report (#239) --------------------------
        #
        # **Not one of these five sentences says whether an occurrence had to be
        # reported, and none ever may.** The duty is switched on by the RESULT of
        # the occurrence — article 3(2) of Regulation (EU) 376/2014 — so what this
        # product can say is what a form needs and who demands it, never what
        # follows for this case. `test_no_promises.py` carries the shapes.
        #
        # `unknown_code` names the number, because that is the only thing that
        # separates «a heading that is not in the annex» from «a heading of a
        # version we have not transcribed yet» when somebody writes in. The
        # sentence says where the list came from rather than «no vale»: the annex
        # is the authority's and the pruning is ours, and a person who typed
        # `1.5.2` deserves to know which of the two refused them.
        # **La frase NO nombra el reglamento, y no es una omisión.** La primera
        # versión citaba «Reglamento de Ejecución (UE) 2026/1821» y
        # `test_i18n_frontier.py` la rechazó con razón: el catálogo tiene copia de
        # interfaz, y lo que cita un artículo vive donde vive su fuente y su fecha
        # —aquí `aerset_domain.occurrences`, que sirve la procedencia entera por
        # `GET /v1/occurrences/annex-vi`— y no se traduce. Lo que la frase sí dice
        # es de quién es el hueco: si el epígrafe existe en una versión más nueva,
        # el que va por detrás es nuestro catálogo.
        "occurrence.unknown_code": (
            "El epígrafe {code} no está en la lista de sucesos que tenemos transcrita. "
            "Déjalo en blanco y quédate con la sección, o escríbenos si lo has leído en "
            "una versión más nueva que la nuestra."
        ),
        # It says WHY the studio is being asked for a member and not what the
        # handler is for: that the person of article 6.1 has to be somebody of this
        # studio is a property of the frontier, and explaining the article here
        # would be this catalogue wording a norm.
        "occurrence.handler_not_a_member": (
            "El gestor de partes tiene que ser alguien de este estudio. "
            "Invítale primero desde Ajustes → Miembros."
        ),
        # A 422 and never a 403 — see `refusals.InvalidOccurrence`. The sentence
        # names the two people who can act and nothing else: saying WHO wrote the
        # report would undo the de-identification in the refusal itself.
        "occurrence.not_yours": (
            "Ese parte lo edita quien lo escribió o el gestor de partes del estudio. "
            "Tú puedes verlo sin los datos de quien lo notificó."
        ),
        # The `CHECK` of migration 0109 says the same thing, and this exists so the
        # person reads a sentence instead of a constraint name. One condition, two
        # places, and the one that decides is the database — the shape
        # `client.duplicate_name` already has written down.
        "occurrence.reported_without_date": (
            "Si marcas el parte como notificado, pon también la fecha en que lo "
            "notificaste. Y al revés: una fecha sin notificación no dice nada."
        ),
        # --- the handler's procedure (#239, F2) -------------------------------
        #
        # Los tres estados y los tres actos viven en `aerset_domain.occurrences`
        # (`TRANSITIONS`); aquí solo está la frase. **Ninguna de las tres nombra
        # un artículo**: que el gestor sea independiente es una propiedad de la
        # frontera, y explicarla aquí sería este catálogo redactando una norma —
        # que es justo lo que `test_i18n_frontier.py` mide.
        #
        # Dice el estado en que está el parte y no el que se pedía: quien pulsa ya
        # sabe qué botón ha pulsado, y lo que no sabe es que otro lo movió antes.
        "occurrence.transition_not_available": (
            "Ese parte ya no está donde estaba: alguien lo ha movido mientras lo tenías "
            "abierto. Recarga la ficha y verás lo que se puede hacer ahora."
        ),
        # Ni nombra a quien lo escribió ni a quien lo gestiona. Decirlo aquí
        # desharía la despersonalización dentro de la propia negativa, que es la
        # misma razón por la que `occurrence.not_yours` tampoco lo dice.
        "occurrence.transition_not_yours": (
            "Ese paso lo da el gestor de partes del estudio. Tú puedes escribir partes y "
            "enviar los tuyos."
        ),
        # Cerrar sin escribir nada deja un parte que no se distingue de uno
        # olvidado, y esa diferencia es todo lo que vale el archivo seis meses
        # después.
        "occurrence.conclusion_required": (
            "Para cerrar el parte escribe qué se concluyó. Puede ser una línea; lo que no "
            "puede es quedarse en blanco."
        ),
        # --- attachments -------------------------------------------------------
        #
        # La tabla todavía no existe (`ATTACHMENTS_SCHEMA` dice por qué y con qué
        # DDL). La frase no promete una fecha ni pide reintentar: no es un fallo.
        "occurrence.attachments_unavailable": (
            "Todavía no se pueden guardar fotos ni PDF en un parte. Lo que escribas se "
            "guarda igual; los ficheros llegarán después."
        ),
        "occurrence.attachment_type": (
            "A un parte se le adjuntan fotos (JPG, PNG o WebP) y PDF. Si lo que tienes es "
            "otra cosa, haz una foto o pásalo a PDF."
        ),
        "occurrence.attachment_too_big": (
            "Ese fichero pasa de {mb} MB. Baja la resolución de la foto o divide el PDF."
        ),
        # --- the history as a file --------------------------------------------
        #
        # Dos frases y no una, por lo mismo que en `flight_export`: un archivo
        # vacío es una descarga que enseña que la herramienta está rota, y «no hay
        # partes» y «el filtro no coge ninguno» mandan a sitios distintos.
        "occurrence.nothing_to_export": (
            "Todavía no hay ningún parte escrito, así que no hay nada que exportar."
        ),
        # Un valor de filtro que no existe. Es de QUIEN LLAMA y no del archivo, así
        # que no puede compartir clave con «el filtro no coge ninguno»: aquel se
        # arregla ensanchando las fechas y este recargando la pantalla.
        "occurrence.unknown_filter": (
            "Ese filtro no existe. Recarga la pantalla y vuelve a elegirlo de la lista."
        ),
        "occurrence.nothing_matches": (
            "Con esos filtros no queda ningún parte. Prueba a ensanchar las fechas o a "
            "quitar el estado."
        ),
        # The black box, and it says what still works. A flight typed by hand or
        # imported from a CSV has no telemetry and never will, so this is not an
        # error to retry — it is a door that does not exist for this flight.
        "occurrence.no_black_box": (
            "Ese vuelo no tiene registro de la caja negra, así que no hay ningún instante "
            "del que sacar un borrador. Puedes escribir el parte a mano y vincularlo al "
            "vuelo igualmente."
        ),
        # --- permit · the rule a TENANT wrote for ITSELF -----------------------
        #
        # Nothing normative is worded here and nothing can be: what is refused is
        # the shape of a form the studio filled in about its own entry.
        # `lead_time_days` is the name of a field and is not translated.
        "permit.duplicate_code": "Ya tienes una regla con el código {code}",
        "permit.negative_lead_time": "lead_time_days debe ser >= 0",
        # --- portfolio · a piece of the tenant's public face ------------------
        #
        # `thumbnail_too_big` and `thumbnail_over_the_cap` are the same refusal
        # over a measurement that is exact and one that is a floor: «más de» used
        # to be a Spanish fragment glued in front of the sentence, i.e. a hole
        # holding half a template.
        "portfolio.title_has_no_slug": (
            "El título {title} no da ninguna dirección web. "
            "Añade al menos una palabra con letras o números."
        ),
        "portfolio.slug_taken": (
            "Ya tienes una pieza publicada en /{slug}. Cambia el título de esta."
        ),
        "portfolio.video_id_too_long": (
            "«{field}» no cabe: el identificador tiene {length} caracteres y el tope son {limit}."
        ),
        "portfolio.thumbnail_not_https": (
            "La miniatura tiene que ser una dirección https:// completa. "
            "Una http:// la bloquea el navegador en una página segura."
        ),
        "portfolio.thumbnail_too_big": (
            "Esa miniatura pesa {size} y el tope "
            "son {cap}. Se enseña en una tarjeta de 333 px, "
            "así que lo que sobra no se ve: solo lo paga el cliente que abre tu "
            "portfolio con datos. Exporta la imagen a 1280x720 y vuelve a subirla, "
            "o deja el campo vacío para usar la miniatura del propio vídeo."
        ),
        "portfolio.thumbnail_over_the_cap": (
            "Esa miniatura pesa más de {size} y el tope "
            "son {cap}. Se enseña en una tarjeta de 333 px, "
            "así que lo que sobra no se ve: solo lo paga el cliente que abre tu "
            "portfolio con datos. Exporta la imagen a 1280x720 y vuelve a subirla, "
            "o deja el campo vacío para usar la miniatura del propio vídeo."
        ),
        # --- profile · the community signature, refused by the ROUTE ----------
        #
        # The twelve above are raised by the cleaners; these three are about the
        # STATE the profile would be left in, which only the route knows because
        # it holds the switch as well as the fields.
        "profile.handle_required_before_publishing": (
            "Elige tu dirección pública antes de encender el perfil"
        ),
        "profile.display_name_required_before_publishing": (
            "Elige cómo firmas antes de encender el perfil"
        ),
        "profile.handle_taken": "Esa dirección ya está cogida",
        # --- project · a project of the studio --------------------------------
        #
        # `project.title_has_no_slug` says the same as `portfolio`'s in Spanish
        # and is a second entry all the same: two surfaces can want two different
        # words tomorrow, the same shape as the two `not_an_address`.
        "project.title_has_no_slug": (
            "El título {title} no da ninguna dirección web. "
            "Añade al menos una palabra con letras o números."
        ),
        "project.no_handwritten_client": "Este proyecto no tiene ningún cliente escrito a mano.",
        "project.slug_taken": "Ya existe un proyecto con el slug {slug}",
        "project.client_already_linked": "Este proyecto ya tiene una ficha de cliente asociada.",
        "project.client_just_created": (
            "Alguien acaba de crear ese cliente. Vuelve a abrir el proyecto y elígelo."
        ),
        # --- repair · a breakdown report and who fixed it ---------------------
        "repair.crew_member_required": "Elige a la persona del reparto que hizo la reparación.",
        "repair.crew_member_without_crew": (
            "Solo se puede nombrar a una persona del reparto si la hizo ella. "
            "Cambia quién la hizo o quita a la persona."
        ),
        "repair.workshop_required": "Escribe el nombre del taller.",
        "repair.workshop_without_workshop": (
            "Solo se puede nombrar un taller si la hizo un taller. "
            "Cambia quién la hizo o borra el nombre."
        ),
        "repair.closed_before_reported": (
            "La fecha de alta no puede ser anterior a la de la avería."
        ),
        # --- shoot · the shoot and the crew declared on it --------------------
        "shoot.unknown_operator": "Ese operador no está dado de alta en tu estudio.",
        "shoot.only_a_pilot_signs": "Solo un piloto puede firmar la comunicación.",
        "shoot.crew_already_assigned": "Esa persona ya está asignada a este rodaje.",
        # --- preferences · the person's own two switches -----------------------
        "preferences.nothing_to_change": (
            "Dinos qué quieres cambiar: el idioma, los avisos por correo, o los dos"
        ),
        # --- block · one person's decision about another (0121) ---------------
        #
        # Guideline 1.2 asks for a way to block an abusive user, and these are the
        # only three ways of getting it wrong. There is deliberately no sentence
        # for «already blocked»: pressing twice is the same block and answers the
        # same way.
        "block.yourself": "No puedes bloquearte a ti mismo",
        "block.nobody_to_block": "Ese spot no tiene autor a quien bloquear",
        "block.name_one": "Dinos a quién bloquear: un spot o un identificador público",
        # --- spot · the community spot and the public map ---------------------
        "spot.unknown_values": "Valores no reconocidos — {problems}",
        "spot.bad_bbox": "Rectángulo de búsqueda no válido",
        "spot.bad_near": (
            "Para buscar cerca de un punto hace falta «near=latitud,longitud» y un radio en kilómetros, y no un rectángulo a la vez"
        ),
        "spot.not_a_suggestion": "Eso no es una sugerencia de sitio",
        "spot.zoom_in": "Acerca el mapa para ver los spots de la zona",
        "spot.cannot_rate_your_own": "No puedes valorar tu propio spot",
        "spot.photo_cap": "Este spot ya tiene {max} fotos",
        # --- storyboard · the frames and the sketch behind them ---------------
        #
        # `sketch_failed` is what is said when the provider says nothing: the
        # route prefers the model's own message when there is one, because that
        # one says WHAT it refused.
        "storyboard.unknown_values": "Valores no reconocidos — {problems}",
        "storyboard.frames_do_not_match": "La lista de viñetas no coincide con las del proyecto",
        "storyboard.sketch_failed": "No se pudo generar el boceto",
        "storyboard.banner_failed": "No se pudo dibujar el banner",
        "storyboard.banner_needs_frames": "Escribe al menos una viñeta: el banner se dibuja a partir de ellas.",
        # ─── device_link · el enlace del móvil (issue #261, carril B) ────────
        # Bloque de la oleada 75, carril B. UNA frase por superficie y NUNCA una
        # por motivo: §1.2 del dossier del acceso móvil dice que quien prueba
        # credenciales al azar no puede aprender cuáles existieron, y quien
        # acaba de ser sacado de un estudio no se entera por su teléfono. Los
        # cuatro motivos que el definidor de la 0120 sabe distinguir —inválido,
        # revocado, caducado, ya no es miembro— y el quinto que estrena la
        # rotación —`reused`— se separan en el LOG y jamás en el cable.
        "device_link.code_refused": (
            "Ese enlace ya no vale. Crea otro desde Ajustes → Enlazar la app en el "
            "ordenador: los códigos caducan a los diez minutos y se gastan al usarlos."
        ),
        "device_link.refresh_refused": (
            "Este teléfono ha dejado de estar enlazado. Vuelve a enlazarlo desde "
            "Ajustes → Enlazar la app."
        ),
        "device_link.not_a_device": (
            "Esta credencial no es la de un teléfono enlazado, así que no hay nada que renovar."
        ),
        "device_link.already_paired": (
            "Este teléfono ya usa la credencial nueva: no hay nada que canjear."
        ),
        # El enlace de revisión (0148) se canjea sin gastarse, así que tiene un
        # techo de familias vivas. Quien lo alcanza sigue dentro con el `aex_`.
        "device_link.demo_full": (
            "Este enlace de demostración ya tiene demasiados teléfonos enlazados. Este "
            "sigue entrando con el enlace tal cual."
        ),
        # ─── live · «Rodando», la vista en vivo (#341) ──────────────────────────
        # Un interruptor por CUENTA que se enciende desde el panel: no es un plan
        # ni un papel, así que la frase no manda a /precios.
        "live.not_enabled": (
            "La vista en vivo de los rodajes está en pruebas y no está activada para tu "
            "cuenta. Si quieres probarla, escríbenos desde Soporte."
        ),
        # ─── live_socket · el canal en directo de Rodando (ADR-059) ─────────────
        # Sin clave con la que firmar el billete no hay socket; la pantalla sigue con
        # el sondeo de respaldo y lo dice.
        "live_socket.not_configured": (
            "La conexión en directo no está disponible ahora mismo. La pantalla sigue "
            "actualizándose cada pocos segundos."
        ),
        # ─── voice · la voz premium de Rodando (#341, oleada D) ─────────────────
        "voice.not_in_plan": (
            "La voz premium no entra en tu plan. Los avisos se siguen diciendo con la voz del sistema."
        ),
        "voice.quota_exhausted": (
            "Has usado los {minutes} minutos de voz premium de este mes. Los avisos se siguen diciendo con la voz del sistema."
        ),
        "voice.unavailable": (
            "La voz premium no está disponible ahora mismo. Los avisos se siguen diciendo con la voz del sistema."
        ),
        "voice.transcription_unavailable": (
            "Ahora mismo no podemos transcribir la pregunta. Vuelve a intentarlo en un momento."
        ),
        "voice.invalid_phrase": (
            "Esa frase no la compone el locutor de Rodando, así que no se puede decir con la voz premium."
        ),
        "voice.audio_empty": (
            "No ha llegado ningún audio. Mantén pulsado «Preguntar» mientras hablas."
        ),
        "voice.audio_too_long": (
            "La pregunta dura más de {seconds} segundos. Pregunta algo más corto."
        ),
        "voice.audio_format": ("Ese formato de audio no lo podemos transcribir."),
        "voice.nothing_heard": (
            "No hemos entendido ninguna palabra. Vuelve a intentarlo más cerca del micrófono."
        ),
        "voice.answer_failed": (
            "El asistente no ha podido terminar la respuesta. Vuelve a intentarlo en un momento."
        ),
        # ─── storage · la capacidad de media del estudio (ADR-060, #383) ────────
        # Un 402: hay una salida que es un plan o un pack, salvo arriba del todo.
        # Nunca se borra nada por llegar al tope, y la frase lo dice.
        "storage.full": (
            "El almacenamiento de tu estudio está lleno: {used} de {capacity}. Para subir "
            "más, libera espacio en la biblioteca o amplía la capacidad desde Ajustes. No "
            "se ha borrado nada."
        ),
        "storage.photo_too_big": ("Esa foto pesa {size} y tu plan admite fotos de hasta {limit}."),
        "storage.video_too_big": (
            "Ese vídeo pesa {size} y tu plan admite vídeos de hasta {limit}."
        ),
        "storage.downloads_exhausted": (
            "Este mes ya se han descargado {used} de los {limit} de originales que trae tu "
            "plan, y este archivo pesa {size}. El cupo vuelve el día 1; los pósteres y las "
            "miniaturas se siguen viendo."
        ),
        # ─── media · la biblioteca de fotos y vídeos (ADR-060, #383) ────────────
        "media.type_not_supported": (
            "Ese tipo de archivo no entra en la biblioteca: fotos JPEG, PNG, WebP, HEIC o "
            "DNG, y vídeos MP4 o MOV."
        ),
        "media.upload_expired": ("Esa subida ya no está abierta. Vuelve a elegir el archivo."),
        "media.upload_incomplete": (
            "El archivo todavía no ha terminado de subir. Espera a que la barra llegue al final."
        ),
        "media.size_mismatch": (
            "El archivo que ha llegado no mide lo que se anunció y se ha descartado. Vuelve a subirlo."
        ),
        "media.not_what_it_says": (
            "El contenido del archivo no es una foto ni un vídeo que reconozcamos y se ha descartado."
        ),
        "media.not_configured": (
            "La biblioteca no está disponible ahora mismo. Vuelve a intentarlo en un momento."
        ),
        "media.upload_not_opened": (
            "No hemos podido preparar la subida. No se ha guardado nada ni se ha descontado "
            "espacio; vuelve a intentarlo en un momento."
        ),
        "media.download_not_signed": (
            "No hemos podido preparar la descarga. No se ha descontado nada de tu cupo; "
            "vuelve a intentarlo en un momento."
        ),
        # ─── shoot_session · la sesión del día de rodaje (#341, 0150) ──────────
        "shoot_session.already_open": (
            "Este rodaje ya tiene una sesión abierta. Termínala antes de empezar otra."
        ),
        "shoot_session.already_ended": "Esta sesión ya está terminada.",
        "shoot_session.event_out_of_window": (
            "La hora de ese registro cae fuera de la sesión: tiene que estar entre su "
            "inicio y ahora."
        ),
        "shoot_session.event_incomplete": (
            "A ese registro le falta lo que lo identifica: un aviso lleva su clave y su "
            "gravedad, y una marca de checklist su línea y su estado."
        ),
        "shoot_session.too_many_events": (
            "Esta sesión ya tiene {limit} registros, el máximo. Termínala y empieza otra."
        ),
        # ─── preflight_video · el vídeo antes de despegar de Rodando (#370) ────
        "preflight_video.not_a_video": (
            "Ese fichero no es un vídeo que podamos leer: graba con Rodando o sube un "
            "MP4, MOV o WebM."
        ),
        "preflight_video.too_big": (
            "El vídeo pesa más de {max_mb} MB. Grábalo desde Rodando, que lo pide a 720p, "
            "o recórtalo."
        ),
        "preflight_video.too_long": (
            "El vídeo dura más de {seconds} segundos. Graba una vuelta corta alrededor del "
            "punto de despegue."
        ),
        "preflight_video.too_many": (
            "Esta sesión ya tiene {max} vídeos. Quita uno antes de subir otro."
        ),
        "preflight_video.bad_frame": (
            "Uno de los fotogramas no es una imagen pequeña: tiene que ser JPEG o WebP de "
            "{max_px} px como mucho y {max_kb} KB."
        ),
        "preflight_video.too_many_frames": "Llegan más de {max} fotogramas con el vídeo.",
        "preflight_video.not_this_flight": (
            "Ese vídeo es de una sesión de otro rodaje y no se puede unir a este vuelo."
        ),
        # ─── shoot_session · la torre de Rodando (#372, 0158) ───────────────────
        "shoot_session.message_incomplete": (
            "A ese mensaje le falta lo que lo identifica: un aviso lleva su tipo (y su "
            "texto si es «otro aviso»), y una línea de chat su texto."
        ),
        "shoot_session.message_too_long": (
            "Ese texto pasa de {limit} caracteres. Acórtalo y vuelve a enviarlo."
        ),
        "shoot_session.too_many_messages": (
            "Esta sesión ya tiene {limit} mensajes, el máximo. Termínala y empieza otra."
        ),
        "shoot_session.voice_note_empty": (
            "No ha llegado ningún audio. Mantén pulsado el botón mientras hablas."
        ),
        "shoot_session.voice_note_too_long": (
            "La nota de voz dura más de {seconds} segundos. Graba una más corta."
        ),
        "shoot_session.voice_note_format": "Ese formato de audio no lo podemos guardar.",
        "shoot_session.voice_note_expired": (
            "El audio de esta nota se borró a los {days} días, como dice la política de "
            "privacidad. Lo que se dijo sigue en el registro si se transcribió."
        ),
        # ─── shoot_session · compartir una respuesta de «Preguntar» (0160) ──────
        "shoot_session.answer_not_yours": (
            "Solo quien hizo la pregunta puede compartir esa respuesta con la tripulación."
        ),
        "shoot_session.answer_not_from_rodando": (
            "Esa respuesta no salió de «Preguntar» en Rodando, así que no se puede "
            "compartir con la tripulación desde aquí."
        ),
        "shoot_session.answer_before_session": (
            "Esa respuesta es de antes de empezar esta sesión. Vuelve a preguntar y "
            "comparte la respuesta nueva."
        ),
        "shoot_session.answer_too_long": (
            "Esa respuesta pasa de {limit} caracteres y no cabe en la torre. Haz una "
            "pregunta más concreta y comparte esa."
        ),
        # ─── device_attest · la atestación del dispositivo (#261, carril C1) ──
        # Bloque de la oleada 76, carril C1. DOS frases y no una porque la
        # salida es distinta: la primera se arregla instalando la app de la
        # tienda, la segunda no se arregla desde el teléfono en absoluto. Y
        # ninguna de las dos dice cuál de las siete comprobaciones de Apple
        # falló — eso va al log, que es la misma línea que traza `device_link`
        # entre lo que el operador puede saber y lo que el que llama no.
        "device_attest.required": (
            "Este estudio solo enlaza teléfonos que puedan demostrar que ejecutan la app "
            "de Aerset. Instálala desde la App Store y vuelve a escanear el código."
        ),
        "device_attest.refused": (
            "No hemos podido comprobar que este dispositivo ejecuta la app de Aerset, "
            "así que no se ha enlazado. Instálala desde la App Store y vuelve a "
            "escanear el código."
        ),
        # Tercera frase del bloque, oleada 78 (migración 0124). No dice de quién es
        # la credencial que ya lleva esa clave —eso es información de un tercero, el
        # criterio del 409 del dominio propio— y la salida que nombra es la única
        # que existe: volver a escanear DESDE LA APP, que acuña una clave nueva por
        # enlace. Un teléfono honesto no llega aquí nunca.
        "device_attest.key_bound": (
            "La prueba que ha presentado este dispositivo ya está asociada a otro "
            "teléfono enlazado, así que no se ha enlazado. Vuelve a escanear el código "
            "desde la app de Aerset en el teléfono que quieras enlazar."
        ),
        # --- billing · el cobro y la suscripción, cuando Stripe no está o no contesta ---
        "billing.not_configured": ("El cobro no está configurado todavía"),
        "billing.plan_not_published": ("Ese plan todavía no está publicado para su compra"),
        "billing.storage_addon_not_published": ("El almacenamiento extra no está publicado"),
        "billing.no_payment_url": ("Stripe no devolvió una URL de pago"),
        "billing.storage_addon_change_refused": (
            "Stripe no ha aceptado el cambio; no se ha cobrado nada"
        ),
        "billing.checkout_failed": (
            "No hemos podido abrir la pasarela de pago. Vuelve a intentarlo; si sigue pasando, escríbenos y dinos cuándo fue."
        ),
        "billing.checkout_failed_with_reference": (
            "No hemos podido abrir la pasarela de pago. Vuelve a intentarlo; si sigue pasando, escríbenos y dinos cuándo fue. Referencia: {reference}."
        ),
        "billing.no_subscription": ("Todavía no hay una suscripción que gestionar"),
        "billing.private_preview": (
            "Aerset está en vista previa privada: todavía no se puede contratar"
        ),
        "billing.founders_exhausted": (
            "Las plazas de la oferta de fundadores se acaban de agotar. Vuelve a intentarlo y verás el precio de lista."
        ),
        # --- catalog · el catálogo de equipos: fichas y propuestas ---
        "catalog.no_such_model": ("No existe ese modelo"),
        "catalog.no_photo": ("Este modelo no tiene foto"),
        "catalog.no_3d_model": ("Este modelo no tiene modelo 3D"),
        "catalog.already_listed": ("«{name}» ya está en el catálogo, puedes usarlo ya."),
        "catalog.already_proposed": ("Ya nos has propuesto ese modelo y está en la cola."),
        # --- stored_file · un fichero que la fila nombra y el almacén ya no tiene ---
        "stored_file.document_missing": (
            "El fichero de este documento no está en el almacén: la ficha apunta a algo que ya no existe. Lo hemos anotado; el resto de la ficha sigue siendo correcto y puedes volver a subir el fichero."
        ),
        "stored_file.flight_thumbnail_missing": (
            "La miniatura de este fichero no está en el almacén: la fila apunta a algo que ya no existe. Lo hemos anotado; el resto del vuelo sigue siendo correcto."
        ),
        "stored_file.voice_note_missing": (
            "El audio de esta nota no está en el almacén: la fila apunta a algo que ya no existe. Lo hemos anotado; el resto del registro sigue siendo correcto."
        ),
        "stored_file.preflight_frame_missing": (
            "Este fotograma no está en el almacén: la fila apunta a algo que ya no existe. Lo hemos anotado; la lectura del vídeo sigue siendo la misma."
        ),
        "stored_file.flight_photo_missing": (
            "El fichero de esta foto no está en el almacén: la fila apunta a algo que ya no existe. Lo hemos anotado; el resto del vuelo sigue siendo correcto."
        ),
        "stored_file.catalog_photo_missing": (
            "La foto de este modelo no está en el almacén: la ficha apunta a un fichero que ya no existe. Lo hemos anotado; el resto de la ficha sigue siendo correcto."
        ),
        "stored_file.catalog_model_missing": (
            "El modelo 3D de esta ficha no está en el almacén: la ficha apunta a un fichero que ya no existe. Lo hemos anotado; el resto de la ficha sigue siendo correcto."
        ),
        # --- support · lo que el estudio le cuenta al equipo ---
        "support.already_open": (
            "Ya nos has escrito sobre eso y todavía no lo hemos mirado. Vamos a ello."
        ),
        "support.no_such_thread": ("Ese hilo no existe"),
        # --- job_board · la bolsa de la comunidad: anuncios y candidaturas ---
        "job_board.no_such_posting": ("No encontramos ese anuncio."),
        "job_board.no_such_open_posting": ("No encontramos ese anuncio abierto."),
        "job_board.no_such_published_posting": ("No encontramos ese anuncio publicado."),
        "job_board.published_is_frozen": (
            "Un anuncio publicado no se edita: se cierra y se publica otro. Quien se haya postulado lo hizo sobre lo que decía este, y cambiarlo por debajo dejaría su candidatura hablando de otro trabajo."
        ),
        "job_board.own_posting": (
            "Este anuncio lo publica tu propio estudio, así que no hay a quién avisar."
        ),
        "job_board.already_applied": ("Ya te habías postulado a este anuncio."),
        "job_board.no_such_application": ("No encontramos esa candidatura."),
        "job_board.application_of_another_studio": (
            "Esta candidatura contesta a un anuncio de otro estudio."
        ),
        "job_board.only_the_applicant_withdraws": (
            "Solo quien se postuló puede retirar su candidatura."
        ),
        "job_board.applicant_withdrew": ("Quien se había postulado ha retirado su candidatura."),
        "job_board.application_not_alive": (
            "Esa candidatura ya no está viva: se retiró o se rechazó."
        ),
        "job_board.already_accepted": ("Ya habías aceptado esta candidatura."),
        # --- assistant · una conversación que no es tuya ---
        "assistant.not_your_conversation_ask": (
            "Esa conversación es de otra persona: puedes leerla, pero para preguntar abre una nueva."
        ),
        "assistant.not_your_conversation_read": (
            "Esa conversación es de otra persona: solo puedes leerla."
        ),
        # --- permit · el catálogo global no se edita desde un estudio ---
        "permit.global_rules_are_read_only": ("Las reglas del catálogo global no se editan"),
        # --- credential · revocar la credencial de la app o de la extensión ---
        "credential.review_demo_link": (
            "Este es el enlace de demostración de la revisión: se revoca desde el estudio en el navegador, no desde un teléfono."
        ),
        "credential.not_yours": (
            "Esa credencial es de otra persona del estudio. Puedes revocar las tuyas; las demás, quien administre el estudio."
        ),
        # --- briefing · el briefing de dron por coordenadas y fecha (#585) ---
        "briefing.date_out_of_range": (
            "La fecha del briefing tiene que estar entre ayer y los próximos {days} días."
        ),
        # --- api_key · la clave de API de solo lectura para terceros (#585) ---
        "api_key.invalid": (
            "La clave de API no es válida, ha caducado, se ha revocado o su estudio ya no la reconoce."
        ),
        "api_key.scope_missing": ("Esta clave de API no tiene permiso para esta consulta."),
        "api_key.too_many": (
            "Este estudio ya tiene {count} claves de API activas, que es el máximo. Revoca una que no uses para crear otra."
        ),
        "api_key.briefings_exhausted": (
            "Este estudio ha usado los {count} briefings de dron por clave de API de este mes. El contador se reinicia el día 1, o puedes mejorar de plan."
        ),
        "api_key.briefings_ceiling": (
            "Este estudio ha usado los {count} briefings de dron por clave de API de este mes, que es el techo del plan {plan}. El contador se reinicia el día 1; si necesitas más de forma habitual, escríbenos."
        ),
        "api_key.capability_required": (
            "La API del estudio y su MCP no están incluidos en el plan de este estudio. Es una función de Productora."
        ),
        "api_key.scope_unknown": ("«{scope}» no es un alcance de clave de API que exista."),
        "api_key.scopes_empty": ("Una clave de API necesita al menos un alcance."),
        "api_key.expiry_past": ("La caducidad de la clave tiene que ser una fecha futura."),
        "api_key.cursor_invalid": (
            "El cursor de paginación no es válido: pide la primera página otra vez."
        ),
        "rate.api_key_studio": (
            "Demasiadas peticiones seguidas con esta clave. No es un tope del plan: espera {seconds} s."
        ),
        # --- webhook · los webhooks firmados de la API del estudio (#294) ---
        "webhook.url_invalid": ("La dirección del webhook no es una dirección válida."),
        "webhook.url_not_https": ("La dirección del webhook tiene que empezar por https://."),
        "webhook.url_private": (
            "La dirección del webhook apunta a una red interna o privada, y solo se llama a direcciones públicas de internet."
        ),
        "webhook.url_unresolvable": (
            "No se ha podido resolver el nombre de la dirección del webhook. Comprueba que existe."
        ),
        "webhook.events_invalid": ("Elige al menos un evento y que sea uno de los que existen."),
        "webhook.too_many": (
            "Este estudio ya tiene {count} webhooks, que es el máximo. Borra uno que no uses para crear otro."
        ),
        "webhook.disabled": (
            "Este webhook está desactivado. Actívalo de nuevo antes de enviarle eventos."
        ),
        "platform.ai_paused": (
            "La inteligencia artificial está en pausa temporalmente en toda la plataforma. No es un límite de tu plan: vuelve a intentarlo en un rato."
        ),
        "platform.ai_budget_spent": (
            "La plataforma ha agotado hoy su presupuesto de inteligencia artificial. No es un límite de tu plan: vuelve a intentarlo mañana."
        ),
        "quota.places_exhausted": (
            "Has usado las {count} búsquedas de lugares de este mes. El contador se reinicia el día 1."
        ),
        "quota.too_many_at_once": (
            "Ya tienes {count} consultas en curso. Espera a que termine una para lanzar otra."
        ),
        # --- lightwake_link · la clave del estudio a su espacio de Lightwake (#616) ---
        "lightwake_link.rejected": (
            "Lightwake no acepta esta clave. Comprueba que la creó un propietario del espacio y vuelve a pegarla."
        ),
        "lightwake_link.malformed": (
            "Eso no tiene forma de clave de Lightwake: empieza por lws_. Pega solo la clave, sin espacios ni comillas."
        ),
        "lightwake_link.unavailable": (
            "Este servidor no puede guardar claves de otros productos todavía. Escríbenos y lo activamos."
        ),
        "lightwake_link.silent": (
            "Lightwake no ha contestado y no hemos guardado nada. Inténtalo en un rato."
        ),
        # --- ai_key · la clave propia de proveedor de IA de un estudio (#612) ---
        "ai_key.rejected": (
            "{provider} no acepta esta clave. Compruébala en su consola y vuelve a pegarla."
        ),
        "ai_key.malformed": (
            "Eso no tiene forma de clave de {provider}: pega solo la clave, sin espacios ni comillas."
        ),
        "ai_key.unavailable": (
            "Este servidor no puede guardar claves propias todavía. Escríbenos y lo activamos."
        ),
        "ai_key.turn_rejected": (
            "Tu proveedor de IA ha dejado de aceptar la clave guardada. Vuelve a pegarla en "
            "Ajustes → IA; no hemos usado créditos de Aerset en su lugar."
        ),
        "ai_key.turn_unavailable": (
            "No hemos podido abrir la clave de IA guardada de tu estudio. Vuelve a pegarla en "
            "Ajustes → IA; no hemos usado créditos de Aerset en su lugar."
        ),
        "rate.api_key_briefing": (
            "Demasiados briefings seguidos con esta clave. No es un tope del plan: espera {seconds} s."
        ),
        # --- storyboard · servir un fotograma cuando la marca de agua falla ---
        "storyboard.banner_not_ready": (
            "No se pudo preparar el banner para servirlo. Vuelve a intentarlo."
        ),
        "storyboard.sketch_not_ready": (
            "No se pudo preparar el boceto para servirlo. Vuelve a intentarlo."
        ),
        # --- rate · un tope de ritmo, que no es un fallo ni un tope de plan ---
        "rate.api_per_user": (
            "Estás haciendo muchas peticiones seguidas. No es un tope de tu plan ni un fallo: espera {seconds} s y sigue donde estabas."
        ),
        "rate.live_socket_tickets": (
            "Demasiadas reconexiones seguidas. La pantalla sigue actualizándose mientras tanto; vuelve a intentarlo en un momento."
        ),
        "rate.live_voice": (
            "Demasiadas peticiones de voz seguidas. Mientras tanto se usa la voz del sistema."
        ),
        "rate.crew_alerts": (
            "Demasiados avisos seguidos. El último ya ha llegado a la tripulación."
        ),
        "rate.session_messages": (
            "Demasiados mensajes seguidos. Espera un momento antes de enviar otro."
        ),
        "rate.shared_answers": (
            "Demasiadas respuestas compartidas seguidas. Espera un momento antes de compartir otra."
        ),
        "rate.voice_notes": (
            "Demasiadas notas de voz seguidas. Espera un momento antes de enviar otra."
        ),
        "rate.media_library": (
            "Demasiadas peticiones seguidas a la biblioteca. Espera un momento."
        ),
        "rate.block_people": (
            "Has bloqueado o desbloqueado a mucha gente seguida. Espera {seconds} s y vuelve a intentarlo."
        ),
        "rate.reclassify_spot": (
            "Has vuelto a comprobar muchos spots seguidos. Espera un momento y vuelve a intentarlo."
        ),
    },
)

#: The 404s. Issue **#226**; the template was measured by F5 and the nouns are
#: the copy bug it found beside it.
#:
#: **This is the one block of the catalogue where Spanish is NEW**, and that is
#: the point rather than an exception to the rule: the sentence a Spanish reader
#: gets today is `Spot not found: <uuid>` — the English template with an English
#: class name inside it — because `NotFoundError` was written for a log and then
#: served to a customer. Twenty-five of the thirty-three nouns were English and
#: eight were Spanish (`Viñeta`, `Conversación`…), which is the same product
#: calling the same kind of thing by two names. So there is no baseline to hold
#: here: the previous state is the bug.
#:
#: **The keys are the identifiers the raise sites already pass** —
#: `NotFoundError.resource`, which for most sites is a model's `__name__` handed
#: over by `_helpers.get_tenant_owned_or_404` — and they do not move. That is the
#: same argument `errors.Coded` makes about a code: what has travelled through
#: logs stays as it is, and the words are looked up at the edge, where the
#: reader's language is known.
NOT_FOUND = NotFoundMessages(
    template="No encontramos {resource}: {key}",
    nouns={
        # The media library (ADR-060, #383).
        "MediaLibrary": "la biblioteca de medios",
        "MediaItem": "ese archivo de la biblioteca",
        "MediaUpload": "esa subida",
        "StorageAddon": "el almacenamiento extra",
        "MediaFile": "ese archivo",
        "Autor": "el autor",
        # La batería del inventario, y no cualquier equipo (0108, #245). Es un
        # nombre PROPIO y no un sinónimo de «el equipo»: la ruta de salud de
        # baterías contesta 404 a un equipo que existe y no es una batería, y
        # «no encontramos el equipo» sobre una fila que está delante sería una
        # negativa que miente sobre lo que pasó.
        "Battery": "la batería",
        "Boceto": "el boceto",
        "Banner": "el banner del storyboard",
        "ChecklistItem": "la línea de la lista",
        "ChecklistTemplate": "la plantilla de listas",
        "ChecklistTemplateItem": "la línea de la plantilla",
        "Client": "el cliente",
        "Conversación": "la conversación",
        "CrewMember": "la persona del equipo",
        "Document": "el documento",
        "Equipment": "el equipo",
        "ExtensionToken": "la credencial de la extensión",
        "ApiKey": "la clave de API",
        "WebhookEndpoint": "el webhook",
        "Flight": "el vuelo",
        "FlightContext": "el contexto del vuelo",
        # La caja negra (#242/#243). Cuatro nombres y no tres: el cuarto no tiene
        # clase detrás porque no es una fila, es la columna `pilot_blob` de una —
        # y aun así necesita su palabra, porque el 404 de borrarla se le contesta
        # a una persona. Se dice igual exista la serie o no, que es justo lo que
        # se quiere: una negativa distinta confirmaría que la hay.
        "FlightImportJob": "la importación",
        "FlightOperator": "el operador",
        "FlightPhoto": "la foto del vuelo",
        "FlightMedia": "la foto o el vídeo asociado al vuelo",
        "FlightPilotSeries": "la traza del piloto",
        # Issue **#248**. `FlightShare` is the noun of the FOUR ways a shared link
        # does not resolve — invented, expired, revoked, or a black box deleted
        # after the link was made — and it is deliberately one noun for all four:
        # a sentence that told them apart would confirm that the link once worked,
        # which is exactly what a share link protects. It is also why there is no
        # keyed refusal on that path.
        "FlightShare": "ese enlace",
        "LightwakeHandoff": "ese enlace",
        "LightwakeConnection": "esa conexión",
        "HistoryExport": "esa exportación",
        "FlightTelemetry": "la telemetría del vuelo",
        "Foto": "la foto",
        "Invitación": "la invitación",
        "Location": "la localización",
        "MaintenanceLog": "el apunte de mantenimiento",
        "Notification": "el aviso",
        "Occurrence": "el parte de suceso",
        "PermitRequest": "la solicitud de permiso",
        "PermitDraft": "el texto de ese trámite",
        # The tenant's OWN rule row, the one the plan calls
        # `custom_permit_rules` — a thing this studio created and can delete, so
        # its label is interface. What the frontier keeps out of every catalogue
        # is the rule's TEXT, its article and its lead time, none of which is
        # here: this is the word a «that row is gone» sentence needs.
        "PermitRule": "la regla de permisos",
        "PortfolioPiece": "la pieza de portfolio",
        # Two keys, one thing, and that is the copy bug in the flesh: the
        # storyboard raises the Spanish literal and every other route hands over
        # the model's name. Both are answered with the same word rather than one
        # of them being «fixed» at its raise site, because the key is what has
        # already travelled through the logs.
        "Project": "el proyecto",
        "Proyecto": "el proyecto",
        "PublicPortfolio": "el portfolio público",
        "Repair": "la reparación",
        "RepairPart": "la pieza de la reparación",
        "Respuesta": "la respuesta",
        "Shoot": "el rodaje",
        "ShootSession": "la sesión de rodaje",
        "PreflightVideo": "el vídeo antes de despegar",
        "PreflightVideoFrame": "el fotograma del vídeo",
        "SessionMessage": "el mensaje de la torre",
        "ShootCrew": "la asignación de equipo",
        "Spot": "el spot",
        "Tenant": "el estudio",
        "Track": "la traza",
        "Viñeta": "la viñeta",
    },
)

#: Por qué un NOTAM sigue en la lista, o por qué se aparta. Issue **#226**.
#:
#: **Ni una de estas frases es nueva.** Las siete se sacaron carácter a carácter
#: de `aerset_domain/notam.py`, que las componía él mismo, y
#: `test_notam_notes.py` las sostiene contra una baseline transcrita del estado
#: anterior — comparar el catálogo consigo mismo habría pasado dijera lo que
#: dijera.
#:
#: Lo que se interpola es DATO: `{schedule}` es el ítem D de ENAIRE tal cual y
#: `{floor}` el ítem F tal cual, la misma frontera que los correos trazan
#: alrededor del título de un documento.
NOTAM = NotamMessages(
    period_incomplete="Periodo de validez incompleto: se mantiene.",
    period_before="El rodaje termina antes de que el NOTAM entre en vigor.",
    period_after="El NOTAM deja de estar en vigor antes del rodaje.",
    schedule_unreadable=("Horario diario «{schedule}»: no se pudo acotar el horario, se mantiene."),
    schedule_outside="Activo solo {schedule} UTC; las horas del rodaje quedan fuera.",
    floor_unreferenced=(
        "Suelo del NOTAM {floor}: no está referido al terreno, depende de la elevación "
        "del punto. Se mantiene."
    ),
    floor_above_flight=(
        "Su suelo está en {floor_m} m AGL, por encima de los {flight_m} m del rodaje."
    ),
    floor_quoted="«{floor}»",
    floor_absent="sin dato",
)


#: La proyección de la bolsa: qué se imprime al lado de un papel archivado.
#: Issue **#231** (la frase) y **#226** (que exista en dos idiomas).
#:
#: **Castellano BYTE A BYTE lo que componía `job_board.credential_sentence`**
#: antes de que este bloque existiera, y hay una BASELINE transcrita a mano en
#: `test_job_board_messages.py` que lo dice: comparar el catálogo consigo mismo
#: habría pasado dijera lo que dijera.
#:
#: Los nombres de ranura son los del DOSSIER —los largos y formales— y no los de
#: `forms.ts::documentKinds`, que son los cortos que imprime la pantalla del
#: estudio. La divergencia es más vieja que este bloque y se conserva: lo que
#: viaja dentro de una frase compuesta por el SERVIDOR es el vocabulario del
#: cable, y lo que pinta la pantalla es el suyo (#231, F2).
JOB_BOARD = JobBoardMessages(
    slots={
        "PILOT:PILOT_TRAINING_A1_A3": "Formación A1/A3",
        "PILOT:PILOT_COMPETENCE_A2": "Competencia A2",
        "PILOT:RADIO_OPERATOR": "Certificado de radiofonista",
        "PILOT:QUALIFICATION": "Titulación de piloto (sin especificar)",
        "PILOT:INSURANCE": "Seguro de responsabilidad civil",
        "PILOT:OPERATOR_REGISTRATION": "Registro de operador",
        "FLIGHT_PERMIT:STS_DECLARATION": "Declaración operacional (escenario sin especificar)",
        "FLIGHT_PERMIT:STS_ES_01": "Declaración operacional STS-ES-01",
        "FLIGHT_PERMIT:STS_ES_02": "Declaración operacional STS-ES-02",
        "FLIGHT_PERMIT:STS_EU_01": "Declaración operacional STS-EU-01",
        "FLIGHT_PERMIT:STS_EU_02": "Declaración operacional STS-EU-02",
    },
    credential_absent="No aporta ningún documento archivado en la ranura {slot}",
    credential_no_expiry=(
        "Tiene archivado un documento en la ranura {slot}, sin fecha de "
        "caducidad anotada ({provenance})"
    ),
    credential_with_expiry=(
        "Tiene archivado un documento en la ranura {slot} que declara caducar "
        "el {date}, {provenance}"
    ),
    provenance_confirmed="fecha confirmada por su titular",
    provenance_read="fecha leída automáticamente del documento",
    provenance_typed="fecha tecleada, sin confirmar",
)


#: El aviso de campana que deja una importación de DJI terminada (#242, #243).
#:
#: **Se escribe en el idioma de QUIEN SUBIÓ el registro**, y eso rompe a propósito
#: con las dos campanas anteriores: `document_expiry` y `job_alert_sweep` guardan
#: la fila en el idioma por omisión porque lo que guardan lo pinta el panel del
#: estudio, y el panel es castellano. Aquí hay una COLUMNA que dice quién —
#: `flight_import_jobs.user_id`—, así que hay una persona a la que escribir y no
#: un estudio. Ver `shapes.FlightImportMessages`.
#:
#: El cuerpo de un fallo NO está aquí: es la propia frase de la negativa
#: (`refusal(error_code, locale)`), que ya dice cuál de los cuatro problemas fue y
#: si merece la pena reintentar. Una segunda redacción sería una paráfrasis que se
#: separa.
OCCURRENCE = OccurrenceMessages(
    notice_title="Se ha escrito un parte de suceso",
    notice_body=(
        "Alguien de tu estudio ha registrado un parte de suceso y te toca a ti gestionarlo. Ábrelo para verlo entero: aquí no ponemos ni quién lo escribió ni qué dice."
    ),
    closed_title="Tu parte de suceso se ha cerrado",
    closed_body=(
        "Quien lo gestiona ha dado el parte por cerrado y ha dejado escrita la conclusión. Ábrelo para leerla."
    ),
)


#: El aviso de campana de una exportación del histórico (#248). Gemelo del de
#: la importación en el otro extremo de la caja negra, y en el idioma de la
#: PERSONA por la misma razón: `history_export_jobs.user_id` dice quién la
#: pidió. Ver `shapes.FlightExportMessages`.
FLIGHT_EXPORT = FlightExportMessages(
    ready_title="Tu exportación está lista",
    ready_body=(
        "Hemos empaquetado tus {flights} vuelos. {tracks} llevan traza: los demás "
        "se apuntaron a mano o vinieron de un CSV, que no traen telemetría. "
        "Descárgala desde aquí; el fichero se guarda unos días y luego se borra."
    ),
    failed_title="No hemos podido preparar tu exportación",
)


FLIGHT_IMPORT = FlightImportMessages(
    read_title="Registro de vuelo leído",
    read_body=(
        "Hemos leído «{filename}» y ya tienes la propuesta lista. Falta que elijas "
        "la aeronave y confirmes: el vuelo lo creas tú, no la importación."
    ),
    failed_title="No hemos podido leer el registro de vuelo",
    duplicate_title="Ese registro de vuelo ya estaba leído",
    duplicate_body_flight=(
        "«{filename}» es el mismo registro que ya importaste, y su vuelo está en el "
        "libro. No hemos vuelto a pedirle nada a DJI."
    ),
    duplicate_body_proposal=(
        "«{filename}» es el mismo registro que ya subiste, y su propuesta sigue "
        "esperando a que confirmes el vuelo. No hemos vuelto a pedirle nada a DJI."
    ),
)


#: Lo que los papeles de UN vuelo dicen de sí mismos (#244, fase 3). Lo lee la
#: ruta `GET /v1/flights/{id}/papers` en el idioma de quien mira y la hoja de
#: vuelo en el suyo, que es castellano — una sola redacción para las dos, porque
#: dos redacciones de la misma frase son una que deja de actualizarse.
#:
#: Todas las frases hablan de lo que CONSTA y de lo que el papel dice de sí
#: mismo, valorado a la fecha del vuelo. Ninguna dice que un vuelo fuera legal ni
#: que nadie estuviera habilitado: eso no lo sabemos y no es nuestro (#223).
#: Qué NO cuenta cada sección del contexto de un vuelo. Issue **#244**.
#:
#: Las claves son los valores de `flight_context.ContextReason` tal cual, que es lo
#: que va guardado en `flight_context.payload`: así la búsqueda no necesita una
#: tabla de traducción por medio, y una clave leída de una fila dentro de un año
#: nombra la superficie de la que habla.
#:
#: **Tres de estas frases acompañan a una sección que SÍ está disponible**
#: (`zones.published_today`, `height.aircraft_limit_not_recorded`,
#: `window.hours_not_recorded`): la consulta se hizo, contestó, y esto es la parte
#: de la pregunta que no contestó. `flight_context.CAVEATS` es lo que impide
#: confundir los dos papeles.
#:
#: Ni una afirma nada sobre el vuelo de nadie: todas hablan de NUESTRAS FUENTES y
#: de sus fechas — qué publica un servicio, qué conserva nuestro lector, a dónde no
#: llegó una consulta. Sin números dentro, a propósito: los números de este panel
#: los pinta el navegador con `@numbers`, y una cifra formateada en el servidor se
#: salta el único sitio que sabe que un decimal castellano lleva coma (#178).
FLIGHT_CONTEXT = FlightContextMessages(
    reasons={
        "flight_context.no_track": (
            "Este vuelo no trae ninguna posición utilizable, así que no hay recorrido "
            "que cruzar con nuestras fuentes."
        ),
        "flight_context.zones.unreachable": (
            "No hemos podido consultar las zonas UAS de ENAIRE. Eso no dice nada sobre "
            "lo que hubiera sobre el recorrido: dice que la consulta no llegó."
        ),
        "flight_context.zones.published_today": (
            "Estas son las zonas que ENAIRE publica HOY, no las que hubiera a la hora "
            "del vuelo: su servicio no publica vigencia temporal por zona, solo la "
            "fecha en que actualizó cada una."
        ),
        "flight_context.notam.not_retrievable_for_past_flights": (
            "El servicio de ENAIRE solo publica los NOTAM que siguen en vigor, así que "
            "de un vuelo que ya terminó únicamente se recupera lo que aún no ha "
            "caducado. Lo que hay aquí estaba en vigor a esa hora; lo que caducó entre "
            "medias no está en ninguna fuente que tengamos, y no sabemos cuánto es."
        ),
        "flight_context.notam.unreachable": (
            "No hemos podido consultar el servicio de NOTAM de ENAIRE."
        ),
        "flight_context.protected_areas.unreachable": (
            "La consulta a los espacios protegidos de MITECO falló, así que esta "
            "sección no dice nada en ningún sentido."
        ),
        "flight_context.height.not_recorded": (
            "El registro de este vuelo no trae columna de altura, así que no hay altura "
            "volada que poner al lado del límite del punto."
        ),
        "flight_context.height.aircraft_limit_not_recorded": (
            "El techo y la altura de regreso que la aeronave tenía configurados vienen "
            "en el registro y nuestro lector no los conserva, así que esa mitad falta. "
            "El número que ves es el de nuestro catálogo, no el que llevaba el mando."
        ),
        "flight_context.terrain.unreachable": (
            "No hemos podido obtener la elevación del terreno bajo el recorrido, así "
            "que los suelos referidos al nivel del mar se quedan sin decidir."
        ),
        "flight_context.terrain.rate_limited": (
            "Se han pedido demasiadas elevaciones seguidas y el terreno se queda sin "
            "consultar. El resto del contexto no depende de ese dato."
        ),
        "flight_context.terrain.obstacles_unreachable": (
            "No hemos podido consultar los obstáculos publicados junto al recorrido. "
            "Una lista vacía tampoco significaría que no hubiera nada: ENAIRE solo "
            "levanta los del entorno de los aeródromos."
        ),
        "flight_context.weather.not_contracted": (
            "El tiempo de aquel día no lo tenemos, y no es una avería: este "
            "entorno no tiene clave comercial de Open-Meteo, y el servicio gratuito "
            "no permite el uso comercial de lo que devuelve. Con la clave puesta, "
            "esta sección se rellena al recalcular el contexto."
        ),
        "flight_context.weather.unreachable": (
            "No hemos podido consultar el servicio meteorológico de Open-Meteo."
        ),
        "flight_context.weather.day_not_published": (
            "El servicio meteorológico todavía no publica nada para las horas de "
            "este vuelo. Un vuelo muy reciente puede rellenarse al recalcular el "
            "contexto más adelante."
        ),
        "flight_context.weather.beyond_the_window": (
            "El tiempo de aquel día ya no está: el servicio meteorológico guarda "
            "unos dos meses hacia atrás y este vuelo es anterior. Recalcular el "
            "contexto no lo cambia; el resto de la hoja de vuelo sigue completo."
        ),
        "flight_context.weather.rate_limited": (
            "Nuestro propio tope de consultas al servicio meteorológico ha saltado, "
            "así que esta vez no hemos preguntado. No es una avería de Open-Meteo: "
            "espera un momento y vuelve a calcular el contexto."
        ),
        "flight_context.kp.unreachable": ("No hemos podido consultar el archivo del índice Kp."),
        "flight_context.kp.day_not_published": (
            "El archivo del índice Kp no publica ningún intervalo de tres horas que "
            "cubra este vuelo."
        ),
        "flight_context.window.hours_not_recorded": (
            "Este vuelo no tiene horas anotadas, así que la ventana evaluada es el día "
            "local completo. Anotarlas es lo que estrecha la lista de NOTAM."
        ),
    },
)


FLIGHT_PAPERS = FlightPapersMessages(
    papers={
        "flight_papers.as_of": (
            "Todo lo de abajo se valora a la fecha del vuelo, {date}, y no a la de hoy: un "
            "seguro que vale hoy no cubría un vuelo del año pasado."
        ),
        "flight_papers.pilot.not_named": (
            "El vuelo no anotó piloto, así que no hay ficha de tripulación con la que cruzar "
            "los documentos."
        ),
        "flight_papers.pilot.no_match": (
            "El nombre anotado en el vuelo, «{name}», no coincide con ninguna ficha de "
            "tripulación de este estudio: los documentos de esa persona, si los hay, no "
            "constan aquí."
        ),
        "flight_papers.pilot.ambiguous": (
            "El nombre anotado en el vuelo, «{name}», coincide con {count} fichas de "
            "tripulación. No elegimos una: hasta que alguien diga cuál era, no atribuimos "
            "documentos a ninguna."
        ),
        "flight_papers.pilot.matched": (
            "Documentos que constan a nombre de {name}, la ficha que coincide con el nombre "
            "anotado en el vuelo, valorados a la fecha del vuelo."
        ),
        "flight_papers.pilot.matched_without_papers": (
            "No consta en Aerset ningún documento a nombre de {name} para la fecha de este "
            "vuelo. Puede tenerlos y no haberlos subido."
        ),
        "flight_papers.operator.account_holder": (
            "El vuelo va bajo el titular de la cuenta, {name}, que es lo que consta en los "
            "ajustes del estudio."
        ),
        "flight_papers.operator.foreign": (
            "El rodaje de este vuelo consta bajo el operador {name}, y su documentación no "
            "está en Aerset: lo que consta aquí es del titular de la cuenta y no ampara "
            "este vuelo."
        ),
        "flight_papers.operator.unknown": (
            "No consta el nombre del operador en los ajustes del estudio, así que esta hoja "
            "no lo dice."
        ),
        "flight_papers.aircraft.matched": (
            "La aeronave del vuelo es {name}, tal y como consta en el inventario del estudio."
        ),
        "flight_papers.aircraft.serial_differs": (
            "El número de serie que trae el registro del vuelo, {log}, no es el que consta en "
            "el inventario, {inventory}. Puede ser otra aeronave o un dato del inventario sin "
            "actualizar: compruébalo tú, nosotros solo lo enseñamos."
        ),
        "flight_papers.aircraft.missing": (
            "La aeronave de este vuelo ya no consta en el inventario del estudio."
        ),
        "flight_papers.shoot.none": (
            "Este vuelo no cuelga de ningún rodaje. Un vuelo de prueba o de práctica es un "
            "vuelo real, y no tiene por qué tener rodaje detrás."
        ),
        "flight_papers.shoot.linked": (
            "El vuelo cuelga del rodaje de «{project}» del {date}, y de ahí salen el cliente y "
            "los trámites que constan más abajo."
        ),
        "flight_papers.shoot.gone": (
            "El vuelo apuntaba a un rodaje que ya no consta, así que no hay cliente ni "
            "trámites que enlazar."
        ),
        "flight_papers.permits.no_shoot": (
            "Sin rodaje no hay trámites que calcular: el motor evalúa un rodaje con su punto, "
            "su hora y su aeronave, y un vuelo suelto no tiene nada de eso escrito."
        ),
        "flight_papers.permits.computed": (
            "Requisitos que el motor calcula hoy para ese rodaje ({count}), con los documentos "
            "que constan valorados a la fecha del vuelo. Es lo que el catálogo dice que se "
            "pide, no un dictamen sobre este vuelo."
        ),
        "flight_papers.storyboard.none": "No consta storyboard en el proyecto de este rodaje.",
        "flight_papers.storyboard.present": (
            "El proyecto de este rodaje tiene storyboard: {frames} viñetas, {here} de ellas "
            "anotadas para este rodaje."
        ),
        "flight_papers.document.valid": "consta vigente hasta el {date}",
        "flight_papers.document.expired": "según lo que consta, caducó el {date}",
        "flight_papers.document.unverified": (
            "no consta su fecha de caducidad: no podemos decir qué vigencia tenía ese día"
        ),
        "flight_papers.document.unconfirmed": " (fecha leída por OCR, sin confirmar)",
        "flight_papers.insurance.valid": "consta con vigencia hasta el {date}",
        "flight_papers.insurance.expired": (
            "según lo que consta, su vigencia terminó el {date}, antes de este vuelo"
        ),
        "flight_papers.insurance.unknown": (
            "no consta fecha de vigencia, así que no decimos nada de ella"
        ),
    },
    sheet={
        "flight_sheet.profile.caption": (
            "Máximo dibujado {top} m sobre el punto de despegue, a lo largo de {minutes} min "
            "de vuelo."
        ),
        "flight_sheet.profile.footnote": (
            "El perfil se dibuja de la telemetría del propio registro, decimada para poder "
            "dibujarla. La altura es sobre el punto de despegue y no sobre el nivel del mar."
        ),
        "flight_sheet.events.none": ("El registro de este vuelo no dejó sucesos anotados."),
        "flight_sheet.events.more": (
            "Y {count} sucesos más que no caben en esta hoja. La lista completa está en la "
            "reproducción del vuelo."
        ),
        "flight_sheet.severity.info": "Dato",
        "flight_sheet.severity.warning": "Aviso",
        "flight_sheet.severity.serious": "Grave",
        "flight_sheet.papers.footnote": (
            "Es lo que consta subido a Aerset y lo que esos papeles dicen de sí mismos, "
            "valorado a la fecha del vuelo. Nadie lo ha verificado y no acredita nada sobre "
            "este vuelo."
        ),
        "flight_sheet.context.missing": (
            "El contexto de este vuelo no está calculado, así que esta hoja no lo dice."
        ),
    },
)


#: De dónde sale cada cifra del panel de flota (#245, fase 4). Lo compone
#: `GET /v1/flights/stats` en el idioma de quien pregunta, y la clave viaja al
#: lado de la frase para que una pantalla sepa dónde poner cada nota sin leerla.
#:
#: Todas hablan de NUESTRO ALMACENAMIENTO y de NUESTRAS FUENTES: qué guarda una
#: migración, qué trae solo una importación, qué se agrupa por un número de serie
#: porque no hay ficha a la que apuntar. Ninguna afirma nada sobre el vuelo de
#: nadie (#223). Sin números dentro, a propósito: los pinta el navegador con
#: `@numbers`, y una cifra formateada en el servidor se salta el único sitio que
#: sabe que un decimal castellano lleva coma (#178).
FLIGHT_STATS = FlightStatsMessages(
    notes={
        "flight_stats.travelled.only_where_context_is_computed": (
            "El recorrido de un vuelo no lo guarda ninguna columna: se calcula al cruzar el "
            "vuelo con nuestras fuentes, y ese cruce se pide vuelo a vuelo. Así que esta suma "
            "es solo la de los vuelos cuyo contexto ya está calculado, y el bloque de "
            "cobertura dice cuántos son de cuántos."
        ),
        "flight_stats.speed.not_stored": (
            "La velocidad no la guarda ninguna columna: vive dentro de la telemetría "
            "comprimida de cada vuelo, que se abre de uno en uno. Por eso este panel la deja "
            "en hueco en vez de poner un número que no ha medido nadie; vuelo a vuelo se ve "
            "en la reproducción."
        ),
        "flight_stats.maxima.imported_only": (
            "La altura sobre el punto de despegue y la distancia desde ese punto solo las "
            "trae un vuelo importado de un registro. Un vuelo tecleado a mano no las tiene, y "
            "aquí no se rellenan con nada."
        ),
        "flight_stats.duration.zero_is_not_a_short_flight": (
            "Un vuelo con la duración a cero no es un vuelo corto: es un vuelo al que nadie "
            "le anotó la duración, que es como empieza la fila. Por eso no entra ni en el "
            "reparto por tramos ni en la media."
        ),
        "flight_stats.hour.only_with_a_start_time": (
            "El reparto por hora del día cuenta solo los vuelos con hora de inicio anotada, y "
            "la hora es la local del vuelo tal cual se anotó."
        ),
        "flight_stats.battery.by_serial": (
            "Las baterías se agrupan por el número de serie que dejó el registro del vuelo, "
            "que no es lo mismo que una ficha del inventario. Cuando ese número coincide con "
            "el de una batería registrada se dice cuál es; cuando no coincide, el grupo "
            "existe igual y se queda sin ficha."
        ),
        "flight_stats.home.from_the_track_or_the_place": (
            "Los puntos de despegue salen del primer punto del recorrido cuando el contexto "
            "del vuelo está calculado, y del lugar anotado en el vuelo cuando no. La traza no "
            "sale de aquí: solo la celda de un kilómetro donde empezó cada vuelo."
        ),
        "flight_stats.pilot.by_folded_name": (
            "Los minutos por piloto se agrupan por el nombre anotado en cada vuelo, plegado "
            "igual que en los papeles de un vuelo: da igual la tilde y la mayúscula, no el "
            "orden de los apellidos. Cuando ese nombre coincide con dos fichas de "
            "tripulación no se elige ninguna."
        ),
        "flight_stats.range.clamped": (
            "La ventana pedida es más ancha que la que este panel suma, así que lo que viene "
            "es la ventana recortada. Las fechas que trae son las que se han sumado."
        ),
        "flight_stats.range.empty": (
            "Las dos fechas pedidas dejan la ventana del revés, así que no contiene ningún "
            "día y todas las cifras salen vacías."
        ),
    },
)


# ---------------------------------------------------------------------------
# La salud de una batería, y lo que se le dice a su dueño (#245, migración 0108)
# ---------------------------------------------------------------------------
#
# Las claves de las ETIQUETAS son identificadores ingleses; estas frases son las
# de un AVISO, que se escribe en `notifications` y se lee en el panel. Los dos
# umbrales que interpolan son los medidos sobre los treinta y cinco registros
# reales del dueño — ver `djilog.CELL_DEVIATION_ALERT_V` y `HEALTH_ALERT_PCT`.
BATTERY_HEALTH = BatteryHealthMessages(
    notices={
        "battery.cell_deviation_title": "Desequilibrio entre celdas: {name}",
        "battery.cell_deviation_body": (
            "En el último vuelo ({date}) las celdas de esta batería llegaron a "
            "diferenciarse {deviation} V, por encima de los {threshold} V a partir de los "
            "cuales avisamos. El umbral no es de catálogo: sale de medir 35 vuelos reales, "
            "en los que la peor diferencia fue de 0,070 V. Revísala antes del próximo "
            "rodaje y, si vuelve a subir, retírala."
        ),
        "battery.health_title": "Capacidad a la baja: {name}",
        # «Ciclos contados: {cycles}» como frase aparte y no «con {cycles} ciclos»,
        # porque cuando el registro no los trae ahí va una palabra y no un número
        # («desconocidos»), y «con desconocidos ciclos» no es castellano. Una
        # plantilla que solo lee bien con el dato presente es una plantilla que se
        # rompe justo en el caso que la hace falta.
        "battery.health_body": (
            "Esta batería da {health} % de su capacidad de diseño ({full} de {designed} mAh) "
            "y avisamos por debajo del {threshold} %. Ciclos contados: {cycles}. La autonomía "
            "con la que planificas los vuelos de esta aeronave es la que ya no cuadra: cuenta "
            "con menos tiempo de vuelo, o cámbiala."
        ),
        # El nombre con el que se la llama en el aviso, cuando en el inventario no
        # tiene ni marca ni modelo escritos. **No se inventa un modelo**: se dice
        # el número de serie, que es lo que lleva pegado encima.
        "battery.cycles_unknown": "desconocidos",
        "battery.unnamed": "Batería {serial}",
    },
)


# ---------------------------------------------------------------------------
# Los avisos de FLOTA, y de dónde sale cada umbral (#249, fase 7)
# ---------------------------------------------------------------------------
#
# Las claves son identificadores ingleses; estas frases son las de un AVISO que
# `fleet_alerts.py` escribe en `notifications` y que se lee en el panel. Las tres
# condiciones hablan de NUESTROS REGISTROS y nunca del vuelo de nadie (#223): dos
# aeronaves iguales traen versiones distintas, un pack cuenta muchos ciclos, un
# libro dejó de alimentarse de sus propios registros. Ninguna dice qué significa
# eso legalmente, porque no lo sabemos.
#
# El umbral de ciclos es el único de este producto que NO sale de la flota medida
# — ver `aerset_worker.jobs.fleet_alerts.BATTERY_CYCLES_ALERT` — así que la
# frase lo dice en voz alta en vez de presentarlo como nuestro.
FLEET_ALERTS = FleetAlertMessages(
    notices={
        "fleet_alert.firmware_title": "Firmware distinto entre dos {model}",
        # «figuran con» y no «llevan»: lo que consta es lo que el controlador de
        # vuelo dijo de sí mismo en un registro, no una inspección nuestra.
        "fleet_alert.firmware_body": (
            "En el último registro importado de cada una, estas aeronaves del mismo modelo "
            "figuran con versiones de firmware distintas: {units}. Es lo que declaró el "
            "controlador de vuelo de cada aparato, no una comprobación nuestra, y no "
            "sabemos qué versión pide el fabricante para este modelo. Lo que consta es que "
            "no coinciden."
        ),
        "fleet_alert.cycles_title": "Ciclos contados: {name}",
        # El umbral se explica DENTRO de la frase, y no en una nota al pie: es el
        # único de esta familia que no sale de lo que hemos medido, y un aviso que
        # no dice de dónde sale su número es un aviso que nadie puede discutir.
        "fleet_alert.cycles_body": (
            "El último registro de esta batería ({date}) cuenta {cycles} ciclos de carga, "
            "por encima de los {threshold} a partir de los cuales avisamos. Ese umbral no "
            "sale de nuestras mediciones: los packs que hemos leído no pasan de "
            "{measured_max} ciclos y el catálogo no guarda la vida útil que publique cada "
            "fabricante, así que es una cota conservadora escrita a mano. La cifra que sí "
            "hemos medido es la capacidad: {health}."
        ),
        "fleet_alert.cycles_health_known": "el pack da {health} % de su capacidad de diseño",
        "fleet_alert.cycles_health_unknown": (
            "el registro no trae las dos capacidades, así que no se puede calcular"
        ),
        "fleet_alert.import_gap_title": "Horas anotadas a mano: {name}",
        # Nunca «las horas no valen». Lo que se dice es de DÓNDE salen, y qué
        # cuelga de ellas — que es lo que convierte el dato en una decisión.
        "fleet_alert.import_gap_body": (
            "De esta aeronave constan {typed} vuelos anotados a mano desde el último "
            "registro importado, que es del {last} ({days} días). Las horas que suma su "
            "libro salen de lo que tecleó una persona y no de lo que midió la aeronave, y "
            "de esas horas sale la fecha de su próxima revisión. Si guardas los registros "
            "de esos vuelos, impórtalos."
        ),
        "fleet_alert.import_gap_never": (
            "De esta aeronave constan {typed} vuelos anotados a mano y ningún registro "
            "importado. Las horas que suma su libro salen de lo que tecleó una persona y no "
            "de lo que midió la aeronave, y de esas horas sale la fecha de su próxima "
            "revisión. Si guardas los registros de esos vuelos, impórtalos."
        ),
        # El nombre con el que se llama a un aparato al que en el inventario no le
        # escribieron ni marca ni modelo. No se inventa un modelo: se dice el
        # número de serie, que es lo que lleva pegado encima.
        "fleet_alert.unnamed": "Aeronave {serial}",
    },
)


# ---------------------------------------------------------------------------
# Lo que se dice de los vuelos anotados de un piloto (#249, fase 7)
# ---------------------------------------------------------------------------
#
# **La frase de destino está en las cuatro: «según los vuelos anotados».** Lo que
# se cuenta son minutos de NUESTRO libro, que no es un registro de licencias ni el
# libro de formación del operador ni los vuelos que esa persona haya hecho en otro
# sitio. Ninguna frase dice si alguien puede volar: eso lo decide el operador.
TRAINING = TrainingMessages(
    notices={
        "training.currency_title": "Vuelos anotados de {pilot} en {window} días",
        "training.currency_body": (
            "Según los vuelos anotados en este estudio, a {pilot} le constan {minutes} "
            "minutos en {flights} en los últimos {window} días, por debajo de los "
            "{threshold} minutos que este producto toma como referencia mientras el estudio no fije los suyos. Es lo que dice "
            "nuestro libro de vuelo y nada más: los vuelos que esa persona haya hecho fuera "
            "de aquí no constan, y lo que pida vuestro manual de operaciones no lo sabemos. "
            "La decisión es del operador."
        ),
        "training.currency_pilot_title": "Tus vuelos anotados en {window} días",
        "training.currency_pilot_body": (
            "Según los vuelos anotados a tu nombre en {studio}, te constan {minutes} "
            "minutos en {flights} en los últimos {window} días, por debajo de los "
            "{threshold} minutos de referencia. Es lo que dice ese "
            "libro de vuelo: lo que hayas volado fuera de él no consta aquí. Si la cifra no "
            "cuadra, díselo al operador."
        ),
        # «ningún vuelo» y NO «0 vuelos»: el cero es la cifra que más se lee como
        # un contador roto, y aquí es un hecho sobre la ventana.
        "training.no_flights": "ningún vuelo",
        "training.one_flight": "1 vuelo",
        "training.many_flights": "{count} vuelos",
        "training.unnamed_pilot": "un piloto sin nombre anotado",
    },
)


# ---------------------------------------------------------------------------
# Un sitio donde ya vuelas (#249, fase 7, la casilla de comunidad)
# ---------------------------------------------------------------------------
# Por qué un anuncio de la bolsa llegó a alguien (#231, F3)
# ---------------------------------------------------------------------------
#
# Cada frase repite un CRITERIO que esa persona escribió y un HECHO que el
# anuncio publicó, y nada más. Ni una palabra sobre si ese vuelo es legal, si
# puede volarlo o qué le pide la norma: la campana es la superficie donde un
# veredicto sobre el vuelo de un tercero se creería más fácil (#223).

JOB_MATCH = JobMatchMessages(
    notices={
        "job_match.region": "Es en {region}, una de las zonas que pediste.",
        "job_match.operation_type": (
            "Es una operación {operation_type}, uno de los tipos que pediste."
        ),
        "job_match.night": "Es un rodaje nocturno y no has excluido los nocturnos.",
        "job_match.notice": ("El rodaje es el {date} y pediste al menos {days} días de margen."),
        "job_match.any": "No has acotado los criterios: te llega todo lo que se publica.",
        "job_match.blocked_region": ("Es en {region} y no está entre las zonas que pediste."),
        "job_match.blocked_operation_type": (
            "Pediste tipos de operación concretos y este anuncio no es de ninguno."
        ),
        "job_match.blocked_night": ("Es un rodaje nocturno y pediste no recibir nocturnos."),
        "job_match.blocked_notice": (
            "El rodaje es el {date} y pediste al menos {days} días de margen."
        ),
        "job_match.blocked_off": "Tus avisos de la bolsa están apagados.",
        "job_match.blocked_not_published": ("El anuncio no está admitiendo postulaciones."),
        "job_match.blocked_own": "El anuncio es de tu propio estudio.",
    },
)


# ---------------------------------------------------------------------------
#
# **Ni una palabra sobre el sitio, solo el recuento de nuestras propias filas.**
# Lo que ha producido este aviso son los puntos de despegue del propio libro de
# vuelo agrupados por distancia: aquí no se le ha preguntado a ENAIRE, ni a
# MITECO, ni al terreno. La clasificación del espacio aéreo ocurre al GUARDAR el
# spot, y las frases lo dicen.

# ---------------------------------------------------------------------------
# Cómo se llama una ruta que se grabó con el teléfono (oleada 69)
# ---------------------------------------------------------------------------
#
# Se GUARDA en `spot_tracks.name` y se lee en la ficha del spot, que se sirve en
# inglés desde la fase 3 del estudio. La fecha va en ISO en los dos idiomas: es un
# nombre que se ordena en una lista, no una fecha en pantalla. Ver
# `shapes.RecordedTrackMessages`.
RECORDED_TRACK = RecordedTrackMessages(
    labels={
        "recorded_track.default_name": "Ruta grabada {date}",
    },
)


SPOT_SUGGESTIONS = SpotSuggestionMessages(
    notices={
        "spot_suggestion.title": "Un sitio donde ya vuelas: {flights} despegues en {days} días",
        "spot_suggestion.body": (
            "Entre el {first} y el {last} constan {flights} despegues tuyos alrededor de "
            "{point}, en {days} días distintos. {height} No consta ningún spot de la comunidad "
            "a menos de {spot_radius} m ni ninguna localización tuya a menos de "
            "{location_radius} m. Es un recuento de tu libro de vuelo y no dice nada del "
            "sitio: si lo subes como spot, el espacio aéreo del punto se clasifica al "
            "guardarlo y el spot lo firmas tú."
        ),
        "spot_suggestion.height_known": (
            "La altura máxima anotada allí es de {height} m sobre el punto de despegue."
        ),
        "spot_suggestion.height_unknown": "Ninguno de esos vuelos trae altura anotada.",
    },
)


# ---------------------------------------------------------------------------
# Lo que el asistente lee sobre el vuelo que tiene delante (#249, fase 7)
# ---------------------------------------------------------------------------
#
# Estas notas viajan DENTRO del resultado de `flight_lookup`, así que el modelo las
# lee como DATOS — el mismo estatus que `corpus_status` en `search_regulation`, y
# por el mismo motivo: un hueco sin explicación se rellena de memoria. Cada una
# dice qué consta y qué no, en la forma en que se espera que el asistente lo
# repita.
AGENT_FLIGHT = AgentFlightMessages(
    notes={
        "agent.flight.voice": (
            "Describe lo que midió el registro y lo que consta en nuestras fuentes. No "
            "juzgues el vuelo ni a quien lo voló, y no dictamines sobre su legalidad: eso lo "
            "decide la autoridad competente con el expediente delante, no este registro."
        ),
        "agent.flight.several_matches": (
            "Varios vuelos de este estudio encajan con esa descripción. Pregunta cuál de "
            "los de `matches` antes de responder; no elijas tú."
        ),
        "agent.flight.no_match": (
            "Ningún vuelo de este estudio encaja con esa descripción. Dilo y ofrece los "
            "vuelos recientes que sí constan."
        ),
        "agent.flight.times_are_as_annotated": (
            "La hora de cada suceso se calcula sumando su instante a la hora de inicio "
            "anotada en el vuelo, que es la hora local tal y como la anotó quien lo "
            "registró."
        ),
        "agent.flight.no_start_time": (
            "Este vuelo no tiene hora de inicio anotada, así que los sucesos van en minutos "
            "y segundos desde el despegue y no en hora de reloj. Dilo si te preguntan por "
            "una hora concreta."
        ),
        "agent.flight.typed_flight": (
            "Este vuelo se anotó a mano: detrás no hay ningún registro de la aeronave, así "
            "que no constan ni telemetría, ni sucesos, ni los máximos que mide un registro."
        ),
        "agent.flight.no_telemetry": (
            "De este vuelo constan los sucesos pero no la telemetría, así que no hay "
            "porcentaje de batería ni velocidad que citar en cada instante."
        ),
        "agent.flight.events_truncated": (
            "Este vuelo tiene {total} sucesos anotados y aquí van {shown}. Se han conservado "
            "los avisos y los cambios de modo y se han recortado los de menor gravedad, así "
            "que no hagas recuentos con esta lista."
        ),
        "agent.flight.context_not_computed": (
            "El contexto de este vuelo —zonas, NOTAM, espacios protegidos, altura, terreno, "
            "meteorología y Kp— no está calculado, así que esta ficha no dice nada sobre "
            "ellos. No lo rellenes con conocimiento propio: di que está sin calcular y que "
            "se pide desde la hoja del vuelo."
        ),
        "agent.flight.context_sections": (
            "Cada sección del contexto trae `available` y, cuando vale false, la razón por "
            "la que no se pudo consultar. Repite esa razón tal cual: una sección que no se "
            "pudo consultar no es una sección vacía, y no consta lo mismo que no hay."
        ),
    },
)


# ---------------------------------------------------------------------------
# Por qué estas condiciones merecen una segunda mirada (#236, el último bocado)
# ---------------------------------------------------------------------------
#
# NI UNA de estas frases es nueva. Todas estaban dentro de `assess()` en
# `flight_conditions.py`, y se han transcrito carácter a carácter: esto es una
# mudanza y jamás una reescritura, que es lo que permite afirmar que el
# castellano no se mueve un byte. La baseline que lo comprueba está en
# `test_flight_condition_notes.py`, leída del árbol ANTERIOR con `git show`.
#
# Las tres formas de una misma frase («tu Mavic 3 Pro», «tu aeronave», «un
# multirrotor típico») son TRES entradas y no un hueco: ver `ConcernNote`.

FLIGHT_CONDITIONS = FlightConditionMessages(
    notes={
        "flight_conditions.gusts.stop_named": (
            "Rachas de {value} m/s, por encima de los {limit} m/s que aguanta tu {craft}."
        ),
        "flight_conditions.gusts.stop_own": (
            "Rachas de {value} m/s, por encima de los {limit} m/s que aguanta tu aeronave."
        ),
        "flight_conditions.gusts.stop_generic": (
            "Rachas de {value} m/s, por encima de los {limit} m/s que aguanta un "
            "multirrotor típico."
        ),
        "flight_conditions.gusts.caution_own": (
            "Rachas de {value} m/s ({share} de su límite). Son el factor que descoloca el "
            "gimbal, más que el viento sostenido."
        ),
        "flight_conditions.gusts.caution_generic": (
            "Rachas de {value} m/s. Son el factor que descoloca el gimbal, más que el "
            "viento sostenido."
        ),
        "flight_conditions.wind.stop_named": (
            "Viento sostenido de {value} m/s, por encima de los {limit} m/s que resiste tu {craft}."
        ),
        "flight_conditions.wind.stop_own": (
            "Viento sostenido de {value} m/s, por encima de los {limit} m/s que resiste "
            "tu aeronave."
        ),
        "flight_conditions.wind.stop_generic": (
            "Viento sostenido de {value} m/s, por encima del límite habitual de {limit} m/s."
        ),
        "flight_conditions.wind.caution_named": (
            "Viento de {value} m/s, el {share} de los {limit} m/s de tu {craft}: vuela, "
            "pero sin margen para una racha."
        ),
        "flight_conditions.wind.caution_own": (
            "Viento de {value} m/s, el {share} de los {limit} m/s de tu aeronave: vuela, "
            "pero sin margen para una racha."
        ),
        "flight_conditions.wind.caution_generic": (
            "Viento de {value} m/s: vuela, pero gasta batería y se nota en los planos."
        ),
        "flight_conditions.rain.stop": (
            "{value}% de probabilidad de lluvia. Casi ningún dron de cámara está "
            "protegido contra el agua."
        ),
        "flight_conditions.rain.caution": "{value}% de probabilidad de lluvia. Ten plan B.",
        "flight_conditions.visibility.stop": (
            "Visibilidad de {value} km. Mantener la aeronave a la vista, que es lo que "
            "exige el vuelo VLOS, deja de ser realista."
        ),
        "flight_conditions.visibility.caution": (
            "Visibilidad de {value} km, por debajo de los 5 km que el escenario STS-02 "
            "exige como mínimo."
        ),
        "flight_conditions.cold.named": (
            "{value} °C, por debajo del mínimo de {limit} °C de tu {craft}: las baterías "
            "pierden capacidad. Llévalas atemperadas."
        ),
        "flight_conditions.cold.own": (
            "{value} °C, por debajo del mínimo de {limit} °C de tu aeronave: las baterías "
            "pierden capacidad. Llévalas atemperadas."
        ),
        "flight_conditions.cold.generic": (
            "{value} °C: las baterías pierden capacidad. Llévalas atemperadas."
        ),
        "flight_conditions.heat.named": (
            "{value} °C, por encima del máximo de {limit} °C de tu {craft}: vigila "
            "baterías y motores."
        ),
        "flight_conditions.heat.own": (
            "{value} °C, por encima del máximo de {limit} °C de tu aeronave: vigila "
            "baterías y motores."
        ),
        "flight_conditions.heat.generic": (
            "{value} °C: vigila la temperatura de baterías y motores."
        ),
        # Las siete de la #287: el viento a la altura del vuelo y la cizalladura.
        # Éstas SÍ son nuevas; su baseline se escribió a mano el mismo día.
        "flight_conditions.wind_aloft.stop_named": (
            "Viento de {value} m/s a {height} m, por encima de los {limit} m/s que resiste "
            "tu {craft}."
        ),
        "flight_conditions.wind_aloft.stop_own": (
            "Viento de {value} m/s a {height} m, por encima de los {limit} m/s que resiste "
            "tu aeronave."
        ),
        "flight_conditions.wind_aloft.stop_generic": (
            "Viento de {value} m/s a {height} m, por encima del límite habitual de {limit} m/s."
        ),
        "flight_conditions.wind_aloft.caution_named": (
            "Viento de {value} m/s a {height} m, cerca de los {limit} m/s de tu {craft}: "
            "arriba sopla más que donde despegas."
        ),
        "flight_conditions.wind_aloft.caution_own": (
            "Viento de {value} m/s a {height} m, cerca de los {limit} m/s de tu aeronave: "
            "arriba sopla más que donde despegas."
        ),
        "flight_conditions.wind_aloft.caution_generic": (
            "Viento de {value} m/s a {height} m: arriba sopla más que donde despegas, y "
            "la vuelta se hace contra él."
        ),
        "flight_conditions.shear.caution": (
            "A {height} m el viento sopla {value} m/s más que a 10 m: desde el suelo no "
            "se nota. Umbral nuestro, medido, no normativo."
        ),
    },
)


#: La viabilidad del rodaje: por qué cada capa está en su estado. Issue **#278**.
#: Cada frase nombra QUÉ fuente lo dice y nunca afirma un permiso (#223).
VIABILITY = ViabilityMessages(
    joiner=", ",
    decimal_mark=",",
    fact_weight="el peso de la aeronave",
    fact_class_marking="el marcado de clase EASA",
    factor_wind="viento",
    factor_gusts="rachas",
    factor_rain="lluvia",
    factor_visibility="visibilidad",
    factor_cold="frío",
    factor_heat="calor",
    factor_wind_aloft="viento a la altura del vuelo",
    factor_shear="cizalladura",
    use_residential="residencial",
    use_commercial="comercial",
    use_industrial="industrial",
    use_public_services="de servicios públicos",
    use_agriculture="agrario",
    use_unpublished="de uso no publicado",
    paperwork_impediment=(
        "Nuestro catálogo marca un impedimento para la operación tal como está planteada: {names}."
    ),
    paperwork_refused="Consta como denegado en tu registro: {names}.",
    paperwork_late=(
        "Sin presentar y con el plazo de antelación de nuestro catálogo ya vencido para "
        "la fecha del rodaje: {names}."
    ),
    paperwork_pending=(
        "Sin presentar: {names}. El primer plazo de nuestro catálogo vence el {date}."
    ),
    paperwork_pending_undated="Sin presentar: {names}.",
    paperwork_awaiting="Presentado y sin respuesta registrada: {names}.",
    paperwork_no_aircraft=(
        "Sin aeronave asignada: el cálculo del papeleo asume el caso más restrictivo."
    ),
    paperwork_unverified="Hay datos sin verificar de los que depende el papeleo: {names}.",
    paperwork_on_record=(
        "Los trámites que pide nuestro catálogo ({count}) constan como aprobados en tu registro."
    ),
    paperwork_none="Con estos datos, nuestro catálogo no pide ningún trámite para este rodaje.",
    airspace_no_point=(
        "La localización no tiene coordenadas: no se ha podido consultar el espacio aéreo."
    ),
    airspace_unavailable="ENAIRE no ha contestado: no se ha podido consultar el espacio aéreo.",
    airspace_areas_unavailable=(
        "No se han podido cruzar las áreas de la localización con las zonas publicadas."
    ),
    airspace_prohibited=(
        "ENAIRE publica como prohibida una zona que alcanza la operación: {names}."
    ),
    airspace_zones=(
        "ENAIRE publica zonas que alcanzan la operación: {names}. Revisa sus condiciones."
    ),
    airspace_above_height=(
        "Las zonas que ENAIRE publica sobre el punto ({count}) quedan por encima de la "
        "altura planificada."
    ),
    airspace_none="En nuestras fuentes (ENAIRE) no consta ninguna zona UAS sobre el punto.",
    infrastructure_no_point=(
        "La localización no tiene coordenadas: no se han podido consultar las zonas de "
        "infraestructuras."
    ),
    infrastructure_unavailable=(
        "ENAIRE no ha contestado: no se han podido consultar las zonas de infraestructuras."
    ),
    infrastructure_inside=(
        "El punto cae en una zona de infraestructura que publica ENAIRE: {names}. Dentro, la "
        "norma exige permiso previo y expreso de su titular."
    ),
    infrastructure_nearby=(
        "ENAIRE publica {count} zonas de infraestructura a menos de 150 m del punto; la más "
        "cercana, a {metres} m. Comprueba si el vuelo entra en alguna."
    ),
    infrastructure_none_published=(
        "En nuestras fuentes (ENAIRE) no consta ninguna zona de infraestructura a menos de "
        "150 m. Las infraestructuras críticas no son públicas, y carreteras, líneas "
        "eléctricas u hospitales no están en nuestras fuentes: la norma los protege igual."
    ),
    a3_not_a3=(
        "Por peso y marcado confirmado, ninguna aeronave del rodaje cae aquí en A3: la "
        "distancia de 150 m de A3 no es su régimen."
    ),
    a3_no_point=(
        "La localización no tiene coordenadas: no se ha podido estimar la distancia de A3."
    ),
    a3_no_aircraft=(
        "Sin aeronave con peso asignada: no se sabe si la operación cae en A3 ni si le toca "
        "su distancia de 150 m."
    ),
    a3_not_consulted=(
        "Sin consultar todavía al Catastro: se le pregunta desde la página de edificios del "
        "rodaje, que tarda unos segundos."
    ),
    a3_no_coverage=(
        "Sin datos del Catastro en este punto (Navarra y el País Vasco tienen catastro "
        "foral): no se ha podido estimar la distancia de A3."
    ),
    a3_unavailable=(
        "No se han podido medir los edificios del Catastro: no se ha podido estimar la "
        "distancia de A3."
    ),
    a3_areas=(
        "Estimación por códigos de uso del Catastro: hay edificios de uso {names}; el más "
        "cercano, a {metres} m. En A3 la norma pide 150 m hasta esas zonas."
    ),
    a3_incomplete=(
        "El Catastro devolvió más edificios de los que pedimos sin que ninguno sea "
        "residencial, comercial, industrial ni de servicios públicos: la estimación queda "
        "abierta."
    ),
    a3_unpublished_use=(
        "Hay {count} edificios a menos de 150 m cuyo uso el Catastro no publica: revísalos "
        "sobre el terreno."
    ),
    a3_none=(
        "En el Catastro no consta ningún edificio residencial, comercial, industrial ni de "
        "servicios públicos a menos de 150 m. Parques, playas y otras áreas recreativas no "
        "están en esa capa: compruébalo sobre el terreno."
    ),
    protected_no_point="La localización no tiene coordenadas: no se ha podido consultar.",
    protected_unavailable="No se ha podido consultar la capa de espacios protegidos.",
    protected_inside=(
        "En nuestras fuentes (MITECO) el punto cae en espacio protegido: {names}. Consulta "
        "a su órgano gestor."
    ),
    protected_none=(
        "En nuestras fuentes (MITECO) no consta ningún espacio protegido sobre el punto."
    ),
    notam_no_point=("La localización no tiene coordenadas: no se han podido consultar los NOTAM."),
    notam_unavailable="ENAIRE no ha contestado: no se han podido consultar los NOTAM.",
    notam_applying=(
        "{count} de {total} NOTAM publicados sobre el punto pueden alcanzar la ventana del rodaje."
    ),
    notam_set_aside=(
        "En nuestras fuentes (ENAIRE) no consta ningún NOTAM que alcance la ventana del "
        "rodaje; {total} quedan fuera por fecha, horario o altura."
    ),
    notam_none="En nuestras fuentes (ENAIRE) no consta ningún NOTAM sobre el punto a fecha de hoy.",
    weather_no_point="La localización no tiene coordenadas: no hay previsión que consultar.",
    weather_unavailable="La previsión no se ha podido consultar: no lo sabemos.",
    weather_rate_limited=(
        "Demasiadas consultas de previsión seguidas: espera unos segundos y vuelve a cargar."
    ),
    weather_past="El rodaje ya pasó: no hay previsión que consultar.",
    weather_not_published=(
        "La previsión aún no llega a esa fecha: se publica con {count} días de antelación."
    ),
    weather_concerns=("La previsión para la ventana del rodaje pasa umbrales genéricos: {names}."),
    weather_after_sunset=(
        "La ventana del rodaje termina después del ocaso ({sunset}): sería operación nocturna."
    ),
    weather_partial=(
        "La previsión no trae {names} para la ventana del rodaje: eso no se ha podido "
        "juzgar, y no consta lo mismo que no hay."
    ),
    weather_none="La previsión para la ventana del rodaje no pasa ningún umbral genérico.",
    kp_unavailable="NOAA no ha contestado: no hay lectura del índice Kp.",
    kp_not_the_day=(
        "El Kp de NOAA es la lectura de ahora (Kp {kp}), no un pronóstico para la fecha "
        "del rodaje: se mira el mismo día."
    ),
    kp_storm=(
        "NOAA clasifica la actividad geomagnética actual como tormenta {scale} en su "
        "escala (Kp {kp})."
    ),
    kp_no_storm="NOAA no publica tormenta geomagnética en su escala (Kp {kp}).",
    gnss_no_point="La localización no tiene coordenadas: no se han podido calcular los satélites.",
    gnss_past="El rodaje ya pasó: los satélites se calculan para fechas por venir.",
    gnss_no_elements=(
        "Aún no tenemos las órbitas de las cuatro constelaciones (CelesTrak): no sabemos qué "
        "satélites habrá."
    ),
    gnss_stale=(
        "Las órbitas guardadas (CelesTrak) llevan días sin renovarse: no las usamos para no "
        "dibujar un cielo viejo."
    ),
    gnss_not_yet=(
        "La fecha queda a más de {count} días de las órbitas que tenemos: se calcula cuando "
        "se acerque."
    ),
    gnss_no_zone="No sabemos en qué hora civil está el punto: no calculamos los satélites por hora.",
    gnss_no_fix=(
        "A las {time} quedarían menos de cuatro satélites a la vista, o una geometría sin "
        "solución: revisa el cielo del punto antes de volar."
    ),
    gnss_high_pdop=(
        "La geometría de satélites empeora: PDOP {pdop} a las {time}, por encima del umbral "
        "{threshold} que usamos nosotros (no es una norma)."
    ),
    gnss_none=(
        "Con el relieve del entorno, la geometría no pasa nuestro umbral de PDOP {threshold} "
        "en la franja (peor PDOP {pdop}; mínimo {count} satélites)."
    ),
    gnss_none_open_sky=(
        "Sin relieve (el modelo de elevación no contestó): a cielo abierto, la geometría no "
        "pasa nuestro umbral de PDOP {threshold} (peor PDOP {pdop}; mínimo {count} satélites)."
    ),
)


#: «Rodando», the live view of the day of a shoot. Issue **#341**. Short sentences,
#: because the web may read them aloud; every one names its source or its limit and
#: none grants anything (#223).
LIVE = LiveAlertMessages(
    decimal_mark=",",
    thousands_mark=".",
    direction_n="norte",
    direction_ne="noreste",
    direction_e="este",
    direction_se="sureste",
    direction_s="sur",
    direction_sw="suroeste",
    direction_w="oeste",
    direction_nw="noroeste",
    altitude_pressure="{feet} pies",
    altitude_geometric="{feet} pies (GNSS)",
    altitude_unknown="altitud desconocida",
    traffic_approaching=(
        "Tráfico visible a {distance} km al {direction}, {altitude}, acercándose. "
        "No todo el tráfico emite su posición."
    ),
    traffic_track_unknown=(
        "Tráfico visible a {distance} km al {direction}, {altitude}, rumbo desconocido. "
        "No todo el tráfico emite su posición."
    ),
    factor_wind="viento",
    factor_gusts="rachas",
    factor_wind_aloft="viento en altura ({height} m)",
    limit_named="límite de {aircraft} ({limit} m/s)",
    limit_own="límite de la aeronave ({limit} m/s)",
    limit_generic="límite genérico ({limit} m/s)",
    wind_now=(
        "Previsión de Open-Meteo para esta hora: {factor} de {measured} m/s, "
        "por encima del {limit}."
    ),
    wind_next_hour=(
        "Previsión de Open-Meteo para la próxima hora ({hour}): {factor} de {measured} m/s, "
        "por encima del {limit}."
    ),
    notam_unnamed="sin identificador",
    notam_floor=" desde {floor}",
    notam_schedule_unknown=" No hemos podido leer su horario, así que lo tratamos como activo.",
    notam_active="NOTAM {notam} activo ahora en este punto{floor}. Consulta su texto.",
    notam_soon=(
        "El NOTAM {notam} se activa en {minutes} min ({clock}) en este punto{floor}. "
        "Consulta su texto."
    ),
    light_sunset="Faltan {minutes} min para la puesta de sol ({clock}).",
    light_civil_dusk="Faltan {minutes} min para el fin del crepúsculo civil ({clock}).",
    kp_storm=(
        "NOAA clasifica la actividad geomagnética actual como tormenta {scale} (Kp {kp}). "
        "Comprueba los satélites en tu aeronave."
    ),
    source_traffic="El tráfico visible",
    source_weather="La previsión",
    source_notam="La lista de NOTAM",
    source_kp="El índice Kp",
    age_seconds="{n} s",
    age_minutes="{n} min",
    age_hours="{n} h",
    data_stale="{source} lleva {age} sin actualizarse: puede no ser actual.",
    data_unavailable="{source} no ha podido consultarse: esa parte está sin datos.",
    data_connection_lost=(
        "Sin conexión con Aerset: lo que ves puede estar desactualizado. Mira la edad de cada dato."
    ),
    disclaimer=(
        "Rodando reúne nuestras fuentes con su hora. Informa al piloto: no es un sistema "
        "anticolisión ni sustituye su criterio, y la decisión de volar es suya."
    ),
    frequencies_verify=(
        "Frecuencias de OurAirports (dominio público), no del AIP: verifica cada una en el "
        "AIP de ENAIRE antes de usarla."
    ),
    logbook_notes=(
        "Sesión de Rodando de {start} a {end}: {alerts} avisos registrados y {marks} marcas "
        "de checklist."
    ),
    logbook_proposal=(
        "Es una propuesta: no se ha escrito ningún vuelo. Revísala y guárdala tú en el libro "
        "de vuelo."
    ),
)


#: The words around the reading of Rodando's pre-flight video (#370).
PREFLIGHT_VIDEO = PreflightVideoMessages(
    category_obstacle_tree="Árboles y ramas",
    category_power_line="Tendido eléctrico y cables",
    category_takeoff_surface="Zona de despegue",
    category_terrain="Terreno",
    category_sun_glare="Sol y deslumbramiento",
    category_people="Personas",
    category_vehicles="Vehículos",
    category_aircraft_condition="Estado del dron",
    category_weather_visible="Tiempo a la vista",
    category_other="Otros",
    confidence_low="poca seguridad",
    confidence_medium="seguridad media",
    confidence_high="bastante claro",
    status_queued="Subido · en cola para analizar",
    status_running="Analizando el vídeo…",
    status_done="Lectura del vídeo",
    status_failed="No se ha podido leer",
    disclaimer=(
        "Es lo que se ve en el vídeo, leído por un modelo de IA. Una vuelta de 30 "
        "segundos desde un punto no lo ve todo: que algo no aparezca no significa que no "
        "exista. Las comprobaciones las decides tú."
    ),
    nothing_flagged=(
        "La lectura no ha señalado nada concreto en el vídeo, lo que no significa que no "
        "haya nada que comprobar."
    ),
    withheld_one=(
        "Hemos retirado una frase de la lectura porque afirmaba más de lo que un vídeo puede decir."
    ),
    withheld_many=(
        "Hemos retirado {count} frases de la lectura porque afirmaban más de lo que un "
        "vídeo puede decir."
    ),
    proposals_title="El vídeo puede ayudarte a comprobar",
    proposals_hint="Márcala tú si lo has comprobado. El vídeo no marca nada.",
    video_expires=(
        "El vídeo se borra el {date}; la lectura y los fotogramas se quedan con la sesión."
    ),
    video_deleted=(
        "El vídeo se borró el {date} (se guarda 30 días); quedan la lectura y los fotogramas."
    ),
    manual_section="Vídeo del entorno antes de despegar",
    manual_intro=(
        "Lectura de un modelo de IA sobre el vídeo que grabó la tripulación alrededor del "
        "punto de despegue. Es lo que se ve en el vídeo: que algo no aparezca no significa "
        "que no exista, y no sustituye a la inspección del sitio por el piloto."
    ),
    manual_recorded="Grabado a las {time} · {seconds} s",
    manual_no_reading="Este vídeo no tiene lectura.",
    failure_reading_failed=(
        "No hemos podido leer el vídeo. El vídeo sigue guardado; puedes subirlo otra vez más tarde."
    ),
    failure_unreadable_answer=(
        "La lectura del vídeo ha vuelto en un formato que no sabemos mostrar. No se ha "
        "marcado nada."
    ),
    failure_video_gone=("El vídeo ya no está guardado, así que no se puede leer."),
    failure_not_configured=(
        "La lectura de vídeo no está disponible en este entorno. El vídeo se ha "
        "guardado igualmente."
    ),
    failure_quota_exhausted=(
        "El estudio ya había agotado las consultas del asistente de este mes cuando le "
        "tocó leer este vídeo. El vídeo se ha guardado igualmente."
    ),
    manual_keyframe_at="segundo {second}",
)


#: Fixed lines of OURS that reach a screen in the studio: the provenance of a figure and
#: the two sentences of the spot classifier. See `shapes.FixedLines`.
FIXED_LINES = FixedLines(
    lines={
        "provenance.miteco": (
            "Fuente: © Ministerio para la Transición Ecológica y Reto Demográfico (MITECO)"
        ),
        "provenance.forecast_open_meteo": ("Previsión: Open-Meteo"),
        "provenance.forecast_ecmwf_ifs": ("Previsión: ECMWF IFS (CC BY 4.0) vía Open-Meteo"),
        "provenance.forecast_ecmwf_aifs": ("Previsión: ECMWF AIFS (CC BY 4.0) vía Open-Meteo"),
        "provenance.weather_archive": (
            "Meteorología de aquel día: Open-Meteo (archivo de sus modelos de previsión), CC BY 4.0"
        ),
        "provenance.terrain": ("Elevación: Copernicus DEM GLO-90 vía Open-Meteo"),
        "provenance.enaire": (
            "Zonas y NOTAM: ENAIRE. La última palabra la tiene su visor oficial."
        ),
        "provenance.enaire_infrastructure": (
            "Zonas de infraestructuras: ENAIRE. La última palabra la tiene su visor oficial."
        ),
        "provenance.solar": ("Cálculo astronómico NOAA (Meeus) a partir de las coordenadas"),
        "provenance.gnss": (
            "Elementos orbitales GP de CelesTrak (datos de 18 SDS), propagados con SGP4"
        ),
        "provenance.aerodromes": ("Aeródromos: OurAirports · dominio público"),
        "provenance.aerodromes_table": (
            "Aeródromos: OurAirports · dominio público (tabla `aerodromes`)"
        ),
        "provenance.aerodrome_frequencies": ("Frecuencias: OurAirports · dominio público"),
        "provenance.buildings_osm": (
            "Edificios: © OpenStreetMap contributors (ODbL), vía OpenMapTiles y OpenFreeMap"
        ),
        "provenance.catastro": ("Fuente: Dirección General del Catastro"),
        "provenance.kp": ("Índice Kp: NOAA SWPC"),
        "provenance.kp_archive": ("Índice Kp (archivo): GFZ, Observatorio Geomagnético de Niemegk"),
        "spot_verdict.abroad": (
            "Fuera de España: no comprobamos el espacio aéreo de este punto. Lo que se muestra lo aporta quien subió el spot — verifica siempre con la autoridad aeronáutica del país antes de volar."
        ),
        "spot_verdict.airspace_unavailable": (
            "No se pudo consultar el espacio aéreo de ENAIRE al clasificar este punto."
        ),
    }
)
