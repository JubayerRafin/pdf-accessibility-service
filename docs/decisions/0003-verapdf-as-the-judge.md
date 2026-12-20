# 3. veraPDF decides PDF/UA rules; nothing else claims a pass

Date: 2026-12-20 · Status: accepted

**Context.** Product wording must never claim compliance. **Decision.** veraPDF 1.30.4 (PDF/UA-1 profile) is the
only automated judge. It is fetched from Maven Central (`eval/scripts/fetch_verapdf.sh`) and baked into the
engine image. **Consequences.** Reports say "passed all machine-checkable PDF/UA rules in veraPDF", never
"compliant". When adding XMP metadata lets veraPDF run rule 5-1 (PDF/UA identifier) or 7.2-33 (metadata
language), the validate stage counts those as unmasked rather than new failures, because the engine never sets
the PDF/UA identifier on purpose.
