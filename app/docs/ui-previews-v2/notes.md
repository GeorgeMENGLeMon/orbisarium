# GetInformation WebUI v2 Notes

## Why the first generation felt too similar

The first generation shared too much hidden structure:

- one common CSS system
- one common layout shell
- one common component vocabulary
- one common information hierarchy
- one common tone for helper copy

That made the three directions feel like one product with three palettes.

## What changed in v2

The second generation first removed the shared visual scaffold, then got folded into a unified
shell so the three directions could stay visually distinct while sharing one consistent product
surface.

Rules for the current v2 shell:

1. One unified shell owns page structure and state.
2. Style switching happens through `G / C / L`.
3. Each style also supports `light / dark`.
4. Helper explanation text stays here instead of living all over the product UI.
5. Fewer rounded rectangles; more bands, ruled sections, tables, rails, and split panes.
6. Signal entries are clickable and open a richer detail layer:
   - summary
   - source links
   - source-body preview
   - taxonomy
   - wiki / people / graph relations
   - strength meters

## User-requested visual constraints applied

- remove meaningless small helper text from the main pages
- avoid turning every chunk into a rounded rectangular card
- put explanatory notes in a separate page
- keep one light direction close to the current white style
- add one gray / gray-black direction
- add one third direction with a different overall tone from the previous Claude version

## What to compare in v2

1. Does one shell now support all pages without drift?
2. Do G / C / L still feel distinct enough?
3. Does light / dark preserve readability and hierarchy?
4. Does the report reading area still feel strong?
5. Is the sidebar-based navigation stable enough to become the real WebUI shell?
