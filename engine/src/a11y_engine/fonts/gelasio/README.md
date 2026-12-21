# Gelasio

Gelasio by Eben Sorkin, drawn to the letter widths of Georgia. SIL Open Font License 1.1
(OFL.txt). The engine embeds it, subset, in files that use Georgia without carrying it
(docs/decisions/0018-remaining-verapdf-failures.md).

Made from the variable fonts in google/fonts at commit ba5b6e57f9ba58c967fbe54dafb5eaa12fcc77c9
(`ofl/gelasio`), as static instances at weights 400 and 700:

```python
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

for src, weight, name in [
    ("Gelasio[wght].ttf", 400, "Gelasio-Regular"),
    ("Gelasio[wght].ttf", 700, "Gelasio-Bold"),
    ("Gelasio-Italic[wght].ttf", 400, "Gelasio-Italic"),
    ("Gelasio-Italic[wght].ttf", 700, "Gelasio-BoldItalic"),
]:
    font = instancer.instantiateVariableFont(TTFont(src), {"wght": weight}, updateFontNames=True)
    font.save(f"{name}.ttf")
```
