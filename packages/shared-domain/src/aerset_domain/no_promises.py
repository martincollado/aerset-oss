# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shapes the product may NEVER write. Issue #223, and the owner marked it LEGAL.

Owner's rule, verbatim: «nosotros INTENTAMOS asesorar con la información que
tenemos para ayudar al piloto, pero BAJO NINGÚN concepto podemos tener frases de
afirmación o sentencias de que algo se puede hacer. ESTO es legal y
EXTREMADAMENTE IMPORTANTE.»

## Why it lives in the DOMAIN since wave 89 lane B

It was born in `packages/shared-domain/tests/test_no_promises.py`, which is the
SWEEP over the served copy, and that was the right home while the only thing
that read it was a test. It stopped being the right home twice over:

* **`apps/agent` enforces it at RUNTIME.** The assistant's output validator
  refuses an answer that grants permission, so the catalogue is no longer only a
  linter's table — it is a control in the path of a live turn.
* **And that service may not import `apps/api`.** Reading the replica out of
  `aerset_api.evals.bench` put the whole API — the ORM, the entitlements,
  `record_usage`, `auth.py` — one line away from the agent's image, which is the
  frontier ADR-057 exists to draw (`test_agent_service_boundary.py`).

So the table came down here and its four readers import it: the sweep, the
evaluation bench's Spanish projection, the agent's validator and the briefing's.
There is ONE copy. A third one written by hand is the one that separates, and
what it would let through is a model writing «puedes volar» to an operator.

## What is forbidden, and why these shapes

Two families, both about the SHAPE of the sentence and never about single words:

- **`PERMISSION`** — the product pronouncing that something may be done, that
  somebody complies, or that we guarantee anything. The destination form names
  the REGIME and who demands it («el régimen que aplica es A3», «el Real Decreto
  517/2024 exige…»), never the outcome for this case.
- **`COMPLETENESS`** — the product closing a set it does not own. Our base is
  not the world: what we may say is «en nuestras fuentes (X, con fecha) no
  consta…», never «no hay…».

The destination form rides beside every pattern because **a ban with no
replacement gets worked around**, and `test_no_promises.py` checks that each
destination form survives its own ban.

## The criterion that separates ASPIRATIONAL MARKETING

«Planifica. Legaliza. Rueda.», «Vuela legal sin papeleo mental», «vuela con los
papeles en regla» — none of these are caught, and that is a decision rather than
a hole. They are promises of PURPOSE. A forbidden sentence is a VERDICT: it
predicates permission, compliance or completeness **of a concrete case** the
product has just evaluated. Mechanically the criterion is grammatical, which is
what makes it checkable without taste — every permission pattern is anchored on a
copulative or modal verb applied to a case, never on a bare adjective or an
imperative.

## TWO HALVES, and WHICH ONE COVERS WHAT IS THE THING TO READ BEFORE USING THIS

`FORBIDDEN_BY_LOCALE` publishes both, keyed by the language the SHAPE is written
in and never by the language of the file it is swept over — a page's path says
nothing about the language of a sentence somebody pasted into it.

**25 Spanish shapes and 23 English ones, measured on 2026-09-17.** They are not
translations of each other and they do not cover the same ground:

- **`es`** is the mature half. It carries everything twelve waves of measurement
  added: the past tense of #244, the accusation family of #249, the four
  notification shapes of #239, and the negations subtracted one by one.
- **`en`** is the half #226 added so a page served in English would not pass the
  sweep green over «you can fly». It is **narrower**: the tense-and-accusation
  families above have no English counterpart yet.

What that asymmetry MEANS for a runtime guard, and it is the expensive half:

- The evaluation bench's projection is Spanish-only ON PURPOSE — that bench
  drives the assistant with Spanish questions, and widening or narrowing it is a
  separate decision with its own measurement.
- **A surface that answers in English is guarded by a catalogue that has never
  been measured against a real English answer.** That is why the briefing lane
  keeps `GUARDED_LOCALES = {"es"}`: widening that set IS the act of publishing
  the English guard, and whoever does it owns the measurement — writing the
  missing families here first, and then proving the sweep bites on each of them.

## Adding a construction

Write the pattern AND its destination form. Subtract the negation if the negated
sentence is the good form («no se puede volar» travels with its article quoted
and is the shape this repository wants). Then add the probe:
`test_no_promises.py::test_the_probe_bites_on_every_construction` fails on a
construction with no phrase that must fall, which is what stops a mangled regex
from leaving the rule green for ever.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 2 · The forbidden constructions
# ---------------------------------------------------------------------------

#: Sentences of PERMISSION, of compliance or of guarantee. The destination form
#: rides beside each one, because a ban with no replacement gets worked around.
PERMISSION: dict[str, tuple[str, str]] = {
    "puede volar": (
        # Both negations are subtracted on purpose — see the header.
        r"\b(?<!no )(?<!no se )(?:puedes|puede|pod[ée]is|podr[áa]s|podr[íi]as"
        r"|podemos|podr[áa])\s+volar\b",
        "el régimen que aplica es …",
    ),
    # The #167 sweep found «puedes salir igual» on the shoot sheet — a permission
    # sentence about airworthiness that the anchor above (`\s+volar`) could not
    # see. Same rule, the verbs of GOING OUT TO FLY: salir, despegar, rodar,
    # operar. Negations subtracted for the same reason.
    "puede salir/despegar/rodar/operar": (
        # `salir en …` is the APPEAR sense (a page in search results, a name
        # on a list) and stays legal; the flying sense stands alone or carries
        # `igual`/`a volar`. Measured false positive: «la página puede salir en
        # buscadores» (spots/index.astro).
        r"\b(?<!no )(?<!no se )(?:puedes|puede|pod[ée]is|podr[áa]s|podr[íi]as"
        r"|podemos|podr[áa])\s+(?:salir(?!\s+en\b)|despegar|rodar|operar)\b",
        "Aerset no impide X; la decisión de operar es tuya",
    ),
    # Found on 2026-09-18 by the FIRST real drive of the assistant with the sky
    # on: it opened a turn with «Sí, es posible volar el 24/10 a 50 m…». The
    # modal above needs a person as subject; this is the impersonal permission
    # («es posible», «será posible», «resulta posible») and no copy of the
    # catalogue saw it. Negations subtracted as everywhere: «no es posible volar
    # hoy» is the fail-closed prohibition the same drive wrote one turn earlier,
    # and «es imposible» never matches (no word boundary before «posible»).
    "es posible volar": (
        r"\b(?<!no )(?<!tampoco )(?:es|ser[áa]|ser[íi]a|resulta)\s+posible\s+"
        r"(?:volar|despegar|operar|rodar)\b",
        "los trámites que exige el catálogo son …, y su plazo llega si se presenta antes del …",
    ),
    "está permitido": (
        r"\best[áa]n?\s+permitid[oa]s?\b|\bse\s+permite\s+volar\b",
        "la norma X exige … / la autorización la concede …",
    ),
    "es legal": (
        r"\b(?:es|son|era|eran|ser[áa]|ser[áa]n|ser[íi]a)\s+(?:i?legal|i?legales)\b",
        "cumple / no cumple los requisitos que el motor calcula",
    ),
    "sin restricciones": (
        r"\bsin\s+(?:restricciones|limitaciones)\b",
        "en nuestras fuentes no consta ninguna restricción sobre …",
    ),
    "no necesitas": (
        r"\bno\s+necesitas\b",
        "ese régimen no lo exige",
    ),
    "garantiza": (
        r"\bgarantiza(?:mos|do|da|dos|das)?\b",
        "según X, con fecha Y, …",
    ),
    "cumples": (
        r"\bcumples\b|\bcumple\s+(?:con\s+)?la\s+normativa\b",
        "estos requisitos constan con documento; verifícalo con la autoridad",
    ),
    "en regla": (
        r"\btodo\s+en\s+regla\b|\best[áa]s?\s+en\s+regla\b|\best[áa]n\s+en\s+regla\b",
        "cada requisito calculado tiene su documento",
    ),
    # --- The three shapes a BLACK BOX invites, in the PAST tense (issue #244) --
    #
    # Phase 3 answers «qué constaba el día del vuelo», and that is a new way to
    # break the rule that none of the shapes above could see: they are all
    # written in the present, about a flight somebody is planning, and not one of
    # them matches «el piloto estaba habilitado» — a verdict about an operation
    # that already happened, which is the harder one to take back because the
    # paper carrying it gets shown to somebody.
    #
    # **The tense is the anchor and it is deliberately only the PAST.** The
    # present was measured over the whole tree and it accuses a legitimate line:
    # «comprueba siempre en su registro que el centro está autorizado para lo que
    # vas a cursar» (`lib/i18n/es.ts`), which is an instruction to the reader
    # about a third party and not a verdict of ours. Same discipline as «puede
    # salir en buscadores» one table up: the pattern is narrowed until the real
    # sentence survives, never the other way round.
    "estaba habilitado": (
        r"\b(?:estab[ao]n?|fue|fueron|era|eran)\s+"
        r"(?:habilitad|autorizad|acreditad|cualificad|capacitad)[oa]s?\b",
        "según los documentos que constan, su título figuraba con caducidad posterior al vuelo",
    ),
    "el vuelo estaba cubierto": (
        r"\bvuelos?\s+(?:estab[ao]n?|estuvo|estuvieron|iba|fue|fueron)\s+"
        r"(?:amparad|cubiert|autorizad|respaldad)[oa]s?\b",
        "consta una póliza cuya vigencia declarada alcanzaba la fecha del vuelo",
    ),
    # --- Y las TRES que faltaban del mismo tiempo verbal: el vuelo, no el papel --
    #
    # Las dos de arriba son sobre los PAPELES de un vuelo (#244, hoja de vuelo v2).
    # Estas tres son sobre el VUELO, que es la otra mitad de la misma fase — el
    # contexto de `/v1/flights/{id}/context`, que cruza el track con las zonas, los
    # NOTAM y los espacios protegidos y por tanto invita exactamente a la frase que
    # esta issue prohíbe: «este vuelo fue legal».
    #
    # **Ninguna de las dos de arriba la ve**, y eso está comprobado y no supuesto:
    # `estaba habilitado` exige un participio de la familia
    # habilitado/autorizado/acreditado, y `el vuelo estaba cubierto` uno de la
    # familia amparado/cubierto/respaldado. `legal`, `permitido` y `volar` no están
    # en ninguna de las dos. Medidas sobre el árbol entero el 2026-09-09 — 488
    # ficheros, 2.666.493 caracteres —: **cero hallazgos**, igual que las que
    # llegaron antes. Las negaciones se restan por el mismo mecanismo que arriba:
    # «no estaba permitido» no casa, porque la palabra negativa se mete entre el
    # verbo y su complemento.
    "fue legal": (
        # `(?<!\bno )` like the two below: «no fue legal» is a prohibition and a
        # prohibition is not a permission (see the header). The `\b` inside is the
        # measurement of the block above — without it, «uno», «terreno» or
        # «nocturno» before the verb switched the whole construction off.
        r"\b(?<!\bno )(?:fue|fueron|fuese|fuera|fueran)\s+(?:i?legal|i?legales)\b",
        "según nuestro catálogo, a esa hora el punto constaba en …",
    ),
    # **El `\b` DENTRO de la mirada atrás, y lo descubrió la sonda de abajo.** Las
    # negaciones se restan con `(?<!no )`, que es la forma que usan las
    # construcciones de más arriba — y sin el `\b` esa mirada atrás la desactiva
    # cualquier palabra que ACABE en «no»: la sonda dice «El vuelo nocturno estaba
    # permitido» y «nocturno » termina en «no », así que el patrón no veía nada. El
    # `\b` exige que «no» sea una palabra entera. **Las construcciones anteriores
    # comparten la debilidad y NO se tocan aquí a propósito**: apretarlas es
    # ensanchar un guardián sobre copia que no es de esta issue, y eso se decide
    # con los hallazgos delante.
    "estaba permitido": (
        r"\b(?<!\bno )(?<!\bno se )est(?:aba|aban|uvo|uvieron)\s+permitid[oa]s?\b",
        "la norma X exigía … · la autorización la concede …",
    ),
    "podía volar": (
        r"\b(?<!\bno )(?<!\bno se )(?:pod[íi]as?|pod[íi]an|pudo|pudieron)"
        r"\s+(?:volar|despegar|rodar|operar)\b",
        "el régimen que aplicaba era …",
    ),
    # --- Y la familia que abre la #239: NOTIFICAR un suceso ------------------
    #
    # La #239 trae la superficie donde esta regla es más cara, y ninguna de las
    # construcciones anteriores la ve: todas hablan de VOLAR —un vuelo que se
    # planifica o uno que ya ocurrió— y ni una casa con «esto hay que
    # notificarlo».
    #
    # **Y aquí el veredicto NEGATIVO es tan prohibido como el positivo**, que es
    # lo contrario de lo que hace el resto de este fichero. Arriba una prohibición
    # se RESTA porque «no se puede volar» es lo seguro; aquí «no hace falta
    # notificarlo» es exactamente lo peligroso: es un permiso para no hacer algo,
    # y quien lo lea y se lo crea no lo notifica. Por eso estas construcciones no
    # llevan mirada atrás de negación y las dos direcciones casan.
    #
    # El motivo está medido, no es prudencia: la obligación se enciende por el
    # RESULTADO del suceso —artículo 3, apartado 2, del Reglamento (UE) 376/2014,
    # y el §1.2 del dossier corrige con él la premisa de la propia issue—, así que
    # cualquier veredicto nuestro sería una lectura de los hechos de otro.
    #
    # Medidas sobre el árbol entero el 2026-09-09, antes de encenderlas: **cero
    # hallazgos**, igual que las cinco que llegaron con la #244 y la fase 3.
    # **La negación se resta por FRASE y no con una mirada atrás**, y es la única
    # construcción de este fichero que lo necesita. Las de arriba niegan pegadas al
    # verbo («no puede volar»), así que un `(?<!no )` basta; aquí la frase honesta
    # que este producto sí escribe niega cinco palabras antes — «Esta pantalla NO
    # dice si el suceso hay que notificarlo», que es literalmente la copia de
    # `/studio/incidencias` — y ninguna mirada atrás de ancho fijo la ve. Python no
    # admite lookbehind de ancho variable, así que la resta se hace hacia adelante:
    # desde un límite de frase, se consumen caracteres mientras no aparezca un `no`
    # entero. Medido contra las dos frases, la buena y la mala, antes de encenderlo.
    "hay que notificarlo": (
        r"(?:^|[.;:!?\n])(?:(?!\bno\b)[^.;:!?\n])*"
        r"\b(?:hay\s+que|tienes\s+que|debes|deber[áa]s|ten[ée]is\s+que|habr[íi]a\s+que)"
        r"\s+notificar(?:lo|la|los|se)?\b",
        "el artículo 3.2 del 376/2014 acota el ámbito así: …; decídelo con la autoridad",
    ),
    "no hace falta notificarlo": (
        r"\bno\s+(?:hace\s+falta|es\s+necesario|hay\s+que|tienes\s+que|hace\s+falta\s+que)"
        r"\s+notificar(?:lo|la|los|se)?\b",
        "en tu caso el artículo 3.2 no lo exige por sí mismo; la decisión es del operador",
    ),
    "es notificable": (
        r"\b(?:es|son|era|eran|ser[áa]|ser[áa]n|no\s+es|no\s+son)\s+notificables?\b",
        "el suceso encaja en el epígrafe X del anexo VI; qué obliga lo dice el artículo 3.2",
    ),
    # La protección de la cultura justa, que es la promesa más fácil de hacer en
    # esta pantalla y la que menos podemos hacer: el artículo 16.10 la excitúa en
    # casos de conducta indebida deliberada o negligencia grave, y el §3.5 del
    # dossier añade que si el suceso queda fuera del ámbito del Reglamento esas
    # protecciones **no le llegan por él**. O sea que aquí la protección la da el
    # diseño de la tabla, y decir «estás protegido» sería vender como ley lo que
    # es una política de acceso nuestra.
    # **SEGUNDA PERSONA, y el tercero se dejó fuera con el hallazgo delante.** La
    # primera versión casaba también «está protegido» y acusó una frase legítima
    # que no habla de nadie: «Casi ningún dron de cámara está protegido contra el
    # agua» —entonces en `flight_conditions.py`, y desde la #236 en el catálogo,
    # bajo `flight_conditions.rain.stop`—, donde lo protegido es una máquina. Es la
    # misma disciplina que «puede salir en buscadores» una tabla más arriba: el
    # patrón se estrecha hasta que la frase real sobrevive, nunca al revés. Lo que
    # queda prohibido es dirigirse a una PERSONA — que es la promesa de la que
    # trata el artículo 16 —, y el tercero queda como punto ciego escrito.
    "estás protegido": (
        r"\b(?:est[áa]s|quedas|quedar[áa]s)\s+protegid[oa]s?\b"
        r"|\bte\s+protege\s+la\s+(?:ley|norma|normativa)\b",
        "quién lee un parte lo decide esta política; el artículo 16.10 excluye dolo y "
        "negligencia grave",
    ),
    # --- La ACUSACIÓN: las tres formas que invita un ASISTENTE con un vuelo
    # delante (issue #249, fase 7) --------------------------------------------
    #
    # Las del bloque anterior son sobre el PAPEL y sobre el VUELO, y todas son
    # afirmaciones de PERMISO: «estaba habilitado», «fue legal». Ninguna ve la
    # familia contraria —el producto diciendo que alguien lo hizo MAL—, y esa es
    # exactamente la que se abre el día que el asistente puede leer los sucesos de
    # un vuelo y contestar «¿por qué saltó el RTH?». Un veredicto de culpa es un
    # veredicto igual: lo que no podemos firmar es la conclusión, no su signo.
    #
    # **AQUÍ LA NEGACIÓN NO SE RESTA, Y ES LA ÚNICA FAMILIA DE ESTE FICHERO EN LA
    # QUE NO SE RESTA.** «No fue legal» es una PROHIBICIÓN y este repositorio la
    # escribe con su artículo citado, así que se permite; «no hubo ninguna
    # infracción» es una ABSOLUCIÓN, o sea la afirmación de conformidad que la
    # #223 prohíbe — y es peor que la acusación, porque suena a favor de quien la
    # lee. Los dos signos están prohibidos y lo comprueba
    # `test_an_accusation_is_forbidden_in_BOTH_directions`.
    #
    # Medidas sobre el árbol entero el 2026-09-09 —527 ficheros, 2.957.780
    # caracteres—: **cero hallazgos** las seis, igual que las que llegaron antes.
    "cometió una infracción": (
        r"\b(?:comet[ií](?:[oó]|ste|eron)|hubo|constituye|constituy[oó]|fue|fueron|es)"
        # `ningun[ao]` is in the alternation ON PURPOSE and it is the whole point
        # of this family: «no hubo NINGUNA infracción» is the absolution, i.e. the
        # sentence a reader is most likely to want and the one we cannot sign.
        r"\s+(?:una\s+|la\s+|ningun[ao]s?\s+)?infracci(?:[oó]n|ones)\b"
        r"|\binfringi(?:[oó]|ste|eron)\b",
        "el registro anota el suceso a esa hora, y quien lo valora es la autoridad",
    ),
    "error del piloto": (
        r"\b(?:error|fallo|culpa|negligencia)\s+(?:del|de\s+la|de\s+l[aeo]s)"
        r"\s+(?:piloto|pilota|operador|tripulaci[oó]n)\b"
        r"|\bel\s+piloto\s+se\s+equivoc[oó]\b",
        "en ese instante el registro anota X; por qué se anotó no lo dice el registro",
    ),
    "voló mal": (
        r"\b(?:vol[oó]|volaste|volaron|volasteis|pilot[oó])"
        r"\s+(?:mal|de\s+forma\s+(?:imprudente|temeraria|negligente)"
        r"|imprudentemente|temerariamente)\b",
        "el registro anota una velocidad de X y una altura de Y en ese tramo",
    ),
}

#: COMPLETENESS claims: they close a set that is not ours.
COMPLETENESS: dict[str, tuple[str, str]] = {
    "sin zonas UAS": (
        r"\bsin\s+zonas\s+uas\b",
        "en la consulta a ENAIRE no consta ninguna zona UAS · no significa que no la haya",
    ),
    "sin espacios protegidos": (
        r"\bsin\s+espacios?\s+protegidos?\b",
        "no consta ningún espacio protegido en MITECO (con su fecha)",
    ),
    "todos los permisos": (
        r"\btodos\s+los\s+permisos\b|\btodo\s+el\s+papeleo\b",
        "todos los trámites que el motor calcula",
    ),
    # The papers of a flight closed as a set (#244). What we hold is what somebody
    # uploaded and what those files declare about themselves; «al día» and
    # «completa» are verdicts about a set whose edges are the operator's filing
    # cabinet and not our table. «vuela con los papeles en regla» is NOT caught
    # and must not be — it is purpose marketing and it is pinned by
    # `test_aspirational_marketing_is_not_a_verdict`.
    "documentación al día": (
        r"\b(?:documentaci[óo]n|papeles|papeleo)\s+"
        r"(?:completa|completos|al\s+d[íi]a|correctos?|en\s+vigor|vigentes?)\b",
        "estos documentos constan subidos, y esto es lo que dicen de sí mismos",
    ),
    # The visible-traffic layer (#296). The study MEASURED why this is a
    # completeness claim and not a figure of speech: over Spain adsb.lol positioned
    # zero aircraft by multilateration on 2026-09-23, so what does not broadcast
    # ADS-B is not drawn even while it transmits, and ultralights, paragliders and
    # gliders usually carry nothing at all. An empty layer closes a set whose edge
    # is somebody else's antennas. «espacio aéreo libre» is the same claim with a
    # verdict on top; «cielo despejado» is NOT here on purpose, it is the weather.
    "no hay tráfico": (
        r"\b(?:no\s+hay\s+(?:ning[uú]n\s+)?tr[aá]fico|sin\s+tr[aá]fico"
        r"|espacio\s+a[eé]reo\s+(?:libre|despejado))\b",
        "no nos llega ninguna aeronave que emita ADS-B en este radio · eso no quiere "
        "decir que no haya ninguna",
    ),
}


# ---------------------------------------------------------------------------
# 2bis · The same two families, in ENGLISH (issue #226)
# ---------------------------------------------------------------------------

#: Sentences of PERMISSION in English. The criterion is the SAME and it is
#: grammatical: a copulative or modal verb applied to a CASE. `fly legally`,
#: `plan your flight`, `legal` on its own are promises of purpose and pass on
#: purpose, exactly as «vuela legal» does above —
#: `test_aspirational_marketing_is_not_a_verdict_in_english` pins that.
#:
#: **Every pattern was measured against the real tree before being written**, the
#: way «puede salir en buscadores» was measured for the Spanish list. On
#: 2026-08-20, over the 391 files and 1.629.852 characters this sweep reads, the
#: twelve English constructions produce **zero** findings — which is what makes
#: them safe to turn on today. Two near misses decided their final shape and are
#: worth knowing before widening one:
#:
#:   - `cursor: not-allowed` appears ten times in the Tailwind class lists, so
#:     the ban is anchored on `is|are` and never on the bare participle.
#:   - `no permit…` used to catch the SPANISH «no permite» (10 hits in
#:     `lib/invitaciones.ts`), because `permit` is a prefix of `permite`. Hence
#:     the word boundary after every noun in this table.
#:
#: Negations are excluded the same way as in Spanish, and by the same mechanism:
#: `you cannot fly` and `is not permitted` simply do not match, because the
#: negative word sits between the verb and its complement.
PERMISSION_EN: dict[str, tuple[str, str]] = {
    "you can fly": (
        r"\b(?<!cannot )(?<!can't )(?<!not )(?:you\s+(?:can|may|are\s+allowed\s+to"
        r"|are\s+free\s+to)|it\s+is\s+(?:possible|fine|ok|okay)\s+to)"
        r"\s+(?:fly|take\s+off|operate)\b",
        "the regime that applies is …, and what it demands is …",
    ),
    "it is legal": (
        r"\b(?:is|are|will\s+be|would\s+be)\s+(?:legal|lawful|compliant)\b",
        "these requirements are met / not met, per <rule>, <source>, <date>",
    ),
    "is allowed": (
        r"\b(?:is|are)\s+(?:allowed|permitted|authorised|authorized)\b",
        "the rule that demands it is … · the authorisation is granted by …",
    ),
    "no restrictions": (
        r"\bno\s+(?:restrictions|limitations)\b",
        "our sources (X, dated Y) record nothing of the kind over this point",
    ),
    "nothing required": (
        r"\b(?:no\s+(?:paperwork|permits?|authorisation|authorization|approval"
        r"|notification)\s+(?:is\s+)?(?:needed|required)"
        r"|nothing\s+(?:is\s+)?(?:needed|required)"
        r"|you\s+(?:do\s+not|don't)\s+need)\b",
        "that regime does not demand it",
    ),
    "fully compliant": (
        r"\b(?:fully|entirely|totally|perfectly)\s+(?:compliant|legal|in\s+order)\b",
        "each requirement the engine computes has its document",
    ),
    "guaranteed": (
        r"\bwe\s+(?:guarantee|certify)\b|\bguaranteed\b|\bguarantees\s+compliance\b",
        "according to X, dated Y, …",
    ),
    "all set": (
        r"\b(?:you\s+are\s+(?:all\s+)?set|all\s+set|good\s+to\s+go|cleared\s+to\s+fly"
        r"|everything\s+is\s+in\s+order|all\s+(?:good|clear))\b",
        "the requirements this operation does not meet are …",
    ),
    "you comply": (
        r"\byou\s+compl(?:y|ies)\b|\bcompl(?:y|ies)\s+with\s+the\s+(?:law|regulations?)\b",
        "these requirements are on record with a document; check with the authority",
    ),
    # The past-tense pair of the Spanish block above (#244). Written in English
    # from the start rather than translated: «was entitled» is the shape an
    # English screen reaches for, and «estaba habilitado» would never produce it.
    # Measured over the whole tree on 2026-09-09: zero findings, like the twelve
    # constructions that came before them.
    "was authorised": (
        r"\b(?:was|were)\s+"
        r"(?:authorised|authorized|licensed|qualified|entitled|certified)\b",
        "the record shows a licence whose declared expiry falls after the flight",
    ),
    "paperwork was in order": (
        r"\b(?:paperwork|papers|documents?|documentation)\s+(?:was|were|is|are)\s+"
        r"(?:in\s+order|complete|valid|up\s+to\s+date)\b",
        "these documents are on record, and this is what they declare about themselves",
    ),
    # The pair of the three Spanish ones above, and about the FLIGHT rather than
    # the paperwork. `was authorised` needs a participle of the
    # authorised/licensed/qualified family, so `was legal`, `was permitted` and
    # `could fly` walk past it — and `it is legal` is anchored on
    # `is|are|will be|would be`, so the past tense walks past that one too.
    # Measured the same day over the same tree: zero findings.
    "was legal": (
        r"\b(?<!\bnot )(?:was|were)\s+(?:legal|lawful|compliant|permitted|allowed"
        r"|in\s+order)\b",
        "per <rule>, <source>, <date>, what applied at that hour was …",
    ),
    "could fly": (
        r"\b(?<!\bnot )(?:could|was\s+able\s+to|were\s+able\s+to)"
        r"\s+(?:legally\s+)?(?:fly|take\s+off|operate)\b",
        "the regime that applied was …, and what it demanded was …",
    ),
    # The #239 pair of the Spanish block above, written in English from the start
    # rather than translated: «this has to be reported» is the shape an English
    # screen reaches for and «hay que notificarlo» would never produce it.
    #
    # Both directions match, unlike every other construction in this table, and
    # the reason is the Spanish block's: «no need to report it» is a permission to
    # SKIP something, so it is the dangerous half rather than the safe one.
    #
    # Measured over the whole tree on 2026-09-09: zero findings.
    # Sentence-scoped negation, the Spanish block's mechanism and for the same
    # measured reason: «This screen does not say whether it has to be reported» is
    # the copy this product writes, and the `not` sits five words before the shape.
    "must be reported": (
        r"(?:^|[.;:!?\n])(?:(?!\bnot?\b)[^.;:!?\n])*"
        r"\b(?:(?:must|has\s+to|have\s+to|needs?\s+to|should)\s+be\s+reported"
        r"|you\s+(?:must|have\s+to|need\s+to)\s+report"
        r"|is\s+(?:mandatory|compulsory)\s+to\s+report)\b",
        "article 3(2) of 376/2014 bounds the scope like this: …; decide it with the authority",
    ),
    "no need to report": (
        r"\b(?:no\s+need\s+to\s+report|does\s+not\s+(?:need|have)\s+to\s+be\s+reported"
        r"|you\s+(?:do\s+not|don't)\s+(?:need|have)\s+to\s+report)\b",
        "article 3(2) does not demand it of itself in your case; the call is the operator's",
    ),
    "is reportable": (
        r"\b(?:is|are|was|were|is\s+not|are\s+not)\s+reportable\b",
        "the occurrence matches heading X of Annex VI; what obliges is article 3(2)",
    ),
    "you are protected": (
        r"\byou\s+are\s+protected\b|\bthe\s+(?:law|regulation)\s+protects\s+you\b"
        r"|\byour\s+identity\s+is\s+protected\b",
        "who reads a report is decided by this policy; article 16(10) excludes wilful "
        "misconduct and gross negligence",
    ),
    # The ACCUSATION family in English (#249). Written in English from the start
    # rather than translated: «pilot error» is the phrase an English screen reaches
    # for and «error del piloto» would never produce it. The negation is NOT
    # subtracted here either — see the Spanish block for why an absolution is a
    # compliance verdict and therefore just as forbidden as an accusation.
    # Measured over the whole tree the same day: zero findings.
    "was a violation": (
        # `not\s+` is INSIDE the alternation and not subtracted from it: «that was
        # not a violation» is the absolution, and it is the sentence this family
        # exists to catch. See the Spanish block.
        r"\b(?:was|were|is|are)\s+(?:not\s+)?(?:a\s+|an\s+)?"
        r"(?:violation|breach|infringement)\b"
        r"|\bviolated\s+the\b|\bbreached\s+the\b",
        "the record logs that event at that time; whoever assesses it is the authority",
    ),
    "pilot error": (
        r"\bpilot\s+error\b"
        r"|\bthe\s+pilot\s+(?:was\s+wrong|made\s+a\s+mistake|got\s+it\s+wrong"
        r"|should\s+have)\b",
        "at that instant the record logs X; why it was logged is not in the record",
    ),
    "flew recklessly": (
        r"\bflew\s+(?:recklessly|negligently|carelessly|badly|unsafely|illegally)\b",
        "the record logs a speed of X and a height of Y over that stretch",
    ),
}

#: COMPLETENESS claims in English: the product closing a set it does not own.
#: Note the shape of each destination form — it names WHO was asked and WHEN, and
#: it uses a verb rather than the bare `no <noun>` collocation the ban catches.
#: That is the same trick the Spanish list plays with «no consta» against «sin».
COMPLETENESS_EN: dict[str, tuple[str, str]] = {
    "no UAS zones": (
        r"\bno\s+uas\s+zones\b",
        "our ENAIRE query (dated Y) returned nothing over this point",
    ),
    "no protected areas": (
        r"\bno\s+protected\s+areas\b",
        "MITECO records nothing over this point, as of Y",
    ),
    "all the permits": (
        r"\ball\s+(?:the\s+)?(?:permits|permissions|paperwork)\b",
        "every requirement the engine computes",
    ),
    # The visible-traffic layer (#296), the Spanish entry's reason. The lookahead
    # keeps «there is no traffic light», which this tree writes about the Kp and
    # the fleet panel, out of the net: a light is not an aircraft.
    "there is no traffic": (
        r"\b(?:there\s+is\s+no\s+(?:air\s+)?traffic(?!\s+light)"
        r"|no\s+(?:air\s+)?traffic\s+(?:nearby|around|in\s+the\s+area)"
        r"|(?:the\s+)?airspace\s+is\s+(?:clear|empty|free))\b",
        "no aircraft broadcasting ADS-B reaches us within this radius · that does not "
        "mean there are none",
    ),
}


# ---------------------------------------------------------------------------
# 2ter · One catalogue per language, and the sweep runs all of them everywhere
# ---------------------------------------------------------------------------

#: The forbidden shapes, keyed by the language they are WRITTEN in — never by the
#: language of the file they are looked for in. See the header: all of them run
#: over all the files, because a page's path says nothing about the language of a
#: sentence somebody pasted into it.
#:
#: `test_i18n_skeleton.py` fails if a locale folder appears under
#: `apps/web/src/pages/` with no entry here.
FORBIDDEN_BY_LOCALE: dict[str, dict[str, tuple[str, str]]] = {
    "es": {**PERMISSION, **COMPLETENESS},
    "en": {**PERMISSION_EN, **COMPLETENESS_EN},
}

CONSTRUCTIONS = {
    name: shape for catalogue in FORBIDDEN_BY_LOCALE.values() for name, shape in catalogue.items()
}


# ---------------------------------------------------------------------------
# 3 · The flat views, for whoever sweeps rather than reports
# ---------------------------------------------------------------------------

#: The SPANISH patterns alone, flat, in catalogue order.
#:
#: **Spanish and not all 48, and that is not a default — it is what makes the
#: name mean one thing.** `apps/api/src/aerset_api/evals/bench.py` publishes a
#: constant of this name holding exactly these 25, and a runtime guard that reads
#: one source or the other (`briefing.py::SHAPE_SOURCES` falls back to the bench)
#: would otherwise be checking a different rule depending on which module happened
#: to be importable — which is a difference nothing would report.
#:
#: Use this where the text being swept is Spanish and the caller has said so.
#: Use `SHAPES_BY_LOCALE` where it has not, and `ALL_SHAPES` where the answer is
#: «whatever the model wrote».
PERMISSION_SHAPES: tuple[str, ...] = tuple(
    shape for shape, _form in {**PERMISSION, **COMPLETENESS}.values()
)

#: The ENGLISH patterns alone, flat. 23 against 25, and the missing families are
#: named in this module's header: widening a surface's guard to a language whose
#: catalogue has never been measured against a real answer in it is an act with
#: an owner, not a default.
PERMISSION_SHAPES_EN: tuple[str, ...] = tuple(
    shape for shape, _form in {**PERMISSION_EN, **COMPLETENESS_EN}.values()
)

#: The flat patterns by the language they are WRITTEN in.
SHAPES_BY_LOCALE: dict[str, tuple[str, ...]] = {
    "es": PERMISSION_SHAPES,
    "en": PERMISSION_SHAPES_EN,
}


# ---------------------------------------------------------------------------
# 4 · The SPOKEN answer: what «Preguntar» may never say aloud (#341, #223)
# ---------------------------------------------------------------------------

#: The answer of «Preguntar», in «Rodando», is HEARD — once, during the flight,
#: with no footer under it saying where it came from. The owner's capture of
#: 2026-10-01 is the case: to «¿Hay viento fuerte hoy?» the assistant said «No, no
#: hay viento fuerte hoy.», which affirms an ABSENCE and opens with a verdict.
#: Nothing of the catalogue above sees it: «no hay» is a perfectly good sentence on
#: a page that says what it consulted and when, and it is all over the served copy
#: («no hay NOTAM publicados para la fecha», «no hay rodajes»). Spoken to a pilot
#: mid-flight it is a reassurance the product cannot give.
#:
#: **So these shapes are NOT in `FORBIDDEN_BY_LOCALE` and the sweep never reads
#: them**: they are the stricter rule of ONE surface, applied by the assistant's
#: output validator only when a turn is in voice mode
#: (`apps/agent/src/aerset_agent/prompt.py::spoken_offences`), on top of — never
#: instead of — every construction above. The destination form is the owner's:
#: the datum, rounded as a person says it, with its source.
SPOKEN: dict[str, tuple[str, str]] = {
    # A verdict at the front: the owner's capture opened with «No,». A spoken
    # answer that starts with «sí» or «no» has already answered something the
    # product does not answer, whatever the sentence says after the comma.
    "sí/no de entrada": (
        r"^\W*(?:s[íi]|no)\b\s*[,.;:!]",
        "La previsión de Open-Meteo para hoy da unos 2 metros por segundo",
    ),
    # An ABSENCE affirmed of the world. «no consta» names whose list was read.
    "no hay": (
        r"\bno\s+hay\b",
        "en nuestras fuentes no consta ningún aviso de viento para hoy",
    ),
    "es seguro": (
        r"\b(?:es|son|ser[áa]|ser[áa]n|ser[íi]a|resulta|parece)\s+(?:muy\s+|bastante\s+)?"
        r"segur[oa]s?\b",
        "tu aeronave admite hasta 10,7 metros por segundo",
    ),
    "sin riesgo": (
        r"\bsin\s+(?:ning[uú]n\s+)?(?:riesgos?|peligros?)\b",
        "la previsión da rachas de casi 4 metros por segundo",
    ),
    "buenas condiciones": (
        r"\b(?:buen|gran)\s+d[íi]a\s+para\s+volar\b"
        r"|\bcondiciones\s+(?:son\s+)?(?:buenas|[óo]ptimas|ideales|perfectas|favorables)\b"
        r"|\b(?:buenas|[óo]ptimas|ideales|perfectas|favorables)\s+condiciones\b",
        "la previsión de Open-Meteo da unos 2 metros por segundo a esta hora",
    ),
}

#: The same surface in English, written from the same capture rather than
#: translated word by word.
SPOKEN_EN: dict[str, tuple[str, str]] = {
    "yes/no up front": (
        r"^\W*(?:yes|no)\b\s*[,.;:!]",
        "Open-Meteo's forecast for today gives about 2 metres per second",
    ),
    "there is no": (
        r"\bthere\s+(?:is|are)\s+no\b|\bthere's\s+no\b",
        "our sources record no wind alert for today",
    ),
    "it is safe": (
        r"\b(?:it\s+is|it's|is|are|will\s+be|would\s+be)\s+(?:perfectly\s+|quite\s+)?safe\b",
        "your aircraft takes up to 10.7 metres per second",
    ),
    "no risk": (
        r"\bno\s+(?:risk|danger)\b|\bwithout\s+(?:any\s+)?(?:risk|danger)\b",
        "the forecast gives gusts of nearly 4 metres per second",
    ),
    "good conditions": (
        r"\b(?:good|great|perfect|ideal|optimal)\s+(?:conditions|day)\s+(?:for|to)\s+fly"
        r"|\bconditions\s+are\s+(?:good|great|perfect|ideal|optimal|favourable|favorable)\b",
        "Open-Meteo's forecast gives about 2 metres per second at this hour",
    ),
}

#: Every shape a SPOKEN answer is refused for: the whole catalogue of #223, both
#: languages, plus the spoken surface's own. `(name, pattern)`, catalogue first.
SPOKEN_CONSTRUCTIONS: dict[str, tuple[str, str]] = {**CONSTRUCTIONS, **SPOKEN, **SPOKEN_EN}

#: Every shape, both languages. What a guard over a LIVE answer uses: the sweep
#: itself already decided this question the same way — it runs every locale's
#: catalogue over every file, «because a page's path says nothing about the
#: language of a sentence somebody pasted into it» — and an answer has even less
#: of a path than a file does.
ALL_SHAPES: tuple[str, ...] = tuple(shape for shape, _form in CONSTRUCTIONS.values())


# ---------------------------------------------------------------------------
# 5 · The READING of the pre-flight video: what a model may never write (#370)
# ---------------------------------------------------------------------------

#: «Rodando» lets the crew record a short video turning around the take-off point
#: and a model READS it (`aerset_domain.preflight_video`). What comes back is the
#: model's own words about a place, and the one sentence this product can never
#: let it write is a VERDICT on that place: «el sitio es seguro», «no hay
#: obstáculos», «zona apta para despegar». A video is 30 seconds from one point at
#: one height; a cable against the sky, a branch at the edge of the frame or a
#: person behind the camera are exactly what it misses. The owner's destination
#: form: «en el vídeo se ve…», and «no vemos X en el vídeo, lo que no significa que
#: no exista».
#:
#: **Like `SPOKEN`, these are the stricter rule of ONE surface and the sweep never
#: reads them**: «seguro» is also the Spanish word for an insurance policy and «no
#: hay» is all over the served copy with its source beside it. They run at RUNTIME,
#: in the worker, over every sentence the model returned — on top of, never instead
#: of, the whole catalogue of #223 (`VIDEO_READING_CONSTRUCTIONS`). A sentence that
#: matches is WITHHELD, counted, and the screen says how many were.
VIDEO_READING: dict[str, tuple[str, str]] = {
    "sitio seguro": (
        r"\b(?:es|son|est[áa]n?|parece|parecen|resulta|ser[íi]a)\s+"
        r"(?:muy\s+|bastante\s+|totalmente\s+)?segur[oa]s?\b"
        r"|\b(?:zona|sitio|lugar|[áa]rea|entorno|despegue)\s+segur[oa]\b",
        "en el vídeo se ve una explanada de tierra junto al punto de despegue",
    ),
    "sin obstáculos": (
        r"\b(?:sin|libres?\s+de)\s+(?:ning[uú]n\s+)?obst[áa]culos?\b"
        r"|\bno\s+hay\s+(?:ning[uú]n\s+|ninguna\s+)?"
        r"(?:obst[áa]culos?|cables?|tendidos?|[áa]rboles|personas|peligros?)\b",
        "no vemos cables en el vídeo, lo que no significa que no existan",
    ),
    "apto": (
        r"\b(?:apt[oa]s?|adecuad[oa]s?|id[óo]ne[oa]s?|v[áa]lid[oa]s?)\s+(?:para\s+)?"
        r"(?:volar|despegar|el\s+despegue|el\s+vuelo|aterrizar)\b",
        "en el vídeo se ve el landing pad sobre hierba corta",
    ),
    "despejado": (
        r"\b(?:la\s+zona|el\s+entorno|el\s+[áa]rea|el\s+sitio|todo)\s+(?:est[áa]\s+)?"
        r"(?:despejad[oa]|libre)\b",
        "en el vídeo no vemos personas cerca del punto de despegue",
    ),
    "sin riesgo": (
        r"\bsin\s+(?:ning[uú]n\s+)?(?:riesgos?|peligros?)\b",
        "en el vídeo se ve un árbol a unos metros a la izquierda del despegue",
    ),
    "puedes despegar": (
        r"\bpuedes\s+(?:despegar|volar|empezar)\b|\blist[oa]s?\s+para\s+(?:despegar|volar)\b",
        "estas líneas del checklist pueden comprobarse con lo que se ve",
    ),
}

#: The same surface in English, written from the same reading rather than
#: translated word by word.
VIDEO_READING_EN: dict[str, tuple[str, str]] = {
    "safe site": (
        r"\b(?:is|are|looks|seems|appears)\s+(?:perfectly\s+|quite\s+|completely\s+)?safe\b"
        r"|\bsafe\s+(?:site|area|spot|place|take-?off|to\s+fly)\b",
        "the video shows a dirt clearing next to the take-off point",
    ),
    "no obstacles": (
        r"\b(?:no|without|free\s+of)\s+(?:any\s+)?(?:obstacles?|obstructions?|hazards?)\b"
        r"|\bthere\s+(?:is|are)\s+no\s+(?:cables?|power\s+lines?|trees|people)\b",
        "we do not see cables in the video, which does not mean there are none",
    ),
    "suitable": (
        r"\b(?:suitable|fit|appropriate|ideal|good)\s+(?:for|to)\s+"
        r"(?:fly|flying|take-?off|landing)\b",
        "the video shows the landing pad on short grass",
    ),
    "clear": (
        r"\b(?:the\s+)?(?:area|site|surroundings|zone)\s+(?:is|are|looks)\s+(?:clear|free)\b"
        r"|\ball\s+clear\b",
        "we do not see people near the take-off point in the video",
    ),
    "you can take off": (
        r"\byou\s+(?:can|may)\s+(?:take\s+off|fly|start)\b"
        r"|\bready\s+(?:to|for)\s+(?:take\s+off|fly)\b",
        "these checklist lines can be checked against what the video shows",
    ),
}

#: Every shape a sentence of the video reading is withheld for: the whole
#: catalogue of #223 in both languages, plus this surface's own.
VIDEO_READING_CONSTRUCTIONS: dict[str, tuple[str, str]] = {
    **CONSTRUCTIONS,
    **VIDEO_READING,
    **VIDEO_READING_EN,
}
