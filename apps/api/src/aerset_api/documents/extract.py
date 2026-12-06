# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read a certificate and pull out the dates that matter.

Gemini with vision rather than Tesseract: these are photographed and scanned
certificates, often skewed, and a vision model reads them far better without
adding infrastructure — the API already talks to Gemini for the agent.

Four rules, all deliberate:

1. THE RESULT IS A SUGGESTION. Nothing here writes a confirmed date. The row
   keeps `confirmed = false` until a human accepts it, and the UI has to say so.
   Same discipline as the MITECO and ENAIRE lookups: the machine proposes.

2. FAILING IS FINE. If extraction breaks, the document is still stored and
   listed. The document is the point; the dates are a convenience. Blocking an
   upload because a model could not read it would be the wrong trade.

3. ONLY THE FIRST PAGES TRAVEL. Gemini bills OCR PER PAGE, so sending the whole
   file turned «un OCR» into not a price but a range two orders of magnitude
   wide, decided by whatever the user uploaded. See `OCR_MAX_PAGES`. What is
   STORED is still the complete original: the crop does not leave this function.

4. THE KIND COMES OUT OF THIS SAME CALL, NOT OF ANOTHER ONE (issue #82).
   Classifying the paper is one more key of the JSON that was already being
   asked for, so the marginal cost is a few input tokens of the prompt and not
   one new page — and pages are what the provider bills. A second call would
   have doubled the expensive half in order to answer something the model
   already had in front of it. Rule 1 applies to the kind just the same, and
   with more reason: a wrong date is seen on the screen, a wrong kind changes
   what paperwork somebody is required to hold in order to fly.
"""

import io
import json
from dataclasses import dataclass, field

import structlog

from aerset_domain.ai_gateway import GatewayCost, GatewayRoute, cost_of_sdk_response
from aerset_domain.costs import TokenUsage, usage_from_gemini
from aerset_domain.enums import DocumentKind, KindConfidence
from aerset_domain.errors import ModelWithdrawn
from aerset_domain.model_eligibility import call_or_fall_back

log = structlog.get_logger()

#: The name this surface has in `PLAN_MODELS`, in `model_choices` and in the log
#: line of a live retirement. One place, so the three cannot drift apart.
SURFACE = "ocr"

#: What the model may propose as a kind, with the gloss that identifies it on the
#: paper. **The list travels in the prompt and is checked AGAIN on the way back**
#: (`_proposed_kind`): a model returning a value from outside it is treated as if
#: it had not answered, never as a new kind.
#:
#: `OTHER` and `UNCLASSIFIED` are NOT here on purpose. The first is a person's
#: choice («otra autorización») and backs a rule of the catalogue; the second is
#: what WE put when this does not answer. Letting the model pick either would be
#: letting it say «es otra cosa» with high confidence.
PROPOSABLE_KINDS: dict[DocumentKind, str] = {
    DocumentKind.OPERATOR_REGISTRATION: "registro de operador UAS (AESA)",
    DocumentKind.PILOT_TRAINING_A1_A3: "formación de piloto A1/A3, y SOLO A1/A3",
    DocumentKind.PILOT_COMPETENCE_A2: "competencia de piloto A2, y SOLO A2",
    DocumentKind.RADIO_OPERATOR: "certificado de radiofonista / operador de radio",
    DocumentKind.QUALIFICATION: (
        "titulación o certificado de piloto que acredita VARIAS cosas a la vez "
        "(por ejemplo A1/A3 y STS en el mismo papel), o cuyo alcance no consta"
    ),
    DocumentKind.INSURANCE: "seguro de responsabilidad civil (póliza, certificado o IPID)",
    DocumentKind.OPERATIONS_MANUAL: "manual de operaciones",
    DocumentKind.SAFETY_STUDY: "estudio aeronáutico de seguridad",
    DocumentKind.STS_ES_01: "declaración operacional bajo el escenario estándar STS-ES-01",
    DocumentKind.STS_ES_02: "declaración operacional bajo el escenario estándar STS-ES-02",
    DocumentKind.STS_EU_01: "declaración operacional bajo el escenario estándar europeo STS-01",
    DocumentKind.STS_EU_02: "declaración operacional bajo el escenario estándar europeo STS-02",
    DocumentKind.STS_DECLARATION: "declaración operacional cuyo escenario no consta en el papel",
    DocumentKind.MIR_REQUEST: "comunicación o solicitud al Ministerio del Interior",
    DocumentKind.EARO: "autorización o coordinación de zona (EARO, ENAIRE, aeródromo)",
}

_KIND_LIST = "\n".join(f'  "{k.value}"  {gloss}' for k, gloss in PROPOSABLE_KINDS.items())

PROMPT = f"""Eres un asistente que lee documentos de operadores de drones en España
(registro de operador, títulos A1/A3, A2, STS, seguros, declaraciones operacionales).

Extrae SOLO lo que aparezca literalmente en el documento. No deduzcas ni inventes.
Si un campo no aparece, devuélvelo como null.

Responde ÚNICAMENTE con un objeto JSON con estas claves:
  "doc_type"   descripción corta del tipo de documento, tal y como se titula
  "kind"       uno de los valores de la lista de abajo, o null si no lo tienes claro
  "confidence" "HIGH", "MEDIUM" o "LOW": cuánto te fías de "kind"
  "holder"     nombre de la persona o empresa titular
  "issuer"     quién lo emite: la COMPAÑÍA en un seguro, el organismo en lo demás
  "number"     número de documento, póliza o certificado
  "issued_on"  fecha de emisión en formato AAAA-MM-DD
  "expires_on" fecha de caducidad o fin de validez en formato AAAA-MM-DD

Valores admitidos para "kind":
{_KIND_LIST}

Reglas para "kind", en este orden:
- Si el papel acredita VARIAS titulaciones a la vez, es "QUALIFICATION". No elijas
  una de ellas.
- Si es una declaración operacional pero el escenario no aparece escrito, es
  "STS_DECLARATION". No deduzcas el escenario por el tipo de operación.
- Si dudas entre dos valores, o el documento no encaja en ninguno, devuelve null.
  Preferimos preguntar a acertar por casualidad.

Si el documento no indica caducidad, "expires_on" debe ser null: no la calcules."""

# Formats a vision model can actually read. Anything else is stored but skipped.
SUPPORTED = {"application/pdf", "image/jpeg", "image/png", "image/webp", "image/heic"}

#: How many pages of a PDF travel to the model. **TWO.**
#:
#: OCR is billed PER PAGE (see `OCR_TOKENS_PER_PDF_PAGE` in
#: `aerset_domain.costs`), and the plan's cap counts DOCUMENTS: two different
#: units with two orders of magnitude between them. While the whole file
#: travelled, the only brake was the upload's 15 MB —hundreds of pages in a text
#: PDF—, so an operations manual cost tens of times what a certificate cost and
#: the plan's margin depended on what each person uploaded.
#:
#: **The number comes from looking at the real documents of the local
#: environment, not from an intuition.** Where the expiry sits, document by
#: document:
#:
#: | document (real) | pages | where the validity is |
#: |---|---|---|
#: | Registro de operador AESA (`AESAPIPAUAS…_DPI.PDF`) | 1 | p. 1 (2029-07-08) |
#: | Certificado de conocimientos teóricos AESA (`AESASGEE…_DPI.pdf`) | 1 | p. 1 (2027-09-30) |
#: | Seguro de dron — Evidence of Cover | 2 | p. 1 |
#: | Seguro de dron — Quote Schedule | 3 | p. 1 |
#: | Seguro de dron — IPID | 2 | **p. 2** |
#: | Seguro de dron — condicionado general | 24 | none: it is not the paper that expires |
#:
#: With a single page the IPID would be lost, which is the only one of the
#: sample that puts the validity on the second. With three nothing measurable is
#: gained and the cost floor of every reading goes up, which is exactly what
#: this came to fix. If some day a real document turns up with the expiry deeper
#: in, the place where this number goes up is here, and with its row in the table.
OCR_MAX_PAGES = 2


@dataclass
class Extraction:
    status: str  # DONE | FAILED | SKIPPED
    data: dict = field(default_factory=dict)
    #: What the call consumed, so the caller can price it. Empty on SKIPPED
    #: (nothing was sent) and on FAILED (no metadata came back) — and empty is
    #: NOT zero cost, it is an unknown one. Recording zero for a failed call
    #: would state a fact we do not have.
    usage: TokenUsage = field(default_factory=TokenUsage)
    #: The model used, needed to price the tokens against the right table.
    model: str = ""
    #: Pages the PDF had and pages that really were sent. `None` on anything
    #: that is not a PDF and on a PDF that could not be opened — which is
    #: different from zero, just as an empty `usage` is not zero cost. They are
    #: here so the crop can be MEASURED and not merely asserted.
    pages_total: int | None = None
    pages_sent: int | None = None
    #: What the LiteLLM proxy stated this call cost (None without a gateway, #610).
    gateway_cost: GatewayCost | None = None


def _parse_json(text: str) -> dict:
    """Models like to wrap JSON in prose or a fenced block."""
    t = text.strip()
    if "```" in t:
        t = t.split("```")[1].removeprefix("json").strip()
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("sin objeto JSON en la respuesta")
    return json.loads(t[start : end + 1])


#: How the confidence the model declares is read. The prompt asks for the enum's
#: values, and **its Spanish equivalents are accepted as well**: the whole prompt
#: is in Spanish, so a model answering «ALTA» is the predictable thing, and
#: reading that as «it did not say» would send every document of the product to
#: `UNCLASSIFIED` without anything failing. It fails towards the safe side
#: anyway —what is not understood is LOW—, but a product that never gets it
#: right is no use either.
_CONFIANZAS: dict[str, KindConfidence] = {
    KindConfidence.HIGH.value: KindConfidence.HIGH,
    KindConfidence.MEDIUM.value: KindConfidence.MEDIUM,
    KindConfidence.LOW.value: KindConfidence.LOW,
    "ALTA": KindConfidence.HIGH,
    "MEDIA": KindConfidence.MEDIUM,
    "BAJA": KindConfidence.LOW,
}


def _proposed_kind(parsed: dict) -> tuple[str | None, str | None]:
    """The kind the model proposes, or nothing — never anything in between.

    It is checked again against `PROPOSABLE_KINDS` even though the list travelled
    in the prompt: what a model returns is untrusted content, exactly as in the
    chat, and here the price of trusting it is not a broken link but the
    paperwork somebody is required to hold in order to fly.

    With no declared confidence it is read as LOW and not as HIGH: whoever does
    not say how much they trust it has not said «mucho».
    """
    bruto = parsed.get("kind")
    if not isinstance(bruto, str):
        return None, None
    try:
        kind = DocumentKind(bruto.strip().upper())
    except ValueError:
        log.info("document_kind_desconocido", propuesto=bruto[:60])
        return None, None
    if kind not in PROPOSABLE_KINDS:
        log.info("document_kind_no_proponible", propuesto=kind.value)
        return None, None

    declarada = _CONFIANZAS.get(str(parsed.get("confidence") or "").strip().upper())
    return kind.value, (declarada or KindConfidence.LOW).value


def _first_pages(data: bytes) -> tuple[bytes, int | None, int | None]:
    """The first `OCR_MAX_PAGES` pages of a PDF, to SEND them and throw them away.

    Returns `(bytes that travel, pages of the original, pages sent)`.

    Three decisions, and all three matter:

    - **The crop is not stored anywhere.** It comes out of here, it is sent and
      it dies. What is stored is the complete original, because that is where the
      dossier's annexes come from (#107) and a mutilated annex in front of an
      authority is worse than not bringing one.
    - **A PDF that already fits comes back AS IT IS**, without opening and
      rewriting it. Opening and re-serialising a one-page certificate costs CPU
      and risks spoiling something that read perfectly, in exchange for zero
      saving.
    - **Nothing here may bring down an upload.** A PDF that is corrupt,
      encrypted or that pypdf does not understand returns the original: sending
      it whole is worse than not reading it, but the upload failing over the
      crop is much worse still.
    """
    try:
        from pypdf import PdfReader, PdfWriter

        reader = PdfReader(io.BytesIO(data))
        total = len(reader.pages)
        if total <= OCR_MAX_PAGES:
            return data, total, total

        writer = PdfWriter()
        for page in reader.pages[:OCR_MAX_PAGES]:
            writer.add_page(page)
        out = io.BytesIO()
        writer.write(out)
        crop = out.getvalue()
        if not crop:
            # An empty crop is not a saving, it is a document nobody reads.
            return data, total, total
        return crop, total, OCR_MAX_PAGES
    except Exception as exc:
        log.warning("document_trim_failed", error=str(exc)[:200])
        return data, None, None


def _pages_read(total: int | None, sent: int | None) -> dict[str, int]:
    """How many pages were READ out of how many the file has, for the row.

    **No migration, and refusing to write one is the decision.** These two
    numbers fit in `ocr_extracted`, a `jsonb` that already carries what the
    reading says ABOUT ITSELF (`kind_confidence`, the proposed date, the reason
    for a failure). They are exactly that: properties of the READING and not of
    the document — the day `OCR_MAX_PAGES` changes, the same PDF is read
    differently and a column on the document would be asserting something that
    stopped being true. A migration would have cost two nullable columns, an
    impossible backfill (those readings already happened and nobody knows how
    many pages were sent) and a `NOT NULL` question with no good answer, in
    exchange for nothing the `jsonb` does not already give.

    They are omitted when unknown —anything that is not a PDF, and a PDF pypdf
    could not open—: an absent key is «I do not know», and a zero there would
    read as «no page was read», which is a different statement.
    """
    if total is None or sent is None:
        return {}
    return {"pages_total": total, "pages_read": sent}


async def extract_document(
    data: bytes,
    content_type: str | None,
    *,
    api_key: str,
    model: str,
    fallback_model: str | None = None,
    gateway: GatewayRoute | None = None,
) -> Extraction:
    """Best effort. Never raises: the caller stores the document either way.

    Returns the token usage alongside the result so the caller can price it.
    OCR is the second-largest variable cost in the product — larger than the
    assistant, since a scanned licence is a whole image of input tokens — and a
    path that spends money without recording what it spent is a hole in the
    margin nobody can see.

    **`fallback_model` is what a live retirement falls back to** (issue #230):
    the provider answering 404 on the model gets ONE retry with the plan's
    reserve, and `Extraction.model` comes back naming whoever answered — which
    is already what the route bills, so the tariff follows the substitute with
    no change at the call site. Rule 2 above is why a double retirement stays a
    `FAILED` here and not a 503: the upload succeeded, the document is stored,
    and refusing it because a model could not be reached would be the wrong
    trade. What changes is that the reason SAYS the model was withdrawn, instead
    of handing the raw provider dump to somebody who cannot act on it.
    """
    if not api_key and gateway is None:
        return Extraction(status="SKIPPED", data={"reason": "sin GEMINI_API_KEY"})
    if (content_type or "") not in SUPPORTED:
        return Extraction(status="SKIPPED", data={"reason": f"formato no legible: {content_type}"})

    # What TRAVELS, which is not what gets stored. Only PDFs are cropped: a photo
    # is one page by definition and there is nothing to take off it.
    payload, pages_total, pages_sent = data, None, None
    if content_type == "application/pdf":
        payload, pages_total, pages_sent = _first_pages(data)

    answered_with = model
    try:
        from google.genai import types

        from aerset_domain.gemini_sdk import gemini_client

        client = gemini_client(api_key, gateway=gateway)
        resp, answered_with = await call_or_fall_back(
            lambda name: client.aio.models.generate_content(
                model=gateway.model(name) if gateway else name,
                contents=[
                    types.Part.from_bytes(data=payload, mime_type=content_type),
                    PROMPT,
                ],
            ),
            model=model,
            fallback=fallback_model,
            surface=SURFACE,
        )
        parsed = _parse_json(resp.text or "")
        usage = usage_from_gemini(resp.usage_metadata)
        gateway_cost = cost_of_sdk_response(resp) if gateway else None
    except ModelWithdrawn as exc:
        # Both models gone. Same `FAILED` as any other failure — the document is
        # already stored — but the reason is OURS and says what happened, because
        # «404 NOT_FOUND {…}» in the studio tells the one person who reads it
        # nothing they can act on.
        return Extraction(
            status="FAILED",
            data={"reason": str(exc)},
            pages_total=pages_total,
            pages_sent=pages_sent,
        )
    except Exception as exc:
        log.warning("document_extract_failed", error=str(exc))
        # A failed call may still have been billed, but we have no metadata to
        # price it with — recording zero would be a guess, so it stays unknown.
        return Extraction(
            status="FAILED",
            data={"reason": str(exc)[:200]},
            pages_total=pages_total,
            pages_sent=pages_sent,
        )

    # Keep only the keys we asked for, so a chatty model cannot smuggle fields
    # into the row.
    keys = ("doc_type", "holder", "issuer", "number", "issued_on", "expires_on")
    kind, confidence = _proposed_kind(parsed)
    # A crop that yields no date is a DONE with `expires_on` null, not a failure:
    # there are documents that simply do not expire, and the screen has told
    # SKIPPED from FAILED since 8c954d9. Turning it into an error would teach
    # people to ignore errors.
    log.info(
        "document_extract_ok",
        pages_total=pages_total,
        pages_sent=pages_sent,
        input_tokens=usage.input_tokens,
        expires_on=parsed.get("expires_on"),
        kind=kind,
        kind_confidence=confidence,
    )
    return Extraction(
        status="DONE",
        # `kind`/`kind_confidence` go ALWAYS, even when null: «no lo sé» is an
        # answer and it has to be written down on the row, because it is what the
        # screen shows in order to ask somebody to say it.
        #
        # And `pages_total`/`pages_read` with them since review #167 (B1): a
        # 40-page manual whose expiry sits on page 30 was filed as «sin
        # caducidad» and **with not a single mark**, so it would never fire the
        # warning that is the product's central promise. The crop to
        # `OCR_MAX_PAGES` is a good, measured decision; what was missing was
        # saying it. See `_pages_read`.
        data={k: parsed.get(k) for k in keys}
        | {"kind": kind, "kind_confidence": confidence}
        | _pages_read(pages_total, pages_sent),
        usage=usage,
        # Who ANSWERED, not who was asked: a live retirement falls back to the
        # plan's reserve and the route prices this row by this field.
        model=answered_with,
        pages_total=pages_total,
        pages_sent=pages_sent,
        gateway_cost=gateway_cost,
    )
