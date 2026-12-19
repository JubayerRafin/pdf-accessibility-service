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
