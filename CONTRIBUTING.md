# Contributing

Thanks for looking. Diffsheet is a v0.2 draft standard plus reference
implementation; the most valuable contributions right now are:

- Real-trace evidence: calibration data for probabilities/consequence
  classes from actual agent runs (anonymised).
- Renderer locales and verb-phrase maps.
- Conformance tests and independent implementations.
- Issue reports where the spec is ambiguous or the runtime misbehaves.

Run tests before submitting: `python3 -m unittest discover -s tests`.
For the Sandbox edition: `cd packages/diffsheet-sandbox && npm install && npm test`.

Contributions require agreeing to the CLA in `CLA.md` (keeps dual
licensing possible). Spec changes should state which invariant or
falsification criterion they affect.
