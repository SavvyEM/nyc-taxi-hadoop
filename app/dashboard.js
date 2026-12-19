"use strict";

const data = JSON.parse(document.getElementById("dataset").textContent);
const $ = (id) => document.getElementById(id);
const origin = $("origin");
const destination = $("destination");
const day = $("day");
const hour = $("hour");
const zones = new Map(data.zones.map((zone) => [zone.id, zone]));
const routes = new Map();
const formatNum = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });
const formatDelta = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1, signDisplay: "exceptZero" });
const hours = Array.from({ length: 24 }, (_, index) => index);
const formatHour = (value) => `${String(value).padStart(2, "0")}:00`;
const zoneLabel = (id) => `${zones.get(id).name} · ${zones.get(id).borough}`;

for (const row of data.metrics) {
  if (!routes.has(row.origin)) routes.set(row.origin, new Map());
  const destinations = routes.get(row.origin);
  if (!destinations.has(row.destination)) destinations.set(row.destination, []);
  destinations.get(row.destination).push(row);
}

function populateZones(select, ids) {
  const sorted = Array.from(ids).sort((a, b) => zoneLabel(a).localeCompare(zoneLabel(b), "en"));
  select.replaceChildren(...sorted.map((id) => new Option(zoneLabel(id), id)));
}

function updateDestinations(preferred) {
  const destinations = routes.get(Number(origin.value));
  populateZones(destination, destinations.keys());
  if (destinations.has(preferred)) destination.value = preferred;
}

function makeElement(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function makeChart(records, reference, selected) {
  const ceiling = Math.max(reference, ...Array.from(records.values(), (row) => row.p90));
  const step = Math.max(5, Math.ceil(ceiling / 20) * 5);
  const maximum = step * 4;
  const plotPercent = (value) => `${100 * value / maximum}%`;
  const grid = makeElement("div", "chart-grid");
  const axis = makeElement("div", "axis");
  axis.setAttribute("aria-hidden", "true");
  const plot = makeElement("div", "plot");
  const buttons = makeElement("div", "hours");
  for (let tick = 0; tick <= maximum; tick += step) {
    const label = makeElement("span", "tick", tick === maximum ? `${tick} мин` : tick);
    const line = makeElement("span", "grid-line");
    label.style.bottom = plotPercent(tick);
    line.style.bottom = plotPercent(tick);
    axis.append(label);
    plot.append(line);
  }
  const baselineLine = makeElement("span", "base-line");
  baselineLine.style.bottom = plotPercent(reference);
  for (const value of hours) {
    const row = records.get(value);
    const button = makeElement("button", row ? "hour" : "hour empty");
    button.type = "button";
    button.dataset.hour = value;
    button.setAttribute("aria-pressed", value === selected);
    const label = row
      ? `${formatHour(value)}, P50 ${formatNum.format(row.p50)} мин, P90 ${formatNum.format(row.p90)} мин`
      : `${formatHour(value)}, мало данных`;
    button.setAttribute("aria-label", label);
    button.title = label;
    if (row) {
      const highBar = makeElement("span", "bar bar-p90");
      const typicalBar = makeElement("span", "bar bar-p50");
      highBar.style.height = plotPercent(row.p90);
      typicalBar.style.height = plotPercent(row.p50);
      button.append(highBar, typicalBar);
    }
    button.append(makeElement("span", "hour-label", String(value).padStart(2, "0")));
    button.addEventListener("click", () => {
      hour.value = value;
      display();
    });
    buttons.append(button);
  }
  plot.append(buttons, baselineLine);
  grid.append(axis, plot);
  return grid;
}

function display() {
  const chart = $("chart");
  const focused = chart.contains(document.activeElement);
  const scrollLeft = chart.scrollLeft;
  const matchingRoute = routes.get(Number(origin.value)).get(Number(destination.value));
  const isWeekend = day.value === "weekend";
  const selected = Number(hour.value);
  const records = new Map(matchingRoute.filter((row) => row.weekend === isWeekend).map((row) => [row.hour, row]));
  const row = records.get(selected);
  const reference = matchingRoute[0];
  const delay = (entry) => formatDelta.format(entry.p50 - entry.baseline_p50);
  $("p50").textContent = row ? `${formatNum.format(row.p50)} мин` : "—";
  $("p90").textContent = row ? `${formatNum.format(row.p90)} мин` : "—";
  $("delta").textContent = row ? `${delay(row)} мин` : "—";
  $("count").textContent = row ? formatNum.format(row.count) : "—";
  $("status").textContent = row ? "" : `Для выбранного часа меньше ${data.stats.minHour} поездок. Выберите другой час или тип дня.`;
  $("route").textContent = `${zones.get(Number(origin.value)).name} → ${zones.get(Number(destination.value)).name} · ${isWeekend ? "Выходные" : "Будни"}`;
  $("baseline").textContent = `Дневная медиана ${formatNum.format(reference.baseline_p50)} мин по ${formatNum.format(reference.baseline_count)} поездкам. Пустые часы — меньше ${data.stats.minHour} поездок.`;
  chart.replaceChildren(makeChart(records, reference.baseline_p50, selected));
  chart.scrollLeft = scrollLeft;
  if (focused) chart.querySelector(`[data-hour="${selected}"]`).focus({ preventScroll: true });
  $("table").replaceChildren(...hours.map((value) => {
    const item = records.get(value);
    const line = document.createElement("tr");
    const values = item ? [item.count, item.p50, item.p90].map(formatNum.format) : ["—", "—", "—"];
    const time = makeElement("th", "", formatHour(value));
    time.scope = "row";
    line.append(time, ...[...values, item ? delay(item) : "—"].map((text) => makeElement("td", "", text)));
    return line;
  }));
}

const first = routes.get(161)?.has(132) ? { origin: 161, destination: 132 } : data.metrics[0];
populateZones(origin, routes.keys());
origin.value = first.origin;
updateDestinations(first.destination);
hour.replaceChildren(...hours.map((value) => new Option(formatHour(value), value)));
const selectedRoute = routes.get(first.origin).get(first.destination);
const start = selectedRoute.find((row) => row.hour === 17 && !row.weekend) || selectedRoute[0];
hour.value = start.hour;
day.value = start.weekend ? "weekend" : "weekday";
const { raw, eligible, displayed, routes: routeCount } = data.stats;
$("coverage").textContent = `Поездок в источнике — ${formatNum.format(raw)}. После очистки — ${formatNum.format(eligible)}. В показанных группах — ${formatNum.format(displayed)} поездок по ${formatNum.format(routeCount)} маршрутам.`;
origin.addEventListener("change", () => {
  updateDestinations(Number(destination.value));
  display();
});
for (const select of [destination, day, hour]) select.addEventListener("change", display);
display();
