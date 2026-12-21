# Form fixtures

Three untagged US federal fillable forms, public domain (17 U.S.C. 105), used as regression
fixtures for the forms step. Both are part of the forms test set (`eval/forms/manifest.json`), taken
from https://github.com/bastosmichael/dsva-firewall-tester at commit 0a3f77519aa5f65f329235426b4e5f183dc3af28
(`pdf/`), checked by SHA-256:

- `10-2409.pdf`: VA Form 10-2409, Patient's Agreement with Hospital (13 text fields, labels above).
- `SF2819.pdf`: Standard Form 2819, Notice of Conversion Privilege (FEGLI): text fields, radio
  groups with a question to the left, check boxes, a table of family members.
- `SF-52.pdf`: Standard Form 52, Request for Personnel Action (112 fields on two pages). Its
  fonts name every glyph by number with no text map, so its text reads as shifted letters
  ("6WDQGDUG" for "Standard") until the font step adds maps from the standard glyph order.
