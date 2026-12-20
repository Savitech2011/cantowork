---
name: diagrams
description: Draw flowcharts, architecture, sequence, org and timeline diagrams as Mermaid or SVG and export them as images.
---

# Diagrams

## Pick the type
| Show | Diagram |
|---|---|
| Steps and decisions | Flowchart |
| Systems and how they connect | Architecture (boxes + arrows, grouped) |
| Who calls whom, in order | Sequence |
| Hierarchy | Org chart / tree |
| Events over time | Timeline / Gantt |
| Data model | Entity-relationship |

## Mermaid (quickest)
```mermaid
flowchart LR
  U[User] --> W[Web app] --> A[(API)]
  A --> DB[(Database)]
  A -->|async| Q[[Queue]] --> J[Worker]
```
Also: `sequenceDiagram`, `erDiagram`, `gantt`, `timeline`, `mindmap`.
Render to an image: `npx -y @mermaid-js/mermaid-cli -i diagram.mmd -o diagram.svg`
(needs Node), or paste into a Markdown viewer that supports Mermaid.

## Hand-written SVG (full control, no tools needed)
Write the SVG with `write_file`: a `viewBox`, `<rect rx="8">` boxes, `<text>` labels
with `text-anchor="middle"`, and `<path>` arrows using a `<marker>` arrowhead.
Lay out on a grid (e.g. 200 px columns, 120 px rows) so spacing is even.
Convert to PNG if needed with `cairosvg` (`cairosvg.svg2png(url="d.svg", write_to="d.png", scale=2)`)
or open in the browser and use `browser_control` action `look` to check it.

## Make it readable
- Flow in one direction (left→right or top→bottom).
- ≤ ~12 boxes per diagram; split big systems into an overview plus detail diagrams.
- Short labels (nouns for boxes, verbs on arrows).
- Group related parts with a light background box and a title.
- Use colour only to mean something (e.g. external systems in grey), and add a
  legend if you do.

Check the rendered result visually before handing it over.
