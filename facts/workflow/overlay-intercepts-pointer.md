---
id: overlay-intercepts-pointer
scope: workflow
skills: [functional-test, app-navigate, bug-reproduce, evidence-gather]
index_line: "visible button click times out; log says 'intercepts pointer events'"
symptoms:
  - "click log: '<div ...> intercepts pointer events'"
  - "submit sent no request; form still shows typed values"
  - "toast appears minutes into the session over buttons"
claim: "A click that times out on a visible, enabled element is blocked by an overlay (a confirmation dialog, a late toast or a survey), so the overlay is answered or dismissed before the control is judged broken"
author: example
observed_on: local-app-default/devbox@a1b2c3d
ticket: PROJ-101
first_seen_run: PROJ-101-20260112-example
source: human
durability: permanent
unverifiable: "needs a live browser session on the app; overlay timing is not recorded in any file"
supersedes: null
nominate_canon: false
---
# A timed-out click is often an overlay

One cause, two shapes. The first looks like a dead button and the second like a page that has stopped responding.

- A submit looks like a no-op because it opened a confirmation rendered outside the form. No request is sent and the form still shows the typed values.
- Every later click times out while Playwright reports the target as "visible, enabled and stable". Something transparent or newly arrived sits on top of it.

The last line of the timeout log names the covering element ("`<div ...>` intercepts pointer events"). Read it before anything else.

The startup-modal dismissal in app-navigate does not catch overlays that arrive later in a session, such as a feedback survey toast that appears minutes in.

## Method

1. Take a screenshot and find the overlay.
2. Answer or dismiss it (confirm the dialog, close the toast).
3. Retry the click.
4. Note recurring overlays in `config/app.md` "UI quirks" so the next run expects them.

Filing "button cannot be clicked" without this check files the overlay, not the product.
