"""Build the editable EV Atlas Tableau workbook and package its local data."""

import csv
from copy import deepcopy
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "ev_market.csv"
MAP_DATA = ROOT / "data" / "world_map.csv"
MAP = ROOT / "static" / "img" / "india-survey-map.png"
WORKBOOK = ROOT / "tableau" / "EV Atlas.twbx"
SOURCE = "federated.ev_atlas"
MAP_SOURCE = "federated.world_map"
CAPTIONS = {
    SOURCE: "Electric car market | IEA via Our World in Data",
    MAP_SOURCE: "World geography | Natural Earth India perspective",
}
SOURCE_FILES = {SOURCE: DATA, MAP_SOURCE: MAP_DATA}
DATA_FIELDS = {
    SOURCE: ("country", "code", "year", "electric_sales", "electric_share", "electric_stock", "battery_share"),
    MAP_SOURCE: ("country", "code", "year", "polygon", "point", "map_x", "map_y", "electric_share"),
}
USER = "http://www.tableausoftware.com/xml/user"
ET.register_namespace("user", USER)
FIELDS = {
    "country": ("Market", "string", "dimension", "nominal"),
    "code": ("Market Code", "string", "dimension", "nominal"),
    "year": ("Year", "string", "dimension", "nominal"),
    "electric_sales": ("Electric Cars Sold", "integer", "measure", "quantitative"),
    "electric_share": ("Electric Share of New Car Sales", "real", "measure", "quantitative"),
    "electric_stock": ("Electric Cars on the Road", "integer", "measure", "quantitative"),
    "battery_share": ("Battery-electric Share of EV Sales", "real", "measure", "quantitative"),
    "hybrid_share": ("Plug-in Hybrid Share of EV Sales", "real", "measure", "quantitative"),
    "polygon": ("Polygon ID", "string", "dimension", "nominal"),
    "point": ("Polygon Vertex", "integer", "dimension", "ordinal"),
    "map_x": ("Longitude position", "real", "measure", "quantitative"),
    "map_y": ("Latitude position", "real", "measure", "quantitative"),
}
PARAMETER_FIELDS = (
    ("[Parameter 1]", "Year"),
    ("[Parameter 2]", "Market"),
)
YEAR_PARAM, MARKET_PARAM = (f"[Parameters].{key}" for key, _ in PARAMETER_FIELDS)
CALCULATIONS = {
    "hybrid_share": "1 - [battery_share]",
    "selected_year": f'IF [year] = {YEAR_PARAM} THEN "Show" ELSE "Hide" END',
    "through_year": f'IF [year] <= {YEAR_PARAM} THEN "Show" ELSE "Hide" END',
    "selected_market": f'IF [country] = {MARKET_PARAM} THEN "Show" ELSE "Hide" END',
    "selected_outline": f'IF {MARKET_PARAM} = "World" OR [country] = {MARKET_PARAM} THEN "Show" ELSE "Hide" END',
    "reported_country": 'IF [code] <> "OWID_WRL" AND NOT ISNULL([electric_sales]) THEN "Show" ELSE "Hide" END',
}
for name, caption in (
    ("selected_year", "Selected year"), ("through_year", "Through selected year"),
    ("selected_market", "Selected market"), ("selected_outline", "Selected map outline"),
    ("reported_country", "Reported country sales"),
):
    FIELDS[name] = (caption, "string", "dimension", "nominal")

AGG = {"None": "none", "Sum": "sum", "Avg": "avg"}
SALES = ("electric_sales", "Sum")
SHARE = ("electric_share", "Avg")
STOCK = ("electric_stock", "Sum")
BATTERY = ("battery_share", "Avg")
HYBRID = ("hybrid_share", "Avg")
YEAR = ("year", "None")
COUNTRY_CODE = ("code", "None")


def node(parent, tag, attrs=None, text=None, **kwargs):
    child = ET.SubElement(parent, tag, (attrs or {}) | kwargs)
    child.text = text
    return child


def field(parent, key):
    caption, datatype, role, field_type = FIELDS[key]
    col = node(parent, "column", name=f"[{key}]", caption=caption,
               datatype=datatype, role=role, type=field_type)
    if key in CALCULATIONS:
        node(col, "calculation", {"class": "tableau"}, formula=CALCULATIONS[key])
    return col


def source_ref(parent, source):
    return node(node(parent, "datasources"), "datasource", caption=CAPTIONS[source], name=source)


def parameter_fields(datasources, years, countries, selected_year, selected_market):
    parameters = node(datasources, "datasource", {
        "hasconnection": "false", "inline": "true", "name": "Parameters", "version": "18.1",
    })
    node(parameters, "aliases", enabled="yes")
    for (key, caption), values, current in zip(
        PARAMETER_FIELDS, (years, countries), (selected_year, selected_market)
    ):
        column = node(parameters, "column", {
            "caption": caption, "datatype": "string", "name": key, "param-domain-type": "list",
            "role": "measure", "type": "nominal", "value": f'"{current}"',
        })
        node(column, "calculation", {"class": "tableau"}, formula=f'"{current}"')
        items = node(column, "members")
        for value in values:
            node(items, "member", value=f'"{value}"')
    return parameters.findall("column")


def data_sources(root, years, countries, selected_year, selected_market):
    datasources = node(root, "datasources")
    parameters = parameter_fields(datasources, years, countries, selected_year, selected_market)
    for source, path in SOURCE_FILES.items():
        connection = source.replace("federated.", "textscan.", 1)
        ds = node(datasources, "datasource", caption=CAPTIONS[source],
                  name=source, inline="true", version="18.1")
        federation = node(ds, "connection", {"class": "federated"})
        named = node(node(federation, "named-connections"), "named-connection",
                     caption=path.name, name=connection)
        node(named, "connection", {
            "class": "textscan", "directory": "Data", "filename": path.name,
            "password": "", "server": "", "workgroup-auth-mode": "as-is",
        })
        table = node(federation, "relation", name=path.name, type="table",
                     connection=connection, table=f"[{path.name}]")
        cols = node(table, "columns", {"character-set": "UTF-8", "header": "yes",
                                      "locale": "en_US", "separator": ","})
        fields = DATA_FIELDS[source]
        for index, key in enumerate(fields):
            node(cols, "column", datatype=FIELDS[key][1], name=key, ordinal=str(index))
        node(ds, "aliases", enabled="yes")
        calculations = ("selected_year", "selected_outline") if source == MAP_SOURCE else (
            "hybrid_share", "selected_year", "through_year", "selected_market", "reported_country",
        )
        for key in (*fields, *calculations):
            field(ds, key)
        add_extract(ds, path, fields)
    return parameters


def add_extract(datasource, path, fields):
    extract = node(datasource, "extract", {
        "count": "-1", "enabled": "true", "units": "records",
    })
    connection = node(extract, "connection", {
        "access_mode": "readonly", "author-locale": "en_US", "class": "hyper",
        "dbname": "Data/" + path.with_suffix(".hyper").name, "default-settings": "hyper",
        "schema": "Extract", "sslmode": "", "tablename": "Extract",
    })
    node(connection, "relation", name="Extract", table="[Extract].[Extract]", type="table")
    metadata = node(connection, "metadata-records")
    type_ids = {"string": "129", "integer": "20", "real": "5"}
    for index, key in enumerate(fields):
        datatype = FIELDS[key][1]
        column = node(metadata, "metadata-record", {"class": "column"})
        content = {
            "remote-name": key, "remote-type": type_ids[datatype], "local-name": f"[{key}]",
            "parent-name": "[Extract]", "remote-alias": key, "ordinal": str(index),
            "family": path.stem, "local-type": datatype,
            "aggregation": "Count" if datatype == "string" else "Sum", "contains-null": "true",
        }
        for key, value in content.items():
            node(column, key, text=value)


def local(ref):
    key, aggregation = ref
    field_type = FIELDS[key][3] if aggregation == "None" else "quantitative"
    return f"[{AGG[aggregation]}:{key}:{field_type[0]}k]"


def qualified(ref, source=SOURCE):
    return f"[{source}].{local(ref)}"


def dependencies(view, refs, source):
    deps = node(view, "datasource-dependencies", datasource=source)
    unique = sorted(set(refs))
    for key in sorted({key for key, _ in unique} | set(DATA_FIELDS[source])):
        field(deps, key)
    for key, aggregation in unique:
        node(deps, "column-instance", column=f"[{key}]", derivation=aggregation,
             name=local((key, aggregation)), pivot="key",
             type=FIELDS[key][3] if aggregation == "None" else "quantitative")


def caption(parent, text, size="13", color="#1a382e", bold="true"):
    parent = node(parent, "formatted-text")
    node(parent, "run", text=text, bold=bold, fontcolor=color, fontsize=size, fontname="Tableau Book")


def title(sheet, text, size):
    caption(node(node(sheet, "layout-options"), "title"), text, size=size)


def identifier(parent, name):
    uid = str(uuid5(NAMESPACE_URL, "ev-atlas/" + name)).upper()
    node(parent, "simple-id", uuid="{" + uid + "}")


def rules(parent, element, **attrs):
    container = node(parent, "style")
    rule = node(container, "style-rule", element=element)
    for attr, value in attrs.items():
        node(rule, "format", attr=attr, value=value)
    return rule


def create_sheet(worksheets, parameter_columns, name, mark, row=None, col=None, label=None,
                 filters=(), metric_format=None, source=SOURCE, polygon_map=False):
    sheet = node(worksheets, "worksheet", name=name)
    title(sheet, name, "12")
    table = node(sheet, "table")
    view = node(table, "view")
    source_ref(view, source)
    node(view.find("datasources"), "datasource", name="Parameters")
    parameter_deps = node(view, "datasource-dependencies", datasource="Parameters")
    parameter_deps.extend(deepcopy(parameter_columns))
    detail = ("polygon", "None")
    path = ("point", "None")
    refs = [ref for ref in (row, col, label) if ref] + [ref for ref, _ in filters]
    if polygon_map:
        refs.extend((SHARE, detail, path, ("country", "None")))
    dependencies(view, refs, source)
    for ref, value in filters:
        filtering = node(view, "filter", {"class": "categorical"}, column=qualified(ref, source))
        node(filtering, "groupfilter", function="member", level=local(ref), member=f'"{value}"')
    if filters:
        slices = node(view, "slices")
        for ref, _ in filters:
            node(slices, "column", text=qualified(ref, source))
    node(view, "aggregation", value="true")

    rule = rules(table, "cell")
    if metric_format:
        node(rule, "format", attr="text-format", field=qualified(label or row or col, source),
             value=metric_format)
    if polygon_map:
        node(rule, "format", attr="text-format", field=qualified(SHARE, source), value="c0.0%")
        axes = node(table.find("style"), "style-rule", element="axis")
        for ref in (row, col):
            node(axes, "format", attr="display", field=qualified(ref, source), value="false")

    pane = node(node(table, "panes"), "pane")
    node(node(pane, "view"), "breakdown", value="auto")
    node(pane, "mark", {"class": mark})
    if polygon_map:
        encodings = node(pane, "encodings")
        node(encodings, "color", column=qualified(SHARE, source))
        node(encodings, "lod", column=qualified(("country", "None"), source))
        node(encodings, "lod", column=qualified(detail, source))
        node(encodings, "path", column=qualified(path, source))
    elif label:
        node(node(pane, "encodings"), "text", column=qualified(label, source))

    style = {
        "mark-color": "#28775d",
        "mark-labels-show": "true" if label else "false",
        "mark-labels-cull": "true",
    }
    if mark == "Text":
        style.update({"font-size": "20", "color": "#194b39"})
    if polygon_map:
        style.update({"has-stroke": "true", "stroke-color": "#f4f7f1"})
    rules(pane, "mark", **style)
    node(table, "rows", text=qualified(row, source) if row else None)
    node(table, "cols", text=qualified(col, source) if col else None)
    identifier(sheet, name)


class Dashboard:
    def __init__(self, parent, name, size=(1200, 850), story=False, parameters=(), width_range=None):
        attrs = {"type": "storyboard"} if story else {}
        self.element = node(parent, "dashboard", attrs, name=name)
        self.name = name
        self.width, self.height = size
        self.sheets = []
        self.zone_id = 0
        title(self.element, name + " | Created by Kritik Pandey", "24")
        rules(self.element, "dashboard", **{"background-color": "#edf3eb"})
        min_width, max_width = width_range or (self.width, self.width)
        node(self.element, "size", {"maxwidth": str(max_width), "minwidth": str(min_width),
                                    "maxheight": str(self.height), "minheight": str(self.height),
                                    "sizing-mode": "range" if width_range else "fixed"})
        if parameters:
            node(node(self.element, "datasources"), "datasource", name="Parameters")
            deps = node(self.element, "datasource-dependencies", datasource="Parameters")
            deps.extend(deepcopy(parameters))
        self.zones = node(self.element, "zones")
        self.root = self.zone((0, 0, *size), "layout-basic")

    def zone(self, box, kind=None, parent=None, **attrs):
        self.zone_id += 1
        x, y, w, h = box
        place = {"x": str(round(x / self.width * 100000)), "y": str(round(y / self.height * 100000)),
                 "w": str(round(w / self.width * 100000)), "h": str(round(h / self.height * 100000)),
                 "id": str(self.zone_id)}
        if kind:
            place["type-v2"] = kind
        return node(self.zones if parent is None else parent, "zone", place | attrs)

    def text(self, box, text, size="12", color="#355349", bold="false"):
        caption(self.zone(box, "text"), text, size, color, bold)

    def card(self, box, name):
        self.sheets.append(name)
        zone = self.zone(box, name=name)
        style = node(zone, "zone-style")
        for attr, value in (
            ("background-color", "#ffffff"), ("border-color", "#d7e3d6"),
            ("border-width", "1"), ("border-style", "solid"), ("padding", "7"),
        ):
            node(style, "format", attr=attr, value=value)

    def parameter(self, box, ref):
        self.zone(box, "paramctrl", param=ref, mode="compact")

    def complete(self):
        identifier(self.element, self.name)


def market(parent, parameters):
    d = Dashboard(parent, "EV Market Dashboard", size=(1200, 1080), parameters=parameters, width_range=(820, 890))
    d.text((24, 12, 1152, 48), "EV ATLAS | Electric Car Market", "25", "#183a2c", "true")
    d.parameter((24, 64, 168, 57), YEAR_PARAM)
    d.parameter((209, 64, 270, 57), MARKET_PARAM)
    d.text((503, 76, 669, 44), "Changes update the figures, map, and sales trend.")
    for index, name in enumerate(("EVs Sold", "EV Share of Sales",
                                  "EVs on the Road", "BEV Share of EVs")):
        d.card((24 + index * 292, 138, 276, 103), name)
    d.card((24, 258, 741, 460), "Electric Share of New Car Sales by Market")
    d.card((783, 258, 393, 460), "Electric Car Sales by Country")
    d.text((24, 724, 1152, 30), "The country comparison shows reported sales for the selected year.")
    d.card((24, 762, 1152, 257), "Electric Car Sales by Year")
    d.text((24, 1032, 1152, 38), "Created by Kritik Pandey  |  IEA via Our World in Data  |  Map boundaries from Natural Earth’s India perspective")
    d.complete()
    return d


def india_market(parent, parameters):
    d = Dashboard(parent, "India Market", parameters=parameters[:1])
    d.text((24, 12, 1152, 50), "EV ATLAS | India", "25", "#183a2c", "true")
    d.text((24, 65, 865, 33), "India electric car sales and adoption")
    d.parameter((950, 53, 223, 53), YEAR_PARAM)
    d.card((24, 115, 278, 115), "Electric Cars Sold in India")
    d.card((320, 115, 278, 115), "India Electric Sales Share")
    d.card((24, 250, 574, 503), "Electric Car Sales in India by Year")
    d.text((625, 114, 548, 38), "India | Survey of India boundaries", "16", "#183a2c", "true")
    d.zone((625, 163, 548, 557), "bitmap", **{"is-scaled": "1", "param": f"Image/{MAP.name}"})
    d.text((625, 735, 548, 56), "Source: Survey of India, Government of India, via DataMeet.")
    d.text((24, 807, 1140, 29), "Created by Kritik Pandey  |  Sales and sales shares from IEA via Our World in Data")
    d.complete()
    return d


def technology(parent, parameters):
    d = Dashboard(parent, "Electric Car Powertrains", parameters=parameters[:1])
    d.text((24, 12, 1152, 50), "EV ATLAS | Battery-electric & Plug-in Hybrid", "25", "#183a2c", "true")
    d.text((24, 65, 865, 34), "Share of electric car sales worldwide by powertrain")
    d.parameter((950, 53, 223, 53), YEAR_PARAM)
    d.card((24, 116, 568, 120), "Global Battery-electric Share")
    d.card((608, 116, 568, 120), "Global Plug-in Hybrid Share")
    d.card((24, 254, 1152, 518), "Global Battery-electric Share by Year")
    d.text((24, 804, 1150, 34), "Created by Kritik Pandey  |  IEA via Our World in Data  |  Shares are within electric car sales")
    d.complete()
    return d


def story(parent, panels):
    d = Dashboard(parent, "EV Market Story", size=(1260, 1260), story=True)
    flow = d.zone((8, 8, 1244, 1244), "layout-flow", parent=d.root, param="vert", removable="false")
    d.zone((8, 8, 1244, 44), "title", parent=flow)
    d.zone((8, 52, 1244, 78), "flipboard-nav", parent=flow,
           **{"paired-zone-id": "5", "is-fixed": "true", "removable": "false"})
    page = d.zone((8, 130, 1244, 1122), "flipboard", parent=flow,
                  **{"paired-zone-id": "4", "removable": "false"})
    board = node(page, "flipboard", {"active-id": "1", "nav-type": "caption", "show-nav-arrows": "true"})
    points = node(board, "story-points")
    chapters = ("1. Global electric car market", "2. India adoption", "3. Electric car powertrains")
    for index, (chapter, panel) in enumerate(zip(chapters, panels), start=1):
        node(points, "story-point", {"captured-sheet": panel.name}, caption=chapter, id=str(index))
    d.complete()
    return d


def build(year=None, market_name="World"):
    with DATA.open(encoding="utf-8", newline="") as source:
        records = list(csv.DictReader(source))
    years = sorted({row["year"] for row in records if row["code"] == "OWID_WRL" and row["electric_sales"]},
                   reverse=True)
    countries = ["World", *sorted({row["country"] for row in records if row["code"] != "OWID_WRL"})]
    selected_year = str(year) if year is not None else years[0]
    if selected_year not in years or market_name not in countries:
        raise ValueError("Choose a year and market present in the EV dataset.")

    workbook = ET.Element("workbook", {"original-version": "18.1", "source-build": "0.0.0 (0000.0.0.0)",
                                       "source-platform": "win", "version": "18.1"})
    manifest = node(workbook, "document-format-change-manifest")
    node(manifest, "SheetIdentifierTracking")
    node(manifest, "WindowsPersistSimpleIdentifiers")
    node(workbook, "preferences")
    node(workbook, "style")
    parameter_columns = data_sources(workbook, years, countries, selected_year, market_name)
    worksheets = node(workbook, "worksheets")
    add_sheet = partial(create_sheet, worksheets, parameter_columns)
    selected = (("selected_market", "None"), "Show")
    year = (("selected_year", "None"), "Show")
    through = (("through_year", "None"), "Show")
    for name, measure, number_format in (
        ("EVs Sold", SALES, "c#,##0"),
        ("EV Share of Sales", SHARE, "c0.0%"),
        ("EVs on the Road", STOCK, "c#,##0"),
        ("BEV Share of EVs", BATTERY, "c0.0%"),
    ):
        add_sheet(name, "Text", label=measure, metric_format=number_format, filters=(selected, year))

    for name, measure, number_format, code in (
        ("Electric Cars Sold in India", SALES, "c#,##0", "IND"),
        ("India Electric Sales Share", SHARE, "c0.0%", "IND"),
        ("Global Battery-electric Share", BATTERY, "c0.0%", "OWID_WRL"),
        ("Global Plug-in Hybrid Share", HYBRID, "c0.0%", "OWID_WRL"),
    ):
        add_sheet(name, "Text", label=measure, metric_format=number_format,
                  filters=((COUNTRY_CODE, code), year))

    add_sheet("Electric Car Sales by Year", "Line", row=SALES, col=YEAR, filters=(selected, through))
    add_sheet("Electric Car Sales in India by Year", "Line", row=SALES, col=YEAR,
              filters=((COUNTRY_CODE, "IND"), through))
    add_sheet("Global Battery-electric Share by Year", "Line", row=BATTERY, col=YEAR,
              filters=((COUNTRY_CODE, "OWID_WRL"), through), metric_format="c0.0%")
    add_sheet("Electric Share of New Car Sales by Market", "Polygon",
              row=("map_y", "Avg"), col=("map_x", "Avg"),
              filters=(year, (("selected_outline", "None"), "Show")),
              source=MAP_SOURCE, polygon_map=True)
    add_sheet("Electric Car Sales by Country", "Bar", row=("country", "None"), col=SALES, label=SALES,
              filters=(year, (("reported_country", "None"), "Show")), metric_format="c#,##0")

    dashboards = node(workbook, "dashboards")
    panels = tuple(create(dashboards, parameter_columns) for create in (market, india_market, technology))
    narrative = story(dashboards, panels)

    windows = node(workbook, "windows")
    for panel in (*panels, narrative):
        window = node(windows, "window", {"class": "dashboard"}, name=panel.name)
        views = node(window, "viewpoints")
        for name in panel.sheets:
            view = node(views, "viewpoint", name=name)
            zoom = "fit-width" if name == "Electric Car Sales by Country" else "entire-view"
            node(view, "zoom", type=zoom)
        node(window, "active", id="-1")
        identifier(window, "window/" + panel.name)

    for worksheet in worksheets:
        name = worksheet.get("name")
        window = node(windows, "window", {"class": "worksheet", "hidden": "true"}, name=name)
        node(node(node(window, "viewpoints"), "viewpoint", name=name), "zoom", type="entire-view")
        node(window, "active", id="-1")
        identifier(window, "window/" + name)
    node(workbook, "thumbnails")
    ET.indent(workbook)
    return ET.tostring(workbook, encoding="utf-8", xml_declaration=True)


def write_extracts(directory):
    from tableauhyperapi import (
        Connection, CreateMode, HyperProcess, SqlType,
        TableDefinition, TableName, Telemetry, escape_string_literal,
    )

    types = {"string": SqlType.text(), "integer": SqlType.big_int(), "real": SqlType.double()}
    with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU, parameters={"log_config": ""}) as hyper:
        for source, path in SOURCE_FILES.items():
            definition = TableDefinition(TableName("Extract", "Extract"), [
                TableDefinition.Column(key, types[FIELDS[key][1]]) for key in DATA_FIELDS[source]
            ])
            name = path.with_suffix(".hyper").name
            with Connection(hyper.endpoint, directory / name, CreateMode.CREATE) as connection:
                connection.catalog.create_schema("Extract")
                connection.catalog.create_table(definition)
                file = escape_string_literal(path.as_posix())
                rows = connection.execute_command(f"COPY {definition.table_name} FROM {file} WITH (FORMAT CSV, HEADER)")
                if rows <= 0:
                    raise ValueError(f"No data was loaded from {path.name}")


def package_workbook(destination=WORKBOOK):
    destination = destination.resolve()
    with TemporaryDirectory(dir=destination.parent, prefix="ev-atlas-workbook-") as folder:
        staging = Path(folder).resolve()
        assert staging.parent == destination.parent
        write_extracts(staging)
        package_path = staging / destination.name
        with ZipFile(package_path, "w", ZIP_DEFLATED) as package:
            package.writestr("EV Atlas.twb", build())
            for path in SOURCE_FILES.values():
                package.write(path, "Data/" + path.name)
                extract = path.with_suffix(".hyper").name
                package.write(staging / extract, "Data/" + extract)
            package.write(MAP, "Image/" + MAP.name)
        package_path.replace(destination)


def main():
    package_workbook()
    print(f"Packaged {WORKBOOK}")


if __name__ == "__main__":
    main()
