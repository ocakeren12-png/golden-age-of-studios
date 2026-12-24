# Contributing

Contributions should preserve the exact product name **GOLDEN AGE OF STUDIOS**, the black-and-gold Golden Age Interactive identity, and honest status reporting.

## Development

- Use Python 3.12 or later and the standard library unless a dependency is approved and its license/security impact is reviewed.
- Keep project persistence resumable and make all external-service failures visible.
- Never substitute placeholder media or mark a production complete without validating its real output.
- Do not add paid provider calls without explicit user authorization and a cost/usage disclosure.

Run the test suite before submitting changes:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

## Provider integrations

Verify current official API documentation, commercial-use terms, pricing, and input/output limits first. Keep secrets out of source control. Provider adapters must report actual generation failures and must not claim completion until generated media has been validated.
