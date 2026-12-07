---
id: pseudo-element-paint-missed-by-probe
scope: workflow
skills: [dom-inspect, design-compare, functional-test]
index_line: "icon or underline is on screen but absent from the DOM probe"
symptoms:
  - "getComputedStyle(el) shows no border or icon"
  - "design-compare: 'icon missing'; screenshot shows it"
claim: "Icons, underlines, markers and fills are often painted by ::before/::after or inside a shadow root, so a probe of the element's own computed style reports them absent while they are on screen"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-112
first_seen_run: PROJ-112-20260406-example
source: human
durability: permanent
unverifiable: "needs a rendered page; which elements paint through pseudo-elements is not recorded in one file"
supersedes: null
nominate_canon: false
---
# Painted by a pseudo-element or a shadow root

| What is on screen | Where it is really painted |
|---|---|
| check mark on a selected `.card` | `.card::after` |
| active tab underline | `::after` with `height: 1px` |
| status dot in a `.list-item` | `::after` with `border-radius: 50%` |
| panel fill of a web component | its `shadowRoot`; the host computes `background: transparent` |

## Method

1. Probe `getComputedStyle(el, '::before')` and `'::after'`; `content` other than `none` means something is painted.
2. Then look inside the shadow root.
3. Compare with the screenshot before filing a deviation.

## One level further in

`querySelector` and `textContent` stop at every shadow boundary, including a nested root inside one you already entered. Playwright locators pierce open roots, but a `browser_evaluate` walker must descend into each `shadowRoot` itself.
