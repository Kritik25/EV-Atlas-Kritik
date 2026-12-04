import csv
from os import environ
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, render_template, send_from_directory

app = Flask(__name__)
ROOT = Path(__file__).resolve().parent
WORKBOOK = "EV Atlas.twbx"
TABLEAU_PUBLIC_WORKBOOK = "https://public.tableau.com/views/EVAtlas_17963323997720"
TABLEAU_PREVIEW = ROOT / "docs" / "images" / "tableau-dashboard.png"
NUMERIC_FIELDS = {
    "year": int,
    "electric_sales": int,
    "electric_share": float,
    "electric_stock": int,
    "battery_share": float,
}


def read_data():
    with (ROOT / "data" / "ev_market.csv").open(encoding="utf-8", newline="") as source:
        return [
            {key: (NUMERIC_FIELDS.get(key, str)(value) if value else None)
             for key, value in record.items()}
            for record in csv.DictReader(source)
        ]


def public_view(setting, view):
    value = environ.get(setting, f"{TABLEAU_PUBLIC_WORKBOOK}/{view}").strip()
    try:
        url = urlsplit(value)
    except ValueError:
        return None
    if url.scheme != "https" or url.netloc.lower() != "public.tableau.com":
        return None

    parts = url.path.strip("/").split("/")
    if len(parts) == 3 and parts[0] == "views":
        workbook, view = parts[1:]
    elif len(parts) == 6 and parts[:2] == ["app", "profile"] and parts[3] == "viz":
        workbook, view = parts[4:]
    else:
        return None
    if workbook and view:
        return f"https://public.tableau.com/views/{workbook}/{view}"
    return None


@app.get("/")
def home():
    data = read_data()
    years = sorted({row["year"] for row in data
                    if row["code"] == "OWID_WRL" and row["electric_sales"] is not None})
    countries = sorted({(row["country"], row["code"]) for row in data if row["code"] != "OWID_WRL"})
    return render_template(
        "index.html", data=data, years=years, countries=countries,
        workbook_ready=(ROOT / "tableau" / WORKBOOK).is_file(),
        tableau_preview_ready=TABLEAU_PREVIEW.is_file(),
        tableau_dashboard=public_view("EV_ATLAS_TABLEAU_DASHBOARD", "EVMarketDashboard"),
        tableau_story=public_view("EV_ATLAS_TABLEAU_STORY", "EVMarketStory"),
    )


@app.get("/download/workbook")
def download_workbook():
    return send_from_directory(ROOT / "tableau", WORKBOOK, as_attachment=True)


@app.get("/tableau/preview.png")
def tableau_preview():
    return send_from_directory(TABLEAU_PREVIEW.parent, TABLEAU_PREVIEW.name)


@app.get("/download/data")
def download_data():
    return send_from_directory(ROOT / "data", "ev_market.csv", as_attachment=True)


if __name__ == "__main__":
    app.run()
