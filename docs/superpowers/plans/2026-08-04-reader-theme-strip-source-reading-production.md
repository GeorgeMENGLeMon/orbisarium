# Reader Theme Strip and Source Reading Production Plan

## Goal

Move the approved disclosure gallery into the production Research Reader without
mixing source capture, translation, or appearance state into the report renderer.

## Architecture

- `reader_appearance.py` owns the six-choice primary theme strip, overflow panel,
  appearance persistence, and theme-specific source-reading tokens.
- `source_reading.py` owns the structured segment contract, authorization and
  coverage validation, Markdown compilation, and repair diagnostics.
- `dossier_enrichment.py` adapts dossier evidence into `source_reading.py`; it does
  not infer missing source wording.
- `reader.py` owns only presentation order: source embed, facts, source-reading
  disclosure, research dossier, research landing, and final commentary.
- `scripts/compile_source_reading.py` turns a governed dossier JSON into an
  auditable Markdown/JSON reading artifact for pipeline and manual reruns.

## Red-Green Sequence

1. Add failing renderer tests for the flat six-theme strip and overflow choices.
2. Add failing reader tests proving the source embed precedes facts and remains
   outside an open-by-default `原文精读` disclosure.
3. Add failing compiler tests for ordered segments, private full-text permission,
   public quotation limits, and explicit incomplete-coverage diagnostics.
4. Implement the smallest production changes that pass those tests.
5. Regenerate the Karpathy dossier preview, exercise every primary theme, test the
   disclosure and more panel, and capture desktop plus narrow-panel screenshots.
6. Run the related regression suite, remove the temporary gallery, stop port 8766,
   and verify the production preview remains independently available.

## Acceptance

- Primary themes switch with one click from a horizontal strip.
- `Default`, `Apple`, `Claude`, `DeepMind`, `Notion`, and `OpenAI` are directly
  available; `Readwise`, `Nature`, and `Custom` live behind the ellipsis.
- The original X component is the first event content and is not inside a
  disclosure.
- `原文精读` is open by default and contains reading content only.
- Each rendered reading item is source-bound and translated; incomplete capture is
  honest and actionable rather than silently shortened or reconstructed.
- Desktop and 390px/narrow-panel layouts have no horizontal page overflow.
- Temporary gallery files and service are removed only after all checks pass.
