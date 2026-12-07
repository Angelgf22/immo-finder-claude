# Contributing

Thanks for helping. A few rules keep this project safe to use and safe to publish.

## Ground rules

- **No personal data, ever.** No real names, e-mail addresses, phone numbers, addresses, salaries or real listing IDs/texts in code, tests, fixtures, docs or screenshots. Use the fictional *Max Mustermann* profile and `@example.com` addresses. Synthetic fixtures only.
- **Assisted, not automated.** Do not add crawling, background polling, CAPTCHA solving, login automation or anything that sends without the user's explicit confirmation. Keep the per-run caps and pauses.
- **Cost ceiling.** Skills and agents pin `model` to `haiku`, `sonnet` or `opus` and `effort` to at most `high`. `tests/test_plugin_structure.py` enforces this.
- **Standard library only** for Python scripts (3.10+). Network access only through `scripts/net.py` (caching, rate limits, User-Agent).

## Workflow

```bash
python -m unittest discover -s tests
python scripts/profile.py validate profile.example.json
claude --plugin-dir ./
```

If ImmoScout24 changes its pages, update the extractor (`scripts/extract_*.js`), bump its version, add a synthetic fixture for the new structure and note the change in `docs/immoscout-page-structure.md` — without copying real listing content.
