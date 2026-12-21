"""Small, dependency-free language guess for setting /Lang.

It only has to pick the main language of a document, so it uses two signals:
the script of the letters (Hangul, Cyrillic, Bengali ...) and, for Latin text,
counts of very common words. It returns None when it is not sure, because a
wrong /Lang makes a screen reader use the wrong voice, which is worse than none.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_STOPWORDS: dict[str, set[str]] = {
    "en": set(
        [
            "the",
            "and",
            "of",
            "to",
            "in",
            "is",
            "that",
            "for",
            "it",
            "with",
            "as",
            "was",
            "on",
            "are",
            "be",
            "this",
            "by",
            "an",
            "or",
            "from",
            "at",
            "which",
            "a",
            "have",
            "has",
            "not",
            "but",
            "all",
            "can",
            "will",
            "your",
            "our",
            "their",
            "more",
            "about",
            "if",
            "its",
            "there",
            "you",
            "we",
            "they",
        ]
    ),
    "es": set(
        [
            "el",
            "la",
            "de",
            "que",
            "y",
            "en",
            "los",
            "se",
            "del",
            "las",
            "por",
            "un",
            "una",
            "para",
            "con",
            "no",
            "es",
            "al",
            "lo",
            "como",
            "más",
        ]
    ),
    "fr": set(
        [
            "le",
            "la",
            "les",
            "de",
            "des",
            "et",
            "en",
            "un",
            "une",
            "du",
            "que",
            "est",
            "pour",
            "dans",
            "qui",
            "au",
            "sur",
            "pas",
            "par",
            "avec",
        ]
    ),
    "de": set(
        [
            "der",
            "die",
            "und",
            "in",
            "den",
            "von",
            "zu",
            "das",
            "mit",
            "sich",
            "des",
            "auf",
            "für",
            "ist",
            "im",
            "dem",
            "nicht",
            "ein",
            "eine",
        ]
    ),
    "pt": set(
        [
            "de",
            "que",
            "e",
            "o",
            "da",
            "do",
            "em",
            "um",
            "para",
            "com",
            "não",
            "uma",
            "os",
            "no",
            "se",
            "na",
            "por",
            "mais",
            "as",
            "dos",
        ]
    ),
    "it": set(
        [
            "di",
            "che",
            "e",
            "il",
            "la",
            "per",
            "un",
            "in",
            "è",
            "del",
            "della",
            "non",
            "una",
            "sono",
            "le",
            "si",
            "con",
            "da",
            "gli",
        ]
    ),
    "nl": set(
        [
            "de",
            "het",
            "een",
            "en",
            "van",
            "in",
            "is",
            "dat",
            "op",
            "te",
            "zijn",
            "voor",
            "met",
            "die",
            "niet",
            "aan",
            "er",
        ]
    ),
}

# (BCP 47 code, compiled range of letters)
_SCRIPTS: list[tuple[str, re.Pattern[str]]] = [
    ("ko", re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")),
    ("ja", re.compile(r"[\u3040-\u30ff]")),
    ("zh", re.compile(r"[\u4e00-\u9fff]")),
    ("ru", re.compile(r"[\u0400-\u04ff]")),
    ("ar", re.compile(r"[\u0600-\u06ff]")),
    ("bn", re.compile(r"[\u0980-\u09ff]")),
    ("hi", re.compile(r"[\u0900-\u097f]")),
    ("el", re.compile(r"[\u0370-\u03ff]")),
    ("he", re.compile(r"[\u0590-\u05ff]")),
    ("th", re.compile(r"[\u0e00-\u0e7f]")),
]

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


@dataclass(frozen=True)
class LanguageGuess:
    code: str
    confidence: float  # 0..1
    method: str  # "script" or "stopwords"


def guess_language(text: str, min_letters: int = 40) -> LanguageGuess | None:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < min_letters:
        return None
    sample = "".join(letters)

    # Japanese kana beats Han characters: Japanese text mixes both.
    counts = {code: len(rx.findall(sample)) for code, rx in _SCRIPTS}
    if counts["ja"] > 0.05 * len(sample):
        return LanguageGuess("ja", min(1.0, counts["ja"] / len(sample) * 3), "script")
    best_script = max(counts, key=lambda k: counts[k])
    share = counts[best_script] / len(sample)
    if share > 0.3:
        return LanguageGuess(best_script, min(1.0, share), "script")

    words = [w.lower() for w in _WORD.findall(text)]
    if len(words) < 15:
        return None
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in _STOPWORDS.items()}
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (top, top_n), (_, second_n) = ranked[0], ranked[1]
    hit_rate = top_n / len(words)
    distinct = len({w for w in words if w in _STOPWORDS[top]})
    # Need a real share of stopwords, several different ones, and a clear winner.
    if hit_rate < 0.08 or distinct < 3 or top_n < 1.5 * max(second_n, 1):
        return None
    margin = (top_n - second_n) / top_n
    return LanguageGuess(top, round(min(1.0, hit_rate * 3) * margin, 3), "stopwords")


# Words common on forms, letters and labels, for choosing between a few known languages
# (the OCR languages of a scan) when there are too few stopwords for guess_language.
_FORM_WORDS: dict[str, set[str]] = {
    "en": set(
        [
            "the",
            "and",
            "of",
            "to",
            "in",
            "for",
            "on",
            "at",
            "by",
            "with",
            "from",
            "or",
            "is",
            "are",
            "be",
            "no",
            "yes",
            "date",
            "name",
            "address",
            "phone",
            "fax",
            "number",
            "total",
            "page",
            "signature",
            "title",
            "company",
            "city",
            "state",
            "zip",
            "code",
            "street",
            "suite",
            "office",
            "department",
            "amount",
            "account",
            "subject",
            "please",
            "return",
            "received",
            "sent",
            "copy",
            "attention",
            "approved",
            "type",
            "report",
            "project",
            "brand",
            "product",
            "cost",
            "price",
            "per",
            "each",
            "new",
            "street",
            "avenue",
            "road",
            "box",
            "case",
            "court",
            "filed",
            "served",
            "counsel",
            "trial",
            "judge",
            "plaintiff",
            "to",
            "from",
            "re",
            "memo",
            "memorandum",
            "invoice",
            "order",
            "item",
            "quantity",
            "description",
            "month",
            "year",
            "week",
            "day",
            "time",
            "first",
            "last",
            "middle",
            "program",
            "results",
            "marketing",
            "sales",
            "research",
            "request",
            "approval",
            "budget",
            "director",
            "manager",
            "president",
            "vice",
            "division",
        ]
    ),
    "es": set(
        [
            "el",
            "la",
            "los",
            "las",
            "de",
            "del",
            "y",
            "en",
            "por",
            "para",
            "con",
            "sin",
            "un",
            "una",
            "que",
            "es",
            "no",
            "si",
            "fecha",
            "nombre",
            "apellido",
            "apellidos",
            "dirección",
            "direccion",
            "domicilio",
            "teléfono",
            "telefono",
            "correo",
            "número",
            "numero",
            "total",
            "página",
            "pagina",
            "firma",
            "título",
            "titulo",
            "empresa",
            "ciudad",
            "provincia",
            "estado",
            "código",
            "codigo",
            "postal",
            "calle",
            "avenida",
            "oficina",
            "departamento",
            "importe",
            "cuenta",
            "asunto",
            "favor",
            "recibido",
            "enviado",
            "copia",
            "tipo",
            "informe",
            "proyecto",
            "producto",
            "precio",
            "cada",
            "nuevo",
            "solicitud",
            "solicitante",
            "datos",
            "personales",
            "nacimiento",
            "lugar",
            "sexo",
            "edad",
            "nacionalidad",
            "documento",
            "identidad",
            "mes",
            "año",
            "día",
            "hora",
            "primer",
            "segundo",
            "hombre",
            "mujer",
            "señor",
            "señora",
            "observaciones",
            "cantidad",
            "descripción",
            "descripcion",
            "pedido",
            "factura",
            "cliente",
            "año",
        ]
    ),
}
_SPANISH_LETTERS = re.compile(r"[ñáéíóúü¿¡]", re.IGNORECASE)


def guess_between(text: str, codes: list[str]) -> LanguageGuess | None:
    """Pick one of `codes` (each in _FORM_WORDS) for short or form-like text.

    For a scan the OCR languages are known, so this is a choice between a few, not an
    open guess: count common form words (and Spanish letters), and pick only a clear winner.
    The result has low confidence on purpose, so a reviewer checks it.
    """
    known = [c for c in codes if c in _FORM_WORDS]
    if not known:
        return None
    if len(known) == 1:
        return LanguageGuess(known[0], 0.3, "ocr")
    words = [w.lower() for w in _WORD.findall(text)]
    if len(words) < 8:
        return None
    hits = {c: sum(1 for w in words if w in _FORM_WORDS[c]) for c in known}
    if "es" in hits:
        hits["es"] += sum(1 for w in words if _SPANISH_LETTERS.search(w))
    ranked = sorted(hits.items(), key=lambda kv: kv[1], reverse=True)
    (top, top_n), (_, second_n) = ranked[0], ranked[1]
    if top_n < 4 or top_n < 1.5 * second_n:
        return None
    return LanguageGuess(top, round(0.4 * (top_n - second_n) / top_n, 3), "form words")


_ALL_STOPWORDS = frozenset(w for sw in _STOPWORDS.values() for w in sw if len(w) > 1)


def reads_as_words(text: str, min_letters: int = 150) -> bool | None:
    """Whether a page's text reads as words of some language: None when there is too little
    text to tell. A text layer whose letters are glyph numbers shifted by a constant
    ("6WDQGDUG" for "Standard", a font with no text map) has plenty of letters and none of
    the small words every language uses. Used to send names read from such text to a person.
    """
    letters = [c for c in text if c.isalpha()]
    if len(letters) < min_letters:
        return None
    sample = "".join(letters)
    if any(len(rx.findall(sample)) > 0.3 * len(sample) for _, rx in _SCRIPTS):
        return True
    words = {w.lower() for w in _WORD.findall(text)}
    return len(words & _ALL_STOPWORDS) >= 3
