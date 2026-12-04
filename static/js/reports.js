const data = JSON.parse(document.querySelector("#ev-dataset").textContent);
const filters = document.querySelector("#report-filters");
const yearField = document.querySelector("#filter-year");
const marketField = document.querySelector("#filter-market");
const metricField = document.querySelector("#filter-metric");
const map = document.querySelector("#world-map");
const mapPaths = [];
const marketOutline = document.querySelector("#market-map-outline");
const surveyMap = document.querySelector("#survey-map");
const mapStatus = document.querySelector("#market-map-status");
const extentButton = document.querySelector("#map-extent");
const countryGeometry = new Map();
let worldGeometry;
let currentExtent;
const worldCode = "OWID_WRL";
const svgNamespace = "http://www.w3.org/2000/svg";
const integer = new Intl.NumberFormat("en");
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });
const count = value => integer.format(value);
const compactCount = value => compact.format(value);
const percentValue = value => percent.format(value);
const yearData = new Map();
const countryTrends = new Map();
const palette = ["#dfede0", "#b4d4ba", "#79b592", "#438d6d", "#195940"];
const noDataColor = "#dadeda";
const metrics = {
  electric_share: {
    label: "Electric share of new car sales",
    limits: [0.05, 0.15, 0.30, 0.50],
    labels: ["Under 5%", "5–<15%", "15–<30%", "30–<50%", "50%+"],
    format: percentValue,
  },
  electric_sales: {
    label: "Electric cars sold",
    limits: [10000, 100000, 500000, 1000000],
    labels: ["Under 10k", "10k–<100k", "100k–<500k", "500k–<1M", "1M+"],
    format: count,
  },
};

for (const row of data) {
  if (!yearData.has(row.year)) yearData.set(row.year, new Map());
  if (!countryTrends.has(row.code)) countryTrends.set(row.code, []);
  yearData.get(row.year).set(row.code, row);
  countryTrends.get(row.code).push(row);
}

function display(id, value) {
  document.getElementById(id).textContent = value;
}

function metricValue(value, format) {
  return value == null ? "Unavailable" : format(value);
}

function chart(id, values, format, fixedMaximum) {
  const list = document.querySelector("#chart-" + id);
  if (!values.length) {
    const row = document.createElement("li");
    row.className = "empty";
    row.textContent = "No data reported.";
    list.replaceChildren(row);
    return;
  }
  const max = fixedMaximum ?? Math.max(1, ...values.map(entry => entry[1]));
  const bars = values.map(([label, value]) => {
    const row = document.createElement("li");
    const caption = document.createElement("span");
    caption.textContent = label;
    const track = document.createElement("span");
    track.className = "bar-track";
    track.setAttribute("aria-hidden", "true");
    const fill = document.createElement("span");
    fill.className = "bar-fill";
    fill.style.width = (value / max * 100) + "%";
    track.append(fill);
    const number = document.createElement("strong");
    number.textContent = format(value);
    row.append(caption, track, number);
    return row;
  });
  list.replaceChildren(...bars);
}

function ranking(rows, field) {
  return [...rows.values()]
    .filter(row => row.code !== worldCode && row[field] != null)
    .sort((a, b) => b[field] - a[field] || a.country.localeCompare(b.country))
    .slice(0, 10)
    .map(row => [row.country, row[field]]);
}

function updateMap(rows, market, year) {
  const field = metricField.value;
  const metric = metrics[field];
  display("map-title", metric.label + " · " + year);
  const legend = document.querySelector("#map-legend");
  const entries = [...metric.labels.map((label, index) => [label, palette[index]]), ["No data", noDataColor]];
  legend.replaceChildren(...entries.map(([label, color]) => {
    const li = document.createElement("li");
    const swatch = document.createElement("span");
    swatch.style.backgroundColor = color;
    swatch.setAttribute("aria-hidden", "true");
    li.append(swatch, label);
    return li;
  }));
  for (const { path, title, code, name } of mapPaths) {
    const value = rows.get(code)?.[field];
    const colorIndex = metric.limits.findIndex(limit => value < limit);
    path.setAttribute("fill", value == null ? noDataColor : palette[colorIndex < 0 ? palette.length - 1 : colorIndex]);
    path.classList.toggle("selected-market", code === market);
    title.textContent = name + " · " + metricValue(value, metric.format);
  }
}

function selectMarket(code) {
  marketField.value = code;
  update();
}

function enclosingBox(boxes) {
  const x = Math.min(...boxes.map(box => box.x));
  const y = Math.min(...boxes.map(box => box.y));
  return {
    x, y,
    width: Math.max(...boxes.map(box => box.x + box.width)) - x,
    height: Math.max(...boxes.map(box => box.y + box.height)) - y,
  };
}

function paddedViewBox({ x, y, width, height }) {
  const padding = Math.max(width, height, 0.25) * 0.13;
  return [x - padding, y - padding, width + padding * 2, height + padding * 2].join(" ");
}

function fitCountryOutline(features) {
  // Measure each ring separately so distant islands do not shrink the main view.
  const ruler = document.createElementNS(svgNamespace, "path");
  marketOutline.append(ruler);
  const boxes = [];
  for (const feature of features) {
    for (const ring of feature.path.match(/M[^M]+/g) ?? []) {
      ruler.setAttribute("d", ring);
      const { x, y, width, height } = ruler.getBBox();
      if (width > 0 && height > 0) boxes.push({ x, y, width, height });
    }
  }
  ruler.remove();
  const full = enclosingBox(boxes);
  const main = boxes.reduce((largest, box) => box.width * box.height > largest.width * largest.height ? box : largest);
  const reach = Math.max(main.width, main.height) * 0.65;
  const nearby = boxes.filter(box =>
    box.x <= main.x + main.width + reach && box.x + box.width >= main.x - reach &&
    box.y <= main.y + main.height + reach && box.y + box.height >= main.y - reach);
  const focus = enclosingBox(nearby);
  return {
    all: paddedViewBox(full),
    focused: nearby.length === boxes.length ? null : paddedViewBox(focus),
  };
}

function updateMarketDetail(record, market, name, year) {
  display("market-detail-title", name);
  display("market-detail-sales", metricValue(record.electric_sales, count));
  const place = market === worldCode ? "worldwide" : "in " + name;
  const label = record.electric_sales == null ? "No electric car sales reported " : "Electric cars sold ";
  display("market-detail-label", label + place + " in " + year + ".");

  const india = market === "IND";
  surveyMap.hidden = !india;
  document.querySelector("#survey-map-credit").hidden = !india;
  document.querySelector("#country-map-credit").hidden = india || !worldGeometry;

  const features = market === worldCode ? worldGeometry?.countries : countryGeometry.get(market);
  marketOutline.toggleAttribute("hidden", india || !features);
  mapStatus.hidden = india || !!features;
  if (india || !features) {
    extentButton.hidden = true;
    return;
  }
  if (marketOutline.dataset.market === market) {
    extentButton.hidden = !currentExtent.focused;
    return;
  }

  marketOutline.dataset.market = market;
  marketOutline.setAttribute("aria-label", "Map outline of " + name);
  marketOutline.replaceChildren(...features.map(feature => {
    const outline = document.createElementNS(svgNamespace, "path");
    outline.setAttribute("d", feature.path);
    outline.setAttribute("fill-rule", "evenodd");
    return outline;
  }));
  currentExtent = market === worldCode
    ? { all: "0 0 " + worldGeometry.width + " " + worldGeometry.height, focused: null }
    : fitCountryOutline(features);
  marketOutline.setAttribute("viewBox", currentExtent.focused ?? currentExtent.all);
  extentButton.hidden = !currentExtent.focused;
  extentButton.textContent = "Show all areas";
}

function update() {
  const year = Number(yearField.value);
  const market = marketField.value;
  const name = marketField.selectedOptions[0].textContent;
  const rows = yearData.get(year);
  const record = rows.get(market) ?? {};
  display("result-note", name + " · " + year);
  display("total-sales", metricValue(record.electric_sales, count));
  display("sales-share", metricValue(record.electric_share, percentValue));
  display("electric-stock", metricValue(record.electric_stock, count));
  display("battery-share", metricValue(record.battery_share, percentValue));
  updateMarketDetail(record, market, name, year);
  display("trend-title", "Electric car sales by year · " + name);
  display("mix-title", "Electric car sales by powertrain · " + name);

  const trend = countryTrends.get(market)
    .filter(row => row.year <= year && row.electric_sales != null)
    .slice(-8)
    .map(row => [row.year, row.electric_sales]);
  const mix = record.battery_share == null ? [] : [
    ["Battery-electric", record.battery_share], ["Plug-in hybrid", 1 - record.battery_share],
  ];
  chart("years", trend, compactCount);
  chart("markets", ranking(rows, "electric_sales"), compactCount);
  chart("share", ranking(rows, "electric_share"), percentValue, 1);
  chart("powertrain", mix, percentValue, 1);
  updateMap(rows, market, year);
}

async function loadMap() {
  try {
    const response = await fetch(map.dataset.source);
    if (!response.ok) throw new Error("Map could not be loaded");
    const geometry = await response.json();
    const svg = document.createElementNS(svgNamespace, "svg");
    svg.setAttribute("viewBox", "0 0 " + geometry.width + " " + geometry.height);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "World map of electric car sales. Use the Market menu to select a country with the keyboard.");
    for (const feature of geometry.countries) {
      const { code, name, path: coordinates } = feature;
      if (!countryGeometry.has(code)) countryGeometry.set(code, []);
      countryGeometry.get(code).push(feature);
      const path = document.createElementNS(svgNamespace, "path");
      const title = document.createElementNS(svgNamespace, "title");
      path.setAttribute("d", coordinates);
      path.setAttribute("fill-rule", "evenodd");
      path.append(title);
      path.dataset.country = code;
      if (countryTrends.has(code)) {
        path.classList.add("map-market");
        path.addEventListener("click", () => selectMarket(code));
      }
      svg.append(path);
      mapPaths.push({ path, title, code, name });
    }
    map.replaceChildren(svg);
    worldGeometry = geometry;
    update();
  } catch {
    map.textContent = "The world map could not load. Use the Market menu to explore the data.";
    mapStatus.textContent = "Map outline unavailable.";
  }
}

filters.addEventListener("change", update);
filters.addEventListener("reset", () => queueMicrotask(update));
document.querySelector("#select-india").addEventListener("click", () => selectMarket("IND"));
extentButton.addEventListener("click", () => {
  const showAll = marketOutline.getAttribute("viewBox") === currentExtent.focused;
  marketOutline.setAttribute("viewBox", showAll ? currentExtent.all : currentExtent.focused);
  extentButton.textContent = showAll ? "Zoom to main area" : "Show all areas";
});

function openLegacyIndiaLink() {
  if (location.hash !== "#india") return;
  selectMarket("IND");
  document.querySelector("#market-detail").scrollIntoView();
}

document.querySelector("#story-india-map").addEventListener("click", () => selectMarket("IND"));
window.addEventListener("hashchange", openLegacyIndiaLink);
update();
openLegacyIndiaLink();
loadMap();

const latest = Number(yearField.options[0].value);
const world = yearData.get(latest).get(worldCode);
const india = yearData.get(latest).get("IND");
display("story-global", `In ${latest}, ${count(world.electric_sales)} new electric cars were sold worldwide, accounting for ${percentValue(world.electric_share)} of new car sales.`);
display("story-india", `India recorded ${count(india.electric_sales)} new electric car sales in ${latest}, or ${percentValue(india.electric_share)} of its new car market.`);
display("story-powertrain", `Battery-electric cars represented ${percentValue(world.battery_share)} of new electric cars sold globally in ${latest}. Plug-in hybrids made up the remaining ${percentValue(1 - world.battery_share)}.`);

const chapters = document.querySelector(".story-controls");
const buttons = [...chapters.querySelectorAll("button")];
const storyPanels = [...document.querySelectorAll("[data-story]")];

function showChapter(chapter) {
  buttons.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.chapter === chapter)));
  storyPanels.forEach(panel => { panel.hidden = panel.dataset.story !== chapter; });
}

chapters.hidden = false;
buttons.forEach(button => button.addEventListener("click", () => showChapter(button.dataset.chapter)));
showChapter("global");
