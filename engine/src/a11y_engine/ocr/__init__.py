"""Read scanned pages on CPU and give them an invisible text layer (ADR 14).

`detect` finds the pages that are pictures of text, `engines` reads them (Tesseract first,
PaddleOCR where Tesseract is unsure), `layer` writes what was read as invisible text that
leaves every drawing operator and pixel of the page as it was, and `read` ties them together
for the text_layer stage. The structure stages then tag those pages like born-digital ones.
"""
