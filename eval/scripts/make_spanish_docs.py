"""Make the eight Spanish documents of the OCR evaluation (our own text, ReportLab).

Municipal-style notices, minutes and reports with accents, ñ, ¿ and ¡, lists and (in half of
them) a ruled table, in four free fonts and sizes. The OCR evaluation turns them into scans;
their text is the answer key. The PDFs are committed, so this only documents how they were made:

    python eval/scripts/make_spanish_docs.py   # needs reportlab and the Liberation and
                                               # Carlito/Caladea fonts
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

F = "/usr/share/fonts/truetype"
FONTS = {
    "LibSerif": f"{F}/liberation/LiberationSerif-Regular.ttf",
    "LibSerifB": f"{F}/liberation/LiberationSerif-Bold.ttf",
    "LibSans": f"{F}/liberation/LiberationSans-Regular.ttf",
    "LibSansB": f"{F}/liberation/LiberationSans-Bold.ttf",
    "Carlito": f"{F}/crosextra/Carlito-Regular.ttf",
    "CarlitoB": f"{F}/crosextra/Carlito-Bold.ttf",
    "Caladea": f"{F}/crosextra/Caladea-Regular.ttf",
    "CaladeaB": f"{F}/crosextra/Caladea-Bold.ttf",
}
SENTENCES = [
    "El Ayuntamiento informa a los vecinos de que el plazo de presentación de solicitudes finaliza el próximo viernes.",
    "Las personas interesadas deberán aportar una copia del documento nacional de identidad y el justificante de empadronamiento.",
    "La biblioteca municipal ampliará su horario durante el período de exámenes, de lunes a sábado, hasta las diez de la noche.",
    "Se recuerda que está prohibido depositar muebles y enseres junto a los contenedores fuera del horario establecido.",
    "El servicio de recogida de residuos voluminosos es gratuito y puede solicitarse por teléfono o en la sede electrónica.",
    "La comisión de urbanismo aprobó por unanimidad la propuesta de rehabilitación del mercado de abastos.",
    "Durante las obras de la calle Mayor, el tráfico se desviará por la avenida de la Constitución y la plaza de España.",
    "Los menores de dieciséis años deberán ir acompañados de una persona adulta en todas las actividades acuáticas.",
    "¿Necesita ayuda para rellenar el formulario? El personal de atención ciudadana le atenderá con cita previa.",
    "¡Participe en los presupuestos participativos y decida en qué se invierten doscientos mil euros!",
    "El pleno acordó destinar una partida específica a la mejora de la accesibilidad en los edificios públicos.",
    "Según el informe técnico, la reparación del puente peatonal tendrá un coste aproximado de cuarenta y dos mil euros.",
    "La concejala de Educación señaló que el comedor escolar atenderá a más de trescientos niños este año.",
    "Quedan suspendidas temporalmente las licencias de ocupación de la vía pública en el casco histórico.",
    "El vecindario podrá consultar el expediente en el tablón de anuncios durante un período de veinte días hábiles.",
    "Se ruega puntualidad a los asistentes; la sesión comenzará a las diecinueve horas en el salón de plenos.",
    "La campaña de vacunación antigripal se desarrollará en el centro de salud desde el lunes catorce de octubre.",
    "Los niños y niñas inscritos en el campamento urbano recibirán la información por correo electrónico.",
    "El equipo de Gobierno propone reducir un cinco por ciento la tasa de basuras para las familias numerosas.",
    "Además, se habilitará un aparcamiento disuasorio junto a la estación de autobuses con doscientas plazas.",
    "La señalización bilingüe se instalará en las oficinas de turismo y en los principales monumentos.",
    "Ninguna solicitud presentada fuera de plazo será admitida, salvo causa de fuerza mayor debidamente acreditada.",
]
TITLES = [
    "Orden del día del Pleno ordinario",
    "Acta de la sesión de la Junta de Gobierno",
    "Aviso a la población",
    "Ordenanza reguladora de la limpieza viaria",
    "Informe de la Intervención municipal",
    "Boletín informativo municipal",
    "Convocatoria de ayudas al alquiler",
    "Bases del concurso de fotografía",
]
SECTIONS = ["Antecedentes", "Propuesta", "Plazos y requisitos", "Información adicional", "Observaciones"]


def make(i: int, out: Path) -> None:
    rnd = random.Random(i)
    reg, bold = [("LibSerif", "LibSerifB"), ("LibSans", "LibSansB"), ("Carlito", "CarlitoB"),
                 ("Caladea", "CaladeaB")][i % 4]
    size = [10, 11, 12, 10.5][i % 4]
    body = ParagraphStyle("b", fontName=reg, fontSize=size, leading=size * 1.35, spaceAfter=6)
    h1 = ParagraphStyle("h1", fontName=bold, fontSize=size + 7, leading=(size + 7) * 1.2, spaceAfter=10)
    h2 = ParagraphStyle("h2", fontName=bold, fontSize=size + 2, leading=(size + 2) * 1.3,
                        spaceBefore=8, spaceAfter=4)
    story = [
        Paragraph("Ayuntamiento de Villanueva del Río", ParagraphStyle("t", fontName=reg, fontSize=size - 1)),
        Paragraph(TITLES[i % len(TITLES)], h1),
    ]
    for s in range(rnd.randint(3, 5)):
        story.append(Paragraph(f"{s + 1}. {SECTIONS[s]}", h2))
        story.append(Paragraph(" ".join(rnd.sample(SENTENCES, rnd.randint(3, 5))), body))
        if s == 1:
            items = [ListItem(Paragraph(x, body)) for x in rnd.sample(SENTENCES, 3)]
            story.append(ListFlowable(items, bulletType="bullet", start="•", leftIndent=14))
        if s == 2 and i % 2 == 0:
            data = [["Concepto", "Importe", "Plazo"], ["Reparación del puente", "42.000 €", "6 meses"],
                    ["Señalización", "8.750 €", "2 meses"], ["Mejora de accesos", "15.300 €", "4 meses"]]
            table = Table(data)
            table.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), reg, size),
                                       ("FONT", (0, 0), (-1, 0), bold, size),
                                       ("GRID", (0, 0), (-1, -1), 0.5, colors.black)]))
            story += [table, Spacer(1, 8)]
    story.append(Paragraph("Villanueva del Río, a 12 de noviembre de 2026. "
                           "La Alcaldesa, María José Núñez Peña.", body))
    SimpleDocTemplate(str(out), pagesize=A4 if i % 3 else LETTER, title="x", leftMargin=60,
                      rightMargin=60, topMargin=60, bottomMargin=60).build(story)


def main() -> None:
    for name, path in FONTS.items():
        pdfmetrics.registerFont(TTFont(name, path))
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        Path(__file__).resolve().parents[1] / "datasets" / "scans" / "spanish")
    out.mkdir(parents=True, exist_ok=True)
    for i in range(8):
        make(i, out / f"es-{i + 1:02d}.pdf")


if __name__ == "__main__":
    main()
