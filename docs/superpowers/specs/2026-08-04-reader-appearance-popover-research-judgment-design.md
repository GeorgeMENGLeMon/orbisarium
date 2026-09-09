# Compact Reader Appearance and Research Judgment Design

## Objective

Replace the permanently visible six-theme rail with one quiet `Aa` appearance
button. Activating it reveals a compact, horizontally animated selector with
three task-oriented modes and a trailing overflow action. Separately, strengthen
the Karpathy dossier commentary so it explains the experiment's actual research
object and its boundary with learned world models.

## Interaction Contract

- The resting top bar shows one icon button labelled `Reading appearance`.
- Clicking, pressing Enter, or pressing Space expands a popover rail anchored to
  the icon. It does not require hover and therefore works on touch devices.
- The primary rail contains `Default`, `Essay`, `Focus`, and `...`.
- `Essay` maps to the existing Claude-inspired preset without exposing the brand
  name. `Focus` maps to the existing Readwise-inspired preset.
- The selected segment uses a single moving indicator. Theme variables transition
  over 180-240ms; reduced-motion users receive an immediate state change.
- The trailing overflow action opens the detailed panel containing Apple,
  DeepMind, Notion, OpenAI, Nature, Custom, and any future secondary presets.
- Outside click and Escape close the compact rail. Opening the detailed panel
  closes the compact rail. Saved appearance state remains backward-compatible.
- On narrow screens the rail remains inside the viewport and all four controls
  stay reachable without changing document width.

## Research Judgment Contract

The commentary must distinguish three layers:

1. **Mechanism**: Opus acts as a long-horizon program synthesizer that compiles
   narrative into explicit Three.js geometry, scene graphs, camera timelines,
   subtitles, and audio hooks.
2. **Research object**: the experiment probes artifact-level construction and
   verification across many files and temporal constraints, not merely response
   quality.
3. **World-model boundary**: the runtime is a deterministic authored program. It
   does not learn a latent transition model or predict future state conditioned
   on new observations and actions. World models are adjacent future components,
   not a supported result of this event.

The final judgment should identify the valuable bottleneck: generation capacity
is moving ahead of multimodal inspection, gameplay interaction, temporal error
localization, and iterative repair.

## Ownership

- `src/getinfo/reporting/reader_appearance.py`: compact trigger, primary popover,
  detailed panel membership, state synchronization, transition CSS and JS.
- `src/getinfo/reporting/reader.py`: consumes appearance fragments unchanged.
- `output/.../karpathy-opus5-lotr-world.dossier.json`: governed commentary source.
- `tests/test_reader_structure.py`: semantic HTML and interaction contract.
- Production Karpathy Markdown/HTML: regenerated artifacts, not hand-maintained
  alternative templates.

## Acceptance

- Resting top bar contains one `Aa` appearance button and no visible theme rail.
- Expanded primary selector contains exactly `Default`, `Essay`, `Focus`, and an
  overflow action.
- Selecting `Essay` applies `claude`; selecting `Focus` applies `readwise`.
- Detailed panel exposes the remaining presets and custom controls.
- Keyboard, outside-click, persistence, reduced-motion, desktop and 390px layouts
  remain functional with no horizontal page overflow.
- The final commentary explicitly states that the artifact is not evidence of a
  learned world model and explains the artifact-level evaluation contribution.

