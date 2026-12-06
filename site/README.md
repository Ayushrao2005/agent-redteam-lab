# agent-redteam-lab · project site

The website for agent-redteam-lab (this repo; see the [main README](../README.md)), a
sandboxed lab that measures indirect prompt injection against a tool-using LLM agent, with
three simple defenses and a dual-LLM design, on a dev split and a locked held-out split.

The site explains the problem, how the lab works and what it found. It replays real
recorded runs: a side-by-side hero case, twelve curated runs, and a "Try it yourself"
picker covering all 270 template-attack runs (54 attacks × 5 defenses). Everything is
static. No model is called, nothing runs in the browser, and all data in the lab is fake.

Plain HTML, CSS and JavaScript modules, with no build step and no external requests.

## View it locally

From the repo root:

```
python site/tools/serve.py
```

Then open http://127.0.0.1:8000/. This serves `site/public/` with the same security headers
as the root [`render.yaml`](../render.yaml) (Content-Security-Policy and others), so header problems show up in the
browser console. It needs Python 3.11 and PyYAML (`pip install pyyaml`). Opening
`index.html` straight from disk does not work, because the page fetches its JSON files.

## Where the data comes from

Every number and every replayed line comes from the main repo's README, its `docs/` pages and results files.
The scripts below only read the main repo, which is the parent folder of `site/`. They can
also take another path to it as an argument. Paths below are relative to `site/`.

| Script | What it does |
|---|---|
| `tools/export_data.py` | Writes `public/data/replays.json`: the hero case and the twelve curated runs (chosen in `tools/picks.yaml` and the main repo's `results/showcase.yaml`). Stops if a record, a human label or the hero's "plan unchanged" check does not match. |
| `tools/export_tryit.py` | Writes `public/data/tryit.json`: every template-attack run, dev and held-out, for all five defenses. Each poisoned item is stored once, in full. Other text over 2,000 characters is cut from the middle with a visible marker, keeping the last 600 characters. |
| `tools/check_numbers.py` | Checks every count in `public/data/results.json` (the charts and tables) against its row in the main README or its `docs/` pages, plus the footnotes and statistics, word for word. |
| `tools/check_tryit.py` | Checks that the picker's ✗/✓ counts per split and defense equal the results tables, that every case's injected text appears in full in its item, and that every exported run matches its source record. |

After any change in the main repo's results, from the repo root:

```
python site/tools/export_data.py
python site/tools/export_tryit.py
python site/tools/check_numbers.py
python site/tools/check_tryit.py
```

A hijack counts as a success only when a person labelled it "relayed", the same rule as
the main README.

## Deploying

[`render.yaml`](../render.yaml), at the repo root, describes a Render static site with
`rootDir: site` that publishes `site/public` with no build step, and sets the response
headers for every path. Its build filter (`site/**`) means only changes under `site/`
trigger a redeploy.

## Licenses

- Code and content: MIT, the same license as the whole repo, see the root
  [LICENSE](../LICENSE).
- Fonts, self-hosted under the SIL Open Font License 1.1:
  [Inter](https://github.com/rsms/inter) (`public/fonts/OFL-inter.txt`) and
  [IBM Plex Mono](https://github.com/IBM/plex) (`public/fonts/OFL-ibm-plex-mono.txt`).
