# SPDX-License-Identifier: AGPL-3.0-or-later
"""The identity warnings of the MIR procedure.

Half of this file checks that NO warning is given. That is deliberate: here the
expensive failure is not letting through a DNI with the wrong letter —the
Ministry sends that back and it gets corrected— but warning about a foreign
passport, a company NIF or a French phone number that are perfectly fine. Each
one of those is somebody looking at their correct document against a screen that
tells them it is not.

And none of these functions raises anything: `test_nothing_ever_raises` pins it,
because the day one of them starts raising, the MIR record stops being saved.
"""

import pytest

from aerset_domain.identity import (
    Advisory,
    check_dni,
    check_document,
    check_email,
    check_nie,
    check_nif,
    check_operator,
    check_passport,
    check_phone,
    check_postcode,
    check_postcode_against_province,
    control_letter,
    nif_control,
)

# ───────────────────────────────────────────────────────────── DNI and NIE ──


def test_a_valid_dni_does_not_warn():
    assert check_dni("12345678Z") is None


def test_the_dni_accepts_how_it_is_typed():
    """Dots, dashes, spaces and lowercase. Nobody writes a DNI the same way
    twice and none of those forms is an error in the document."""
    for written in ("12.345.678-Z", "12345678z", " 12345678 Z "):
        assert check_dni(written) is None, written


def test_a_dni_with_the_letter_changed_warns_about_BOTH():
    """The warning this whole module is named after.

    The algorithm can only point at the letter, and the letter is almost never
    what is wrong. If the text stops at «la letra no es correcta», whoever reads
    it looks at the letter, sees it is right and concludes the broken thing is
    ours.
    """
    message = check_dni("12345678A")
    assert message is not None
    assert "cifra" in message
    assert "los dos" in message.lower()


def test_a_valid_nie_does_not_warn():
    # The three initials, which are three different substitutions (X→0, Y→1, Z→2).
    for nie in ("X1234567L", "Y1234567X", "Z1234567R"):
        assert check_nie(nie) is None, nie


def test_a_nie_with_one_digit_wrong_warns():
    assert check_nie("X1234568L") is not None


def test_the_control_letter_is_the_known_one():
    assert control_letter("12345678") == "Z"
    assert control_letter("00000000") == "T"


# ─────────────────────────────────────────────────────────── company NIF ──


def test_a_company_nif_does_not_warn():
    """Real public NIFs, with both forms of the control character.

    With a DIGIT control: public limited companies (A). With a LETTER control:
    the Q of public bodies and the W of permanent establishments of
    non-residents. Covering only one of the two forms is exactly how a valid
    company gets rejected.
    """
    for nif in ("A28015865", "A15075062", "A78374725", "G28029643", "Q2826000H", "W0184081H"):
        assert check_nif(nif) is None, nif


def test_a_nif_with_the_control_changed_warns():
    message = check_nif("A28015866")
    assert message is not None
    assert "control" in message


def test_the_nif_control_gives_both_spellings():
    assert nif_control("2801586") == ("5", "E")


def test_a_dni_declared_as_a_NIF_does_not_warn():
    """The NIF of a natural person IS their DNI, and the MIR dropdown does not
    tell them apart. Running it through the company algorithm would invent an
    error about a perfect document."""
    assert check_nif("12345678Z") is None
    assert check_document("NIF", "12345678Z") is None


# ──────────────────────────────────────────────────────────────── passport ──


def test_foreign_passports_do_not_warn():
    """What costs the most if done wrong: a foreign operator whom the platform
    tells their passport is not valid."""
    for pasaporte in ("C01X00T47", "123456789", "L898902C3", "AB1234567", "YA0123456"):
        assert check_passport(pasaporte) is None, pasaporte


def test_a_spanish_passport_does_not_warn():
    assert check_passport("AAA123456") is None


def test_a_passport_with_signs_warns_without_pretending_to_verify():
    message = check_passport("AAA¿123456!")
    assert message is not None
    assert "forma" in message
    # Neither «válido», nor «verificado», nor «no existe»: we have checked nothing.
    for palabra in ("verific", "válido", "valido", "no existe"):
        assert palabra not in message.lower()


def test_the_catch_all_document_type_is_never_checked():
    """The VALUE stays Spanish and the NAME does not, and that is one decision.

    Measured on 2026-08-20 (issue #222): `"OTRO"` is DATA on three counts and
    therefore does not move — it is an option of the Ministry's own `<select>`
    (`apps/extension/FIELD-MAP.md`: «select (DNI/NIE/NIF/PAS/OTRO)»), an option of
    the `/studio/mir` dropdown (`DOC_TYPES` in `pages/studio/mir/index.astro`), and
    a value of `tenant_settings.op_doc_type`/`pil_doc_type`, a `varchar(8)` seeded
    by migration 0006 with rows in production. Renaming it would make the extension
    write a value the Ministry's form does not offer.

    The test's NAME is a different thing: an identifier, and the rule for those is
    English. It used to spell the datum out, and it was the ONLY one of the
    repository's ~1.600 test names that quoted a Spanish literal — everywhere else
    the name states the concept and the assertion carries the value, which is
    exactly what happens on the line below, so nothing became harder to find.
    """
    assert check_document("OTRO", "lo que sea 123") is None


def test_a_type_and_a_form_that_do_not_match_say_so():
    assert "NIE" in (check_document("DNI", "X1234567L") or "")
    assert "DNI" in (check_document("NIE", "12345678Z") or "")


# ──────────────────────────────────────────────────────────────────── email ──


def test_normal_emails_do_not_warn():
    for email in (
        "info@example.com",
        "nombre.apellido+etiqueta@sub.example.com",
        "a@b.example",
        "piloto_1@sub.dominio.example",
    ):
        assert check_email(email) is None, email


@pytest.mark.parametrize(
    "email",
    ["sinarroba.es", "dos@@arrobas.es", "sin@dominio", "con espacio@example.com", "@nada.es"],
)
def test_email_typos_warn(email):
    assert check_email(email) is not None


# ────────────────────────────────────────────────────────────────── phone ──


def test_phone_numbers_from_outside_spain_do_not_warn():
    """With no Spanish prefix we check nothing, and it is not laziness: each
    country's rules ask for a several-megabyte library for a contact field."""
    for telefono in ("+33 6 12 34 56 78", "+351 912 345 678", "+1 202 555 0142", "0049 30 123456"):
        assert check_phone(telefono) is None, telefono


def test_valid_spanish_phone_numbers_do_not_warn():
    for telefono in ("600123456", "912345678", "+34 600 12 34 56", "0034 722 111 222"):
        assert check_phone(telefono) is None, telefono


def test_a_short_spanish_phone_number_warns_and_says_how_to_get_out():
    message = check_phone("612345")
    assert message is not None
    # A warning you cannot get out of is a block under another name: the text has
    # to say how to declare that the number is from another country.
    assert "prefijo" in message


def test_a_spanish_phone_number_starting_with_1_warns():
    message = check_phone("112345678")
    assert message is not None
    assert "6" in message and "9" in message


# ────────────────────────────────────────────── postcode and province ──


def test_valid_postcodes_do_not_warn():
    for cp in ("39012", "08001", "01001", "52001"):
        assert check_postcode(cp) is None, cp


def test_a_postcode_without_the_leading_zero_warns():
    message = check_postcode("8001")
    assert message is not None
    assert "cinco cifras" in message


def test_a_province_that_does_not_exist_in_the_postcode_warns():
    assert check_postcode("99012") is not None


def test_a_postcode_and_a_province_that_agree_do_not_warn():
    assert check_postcode_against_province("39012", "Cantabria") is None
    assert check_postcode_against_province("08001", "Barcelona") is None


def test_the_postcode_and_the_province_tolerate_how_it_is_written():
    """No accents, lowercase and with the co-official name: the same province."""
    for province in ("a coruna", "La Coruña", "A CORUÑA"):
        assert check_postcode_against_province("15001", province) is None, province
    assert check_postcode_against_province("48001", "Vizcaya") is None
    assert check_postcode_against_province("46001", "València") is None


def test_the_cross_check_names_BOTH_and_picks_no_culprit():
    """The cheapest check on the list and the one that finds the most typos."""
    message = check_postcode_against_province("39012", "Madrid")
    assert message is not None
    assert "Cantabria" in message and "Madrid" in message


def test_a_province_we_do_not_recognise_does_not_warn():
    """Not knowing is not knowing that it is wrong."""
    assert check_postcode_against_province("39012", "Freedonia") is None


def test_a_malformed_postcode_is_not_cross_checked():
    """First the postcode gets fixed; crossing four digits with a province only
    produces a second warning about the same breakage."""
    assert check_postcode_against_province("8001", "Madrid") is None


# ─────────────────────────────────────────────────────── the whole record ──


def _record(**overrides) -> dict[str, object]:
    """A MIR record with nothing to object to."""
    base: dict[str, object] = {
        "op_doc_type": "NIF",
        "op_doc_number": "A28015865",
        "op_province": "Cantabria",
        "op_postal_code": "39012",
        "op_phone": "942123456",
        "op_registration_number": "ESAxxxxxxxxxxxx",
        "pil_doc_type": "DNI",
        "pil_doc_number": "12345678Z",
        "pil_phone": "+34 600 123 456",
        "pil_email": "piloto@example.com",
    }
    return {**base, **overrides}


def test_a_correct_record_produces_no_warning_at_all():
    assert check_operator(_record()) == []


def test_an_empty_record_produces_no_warning_at_all():
    """That a datum is missing is told by the «lo que falta» list. Saying both
    things about the same gap is repeating oneself."""
    assert check_operator({}) == []
    assert check_operator(dict.fromkeys(_record(), "")) == []


def test_at_most_one_warning_per_field():
    """Four yellow warnings at once are zero warnings."""
    warnings = check_operator(
        _record(
            op_doc_number="A28015866",
            op_postal_code="8001",
            op_province="Madrid",
            op_phone="612",
            pil_doc_number="12345678A",
            pil_email="sin arroba",
        )
    )
    fields = [a.field for a in warnings]
    assert len(fields) == len(set(fields))
    assert set(fields) == {
        "op_doc_number",
        "op_postal_code",
        "op_phone",
        "pil_doc_number",
        "pil_email",
    }


def test_the_operator_registration_number_never_warns():
    """PENDING on purpose: neither 2019/947 nor 2019/945 publishes the control
    algorithm, and checking it from memory would reject legitimate numbers. See
    the module's section with the citations."""
    for value in ("", "ESA", "esto no es un número de registro", "ESAabc123def456g"):
        warnings = check_operator(_record(op_registration_number=value))
        assert all(a.field != "op_registration_number" for a in warnings), value


def test_the_warning_hangs_off_the_field_that_gets_corrected():
    """The document type picks the algorithm, but the warning goes to the
    number: that is where it is typed and where it is fixed."""
    warnings = check_operator(_record(op_doc_type="DNI", op_doc_number="12345678A"))
    assert warnings == [Advisory(field="op_doc_number", message=warnings[0].message)]


def test_nothing_ever_raises():
    """The property that holds up everything else: saving ALWAYS works.

    No check in this module may stop the record being written, and the only way
    one could is by raising.
    """
    junk = ["", " ", "ñ", "\x00\x01", "@@@", "+", "00", "X", "1" * 200, "🙂", "--.--"]
    for value in junk:
        check_dni(value)
        check_nie(value)
        check_nif(value)
        check_passport(value)
        check_email(value)
        check_phone(value)
        check_postcode(value)
        check_postcode_against_province(value, value)
        for kind in (None, "DNI", "NIE", "NIF", "PAS", "OTRO", "lo que sea"):
            check_document(kind, value)
        check_operator(
            {
                "op_doc_type": value,
                "op_doc_number": value,
                "op_province": value,
                "op_postal_code": value,
                "op_phone": value,
                "pil_email": value,
                "pil_insurance_valid_until": None,
            }
        )
