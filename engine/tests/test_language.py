from a11y_engine.pdf.language import guess_language

EN = "The council approved the budget for the new library and the park. " * 4
ES = "El consejo aprobó el presupuesto para la nueva biblioteca y el parque de la ciudad. " * 4
FR = "Le conseil a approuvé le budget pour la nouvelle bibliothèque et le parc de la ville. " * 4
DE = "Der Rat hat den Haushalt für die neue Bibliothek und den Park der Stadt genehmigt. " * 4


def test_latin_languages() -> None:
    assert guess_language(EN).code == "en"
    assert guess_language(ES).code == "es"
    assert guess_language(FR).code == "fr"
    assert guess_language(DE).code == "de"


def test_scripts() -> None:
    assert (
        guess_language("대한민국의 수도는 서울이며 인구가 가장 많은 도시입니다. " * 3).code == "ko"
    )
    assert (
        guess_language("東京は日本の首都です。ここにはたくさんの人が住んでいます。" * 3).code
        == "ja"
    )
    assert guess_language("বাংলাদেশের রাজধানী ঢাকা একটি বড় শহর এবং এখানে অনেক মানুষ থাকে। " * 3).code == "bn"


def test_unsure_returns_none() -> None:
    assert guess_language("") is None
    assert guess_language("12345 67890 ----") is None
    assert (
        guess_language("Lorem ipsum dolor sit amet consectetur adipiscing elit sed do " * 3) is None
    )


def test_choice_between_ocr_languages_for_forms() -> None:
    from a11y_engine.pdf.language import guess_between

    form_en = "CASE FORM CASE NAME: Wanda Robinson COURT: Superior Court DATE FILED: July 23 "
    form_en += "DATE SERVED: August 3 CASE TYPE: Asbestos COUNSEL: Smith Street, Suite 2200"
    form_es = "SOLICITUD DE INSCRIPCIÓN Nombre: Ana Apellidos: Pérez Fecha de nacimiento: "
    form_es += "3/4/1990 Dirección: Calle Mayor 5 Teléfono: 600 Código postal: 28001"
    assert guess_language(form_en) is None and guess_language(form_es) is None
    assert guess_between(form_en, ["en", "es"]).code == "en"
    assert guess_between(form_es, ["en", "es"]).code == "es"
    # low confidence on purpose: a reviewer checks it
    assert guess_between(form_en, ["en", "es"]).confidence < 0.5
    assert guess_between("1234 5678 x y", ["en", "es"]) is None
    assert guess_between(form_en, ["fr"]) is None


def test_reads_as_words() -> None:
    from a11y_engine.pdf.language import reads_as_words

    english = "Name of the employee and the date of the action, as shown on the form. " * 4
    shifted = "".join(chr(ord(c) - 29) if c.isalpha() else c for c in english)
    assert reads_as_words(english) is True
    assert reads_as_words(shifted) is False
    assert reads_as_words("Name") is None  # too little text to tell
    assert reads_as_words("이름과 주소를 적어 주십시오. " * 20) is True
