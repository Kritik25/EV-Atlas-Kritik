# EV Atlas

Created by Kritik Pandey. A college project on the global electric car market.

[Project overview and screenshots](../README.md)

## Run the website

Open PowerShell in the project folder. With Python 3.9 or later installed, run the following commands.

```powershell
python -m pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The world map, year and market filters, story, and downloads work with the bundled files. Select a market and follow **Market details** to see its outline and sales for the selected year. India uses the detailed Survey of India map.

## Project architecture

The CSV data feeds the Tableau workbook. Once you publish the dashboard and story to Tableau Public, EV Atlas displays those views at the top of the corresponding sections. The site also has a browser dashboard that works locally without a published workbook.

## Open and publish the Tableau workbook

1. Open `tableau/EV Atlas.twbx` in Tableau Desktop or Tableau Public. It was tested in Tableau Public 2026.3.2.
2. Explore **EV Market Dashboard**, **India Market**, **Electric Car Powertrains**, and **EV Market Story**. The workbook includes both ready-to-use Tableau data extracts, the source CSVs, and the official India map. The Tableau dashboard’s Year and Market menus update its figures, map, and trend. Electric Car Sales by Country uses the selected year.
3. To publish under your name, sign in to your Tableau Public profile from Tableau and use **Save to Tableau Public**.
4. Open each published view and copy its link. Set the two links in PowerShell, then start the website from the same window. Both the Tableau Public profile link and the shorter embed link work.

[EV Market Dashboard](https://public.tableau.com/views/EVAtlas/EVMarketDashboard) · [EV Market Story](https://public.tableau.com/views/EVAtlas/EVMarketStory)

EV Atlas embeds the published dashboard and story by default. To use another published copy, set the corresponding Tableau Public links before starting Flask.

```powershell
$env:EV_ATLAS_TABLEAU_DASHBOARD = 'https://public.tableau.com/views/EVAtlas/EVMarketDashboard'
$env:EV_ATLAS_TABLEAU_STORY = 'https://public.tableau.com/views/EVAtlas/EVMarketStory'
python app.py
```

## Data and boundaries

- The website and Tableau workbook use International Energy Agency electric car data processed by Our World in Data. **Electric cars** include battery-electric cars and plug-in hybrids. The market is the country where cars were sold. The World series comes from the source. Coverage varies by market, year, and metric. [Sales counts](https://ourworldindata.org/grapher/electric-car-sales) · [Share of new car sales](https://ourworldindata.org/grapher/electric-car-sales-share) · [Cars on the road](https://ourworldindata.org/grapher/electric-car-stocks) · [Battery-electric share of electric car sales](https://ourworldindata.org/grapher/bev-share-new-ev)
- The local `data/ev_market.csv` combines those series by market and year. Shares use fractions between 0 and 1. Blank values indicate unavailable data. Manufacturer sales, production locations, model specifications, and customer ratings are outside the coverage of these series.
- The world map uses Natural Earth's **India point of view** country boundaries. The detailed India map uses Survey of India state and union territory boundaries. [World boundary archive](https://naturalearth.s3.amazonaws.com/10m_cultural/ne_10m_admin_0_countries_ind.zip) · [Survey of India political map](https://surveyofindia.gov.in/pages/political-map-of-india) · [Digital boundaries via DataMeet](https://github.com/ramSeraph/indian_admin_boundaries/releases/tag/states)
- The [senior's GitHub project](https://github.com/PRIYALGUPTA-92/ev-market-web-integration) served as the assignment reference. [Hero photo via Unsplash](https://images.unsplash.com/photo-1560958089-b8a1929cea89)

To refresh the source data and world geometry, run `python -m pip install "pyshp>=2.3,<3" pyproj shapely` and then `python tableau/generate_data.py`. Install `tableauhyperapi==0.0.27579` with pip, then run `python tableau/build_workbook.py` to rebuild the Tableau extracts and package the refreshed workbook.
