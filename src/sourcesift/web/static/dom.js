// Small helpers shared by the page's modules.

export function el(tag, attrs = {}, text) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

const day = new Intl.DateTimeFormat("en", { month: "short", day: "numeric" });
const clock = new Intl.DateTimeFormat("en", { hour: "numeric", minute: "2-digit" });

// When something last changed, as a reader would say it: a time today, else a date.
export function formatWhen(value) {
  const moment = new Date(value);
  if (Number.isNaN(moment.getTime())) return "";
  const today = new Date().toDateString() === moment.toDateString();
  return (today ? clock : day).format(moment);
}

const ICONS = {
  refresh: "M16 10a6 6 0 1 1-1.8-4.3M16 4v3h-3",
  arrow: "M4 10h12M11 5l5 5-5 5",
  download: "M10 3v10M6 9l4 4 4-4M4 16h12",
  close: "M5 5l10 10M15 5L5 15",
};

// A small line icon; decorative, so hidden from assistive technology.
export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("viewBox", "0 0 20 20");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}

// "3 reports", "1 report".
export function count(number, noun) { return `${number} ${noun}${number === 1 ? "" : "s"}`; }
