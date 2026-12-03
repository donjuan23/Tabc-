"""
Daily check for new TABC liquor license applications in one area.

Runs on GitHub Actions (see .github/workflows/tabc-alerts.yml).
- Downloads TABC's pending new-application data from the Texas Open Data Portal.
- Keeps the ones in your area (AREA_TYPE / AREA below, or set them as workflow env vars).
- Compares against seen_applications.json (saved in the repo) and prints any new ones.
- Writes new_applications.md for the workflow to turn into a GitHub issue,
  which makes GitHub email / notify you.
"""
import json
import os
import re
import urllib.request

API = "https://data.texas.gov/resource/mxm5-tdpj.json?$limit=50000"
AREA_TYPE = os.environ.get("AREA_TYPE", "city")   # city, county or zip
AREA = os.environ.get("AREA", "Austin")
SEEN_FILE = "seen_applications.json"
OUT_FILE = "new_applications.md"
PAGE_URL = os.environ.get("PAGE_URL", "")          # optional link to licenses.html


def find_col(keys, include, exclude=None):
    for pattern in include:
        for k in keys:
            if re.search(pattern, k, re.I) and not (exclude and re.search(exclude, k, re.I)):
                return k
    return None


def detect(rows):
    keys = []
    for r in rows[:200]:
        for k in r:
            if k not in keys:
                keys.append(k)
    not_owner = r"mail|owner|applicant|billing"
    return {
        "id": find_col(keys, [r"^application_?id$", r"application_?(number|no)", r"^app.*id", r"^id$"]),
        "date": find_col(keys, [r"submi", r"received", r"applic.*date", r"date"], r"expir|update"),
        "name": find_col(keys, [r"trade", r"dba", r"business", r"location.*name", r"premise.*name", r"name"], r"owner|contact"),
        "owner": find_col(keys, [r"owner", r"applicant", r"legal.*name"]),
        "addr": find_col(keys, [r"^address$", r"premise.*addr", r"location.*addr", r"address"], not_owner),
        "city": find_col(keys, [r"^city$", r"premise.*city", r"location.*city", r"city"], not_owner),
        "zip": find_col(keys, [r"^zip", r"premise.*zip", r"location.*zip", r"zip"], not_owner),
        "county": find_col(keys, [r"county"]),
        "type": find_col(keys, [r"license_?type", r"primary.*type", r"type"], r"status"),
    }


def main():
    req = urllib.request.Request(API, headers={"User-Agent": "tabc-alerts (GitHub Actions)"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        rows = json.load(resp)
    cols = detect(rows)
    print("Detected columns:", cols)

    col = cols.get(AREA_TYPE)
    if not col:
        raise SystemExit(f"No '{AREA_TYPE}' column found in the dataset. Columns: {list(rows[0].keys()) if rows else []}")

    want = re.sub(r"\s+COUNTY$", "", AREA.strip().upper())

    def in_area(r):
        v = str(r.get(col, "")).strip().upper()
        if AREA_TYPE == "zip":
            return v.startswith(want[:5])
        return v == want or re.sub(r"\s+COUNTY$", "", v) == want

    def app_id(r):
        return str(r[cols["id"]]) if cols["id"] and r.get(cols["id"]) else json.dumps(r, sort_keys=True)

    area_rows = [r for r in rows if in_area(r)]
    print(f"{len(rows)} pending statewide, {len(area_rows)} in {AREA}")

    first_run = not os.path.exists(SEEN_FILE)
    seen = set() if first_run else set(json.load(open(SEEN_FILE)))
    new = [r for r in area_rows if app_id(r) not in seen]
    new.sort(key=lambda r: str(r.get(cols["date"] or "", "")), reverse=True)

    # Remember everything currently pending plus anything seen before (so nothing re-alerts)
    json.dump(sorted(seen | {app_id(r) for r in area_rows}), open(SEEN_FILE, "w"), indent=0)

    if first_run:
        body = [f"Tracking has started for **{AREA}**. There are **{len(area_rows)}** pending new license applications right now.",
                "From now on you'll get an issue (and an email) whenever new ones appear."]
        title = f"TABC alerts are on for {AREA} ({len(area_rows)} pending)"
    elif new:
        title = f"{len(new)} new TABC application{'s' if len(new) != 1 else ''} in {AREA}"
        body = []
        for r in new:
            g = lambda k: str(r.get(cols[k], "")).strip() if cols[k] else ""
            line = f"### {g('name') or 'Unnamed applicant'}\n"
            details = [
                ("Filed", g("date")[:10]),
                ("Address", ", ".join(x for x in [g("addr"), g("city"), g("zip")[:5]] if x)),
                ("License type", g("type")),
                ("Owner / applicant", g("owner")),
                ("Application", g("id")),
            ]
            line += "\n".join(f"- **{k}:** {v}" for k, v in details if v)
            body.append(line)
    else:
        print("No new applications.")
        return

    if PAGE_URL:
        body.append(f"\n[Open the full list]({PAGE_URL})")
    with open(OUT_FILE, "w") as f:
        f.write(title + "\n" + "\n\n".join(body) + "\n")
    print(title)


if __name__ == "__main__":
    main()
