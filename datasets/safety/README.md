# Safety datasets

Optional, per city. `scripts/score.py` looks for `datasets/safety/<city lower-case>.json`:

```json
{
  "source": "Polizei Berlin, Kriminalitätsatlas",
  "year": 2025,
  "licence": "<licence of the source data>",
  "areas": {
    "Moabit": "average",
    "*": "average"
  }
}
```

- `areas` maps a neighbourhood or district name (as ImmoScout24 writes it) to `lower`, `average` or `higher` crime level relative to the city. `"*"` is a city-wide fallback.
- Without a file, safety scores **neutral** and the report says "no safety data" — the plugin never guesses.

No dataset is shipped yet. Before adding one: check the source licence (Berlin police atlas tables, BKA PKS city tables) and record it in the file. Safety is a rough estimate by design; the user judges the area at the viewing.
