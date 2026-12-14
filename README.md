# Kaggle clinical competition sweep

Weekly sweep of kaggle.com for clinically relevant competitions, delivered as a dated PDF.

## What it does

1. Pulls **every** competition in Kaggle's listing (paginated, unauthenticated) from
   `POST https://www.kaggle.com/api/i/competitions.CompetitionService/ListCompetitions`.
   That service ignores its own `search` parameter, so all screening is local.
2. Screens title, brief description, host organisation and competition tags against
   a clinical lexicon (67 patterns) and a biomedical lexicon (12 patterns), with a
   negative filter for look-alikes (plant pathology, handwriting strokes, digital learning).
3. Diffs against `data/state.json` so each report marks what is new since the last sweep.
4. Renders `reports/kaggle_clinical_sweep_<YYYY-MM-DD>.pdf` plus
   `data/latest_flagged.csv` and `data/latest_flagged.json` from the same records.

## Run

```bash
./run.sh                  # full sweep -> PDF
./run.sh --no-pdf         # data only
./run.sh --months 6       # shorter "recently closed" window
./run.sh --prize-only     # summary restricted to cash-prize competitions (weekly brief)
```

`--prize-only` restricts the JSON summary's `clinical`, `biomedical`, `open` and `open_prize`
fields to competitions carrying a cash prize, and adds `prize_backed` plus `open_prize` (the open
ones, sorted by days left). The filter lives here rather than in the cron prompt because a prompt
instruction is re-derived by an agent on every run, and the agent's helper-script writes were being
rejected outside its write-safe root.

Interpreter: `/opt/data/venv-bspc/bin/python` (PyMuPDF 2.2 renders the PDF; reportlab is not installed).

## Output

| File | Contents |
|---|---|
| `reports/kaggle_clinical_sweep_<date>.pdf` | the report: open now → new since last sweep → closed within 24 months → earlier, plus method |
| `data/latest_flagged.csv` | one row per flagged competition |
| `data/latest_flagged.json` | same records, full brief text |
| `data/latest_raw.json` | raw listing snapshot (audit trail, not committed) |
| `data/state.json` | `first_seen` map + run counter; drives the NEW flags |

## Report structure

- **Open now** — flagged competitions whose entry deadline is still ahead, sorted by closing date
  (clinical tasks first, closed under 21 days highlighted in red).
- **New since the last sweep** — only competitions first recorded in this run.
- **CLINICAL vs BIOMEDICAL** — patient, disease, diagnostic or health-services task vs molecular,
  genomic or life-science groundwork. A match that only leans on the words "medical"/"healthcare"
  plus a real life-science term is tiered biomedical.
- **Earlier** — compact list of everything else since 2010.

Every row prints the lexicon terms that triggered the match, so the tiering can be checked
rather than trusted.

## Known limits

- A competition whose wording avoids every lexicon term is missed (false negative).
- Coarse terms such as "medicine" can pull in a biomedical rather than a bedside task — the
  matched terms are printed for that reason.
- Deadlines are Kaggle entry deadlines, not dataset-availability dates.
- Kaggle's API rejects requests without browser-like `Origin`/`Referer` headers; keep them.

## Automation

Scheduled through Hermes cron — job name `kaggle-clinical-sweep`, Mondays 08:00 Asia/Riyadh,
delivering the PDF into the desktop chat. State persists in `data/state.json`, so an unattended
run still produces the NEW diff.
