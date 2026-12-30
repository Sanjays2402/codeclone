# AGENTS.md

Instructions for AI coding agents, and a quick start for people.

Fine-tunes a small code model on your own commits and serves it through an OpenAI-compatible API. Python, with a Next.js dashboard. [CONTRIBUTING.md](CONTRIBUTING.md) applies too.

## Set up and check

You need Python 3.11 or newer.

```bash
pip install -e ".[dev]"
pytest -q
ruff check path/to/changed_file.py
```

The tests use a stand-in model, so you need no GPU and no download. Older files still have style notes from `ruff`, so check only the files you changed.

## Where things are

- `services/exporter`: reads commits and turns them into training pairs
- `services/preprocess`, `packages/dataset`: cleans, filters, removes duplicates and splits the data
- `services/trainer`, `services/eval`: training and evaluation
- `services/serve`: the API, with keys, limits, audit log and idempotency
- `packages/config`: settings and recipes
- `web/`: the dashboard

## Rules for this project

- Secrets in commits must never reach the training data. When in doubt, drop the line.
- The same input and seed must give the same dataset.
- Don't drop training data silently. Count it in the report.
- One tenant must never see another tenant's data, keys or answers.
- Public functions have a one-line docstring.

## Pull requests

- Fix one issue per pull request, and keep the change small.
- Start with a test that fails, then fix the code. The test should pass afterwards.
- Run the checks above and say in the pull request what you ran and what happened. If something fails, say so.
- Link the issue, for example `Fixes #1`, and explain in plain words what was wrong and why the change fixes it.
- Don't reformat code you didn't change, add dependencies without a reason, or weaken a test to make it pass.
- Never commit keys, tokens or personal data. Use made-up values in tests.

Good places to start: [issues labelled `agent-friendly`](https://github.com/Sanjays2402/codeclone/issues?q=is%3Aissue+is%3Aopen+label%3Aagent-friendly). Each one says when the work counts as done.
