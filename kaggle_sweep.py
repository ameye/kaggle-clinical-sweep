#!/usr/bin/env python3
"""
Kaggle clinical competition sweep.

Pulls every listed competition from Kaggle's public competition service,
flags the clinically / biomedically relevant ones with a keyword lexicon,
diffs against the previous sweep, and renders a dated PDF digest plus
machine-readable JSON/CSV beside it.

Usage:
    python kaggle_sweep.py                 # full sweep, PDF + CSV + JSON
    python kaggle_sweep.py --no-pdf        # data only
    python kaggle_sweep.py --months 6      # shorter "recently closed" window
"""

import argparse
import csv
import json
import re
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
REPORTS = ROOT / "reports"

API = "https://www.kaggle.com/api/i/competitions.CompetitionService/ListCompetitions"
HEADERS = {
    "Content-Type": "application/json",
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.kaggle.com",
    "Referer": "https://www.kaggle.com/competitions",
}

# --- relevance lexicon -------------------------------------------------------
# (label shown in the report, regular expression)
# Tier A: clinical practice, patients, disease, diagnostics, health data.
TIER_A = [
    ("clinical", r"\bclinical"),
    ("healthcare", r"\bhealthcare\b|\bhealth care\b|\bhealth data\b"),
    ("medical", r"\bmedical\b|\bmedicine"),
    ("patient", r"\bpatient"),
    ("diagnosis", r"\bdiagnos"),
    ("disease", r"\bdisease"),
    ("cancer", r"\bcancer\b|\btumou?r\b"),
    ("oncology", r"\boncolog"),
    ("radiology", r"\bradiolog|\bradiograph"),
    ("MRI", r"\bmri\b"),
    ("X-ray", r"\bx-?ray\b"),
    ("CT scan", r"\bct scan\b"),
    ("ultrasound", r"\bultrasound\b"),
    ("mammography", r"\bmammogra"),
    ("histopathology", r"\bhistopatholog|\bpathology slide\b"),
    ("biopsy", r"\bbiopsy\b"),
    ("ECG", r"\becg\b|\bekg\b"),
    ("EEG", r"\beeg\b"),
    ("EMG", r"\bemg\b"),
    ("sepsis", r"\bsepsis\b"),
    ("diabetes", r"\bdiabet"),
    ("cardiovascular", r"\bcardiovascular\b|\bcardiac\b|\bheart disease\b"),
    ("stroke", r"\bstroke\b"),
    ("epilepsy", r"\bepilep"),
    ("Alzheimer's", r"\balzheimer"),
    ("Parkinson's", r"\bparkinson"),
    ("dementia", r"\bdementia\b"),
    ("mental health", r"\bmental health\b|\bdepression\b|\bptsd\b|\bsuicide\b"),
    ("sleep", r"\bsleep state|\bsleep apnea|\bsleep\b"),
    ("COVID", r"\bcovid\b|\bsars-cov"),
    ("influenza", r"\binfluenza\b"),
    ("pandemic", r"\bpandemic\b"),
    ("epidemiology", r"\bepidemiolog"),
    ("hospital", r"\bhospital\b"),
    ("surgery", r"\bsurgic|\bsurgery\b"),
    ("vaccine", r"\bvaccin"),
    ("immunisation", r"\bimmuni[sz]"),
    ("EHR", r"\behr\b|\belectronic health"),
    ("clinical notes", r"\bclinical notes?\b"),
    ("dermatology", r"\bdermatolog|\bskin lesion"),
    ("ophthalmology", r"\bretina\b|\bfundus\b|\bophthalmolog|\bglaucoma\b"),
    ("dental", r"\bdental\b|\boral health\b"),
    ("hearing", r"\bhearing\b|\baudiolog"),
    ("triage", r"\btriage\b"),
    ("intensive care", r"\bintensive care\b|\bicu\b"),
    ("ventilation", r"\bintubat"),
    ("respiratory", r"\brespiratory\b|\bpneumonia\b|\basthma\b"),
    ("kidney", r"\bkidney\b|\brenal\b"),
    ("liver", r"\bliver\b|\bhepat"),
    ("anaemia", r"\ban[ae]mia\b"),
    ("malaria", r"\bmalaria\b"),
    ("tuberculosis", r"\btuberculo"),
    ("HIV", r"\bhiv\b"),
    ("maternal health", r"\bmaternal\b|\bobstetr"),
    ("neonatal", r"\bneonatal\b"),
    ("paediatrics", r"\bp[ae]diatric"),
    ("fracture", r"\bfracture\b"),
    ("spine", r"\bspine\b|\blumbar\b"),
    ("intracranial", r"\bintracranial\b|\baneurysm\b"),
    ("wearables", r"\bwearable"),
    ("gait", r"\bgait\b"),
    ("prosthetics", r"\bprosthes"),
    ("rehabilitation", r"\brehabilitat"),
    ("disability", r"\bdisabilit"),
    ("medication", r"\bmedication\b|\bdrug dosage\b"),
    ("therapy", r"\btherapy\b"),
    ("public health", r"\bwellbeing\b|\bsmoking\b|\bobesity\b|\bnutrition|\bbody mass"),
]

# Tier B: biomedical / life-science groundwork that is not itself a clinical task.
TIER_B = [
    ("protein", r"\bprotein"),
    ("molecule", r"\bmolecul"),
    ("drug discovery", r"\bdrug discovery\b|\bcompound\b|\bassay\b|\bbioassay\b"),
    ("genomics", r"\bgenomic|\bgenome\b|\bdna\b|\brna\b"),
    ("gene expression", r"\bgene expression\b|\bsingle-cell\b"),
    ("microbiome", r"\bmicrobiom"),
    ("mass spectra", r"\bmass spectra"),
    ("metabolites", r"\bmetabolit"),
    ("bioinformatics", r"\bbioinformatic|\bbiomedic"),
    ("cell imaging", r"\bcell segmentation\b|\bcell instance\b|\bcell type"),
    ("histology", r"\bhistolog"),
    ("RNA folding", r"\brna folding\b"),
]

RE_A = [(lab, re.compile(p)) for lab, p in TIER_A]
RE_B = [(lab, re.compile(p)) for lab, p in TIER_B]

# Contexts that make a clinical-sounding word mean something else entirely.
NEGATIVE = re.compile(
    r"\bplant patholog|\bcassava\b|\bleaf\b|\bleaves\b|\bcrop\b|\bagricultur"
    r"|\bcultivar|\bfarmer|\bweed\b|\bhandwriting\b|\binformation retrieval"
    r"|\bdigital learning\b|\bdistance learning\b|\bstudent|\bschool\b"
    r"|\btraffic\b|\bvehicle\b|\bretail\b|\be-commerce"
)

# Words too generic to make a task clinical on their own.
GENERIC_A = {"medical", "healthcare"}


def _text(comp):
    cats = " ".join((c.get("displayName") or "") for c in comp.get("categories", []))
    org = (comp.get("organization") or {}).get("name") or comp.get("hostName") or ""
    parts = [comp.get("title", ""), comp.get("briefDescription", ""), cats, org]
    return " ".join(parts).lower()


def classify(comp):
    """Return (tier, [labels]) — tier 'A', 'B' or None."""
    t = _text(comp)
    if NEGATIVE.search(t):
        return None, []
    a = [lab for lab, rx in RE_A if rx.search(t)]
    b = [lab for lab, rx in RE_B if rx.search(t)]
    a = list(dict.fromkeys(a))
    b = list(dict.fromkeys(b))
    # "medical"/"healthcare" alone are not enough when a genuine life-science
    # term is present: those tasks are biomedical groundwork, not bedside work.
    if a and b and set(a) <= GENERIC_A:
        return "B", b
    if a:
        return "A", a
    if b:
        return "B", b
    return None, []


# --- fetching ----------------------------------------------------------------
def fetch_page(page_token=None, page_size=100, retries=3):
    body = {
        "competitionIds": [],
        "search": "",
        "pageSize": page_size,
        "sortBy": "ListedDesc",
        "categoryIds": [],
        "hostSegmentIds": [],
        "groupIds": [],
        "tagIds": [],
    }
    if page_token:
        body["pageToken"] = page_token
    payload = json.dumps(body).encode()
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(API, data=payload, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Kaggle API failed after {retries} attempts: {last}")


def fetch_all():
    comps, token, page = {}, None, 0
    while True:
        d = fetch_page(token)
        batch = d.get("competitions") or []
        for c in batch:
            comps[c["id"]] = c
        page += 1
        token = d.get("nextPageToken")
        if not token or not batch or page > 60:
            break
        time.sleep(0.4)
    if not comps:
        raise RuntimeError("Kaggle returned zero competitions; refusing to overwrite state")
    return list(comps.values())


# --- shaping -----------------------------------------------------------------
def parse_dt(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def prize(c):
    r = c.get("reward") or {}
    q = r.get("quantity")
    cur = (r.get("id") or "").upper()
    if not q:
        return ""
    return f"${q:,.0f}" if cur == "USD" else f"{q:,} {cur}"


def row_for(c, now, first_seen):
    deadline = parse_dt(c.get("deadline"))
    days = (deadline - now).days if deadline else None
    tier, hits = classify(c)
    return {
        "id": int(c["id"]),
        "slug": c.get("competitionName", ""),
        "url": f"https://www.kaggle.com/c/{c.get('competitionName', '')}",
        "title": (c.get("title") or "").strip(),
        "host": c.get("hostName") or (c.get("organization") or {}).get("name") or "",
        "brief": (c.get("briefDescription") or "").strip(),
        "deadline": deadline.date().isoformat() if deadline else "",
        "days_left": days,
        "open": days is not None and days >= 0,
        "teams": c.get("totalTeams") or 0,
        "prize": prize(c),
        "tier": tier,
        "keywords": hits[:6],
        "first_seen": first_seen,
    }


# --- PDF ---------------------------------------------------------------------
CSS = """
body { font-family: sans-serif; font-size: 9pt; color: #1a1a1a; line-height: 1.35; }
h1 { font-size: 19pt; margin: 0 0 1mm 0; color: #0b3d5c; }
h2 { font-size: 12pt; color: #0b3d5c; margin: 6mm 0 2mm 0;
     border-bottom: 0.6pt solid #0b3d5c; padding-bottom: 1mm; }
h3 { font-size: 10pt; color: #1a1a1a; margin: 4mm 0 1mm 0; }
p { margin: 0 0 2mm 0; }
.kicker { font-size: 7.5pt; letter-spacing: 0.6pt; color: #0b6fa4;
          text-transform: uppercase; margin-bottom: 1mm; }
.meta { color: #555; font-size: 8pt; }
.lead { font-size: 9pt; color: #333; margin: 2mm 0 4mm 0; }
table { border-collapse: collapse; width: 100%; }
th { color: #0b3d5c; font-size: 7.2pt; text-align: left; letter-spacing: 0.2pt;
     padding: 1.4mm 2mm; font-weight: bold; border-bottom: 0.8pt solid #0b3d5c; }
td { border-bottom: 0.4pt solid #d9d9d9; padding: 1.8mm 2mm; vertical-align: top; font-size: 8.2pt; }
tr { break-inside: avoid; }
td { break-inside: avoid; }
.t { font-weight: bold; font-size: 9pt; color: #102a3a; }
.slug { font-family: monospace; font-size: 6.8pt; color: #0b6fa4; }
.sub { color: #555; font-size: 7.6pt; }
.kw { color: #6b4f00; font-size: 7.2pt; }
.tag { font-size: 6.8pt; font-weight: bold; }
.new { color: #b3261e; font-weight: bold; font-size: 7pt; }
.days { font-weight: bold; }
.soon { color: #b3261e; }
ul { margin: 0 0 2mm 4mm; padding: 0; }
li { margin: 0 0 1mm 0; font-size: 8.2pt; }
.note { font-size: 7.4pt; color: #666; }
"""


def _is(n):
    return "is" if n == 1 else "are"


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def short(s, n):
    s = re.sub(r"\s+", " ", esc(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def row_html(r, is_new):
    tier_tag = (
        '<span class="tag" style="color:#0b6fa4">CLINICAL</span>'
        if r["tier"] == "A"
        else '<span class="tag" style="color:#5b6b7a">BIOMEDICAL</span>'
    )
    if r["days_left"] is None:
        dcell = f'<span class="sub">{r["deadline"] or "n/a"}</span>'
    elif r["open"]:
        cls = ' class="soon"' if r["days_left"] <= 21 else ""
        dcell = f'{r["deadline"]}<br/><span class="days"{cls}>{r["days_left"]} days left</span>'
    else:
        dcell = f'{r["deadline"]}<br/><span class="sub">closed</span>'
    newbit = ' <span class="new">NEW</span>' if is_new else ""
    kw = ", ".join(r["keywords"])
    return (
        f"<td>{dcell}</td>"
        f"<td><span class=\"t\">{short(r['title'], 96)}</span>{newbit}<br/>"
        f"<span class=\"sub\">{short(r['host'], 54)}</span><br/>"
        f"<span class=\"sub\">{short(r['brief'], 175)}</span><br/>"
        f"<span class=\"slug\">{r['url']}</span><br/>{tier_tag} "
        f"<span class=\"kw\">matched: {esc(kw)}</span></td>"
        f"<td>{esc(r['prize'] or '—')}<br/><span class=\"sub\">{r['teams']:,} teams</span></td>"
    )


def table_html(rs, new_ids):
    # Header cells carry no fill: MuPDF Story repaints a filled header cell onto
    # later pages with no text, leaving a dark band over content.
    head = (
        '<table><thead><tr><th style="width:26mm">Deadline</th>'
        "<th>Competition</th>"
        '<th style="width:30mm">Prize</th></tr></thead><tbody>'
    )
    rows = "".join(
        "<tr>" + row_html(r, r["id"] in new_ids) + "</tr>" for r in rs
    )
    return head + rows + "</tbody></table>"


def build_html(rows, stats, now, months):
    open_rows = sorted(
        [r for r in rows if r["open"]],
        key=lambda r: (r["tier"] != "A", r["deadline"]),
    )
    closed_rows = sorted(
        [r for r in rows if not r["open"]], key=lambda r: r["deadline"], reverse=True
    )
    cutoff = (now - timedelta(days=months * 30)).date().isoformat()
    recent_closed = [r for r in closed_rows if r["deadline"] >= cutoff]
    older_closed = [r for r in closed_rows if r["deadline"] < cutoff]
    new_rows = [r for r in rows if r["id"] in stats["new_ids"]]
    # A baseline sweep has no previous run to differ from: do not badge every row NEW.
    badge = set() if stats["run_number"] == 1 else stats["new_ids"]

    open_tbl = (
        table_html(open_rows, badge)
        if open_rows
        else '<p class="note">No flagged competition is open for entry at this sweep; '
        "the next run will re-check.</p>"
    )
    recent_tbl = (
        table_html(recent_closed, badge)
        if recent_closed
        else '<p class="note">None in this window.</p>'
    )
    older_html = "".join(
        f"<li>{esc(r['deadline'])} — {short(r['title'], 92)} "
        f'<span class="sub">({r["tier"]}, {esc(r["prize"] or "no prize")})</span></li>'
        for r in older_closed
    )
    if stats["run_number"] == 1:
        new_section = (
            "<h2>New since the last sweep</h2>"
            '<p class="note">Baseline sweep: every flagged competition below is newly recorded. '
            "Later reports list only competitions added to the listing since the previous sweep.</p>"
        )
    elif new_rows:
        new_section = (
            f"<h2>New since the last sweep ({len(new_rows)})</h2>"
            + table_html(new_rows, badge)
        )
    else:
        new_section = (
            "<h2>New since the last sweep</h2>"
            '<p class="note">No new clinical or biomedical competition was listed since the last sweep.</p>'
        )

    n_a = sum(1 for r in rows if r["tier"] == "A")
    n_b = len(rows) - n_a
    return f"""<html><body>
<div class="kicker">Kaggle · clinical competition sweep</div>
<h1>Clinical &amp; biomedical competitions on Kaggle</h1>
<p class="meta">Sweep #{stats['run_number']} · generated {now.strftime('%d %B %Y, %H:%M UTC')} ·
{stats['scanned']:,} competitions scanned · {len(rows)} flagged · last sweep {stats['last_run'] or '—'}</p>
<p class="lead">Every competition listed by Kaggle's competition service was pulled and screened against a
clinical lexicon ({len(TIER_A)} patterns) and a biomedical lexicon ({len(TIER_B)} patterns).
<b>CLINICAL</b> marks patient, disease, diagnostic or health-services tasks;
<b>BIOMEDICAL</b> marks molecular, genomic or life-science groundwork.
The lexicon terms that triggered each match are printed so the call can be checked.</p>

<h3>The numbers</h3>
<ul>
<li><b>{n_a}</b> clinical and <b>{n_b}</b> biomedical competitions flagged out of {stats['scanned']:,} listed.</li>
<li><b>{len(open_rows)}</b> {_is(len(open_rows))} open for entry right now
({sum(1 for r in open_rows if r['tier'] == 'A')} clinical, {sum(1 for r in open_rows if r['tier'] == 'B')} biomedical).</li>
<li><b>{len(new_rows)}</b> flagged for the first time in this sweep; {len(recent_closed)} closed within the
last {months} months; {len(older_closed)} earlier, listed at the end.</li>
</ul>

<h2>Open now ({len(open_rows)})</h2>
<p class="note">Sorted by closing date, clinical tasks first. Anything under 21 days is highlighted.</p>
{open_tbl}

{new_section}

<h2>Closed within the last {months} months ({len(recent_closed)})</h2>
<p class="note">Datasets and community solutions usually stay available and are reusable for a new study.</p>
{recent_tbl}

<h2>Earlier ({len(older_closed)})</h2>
<ul>{older_html or '<li>None.</li>'}</ul>

<h2>Method &amp; limits</h2>
<p class="note">Source: Kaggle's public competition listing service
(POST /api/i/competitions.CompetitionService/ListCompetitions), paginated 100 records per page until the
listing is exhausted; no account or API key involved. That service ignores its own search parameter, so screening
runs locally over title, brief description, host and competition tags, then the match is tiered.
Limits: wording that avoids every lexicon term is missed (false negative), and a term such as "medicine" can flag a
biomedical rather than bedside task (false positive) — the matched terms are printed for that reason.
Deadlines are Kaggle entry deadlines.</p>
<p class="note">Generated by kaggle_sweep.py · {stats['pdf_name']} · data: latest_flagged.csv / .json</p>
</body></html>"""


def render_pdf(html_str, out_path):
    story = pymupdf.Story(html=html_str, user_css=CSS)
    w, h, m = 595, 842, 38

    def rectfn(num, filled):
        return (pymupdf.paper_rect("a4"), pymupdf.Rect(m, m, w - m, h - m), pymupdf.Identity)

    doc = story.write_with_links(rectfn)
    for i, page in enumerate(doc):
        page.insert_text(
            (m, h - m + 16),
            f"Kaggle clinical competition sweep · page {i + 1} of {doc.page_count}",
            fontsize=6.8,
            color=(0.42, 0.42, 0.42),
        )
    doc.set_metadata(
        {
            "title": "Kaggle clinical competition sweep",
            "author": "Hermes Agent",
            "subject": "Clinically relevant Kaggle competitions",
            "keywords": "kaggle, clinical, biomedical, competitions",
        }
    )
    doc.save(str(out_path), garbage=3, deflate=True)
    return doc.page_count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=24, help="recently-closed window")
    ap.add_argument("--no-pdf", action="store_true")
    ap.add_argument("--out", default=None, help="PDF output path override")
    ap.add_argument("--prize-only", action="store_true",
                    help="summarise only competitions carrying a cash prize (the weekly brief asks for these)")
    args = ap.parse_args()

    DATA.mkdir(exist_ok=True)
    REPORTS.mkdir(exist_ok=True)
    now = datetime.now(timezone.utc)
    today = now.date().isoformat()

    raw = fetch_all()
    state_path = DATA / "state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    first_seen = state.get("first_seen", {})
    prev_ids = set(int(k) for k in first_seen)

    rows, new_ids = [], set()
    for c in raw:
        tier, _ = classify(c)
        if not tier:
            continue
        cid = int(c["id"])
        if str(cid) not in first_seen:
            first_seen[str(cid)] = today
            new_ids.add(cid)
        rows.append(row_for(c, now, first_seen[str(cid)]))

    rows.sort(key=lambda r: (not r["open"], r["deadline"]))
    stats = {
        "today": today,
        "prev_ids": prev_ids,
        "new_ids": new_ids,
        "scanned": len(raw),
        "run_number": int(state.get("runs", 0)) + 1,
        "last_run": state.get("last_run"),
        "pdf_name": f"kaggle_clinical_sweep_{today}.pdf",
    }

    (DATA / "latest_raw.json").write_text(json.dumps(raw, indent=0))

    with (DATA / "latest_flagged.csv").open("w", newline="") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "deadline", "days_left", "status", "tier", "title", "slug", "url",
                "host", "prize", "teams", "keywords", "first_seen", "brief",
            ],
        )
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    "deadline": r["deadline"],
                    "days_left": r["days_left"],
                    "status": "open" if r["open"] else "closed",
                    "tier": "clinical" if r["tier"] == "A" else "biomedical",
                    "title": r["title"],
                    "slug": r["slug"],
                    "url": r["url"],
                    "host": r["host"],
                    "prize": r["prize"],
                    "teams": r["teams"],
                    "keywords": "; ".join(r["keywords"]),
                    "first_seen": r["first_seen"],
                    "brief": r["brief"],
                }
            )
    (DATA / "latest_flagged.json").write_text(json.dumps(rows, indent=1))

    pdf_path = Path(args.out) if args.out else REPORTS / stats["pdf_name"]
    pages = 0
    if not args.no_pdf:
        pages = render_pdf(build_html(rows, stats, now, args.months), pdf_path)

    state_path.write_text(
        json.dumps(
            {
                "first_seen": first_seen,
                "last_run": today,
                "runs": stats["run_number"],
                "last_scanned": len(raw),
                "last_flagged": len(rows),
            },
            indent=1,
        )
    )

    # --prize-only: the weekly brief asks for money-backed competitions only. Doing it here
    # rather than in the agent prompt keeps the filter deterministic and stops the agent
    # writing helper scripts into a scratch directory it cannot write to.
    sel = [r for r in rows if r["prize"]] if args.prize_only else rows
    print(
        json.dumps(
            {
                "scanned": len(raw),
                "flagged": len(rows),
                "prize_backed": sum(1 for r in rows if r["prize"]),
                "clinical": sum(1 for r in sel if r["tier"] == "A"),
                "biomedical": sum(1 for r in sel if r["tier"] == "B"),
                "open": sum(1 for r in sel if r["open"]),
                "open_prize": [
                    {"title": r["title"], "url": r["url"], "deadline": r["deadline"],
                     "days_left": r["days_left"], "prize": r["prize"],
                     "teams": r["teams"], "tier": r["tier"]}
                    for r in sorted(sel, key=lambda x: (x["days_left"] is None, x["days_left"] or 0))
                    if r["open"]
                ] if args.prize_only else [],
                "new": len(new_ids),
                "pdf": str(pdf_path) if not args.no_pdf else None,
                "pages": pages,
                "csv": str(DATA / "latest_flagged.csv"),
                "run": stats["run_number"],
            },
            indent=1,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"SWEEP FAILED: {e}", file=sys.stderr)
        sys.exit(1)
