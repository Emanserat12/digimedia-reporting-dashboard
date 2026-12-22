"""PDF report export: the dashboard's full-account report as one phone-width PDF.

Layers, each testable alone (data flows left to right, nothing flows back):

    aggregator -> snapshot.py -> html.py -> pdf.py -> finish.py
    (figures)     (what to say)  (markup)   (Chromium) (file properties)

* ``snapshot`` turns the aggregator's reports into a presentation model of finished strings.
  Every figure comes from ``build_report``; the only sums are additive spend for bar lengths.
* ``html`` renders that model with an auto-escaping template; the page has no script and no links
  to anywhere but its own sections.
* ``pdf`` prints the page with a locked-down headless Chromium (no script, no network).
* ``finish`` sets the file's properties and its open-at-100% view.

See SECURITY.md (PDF export) and MANIFESTO S16.
"""
