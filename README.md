# Market News Outlook

> **Informational only. Not financial advice. Predictions are probabilistic and often wrong. Do not trade money you can't afford to lose.**

A news research and directional-outlook pipeline that runs only on **GitHub Actions**. Your computer never needs to be on. You read the results on your phone in an installable web app (PWA) hosted on **GitHub Pages**.

Each run takes a **topic**, such as `AI chips`, `oil and energy` or `AAPL, NVDA, TSLA`. For that topic it:

1. **Pulls** the last 7 days of news from the Perplexity Sonar API: earnings, guidance, analyst changes, macro and Fed news, regulation, supply chain, and insider or institutional moves. It also pulls prices and recent moves from Yahoo Finance.
2. **Organizes** the news with Claude: removes duplicates, groups items by ticker and sector, and tags each one with catalyst type, sentiment and time sensitivity. Anything without a verifiable source is dropped.
3. **Looks one step further:** Claude names suppliers, customers and competitors affected by the week's news that are not in the news themselves (read-through). It also flags large earnings surprises where the price has barely reacted yet (post-earnings drift), and checks each ticker's next earnings date.
4. **Ranks** each ticker. Claude rates news strength, source quality and agreement across sources. Code adds recency and how much of the news the price already reflects, then computes a confidence from 0 to 100. The result is a direction (**UP / DOWN / NEUTRAL**) and a horizon (**1d / 1w / 1m**).
5. **Writes** `reports/YYYY-MM-DD-<topic>.md` and `.json`. Each report has a one-screen summary, and every call lists its evidence links, a bear case, and what would invalidate it.
6. **Tracks** results. Every prediction is added to `predictions.csv`. Each run first grades older predictions whose horizon has passed and reports a running hit rate by confidence band.

It never places trades, never connects to a brokerage, and never gives buy/sell instructions or position sizes.

---

## Repository layout

```
.github/workflows/research.yml   weekly cron + "Run workflow" button (topic input), commits, deploys Pages
config/topics.yaml               default topics for scheduled runs (rotate weekly, or run all)
config/settings.yaml             models, spending cap, news categories, scoring weights, grading rules
pipeline/
  run.py          entry point: grade -> pull -> organize -> rank -> output
  pull.py         Perplexity Sonar queries, URL/date verification, dedupe, injection screening
  prices.py       yfinance prices (+ deterministic mock prices for dry runs)
  llm.py          Claude API (structured JSON, streaming, refusal fallback, usage log) + mock
  organize.py     Claude tagging; Python enforces "no new items, no new URLs"
  readthrough.py  Claude maps suppliers/customers/competitors; Python keeps only links that cite real news
  rank.py         Claude judgments + Python scoring formula, drift + earnings-window rules, NEUTRAL rules, sector view
  tracking.py     predictions.csv, grading, hit rates by confidence band
  report.py       Markdown + JSON report, one-screen summary, PWA data files
  guardrails.py   prompt-injection filter on news; strips advice/certainty language from output
  budget.py       per-run call caps, token + cost log, hard $ cap
reports/                         generated reports (.md + .json)
predictions.csv                  every prediction ever made, with grades
logs/usage.csv                   tokens and estimated cost per API call
docs/                            the phone app (served by GitHub Pages)
  index.html app.js styles.css sw.js manifest.webmanifest config.js icons/
  data/index.json stats.json reports/*.json   (written by the pipeline)
tests/                           mock-data tests + fixtures (no network, no keys)
scripts/preview.py               preview the app locally with dry-run data
scripts/make_icons.py            regenerate the app icons
```

---

## Setup (one time, about 10 minutes, all of it doable from a browser)

### 1. Put this code in a GitHub repository

Create a new repository on github.com and push these files to it. A **private repository works**. On the Free plan, though, GitHub Pages needs a public repository; private-repository Pages needs a paid plan. A public repository exposes your reports and `predictions.csv`, but never your API keys.

### 2. Add the two secrets

Repository → **Settings** → **Secrets and variables** → **Actions** → **New repository secret**:

| Name | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com → API Keys |
| `PERPLEXITY_API_KEY` | perplexity.ai → Settings → API |

`PERPLEXITY_API_KEY` is optional. Without it, the pipeline finds news with Claude's built-in web search instead (about $0.01 per search, up to 10 per run). Add the key at any time to switch back to Perplexity, or set `news.provider` in `config/settings.yaml`.

Keys are only read from these secrets as environment variables. They are never written to files, logs or the web app.

### 3. Enable GitHub Pages

Repository → **Settings** → **Pages** → **Build and deployment** → Source: **GitHub Actions**.

### 4. Allow the workflow to commit

Repository → **Settings** → **Actions** → **General** → **Workflow permissions** → choose **Read and write permissions** → Save. (The workflow file also asks for this, but some organizations restrict it here.)

### 5. Do a free dry run first

**Actions** tab → **Market research** → **Run workflow** → tick **Dry run with mock data** → **Run workflow**.

This runs the tests and the whole pipeline on built-in mock data. It makes no API calls, costs nothing and commits nothing. The output is attached to the run as an artifact named `dryrun-output`. If it goes green, the plumbing works.

### 6. First real run

**Run workflow** again with a topic, such as `AI chips`, and leave dry run unticked. When it finishes:
- the report is committed to `reports/`
- the app is live at `https://<your-username>.github.io/<repo-name>/`

---

## Install the app on your phone

**iPhone (Safari):** open `https://<your-username>.github.io/<repo-name>/` → tap the **Share** button → **Add to Home Screen** → **Add**.

**Android (Chrome):** open the same address → tap the **⋮** menu → **Add to Home screen** or **Install app** → **Install**.

The app opens full screen. It also keeps the last reports you viewed for reading offline.

---

## Run a new topic from your phone

1. In the app, tap **Run new topic**. It opens this workflow's page on GitHub. If you have the **GitHub mobile app**, you can also go to the repository → **Actions** → **Market research**.
2. Tap **Run workflow** and type a topic:
   - a theme: `AI chips`, `oil and energy`, `regional banks`
   - or tickers: `AAPL, NVDA, TSLA` (exactly these tickers get ranked)
3. Tap **Run workflow**. A run takes about 2 to 6 minutes. Pull down to refresh the app afterwards.

Leave the topic blank to use the next topic from `config/topics.yaml`.

The app holds no GitHub token. The button is only a link, and GitHub asks you to sign in as usual.

**"Run new topic" opens the wrong page?** The app works out your repository from the Pages address. If you use a custom domain, set `repo: "your-username/your-repo"` in `docs/config.js`.

---

## Schedule and defaults

- **When:** every **Monday at 13:30 UTC**, which is 8:30 am Eastern in winter and 9:30 am in summer. Edit the `cron:` line in `.github/workflows/research.yml` to change it. GitHub can start scheduled runs a few minutes late.
- **Which topic:** `config/topics.yaml`. `schedule_mode: rotate` runs one topic per week in turn. `all` runs every topic each week, which multiplies the cost.
- GitHub pauses scheduled workflows in repositories with no activity for 60 days. The weekly report commits count as activity, so this should not happen while the schedule is running.

## Cost control

Set in `config/settings.yaml` under `budget:`:

| Setting | Default | Meaning |
|---|---|---|
| `max_perplexity_calls` | 6 | one search per news category |
| `max_claude_calls` | 3 | organize, read-through, then rank and write-up |
| `max_estimated_cost_usd` | 3.00 | the run stops before the next call once its estimated spend passes this |
| `max_items_to_claude` | 80 | maximum number of news items sent to Claude |

Every API call prints its tokens and estimated cost in the Actions log and adds a line to `logs/usage.csv`. Each report also shows the run's total. Expect roughly **$0.35 to $1.70 per topic** with the defaults (Claude Opus 5.5 at high effort plus Perplexity sonar-pro). To spend less, set `claude_effort: medium` or `perplexity: sonar`. The cost estimate uses the price table in `settings.yaml`; update it if prices change.

## How confidence works

```
base       = 0.35·news_strength + 0.20·source_quality + 0.15·recency + 0.30·agreement
confidence = base × (1 − 0.5 × priced_in/100), capped at 85
```

- `news_strength`, `source_quality` and `agreement` come from Claude (0–100).
- `recency` is computed from publish dates.
- `priced_in` is computed from the stock's recent move in the predicted direction (for a 1-week call, a +8% move over 5 days counts as fully priced in).

A call is reported as **NEUTRAL** when any of these is true:
- there is no cited evidence
- the cited evidence points the other way
- there are fewer than 2 independent sources
- confidence is below 45

Claude can only cite news items that the pull step actually retrieved, so it cannot invent catalysts or links.

Three extra signals adjust this, and each prediction records which ones it used, so the report shows a hit rate per signal:

- **Read-through:** a call about a supplier, customer or competitor of a company in the news. Its evidence is the original article, labelled as read-through. If read-through is the only evidence, confidence is capped at 65.
- **Earnings drift:** after a large earnings beat or miss, if the stock has moved less than 4% in that direction so far, the call gets +6 confidence.
- **Earnings inside the horizon:** if the stock reports earnings before the prediction is graded, confidence is multiplied by 0.9, because the result can swamp this week's news.

All of these numbers can be changed in `settings.yaml`.

**Grading:** the entry price is the last close before the run. A prediction is graded at the first close on or after N trading days (1d = 1, 1w = 5, 1m = 21). UP hits if the price rose, DOWN hits if it fell, and NEUTRAL hits if the move stayed inside ±1% (1d), ±2.5% (1w) or ±5% (1m). US market holidays are not modeled, so a due date that lands on a holiday is graded on the next close.

## Guardrails

- The disclaimer is the first line of every report and is always shown in the app.
- Fetched news is treated as untrusted data:
  - items whose text looks like instructions to an AI are dropped before any model sees them
  - prompts tell Claude to ignore instructions inside news
  - an item's URL must match a source Perplexity actually retrieved
  - every item must have a date inside the 7-day window
- Any model-written sentence with buy/sell instructions, position sizing, stop-losses or "guaranteed" or "risk-free" language is removed, and the removals are counted in the report.
- There is no brokerage connection and no trading code.

---

## Testing locally (optional)

```bash
python -m venv .venv && source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

```bash
python -m pytest -q
```

```bash
python -m pipeline.run --dry-run --topic "AI chips"
```

```bash
python scripts/preview.py
```

The dry run writes to `dryrun_output/` (ignored by git) and never touches `reports/` or `predictions.csv`. The preview serves the app with that data at http://localhost:8000.

The mock data covers the cases the pipeline must reject: a duplicate story, a story with no URL, a URL Perplexity never retrieved, a story older than 7 days, and a story containing a prompt-injection attempt. The tests check that all of them are dropped, that thin or contradictory evidence becomes NEUTRAL, that invented evidence ids are discarded, that a large recent move lowers confidence, and that grading follows the hit rules.

## Limits worth knowing

- Yahoo Finance data through `yfinance` is free and unofficial. It can be delayed, can break, or can rate-limit. A ticker it cannot price is shown without a price and is not added to the track record.
- News-based outlooks are noisy. Read the hit-rate chart before trusting any confidence band, and treat small sample sizes as close to no information.
