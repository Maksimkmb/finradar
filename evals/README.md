# Evals

`labeled_changes.jsonl` — 40 hand-labeled competitor changes (release notes, news, tariff
page diffs) in Ukrainian and English. Each line has an `input` (what the analyzer sees)
and a `label` (`category`, `impact` relative to `config/our_product.yaml`).

The examples are written to mirror real-world release notes and news; impact labels assume
the fictional "Hryvnia Neo" profile, so re-label them if you change the product profile.

```bash
uv run finradar eval --offline   # keyword baseline
uv run finradar eval             # Claude (needs ANTHROPIC_API_KEY)
```

Metrics: category accuracy, macro-F1 over present categories, impact accuracy, top confusions.
