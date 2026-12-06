# SPDX-License-Identifier: AGPL-3.0-or-later
"""The identity data of the MIR filing: what looks wrong, and why.

## Nothing in here stops a save. Nothing.

Not the DNI, not the NIE, not the NIF. Every function in this module returns a
text or `None`; none raises, none is called from a Pydantic validation and none
decides whether a row gets written. It is deliberate and it comes from having
suffered it: **a check digit says something does not add up, not WHAT does not
add up.** If somebody mistypes one figure of their NIE, the algorithm points at
the letter — and the letter was right. The result is a screen calling a document
false while the person has it in front of them and it is correct.

Where the cost of the error is, which is what decides the policy:

- **False negative** (something wrong that gets saved): the Ministry sends it
  back, it gets corrected and re-filed. Annoying.
- **False positive** (something right that gets refused): that person cannot use
  the platform, and in a compliance tool somebody we will not let save their own
  data is somebody who goes back to filling the Ministry's form by hand — that
  is, exactly what we came to take away.

That is why the warning of a check digit can be blunt, but the last word belongs
to the person.

## And warning well is not warning about everything

`check_operator()` returns **at most one warning per field**. Four warnings at
once are zero warnings: nobody reads them and by the fifth day not even the ones
that matter get looked at. When a field can fail in several ways, the most
actionable one is chosen and the rest are kept quiet.

## What has an algorithm and what does not

Only the DNI, the NIE and the NIF carry a control character, and there the check
is exact. The rest —passport, email, phone, postcode— is shape, and the text of
the warning says so: implying we have *verified* a passport would be lying with
our logo on it.

The interesting exception is the **cross of the postcode against the province**.
It checks no algorithm at all and it is, by a distance, what finds the most real
typos: `39012` is Cantabria, and if the field beside it says something else, one
of the two is wrong.

It lives in `shared-domain` for the same reason as `entitlements.py`: the API
warns on save and the form repeats the warning next to the field. Two copies of
these rules would be two products disagreeing about the same person's document.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass

# ────────────────────────────────────────────────────────────── the result ──


@dataclass(frozen=True)
class Advisory:
    """A datum that looks wrong and the sentence shown to whoever typed it.

    There is no level and no severity on purpose: everything that comes out of
    here weighs the same —it informs— and a scale would invite something to block
    one day.
    """

    #: The field's `id` in `/studio/mir`, which is also the name of the column in
    #: `tenant_settings`. It is what lets the warning be painted beside it.
    field: str
    #: What has been detected and what to look at. A person reads it, not a log.
    message: str


# ──────────────────────────────────────────────────────────── DNI, NIE, NIF ──

#: The 23 letters, in the order the modulo-23 remainder indexes them. It is not
#: an alphabet: I, Ñ, O and U are missing precisely so they cannot be confused
#: with 1 and 0.
CONTROL_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"

#: In the NIE the initial takes the place of a digit before the modulo is applied.
_NIE_INITIAL = {"X": "0", "Y": "1", "Z": "2"}

_RE_DNI = re.compile(r"^(\d{8})([A-Z])$")
_RE_NIE = re.compile(r"^([XYZ])(\d{7})([A-Z])$")
_RE_NIF = re.compile(r"^([A-Z])(\d{7})([0-9A-Z])$")

#: What is tolerated while typing: dots, dashes and spaces are surplus in every
#: form of the document, so they are stripped before anything is looked at.
_SEPARATORS = re.compile(r"[\s.\-/]")


def _clean(value: str) -> str:
    return _SEPARATORS.sub("", value).strip().upper()


def control_letter(eight_digits: str) -> str:
    """The letter that corresponds to eight digits. A total function: the caller
    has already checked the shape."""
    return CONTROL_LETTERS[int(eight_digits) % 23]


#: The sentence that appears in EVERY check-digit warning, and the reason this
#: module exists. The algorithm can only say «the letter does not match», so the
#: warning has to dismantle that conclusion before the reader is left staring at
#: the letter —which is almost never what is wrong—.
_CHECKS_BOTH = (
    "Revisa los dos: la comprobación señala siempre la letra, pero lo que suele "
    "estar mal es una cifra."
)


def check_dni(value: str) -> str | None:
    """DNI: eight figures and the letter that comes out of them."""
    matched = _RE_DNI.match(_clean(value))
    if not matched:
        return "Un DNI son ocho cifras y una letra al final."
    digitos, letra = matched.groups()
    if letra != control_letter(digitos):
        return f"La letra no corresponde a estas cifras. {_CHECKS_BOTH}"
    return None


def check_nie(value: str) -> str | None:
    """NIE: the initial counts as a digit and from there on it is a DNI."""
    matched = _RE_NIE.match(_clean(value))
    if not matched:
        return "Un NIE empieza por X, Y o Z, sigue con siete cifras y termina en letra."
    inicial, digitos, letra = matched.groups()
    if letra != control_letter(_NIE_INITIAL[inicial] + digitos):
        return f"La letra no corresponde a este número. {_CHECKS_BOTH}"
    return None


#: NIF initials whose control is a DIGIT, and the ones whose control is a LETTER.
#: They are documented and are NOT used to demand one or the other: the character
#: that matches either of the two forms is accepted.
#:
#: This is the NIF's extra twist and where valid companies get refused. This table
#: changes when the tax office adds a type of entity, and the day it goes stale,
#: enforcing it would turn a correct NIF into an error — which is precisely the
#: false positive this module cannot afford. The control character is already the
#: strong signal; the type of entity only explains why there are two forms.
NIF_CONTROL_DIGIT = frozenset("ABEH")
NIF_CONTROL_LETTER = frozenset("KNPQRSW")
NIF_CONTROL_EITHER = frozenset("CDFGJLMUV")

#: The check digit is written as a letter with this correspondence.
_NIF_LETTERS = "JABCDEFGHI"


def nif_control(seven_digits: str) -> tuple[str, str]:
    """The two spellings of a NIF's control: (digit, letter).

    Odd positions are doubled and their figures added up; even ones go as they
    are. Checked against real public NIFs (A28015865, A15075062, A78374725,
    G28029643, Q2826000H, W0184081H).
    """
    total = 0
    for posicion, caracter in enumerate(seven_digits):
        digit_char = int(caracter)
        if posicion % 2 == 0:
            doble = digit_char * 2
            total += doble // 10 + doble % 10
        else:
            total += digit_char
    digit = (10 - total % 10) % 10
    return str(digit), _NIF_LETTERS[digit]


def check_nif(value: str) -> str | None:
    """Entity NIF. A DNI written here is checked as a DNI.

    Somebody working as a sole trader has the type «NIF» in front of them and
    their DNI in hand, and choosing it is not a mistake of theirs: in Spain a
    natural person's NIF IS their DNI. Checking it with the company algorithm
    would produce a false warning about a perfect document.
    """
    cleaned = _clean(value)
    if _RE_DNI.match(cleaned):
        return check_dni(cleaned)
    if _RE_NIE.match(cleaned):
        return check_nie(cleaned)
    matched = _RE_NIF.match(cleaned)
    if not matched:
        return "Un NIF son nueve caracteres: una letra, siete cifras y el carácter de control."
    _inicial, digitos, control = matched.groups()
    if control not in nif_control(digitos):
        return (
            "El carácter de control no corresponde a estas cifras. Revisa el número "
            "entero, no solo el último carácter."
        )
    return None


# ────────────────────────────────────────────────────────────────── passport ──

#: The only thing that can be asserted about any passport: alphanumeric and of a
#: reasonable length. The margin is wide on purpose, because here the expensive
#: error is leaving a foreign operator out over a format we do not know.
#:
#: The Spanish passport —three letters and six figures— fits entirely inside
#: this, so checking it separately would not find one extra typo: it would only
#: give an appearance of rigour, which is exactly what this field cannot feign.
_RE_POSSIBLE_PASSPORT = re.compile(r"^[A-Z0-9]{5,15}$")


def check_passport(value: str) -> str | None:
    """ONLY the shape, and the text cannot pretend otherwise.

    There is no public check digit that can be verified offline: the ones that
    exist live in the machine-readable zone, not in the bare number. So this does
    not verify a passport and the warning does not insinuate that it does.
    """
    if _RE_POSSIBLE_PASSPORT.match(_clean(value)):
        return None
    return (
        "De un pasaporte solo miramos la forma —no hay manera de comprobarlo sin "
        "conexión— y esta no la tiene: letras y cifras, sin espacios ni signos."
    )


# ─────────────────────────────────────────────── the document, by its type ──

#: The values of the «Tipo doc.» dropdown in `/studio/mir`.
DOCUMENT_TYPES = ("DNI", "NIE", "NIF", "PAS", "OTRO")


def check_document(kind: str | None, number: str | None) -> str | None:
    """The warning of the «Documento» field, once the type has picked the algorithm.

    With the type unchosen it is deduced from the shape: a typo in a DNI is one
    even if the dropdown is half filled in. If it does not look like anything
    known it stays quiet, because then anything we said would be made up.

    `OTRO` is never checked: it is literally «a document we do not know which one
    it is».
    """
    if not number or not number.strip():
        return None
    cleaned = _clean(number)
    declared = (kind or "").strip().upper()

    if declared == "OTRO":
        return None
    if declared == "PAS":
        return check_passport(cleaned)
    if declared == "DNI":
        # A badly chosen type is more actionable than the check digit, and only
        # one warning fits: the type is what gets said, and the control is left
        # for when the dropdown is set.
        if _RE_NIE.match(cleaned):
            return "Esto tiene forma de NIE y el tipo dice DNI. Cambia uno de los dos."
        return check_dni(cleaned)
    if declared == "NIE":
        if _RE_DNI.match(cleaned):
            return "Esto tiene forma de DNI y el tipo dice NIE. Cambia uno de los dos."
        return check_nie(cleaned)
    if declared == "NIF":
        return check_nif(cleaned)

    # With no declared type: we only speak about what we recognise for certain.
    if _RE_DNI.match(cleaned):
        return check_dni(cleaned)
    if _RE_NIE.match(cleaned):
        return check_nie(cleaned)
    if _RE_NIF.match(cleaned):
        return check_nif(cleaned)
    return None


# ──────────────────────────────────────────────────────────────────── email ──

#: A short check, and short on purpose.
#:
#: The «definitive» expressions doing the rounds out there refuse perfectly valid
#: addresses, and every one of those is somebody who cannot save their email. One
#: at sign, something before it, something after it and a dot in the domain cover
#: practically every real keyboard typo, which is what is here.
#:
#: The only thing that really validates an email is sending one, and we already
#: do that for other things.
_RE_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")


def check_email(value: str) -> str | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    if " " in cleaned:
        return "Hay un espacio dentro de la dirección."
    if cleaned.count("@") != 1:
        return "Una dirección de correo lleva una arroba, y solo una."
    if _RE_EMAIL.match(cleaned):
        return None
    return (
        "Esta dirección no tiene la forma de un correo: algo delante de la arroba, "
        "algo detrás y un punto en el dominio."
    )


# ──────────────────────────────────────────────────────────────────── phone ──

#: Spanish numbers: nine figures, and the first says which type it is.
_MOBILE = ("6", "7")
_LANDLINE = ("8", "9")

_ES_PREFIXES = ("+34", "0034", "34")


def check_phone(value: str) -> str | None:
    """Only the SPANISH ones are checked, and there has to be a way out.

    Outside Spain each country's rules are needed —a library along the lines of
    `libphonenumber`, which weighs several megabytes— and a contact field does
    not justify that weight. So a number with another country's international
    prefix gets no warning at all, and the warning for one without a prefix
    EXPLAINS how to declare that it is foreign. A warning you cannot get out of
    is a block under another name.
    """
    cleaned = _SEPARATORS.sub("", value).strip()
    if not cleaned:
        return None

    international = cleaned.startswith("+") or cleaned.startswith("00")
    body = cleaned
    spanish = not international
    for prefix in _ES_PREFIXES:
        if body.startswith(prefix) and len(body) > len(prefix):
            body = body[len(prefix) :]
            spanish = True
            break
    if international and not spanish:
        # Another country. We do not know its rules and we are not going to
        # pretend we do.
        return None

    if not body.isdigit():
        return "El teléfono solo lleva cifras, y el prefijo +34 delante si lo pones."
    if len(body) != 9:
        return (
            f"En España los teléfonos son nueve cifras y aquí hay {len(body)}. Si es "
            "de otro país, ponle su prefijo (+33, +351…) y dejamos de comprobarlo."
        )
    if body[0] not in _MOBILE + _LANDLINE:
        return (
            f"En España los números empiezan por 6 o 7 (móvil) y 8 o 9 (fijo), y este "
            f"empieza por {body[0]}."
        )
    return None


# ───────────────────────────────────────────────── postcode against province ──

#: The first two figures of the postcode are the province, from 01 to 52.
#:
#: The FIRST name of each entry is the one written into the warning; the rest are
#: the forms the datum can arrive in —the co-official one, the lifelong Spanish
#: one, the one in the Ministry's dropdown—. A missing alias does not produce a
#: false warning, because what is not recognised stays quiet; what it does is
#: stop finding the error that really was there.
PROVINCES: dict[str, tuple[str, ...]] = {
    "01": ("Álava", "Araba", "Araba/Álava"),
    "02": ("Albacete",),
    "03": ("Alicante", "Alacant", "Alicante/Alacant"),
    "04": ("Almería",),
    "05": ("Ávila",),
    "06": ("Badajoz",),
    "07": ("Illes Balears", "Baleares", "Islas Baleares", "Balears"),
    "08": ("Barcelona",),
    "09": ("Burgos",),
    "10": ("Cáceres",),
    "11": ("Cádiz",),
    "12": ("Castellón", "Castelló", "Castellón/Castelló"),
    "13": ("Ciudad Real",),
    "14": ("Córdoba",),
    "15": ("A Coruña", "La Coruña", "Coruña"),
    "16": ("Cuenca",),
    "17": ("Girona", "Gerona"),
    "18": ("Granada",),
    "19": ("Guadalajara",),
    "20": ("Gipuzkoa", "Guipúzcoa"),
    "21": ("Huelva",),
    "22": ("Huesca",),
    "23": ("Jaén",),
    "24": ("León",),
    "25": ("Lleida", "Lérida"),
    "26": ("La Rioja", "Rioja"),
    "27": ("Lugo",),
    "28": ("Madrid", "Comunidad de Madrid"),
    "29": ("Málaga",),
    "30": ("Murcia", "Región de Murcia"),
    "31": ("Navarra", "Nafarroa"),
    "32": ("Ourense", "Orense"),
    "33": ("Asturias", "Principado de Asturias"),
    "34": ("Palencia",),
    "35": ("Las Palmas", "Palmas"),
    "36": ("Pontevedra",),
    "37": ("Salamanca",),
    "38": ("Santa Cruz de Tenerife", "Tenerife"),
    "39": ("Cantabria",),
    "40": ("Segovia",),
    "41": ("Sevilla",),
    "42": ("Soria",),
    "43": ("Tarragona",),
    "44": ("Teruel",),
    "45": ("Toledo",),
    "46": ("Valencia", "València", "Valencia/València"),
    "47": ("Valladolid",),
    "48": ("Bizkaia", "Vizcaya"),
    "49": ("Zamora",),
    "50": ("Zaragoza",),
    "51": ("Ceuta",),
    "52": ("Melilla",),
}


def _normalise(text: str) -> str:
    """No accents, no capitals and nothing that is not a letter or a figure.

    «A Coruña», «a coruna» and «A CORUÑA.» are the same province, and whoever
    types has no reason to hit the exact form of the Ministry's dropdown.
    """
    decomposed = unicodedata.normalize("NFD", text)
    without_accents = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
    return "".join(c for c in without_accents.lower() if c.isalnum())


_PROVINCE_INDEX: dict[str, str] = {
    _normalise(name): code for code, names in PROVINCES.items() for name in names
}

_RE_POSTCODE = re.compile(r"^\d{5}$")


def province_code(name: str | None) -> str | None:
    """The two-figure code, or `None` if we do not recognise the name.

    `None` is NOT an error: it means we do not know, and nothing gets warned
    about on that.
    """
    if not name:
        return None
    return _PROVINCE_INDEX.get(_normalise(name))


def province_name(code: str) -> str | None:
    """The canonical name of a code, which is the first one on the list."""
    names = PROVINCES.get(code)
    return names[0] if names else None


def check_postcode(value: str) -> str | None:
    cleaned = _SEPARATORS.sub("", value).strip()
    if not cleaned:
        return None
    if not _RE_POSTCODE.match(cleaned):
        return (
            "El código postal son cinco cifras. Ojo con el cero de delante: "
            "Barcelona es 08001, no 8001."
        )
    if cleaned[:2] not in PROVINCES:
        return (
            f"Las dos primeras cifras son la provincia, del 01 al 52, y «{cleaned[:2]}» no existe."
        )
    return None


def check_postcode_against_province(postcode: str | None, province: str | None) -> str | None:
    """The cross: the cheapest of the lot and what finds the most typos.

    Neither field has a check digit, but together they check themselves. The
    warning names BOTH and picks no culprit — there is no way to know which of
    the two was mistyped, and pointing at the wrong one sends somebody off to
    correct the datum that was right.
    """
    if not postcode or not province:
        return None
    cleaned = _SEPARATORS.sub("", postcode).strip()
    if not _RE_POSTCODE.match(cleaned):
        return None
    postcode_prefix = cleaned[:2]
    province_prefix = province_code(province)
    if province_prefix is None or postcode_prefix not in PROVINCES:
        return None
    if postcode_prefix == province_prefix:
        return None
    return (
        f"El código postal {cleaned} es de {province_name(postcode_prefix)} y en "
        f"Provincia pone «{province.strip()}». Uno de los dos está mal: mira cuál."
    )


# ────────────────────────────────────── operator registration number — PENDING ──
#
# **Unchecked, and on purpose.**
#
# The question was whether the UAS operator identifier carries a control
# character at the end that can be recomputed offline. Checked against the
# corpus, on 2026-08-10:
#
# - **Regulation (EU) 2019/947, article 14.6** (consolidated, ES): Member States
#   issue «un número de registro digital único» which «se establecerá sobre la
#   base de normas que promuevan la interoperabilidad». It defines no format and
#   mentions no control character.
# - **Regulation (EU) 2019/945, annex, part 6**: it does speak of a «control de
#   coherencia», but over «la cadena completa suministrada al operador» — that
#   is, the number PLUS the «código de verificación proporcionado por el Estado
#   miembro durante el proceso de registro». That code is a separate part the
#   operator does not publish, and the algorithm is not in the text.
#
# In other words: there is a control, but it is computed over something we do not
# have and with an algorithm these two sources do not publish. Implementing it
# from memory would refuse legitimate numbers, which is worse than checking
# nothing.
#
# It stays pending a source that publishes the algorithm (the AMC/GM of article
# 14.6 in EASA's Easy Access Rules). Until then `op_registration_number` gets no
# warning at all.


# ───────────────────────────────────────────────── all together, for the API ──

#: Which field is checked with what, in the order they are read on screen. The
#: document type is not checked on its own: it is used to pick the number's
#: algorithm, and the warning always hangs off the number, which is where it gets
#: corrected.
_DOCUMENT_FIELDS = (
    ("op_doc_type", "op_doc_number"),
    ("pil_doc_type", "pil_doc_number"),
)
_PHONE_FIELDS = ("op_phone", "pil_phone")
_EMAIL_FIELDS = ("pil_email",)


def _text(data: Mapping[str, object], key: str) -> str | None:
    """The value as text, or `None`. The settings arrive with dates and booleans
    inside, and only text fields are looked at here."""
    value = data.get(key)
    if not isinstance(value, str):
        return None
    return value.strip() or None


def check_operator(data: Mapping[str, object]) -> list[Advisory]:
    """Every warning of the MIR sheet. At most one per field.

    `datos` are the operator's settings exactly as they come out of
    `tenant_settings`. An empty field never produces a warning: a missing datum is
    already counted by the «lo que falta» list, and saying both things at once
    about the same gap is repeating oneself.
    """
    warnings: list[Advisory] = []

    for kind_field, number_field in _DOCUMENT_FIELDS:
        message = check_document(_text(data, kind_field), _text(data, number_field))
        if message:
            warnings.append(Advisory(field=number_field, message=message))

    for field in _EMAIL_FIELDS:
        value = _text(data, field)
        message = check_email(value) if value else None
        if message:
            warnings.append(Advisory(field=field, message=message))

    for field in _PHONE_FIELDS:
        value = _text(data, field)
        message = check_phone(value) if value else None
        if message:
            warnings.append(Advisory(field=field, message=message))

    # The postcode: first its own shape and, only if that is right, the cross
    # against the province. Both warnings hang off the same field, and a
    # four-figure postcode is crossed with nothing — what has to be fixed first
    # is the code.
    postcode = _text(data, "op_postal_code")
    if postcode:
        message = check_postcode(postcode) or check_postcode_against_province(
            postcode, _text(data, "op_province")
        )
        if message:
            warnings.append(Advisory(field="op_postal_code", message=message))

    return warnings
