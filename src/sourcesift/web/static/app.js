import { count, el, formatWhen, icon } from "/dom.js";

const $ = (id) => document.getElementById(id);
const transcript = $("transcript");
const scroller = $("scroller");
const state = {
  token: "",
  session: null,
  saving: false,
  formats: [],
  busy: false,
  abort: null,
  references: new Map(),
  sources: [],
  artifacts: [],
  turns: 0,
  panel: null,
  shown: null,
  model: "",
  effort: null,
};

let toastTimer = 0;
function toast(text) {
  const node = $("toast");
  node.textContent = text;
  node.hidden = !text;
  clearTimeout(toastTimer);
  if (text) toastTimer = setTimeout(() => { node.hidden = true; }, 6000);
}

async function api(path, { method = "GET", body, signal } = {}) {
  const response = await fetch(path, {
    method,
    signal,
    headers: { Authorization: `Bearer ${state.token}`, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    let message = `Request failed (${response.status}).`;
    try { message = (await response.json()).error || message; } catch { /* keep the default */ }
    throw new Error(message);
  }
  return response;
}
const sessionPath = (rest = "") => `/api/sessions/${encodeURIComponent(state.session)}${rest}`;

// Follow new content only while the reader is already at the bottom.
function nearBottom() { return scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 120; }
function follow(wasNear) { if (wasNear) scroller.scrollTop = scroller.scrollHeight; }

// ---- Rendered text -----------------------------------------------------------

function linkCitations(root) {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) {
    if (!walker.currentNode.parentElement.closest("code, pre, a")) nodes.push(walker.currentNode);
  }
  for (const node of nodes) {
    // Answers saved before grouped citations were separated: "[S1, S3]" and
    // "[S1–S3]" are shown as the single citations they mean.
    const text = node.textContent.replace(/\[S\d+(?:\s*(?:,|;|&|and|-|–|—)\s*S\d+)+\]/gi, (group) => {
      const spread = group.replace(/S(\d+)\s*[-–—]\s*S(\d+)/g, (range, a, b) => (b - a > 0 && b - a < 20 ? Array.from({ length: b - a + 1 }, (_, n) => `S${Number(a) + n}`).join(" ") : range));
      return /[-–—]/.test(spread) ? group : (spread.match(/S\d+/g) || []).map((id) => `[${id}]`).join("");
    });
    const parts = text.split(/\[(S\d+)\]/);
    if (parts.length === 1) continue;
    const fragment = document.createDocumentFragment();
    parts.forEach((part, i) => {
      if (i % 2 === 0) { if (part) fragment.append(part); return; }
      fragment.append(el("button", { type: "button", class: "cite", "data-cite": part, "aria-expanded": "false", "aria-haspopup": "dialog", title: state.references.get(part)?.title ?? part }, part.slice(1)));
    });
    node.replaceWith(fragment);
  }
  for (const link of root.querySelectorAll("a")) { link.target = "_blank"; link.rel = "noopener noreferrer"; }
}

function setRendered(node, html) {
  // Rendered by the server: raw HTML escaped and no images.
  node.innerHTML = html;
  linkCitations(node);
}

function safeUrl(url) { return /^https?:\/\//i.test(url) ? url : null; }

// An outlet by its name where the catalog knows it, else its address.
function publisherName(ref) {
  const host = ref.publisher.replace(/^www\./, "");
  // A paper's publisher is its journal, which says more than the index it came from.
  if (ref.kind === "paper") return host;
  const known = state.sources.find((source) => source.id === ref.source_id) ?? state.sources.find((source) => source.host && (host === source.host || host.endsWith(`.${source.host}`)));
  return known?.name ?? host;
}

function referenceItem(ref) {
  const item = el("div", { class: "item", "data-ref": ref.id });
  const url = safeUrl(ref.url);
  const title = url ? el("a", { class: "title", href: url, target: "_blank", rel: "noopener noreferrer" }, ref.title) : el("span", { class: "title" }, ref.title);
  const head = el("div");
  head.append(el("span", { class: "badge" }, ref.id.slice(1)), " ", title);
  const date = ref.published_at || ref.updated_at;
  const meta = [publisherName(ref), KINDS[ref.kind]?.[0] ?? ref.kind.replaceAll("_", " "), date ? `published ${date.slice(0, 10)}` : null, `read ${formatWhen(ref.retrieved_at)}`];
  const line = el("div", { class: "meta", title: `Retrieved ${ref.retrieved_at.slice(0, 16).replace("T", " ")} UTC` }, meta.filter(Boolean).join(" · "));
  item.append(head, line);
  for (const note of ref.limitations) item.append(el("div", { class: "caveat" }, note));
  return item;
}

// Evidence kinds: what one item is called, and the heading over a group of them.
const KINDS = {
  article: ["news report", "News reports"],
  feed_summary: ["feed summary", "Feed summaries"],
  paper: ["research paper", "Research papers"],
  api_record: ["record", "Records"],
};

// ---- Citation preview: a small card beside the number that was clicked ----------

function closePreview() {
  const open = $("cite-preview");
  if (!open) return;
  const chip = document.querySelector('.cite[aria-expanded="true"]');
  chip?.setAttribute("aria-expanded", "false");
  open.remove();
}

function showPreview(chip) {
  const already = chip.getAttribute("aria-expanded") === "true";
  closePreview();
  const ref = state.references.get(chip.dataset.cite);
  if (already || !ref) { if (!ref) showEvidence(chip.dataset.cite); return; }
  const card = el("div", { id: "cite-preview", role: "dialog", "aria-label": `Source ${ref.id.slice(1)}` });
  card.append(referenceItem(ref));
  // Retrieved text is set as text, never as markup.
  if (ref.excerpt) card.querySelector(".item").append(el("p", { class: "excerpt" }, ref.excerpt));
  const more = el("button", { type: "button", class: "ghost" }, "Show in evidence");
  more.addEventListener("click", () => { closePreview(); showEvidence(ref.id); });
  card.append(more);
  document.body.append(card);
  chip.setAttribute("aria-expanded", "true");
  // Below the number when there is room, otherwise above; kept inside the window.
  const at = chip.getBoundingClientRect();
  const size = card.getBoundingClientRect();
  const left = Math.max(8, Math.min(at.left, window.innerWidth - size.width - 8));
  const below = at.bottom + 6 + size.height <= window.innerHeight - 8;
  const top = below ? at.bottom + 6 : Math.max(8, at.top - 6 - size.height);
  card.style.left = `${left + window.scrollX}px`;
  card.style.top = `${top + window.scrollY}px`;
}

function flash(body, id) {
  const target = id && body.querySelector(`[data-ref="${CSS.escape(id)}"]`);
  if (!target) return;
  target.classList.add("flash");
  target.scrollIntoView({ block: "center" });
  setTimeout(() => target.classList.remove("flash"), 1600);
}

// ---- Activity: what the agent is doing ---------------------------------------

function createActivity(timed = false) {
  const root = el("div", { class: "activity working open" });
  const head = el("button", { type: "button", class: "activity-head", "aria-expanded": "true" });
  const mark = el("span", { class: "spinner" });
  const text = el("span", { class: "activity-text" }, "Thinking…");
  const clock = el("span", { class: "activity-time" });
  head.append(mark, text, clock, el("span", { class: "chevron" }, "›"));
  const list = el("div", { class: "steps" });
  root.append(head, list);
  head.addEventListener("click", () => head.setAttribute("aria-expanded", String(root.classList.toggle("open"))));
  const rows = new Map();
  const started = performance.now();
  const elapsed = () => Math.max(1, Math.round((performance.now() - started) / 1000));
  // A run takes from a few seconds to a minute; the count shows it is alive.
  const ticking = timed ? setInterval(() => { clock.textContent = `${elapsed()}s`; }, 1000) : 0;

  function upsert(step) {
    let row = rows.get(step.id);
    if (!row) {
      row = el("div", { class: "step" });
      const rowHead = el("button", { type: "button", class: "step-head", "aria-expanded": "false" });
      rowHead.append(el("span"), el("span", { class: "step-title" }), el("span", { class: "step-summary" }));
      row.append(rowHead, el("div", { class: "step-lines" }));
      rowHead.addEventListener("click", () => rowHead.setAttribute("aria-expanded", String(row.classList.toggle("open"))));
      rows.set(step.id, row);
      list.append(row);
    }
    const [mark, title, summary] = row.firstChild.children;
    mark.className = step.state === "running" ? "spinner" : step.state === "failed" ? "mark failed" : "mark";
    mark.textContent = step.state === "done" ? "✓" : step.state === "failed" ? "–" : "";
    title.textContent = step.title;
    summary.textContent = step.summary;
    row.lastChild.textContent = step.lines.join("\n") || "No further detail.";
  }

  return {
    root,
    status(value) { text.textContent = value; },
    step(step) {
      upsert(step);
      text.textContent = step.state === "running" ? `${step.title}…` : "Thinking…";
    },
    finish(steps, failed = false) {
      steps?.forEach(upsert);
      clearInterval(ticking);
      root.classList.remove("working", "open");
      head.setAttribute("aria-expanded", "false");
      mark.className = failed ? "mark failed" : "mark";
      mark.textContent = failed ? "–" : "✓";
      const did = rows.size ? count(rows.size, "step") : "No lookups";
      text.textContent = did;
      // Only a turn watched live has a meaningful duration.
      clock.textContent = timed ? `· ${elapsed()}s` : "";
      if (!rows.size) root.querySelector(".chevron")?.remove();
    },
  };
}

// ---- Side panel: evidence, sources, or an artifact ----------------------------

function openPanel(kind, title, build) {
  state.panel = kind;
  const panel = $("panel");
  panel.className = kind === "artifact" ? "wide" : "";
  $("panel-title").textContent = title;
  $("panel-actions").replaceChildren();
  const body = $("panel-body");
  body.replaceChildren();
  build(body, $("panel-actions"));
  panel.hidden = false;
}

function closePanel() {
  state.panel = null;
  state.shown = null;
  $("panel").hidden = true;
}

function showEvidence(focus) {
  openPanel("evidence", "Evidence", (body) => {
    const refs = [...state.references.values()].sort((a, b) => Number(a.id.slice(1)) - Number(b.id.slice(1)));
    if (!refs.length) body.append(el("p", { class: "muted" }, "No evidence yet. What an answer cites appears here."));
    for (const [kind, [, heading]] of Object.entries(KINDS)) {
      const group = refs.filter((ref) => ref.kind === kind);
      if (!group.length) continue;
      body.append(el("h3", { class: "section" }, `${heading} · ${group.length}`));
      for (const ref of group) body.append(referenceItem(ref));
    }
    for (const ref of refs.filter((item) => !KINDS[item.kind])) body.append(referenceItem(ref));
    flash(body, focus);
  });
}

function showSources() {
  openPanel("sources", "Sources for this chat", (body) => {
    const actions = el("div", { class: "panel-actions" });
    const all = el("button", { type: "button" }, "All");
    const none = el("button", { type: "button" }, "None");
    const apply = el("button", { type: "button", class: "primary" }, "Apply");
    actions.append(all, none, el("span", { class: "grow" }), apply);
    body.append(actions);
    const boxes = [];
    for (const source of state.sources) {
      const item = el("div", { class: "item" });
      const label = el("label");
      const box = el("input", { type: "checkbox", value: source.id });
      box.checked = source.enabled;
      boxes.push(box);
      const text = el("span");
      text.append(el("span", { class: "title" }, source.name), " ", el("span", { class: "badge" }, source.kind), el("div", { class: "meta" }, source.description));
      label.append(box, text);
      item.append(label);
      body.append(item);
    }
    all.addEventListener("click", () => boxes.forEach((box) => { box.checked = true; }));
    none.addEventListener("click", () => boxes.forEach((box) => { box.checked = false; }));
    apply.addEventListener("click", async () => {
      try {
        const enabled = boxes.filter((box) => box.checked).map((box) => box.value);
        const data = await (await api(sessionPath("/sources"), { method: "PUT", body: { enabled } })).json();
        state.sources = data.sources;
        toast(`${enabled.length} of ${state.sources.length} sources enabled for this chat`);
      } catch (error) { toast(error.message); }
    });
  });
}

async function download(artifact, format) {
  const response = await api(sessionPath(`/artifacts/${artifact.id}/download?format=${format}`));
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? `${artifact.id}.${format}`;
  const url = URL.createObjectURL(await response.blob());
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}

function setArtifacts(artifacts) {
  state.artifacts = artifacts;
  const button = $("btn-artifacts");
  button.hidden = !artifacts.length;
  button.textContent = artifacts.length > 1 ? `Artifacts (${artifacts.length})` : "Artifact";
  // Keep an open artifact current after a revision.
  if (state.panel === "artifact") showArtifact(state.shown);
  // A card for a version that has since been replaced says so.
  for (const card of document.querySelectorAll(".artifact-card[data-version]")) {
    const current = artifacts.find((item) => item.id === card.dataset.artifact);
    const replaced = current && current.version > Number(card.dataset.version);
    card.lastChild.textContent = replaced ? `Open version ${card.dataset.version}` : "Open";
  }
}

// `version` shows a version that a later revision replaced; the latest otherwise.
function showArtifact(id, version) {
  const latest = state.artifacts.find((item) => item.id === id) ?? state.artifacts.at(-1);
  if (!latest) { closePanel(); return; }
  state.shown = latest.id;
  const artifact = latest.earlier.find((item) => item.version === Number(version)) ?? latest;
  const old = artifact !== latest;
  openPanel("artifact", artifact.title, (body, tools) => {
    if (state.artifacts.length > 1) {
      const pick = el("select", { "aria-label": "Choose an artifact" });
      for (const item of state.artifacts) {
        const option = el("option", { value: item.id }, item.title);
        option.selected = item.id === artifact.id;
        pick.append(option);
      }
      pick.addEventListener("change", () => showArtifact(pick.value));
      tools.append(pick);
    }
    if (latest.earlier.length) {
      const pick = el("select", { "aria-label": "Choose a version" });
      for (const item of [...latest.earlier, latest].reverse()) {
        const label = `Version ${item.version}${item === latest ? " (latest)" : ""}`;
        const option = el("option", { value: String(item.version) }, label);
        option.selected = item === artifact;
        pick.append(option);
      }
      pick.addEventListener("change", () => showArtifact(latest.id, pick.value));
      tools.append(pick);
    }
    const act = async (button, work) => {
      button.disabled = true;
      try { await work(); } catch (error) { toast(error.message); }
      button.disabled = false;
    };
    const copy = el("button", { type: "button", class: "ghost" }, "Copy");
    copy.title = "Copy the Markdown";
    copy.addEventListener("click", () => act(copy, async () => {
      await navigator.clipboard.writeText(artifact.markdown);
      toast("Markdown copied");
    }));
    const save = el("button", { type: "button", class: "ghost" }, "Download");
    save.title = "A zip with the Quarto file and its references";
    save.addEventListener("click", () => act(save, async () => { await download(artifact, "zip"); toast("Downloaded"); }));
    tools.append(copy);
    // Files are made from the latest version only.
    if (!old) tools.append(save);
    if (state.formats.length && !old) {
      const pick = el("select", { "aria-label": "Export with Quarto" });
      pick.append(el("option", { value: "" }, "Export as…"));
      for (const format of state.formats) pick.append(el("option", { value: format.id }, format.label));
      pick.addEventListener("change", () => {
        const format = pick.value;
        pick.value = "";
        if (!format) return;
        toast("Exporting…");
        act(pick, async () => { await download(artifact, format); toast("Exported"); });
      });
      tools.append(pick);
    }

    const meta = [`Version ${artifact.version}`, `${old ? "written" : "updated"} ${formatWhen(artifact.updated_at)}`];
    if (old) meta.push(`replaced by version ${latest.version}`);
    body.append(el("p", { class: "muted small" }, meta.join(" · ")));
    const page = el("article", { class: "answer document" });
    setRendered(page, artifact.html);
    body.append(page);
    if (artifact.notes.length) {
      const notes = el("ul", { class: "notes" });
      for (const note of artifact.notes) notes.append(el("li", {}, note));
      body.append(el("h3", { class: "section" }, "Notes"), notes);
    }
    const cited = [...new Set([...page.querySelectorAll("[data-cite]")].map((chip) => chip.dataset.cite))];
    const refs = cited.map((key) => state.references.get(key)).filter(Boolean);
    if (refs.length) {
      body.append(el("h3", { class: "section" }, "References"));
      for (const ref of refs) body.append(referenceItem(ref));
    }
  });
}

// ---- Turns -------------------------------------------------------------------

function fillTurn(node, turn, index) {
  const result = turn.result;
  for (const ref of result.references) state.references.set(ref.id, { ...ref, excerpt: turn.excerpts?.[ref.id] });
  const answer = el("div", { class: "answer" });
  setRendered(answer, turn.answer_html);
  node.append(answer);
  for (const artifact of result.artifacts) {
    const card = el("button", { type: "button", class: "artifact-card", "data-artifact": artifact.id, "data-version": String(artifact.version) });
    card.append(el("span", { class: "artifact-kind" }, artifact.version > 1 ? "Revised artifact" : "Artifact"), el("strong", {}, artifact.title), el("span", { class: "muted" }, "Open"));
    node.append(card);
  }

  const foot = el("div", { class: "turn-foot" });
  const meta = el("div", { class: "meta-body" });
  const notes = result.limitations.length;
  if (result.references.length || notes) {
    // What the answer rests on: each report by its outlet, the papers together.
    const basis = el("div", { class: "basis" });
    const open = (label, id, title) => {
      const chip = el("button", { type: "button", title: title ?? "Show in evidence" }, label);
      chip.addEventListener("click", () => showEvidence(id));
      basis.append(chip);
    };
    const reports = result.references.filter((ref) => ref.kind === "article" || ref.kind === "feed_summary");
    const papers = result.references.filter((ref) => ref.kind === "paper");
    const other = result.references.length - reports.length - papers.length;
    if (reports.length) {
      basis.append(el("span", { class: "basis-label" }, "Reports"));
      for (const ref of reports) open(publisherName(ref), ref.id, ref.title);
    }
    if (papers.length) {
      basis.append(el("span", { class: "basis-label" }, "Research"));
      open(count(papers.length, "paper"), papers[0].id);
    }
    if (other) open(count(other, "other source"));
    if (notes) {
      const toggle = el("button", { type: "button", "aria-expanded": "false", title: "What limits this answer" }, count(notes, "note"));
      toggle.addEventListener("click", () => toggle.setAttribute("aria-expanded", String(meta.classList.toggle("open"))));
      basis.append(el("span", { class: "grow" }), toggle);
      const list = el("ul", { class: "notes" });
      for (const note of result.limitations) list.append(el("li", {}, note));
      meta.append(list);
    }
    node.append(basis, meta);
  }
  const copy = el("button", { type: "button", class: "ghost" }, "Copy");
  copy.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(result.answer); toast("Answer copied"); } catch { toast("Copying is not available here."); }
  });
  foot.append(copy);
  // An answer kept earlier is already an artifact; keeping it again would copy it.
  const kept = state.artifacts.find((item) => item.version === 1 && result.answer.trim().endsWith(item.markdown));
  if (kept) {
    const open = el("button", { type: "button", class: "ghost", "data-artifact": kept.id }, "Open artifact");
    foot.append(open);
  } else if (!result.artifacts.length) {
    const keep = el("button", { type: "button", class: "ghost" }, "Keep as artifact");
    keep.addEventListener("click", async () => {
      keep.disabled = true;
      try {
        const data = await (await api(sessionPath("/artifacts"), { method: "POST", body: { turn: index } })).json();
        setArtifacts(data.artifacts);
        showArtifact(data.id);
        keep.replaceWith(el("button", { type: "button", class: "ghost", "data-artifact": data.id }, "Open artifact"));
        refreshConversations();
      } catch (error) { toast(error.message); keep.disabled = false; }
    });
    foot.append(keep);
  }
  node.append(foot);
}

// A question written by the news page lists outlets and links. Shown as the task,
// the outlets, and what was left out; any other question is shown as typed.
function questionNode(prompt) {
  const lines = prompt.split("\n");
  const reports = lines.map((line) => /^- (.+?): (https?:\/\/\S+)$/.exec(line)).filter(Boolean);
  const first = lines.findIndex((line) => line.startsWith("- "));
  if (!reports.length || first !== 1 || reports.length !== lines.filter((line) => line.startsWith("- ")).length) {
    return el("div", { class: "question" }, prompt);
  }
  const node = el("div", { class: "question from-story" });
  node.append(el("div", {}, lines[0]));
  const outlets = el("div", { class: "story-outlets" });
  for (const [, name, url] of reports) outlets.append(el("a", { class: "outlet", href: url, target: "_blank", rel: "noopener noreferrer" }, name));
  node.append(outlets);
  const rest = lines.slice(first + reports.length).filter(Boolean);
  if (rest.length) node.append(el("p", { class: "left-out" }, rest.join(" ")));
  return node;
}

function renderTurn(turn) {
  $("empty")?.remove();
  const node = el("article", { class: "turn" });
  node.append(questionNode(turn.prompt));
  const activity = createActivity();
  activity.finish(turn.result.steps);
  if (turn.result.steps.length) node.append(activity.root);
  fillTurn(node, turn, state.turns);
  state.turns += 1;
  transcript.append(node);
}

function setBusy(busy) {
  state.busy = busy;
  $("send").classList.toggle("busy", busy);
  $("send").setAttribute("aria-label", busy ? "Stop" : "Send");
}

async function send(prompt) {
  if (state.busy || !prompt.trim()) return;
  $("empty")?.remove();
  toast("");
  setBusy(true);
  state.abort = new AbortController();
  const node = el("article", { class: "turn" });
  const activity = createActivity(true);
  const draft = el("div", { class: "answer streaming" });
  node.append(questionNode(prompt), activity.root, draft);
  transcript.append(node);
  scroller.scrollTop = scroller.scrollHeight;
  try {
    const response = await api(sessionPath("/turns"), { method: "POST", body: { prompt }, signal: state.abort.signal });
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = "";
    let finished = false;
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const lines = buffer.split("\n");
      buffer = lines.pop();
      for (const line of lines.filter(Boolean)) {
        const event = JSON.parse(line);
        const wasNear = nearBottom();
        if (event.event === "status") activity.status(event.text);
        else if (event.event === "step") activity.step(event.step);
        else if (event.event === "draft") { activity.status("Writing…"); setRendered(draft, event.html); }
        else if (event.event === "reset") draft.replaceChildren();
        else if (event.event === "result") {
          draft.remove();
          activity.finish(event.turn.result.steps);
          fillTurn(node, event.turn, state.turns);
          state.turns += 1;
          finished = true;
          $("title").textContent = event.title || "New chat";
          setArtifacts(event.artifacts);
          const written = event.turn.result.artifacts.at(-1);
          if (written) showArtifact(written.id);
          if (event.save_error) toast(event.save_error);
          refreshConversations();
        } else if (event.event === "error") throw new Error(event.message);
        follow(wasNear);
      }
    }
    if (!finished) throw new Error("The connection closed before the answer finished.");
  } catch (error) {
    draft.remove();
    activity.finish(null, true);
    node.append(el("div", { class: "error" }, error.name === "AbortError" ? "Stopped." : error.message));
  } finally {
    setBusy(false);
    state.abort = null;
  }
}

// ---- News: recent science stories, grouped across outlets -------------------

const news = { data: null, view: "", loading: false, error: "", days: 0, text: null, timer: null };

function newsQuery(extra = {}) {
  const query = new URLSearchParams(extra);
  if (news.days) query.set("days", String(news.days));
  const text = query.toString();
  return text ? `?${text}` : "";
}

async function loadNews(refresh = false) {
  news.loading = true;
  news.error = "";
  renderNews();
  try {
    news.data = await (await api(`/api/news${newsQuery(refresh ? { refresh: "1" } : {})}`)).json();
  } catch (error) { news.error = error.message; }
  news.loading = false;
  renderNews();
}

// Bulk fetch of report text: planned first, started only by its button, then
// watched until it ends. news.text is { scope, plan, job } while its row is open.
async function planText(scope) {
  try {
    const found = await (await api(`/api/news/text${newsQuery({ scope })}`)).json();
    news.text = { scope, ...found };
  } catch (error) { news.error = error.message; }
  renderNews();
  watchText();
}

function watchText() {
  clearTimeout(news.timer);
  if (!news.text?.job?.running) return;
  news.timer = setTimeout(async () => {
    const was = news.text;
    if (!was) return;
    try {
      const found = await (await api(`/api/news/text${newsQuery({ scope: was.scope })}`)).json();
      news.text = { scope: was.scope, ...found };
    } catch { /* keep watching; the next poll may succeed */ }
    if (news.text.job?.running) { renderNews(); watchText(); } else loadNews();
  }, 1500);
}

async function changeText(method, scope) {
  try {
    const found = await (await api(`/api/news/text${newsQuery({ scope })}`, method === "POST" ? { method, body: { scope, days: news.days || null } } : { method })).json();
    news.text = { scope, ...found };
  } catch (error) { news.error = error.message; }
  renderNews();
  watchText();
}

// The status under the toolbar: what is kept, and the way into a bulk fetch.
function statusLine(data) {
  const line = el("div", { class: "news-status" });
  const read = news.loading ? "Reading the feeds…" : `Feeds read ${formatWhen(data.fetched_at)}`;
  const parts = [count(data.outlets.length, "outlet"), read];
  if (data.kept) parts.push(`full text kept for ${data.with_text} of ${count(data.reports, "report")}`);
  line.append(el("span", {}, parts.join(" · ")));
  if (data.kept && !news.text) {
    const open = el("button", { type: "button", class: "link" }, "Fetch full text…");
    open.title = "Read the reports themselves, to mark linked studies and repeated text";
    open.addEventListener("click", () => planText("several"));
    line.append(el("span", {}, "·"), open);
  }
  return line;
}

// The bulk fetch: what it would request, its progress, and how the last one went.
function fetchPanel() {
  const state = news.text;
  const job = state.job;
  const panel = el("div", { class: "fetch" });
  const head = el("div", { class: "fetch-head" });
  head.append(el("strong", {}, job?.running ? "Reading reports" : "Fetch full text"));
  panel.append(head);
  if (job?.running) {
    const stop = el("button", { type: "button" }, "Stop");
    stop.addEventListener("click", () => changeText("DELETE", state.scope));
    head.append(stop);
    const bar = el("div", { class: "progress", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(job.total), "aria-valuenow": String(job.done) });
    const fill = el("span");
    fill.style.width = `${job.total ? Math.round((job.done / job.total) * 100) : 0}%`;
    bar.append(fill);
    panel.append(bar, el("p", { class: "muted" }, `${job.done} of ${job.total} read${job.failed ? ` · ${job.failed} could not be read` : ""}`));
    return panel;
  }
  const close = el("button", { type: "button", class: "ghost", "aria-label": "Close" });
  close.append(icon("close"));
  close.addEventListener("click", () => { news.text = null; renderNews(); });
  head.append(close);
  const row = el("div", { class: "fetch-row" });
  const scope = el("select", { "aria-label": "Which reports to fetch" });
  for (const [value, label] of [["several", "Stories in several outlets"], ["all", "All stories"]]) {
    const option = el("option", { value }, label);
    option.selected = state.scope === value;
    scope.append(option);
  }
  scope.addEventListener("change", () => planText(scope.value));
  const planned = state.plan.reports;
  const start = el("button", { type: "button", class: "primary with-icon" });
  start.append(icon("download"), planned ? `Fetch ${count(planned, "report")}` : "Fetch");
  start.disabled = !planned;
  start.addEventListener("click", () => changeText("POST", state.scope));
  row.append(scope, el("span", { class: "grow" }), start);
  panel.append(row);
  panel.append(el("p", { class: "muted" }, planned
    ? `One request for each report, from ${count(state.plan.outlets, "outlet")}, a second apart for each outlet. Nothing is requested until you press Fetch.`
    : "Every readable report in this period is already kept."));
  if (job) panel.append(el("p", { class: "muted" }, `Last fetch ${job.stopped ? "was stopped after reading" : "read"} ${job.done - job.failed} of ${job.total}.${job.problems.length ? ` ${job.problems.join(" ")}` : ""}`));
  return panel;
}

// One readable report per outlet. Only outlet names from the catalog and links go
// into the question: a headline is the outlet's text, not the reader's.
function storyReports(story) {
  const first = new Map();
  // A report that repeats another outlet's text is not a second account.
  for (const item of story.headlines) {
    if (item.readable && !item.thin && !item.same_text_as && safeUrl(item.url) && !first.has(item.source_id)) first.set(item.source_id, item);
  }
  return [...first.values()].slice(0, 5);
}

// Outlets whose only report is a video page or a stub with too little text.
function storyThin(story) {
  const listed = new Set(storyReports(story).map((item) => item.source));
  return [...new Set(story.headlines.filter((item) => item.thin && !listed.has(item.source)).map((item) => item.source))];
}

function storyCopies(story) {
  const seen = new Map();
  for (const item of story.headlines) if (item.same_text_as && !seen.has(item.source)) seen.set(item.source, item.same_text_as);
  return [...seen].filter(([name, other]) => name !== other);
}

function studyUrl(name) {
  return name.startsWith("arXiv:") ? `https://arxiv.org/abs/${encodeURIComponent(name.slice(6))}` : `https://doi.org/${encodeURI(name)}`;
}

function storyPrompt(story) {
  const reports = storyReports(story);
  const names = reports.map((item) => item.source);
  const listed = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
  const lead = reports.length > 1
    ? `Compare how ${listed} report this story, then set their claims beside the research literature.`
    : `Read this report from ${listed} and set its claims beside the research literature.`;
  const unread = [...new Set(story.headlines.filter((item) => !item.readable).map((item) => item.source))];
  let note = unread.length ? `\n${unread.join(" and ")} also reported it, but only as a feed summary that cannot be read here.` : "";
  const thin = storyThin(story);
  if (thin.length) note += `\n${thin.join(" and ")} carried it as a video or a short item with too little text to compare, and ${thin.length > 1 ? "are" : "is"} not listed.`;
  for (const [name, other] of storyCopies(story)) note += `\n${name} carries the same text as ${other} and is not listed.`;
  return `${lead}\n${reports.map((item) => `- ${item.source}: ${item.url}`).join("\n")}${note}`;
}

async function openStory(story) {
  if (state.busy || !state.session) return;
  const first = state.turns === 0;
  await send(storyPrompt(story));
  // Name the chat after the story instead of the generated question.
  if (!first || !state.saving || state.turns !== 1) return;
  try {
    const title = story.title.slice(0, 120);
    await api(sessionPath(), { method: "PATCH", body: { title } });
    $("title").textContent = title;
    refreshConversations();
  } catch { /* the chat keeps its default name */ }
}

function storyCard(story) {
  const card = el("article", { class: "story" });
  const reports = storyReports(story);
  const several = story.outlets > 1;
  const top = el("div", { class: "story-top" });
  if (several) top.append(el("span", { class: "pill accent" }, count(story.outlets, "outlet")));
  top.append(el("span", {}, formatWhen(story.published_at)));
  // From the kept text, with no model: studies the reports' pages link.
  const studies = [...new Set(story.headlines.flatMap((item) => item.studies || []))].slice(0, 3);
  if (studies.length) top.append(el("span", { class: "pill good" }, "Links a study"));
  card.append(top, el("h3", {}, story.title));
  const lead = story.headlines[0];
  if (lead.summary && lead.summary !== story.title) card.append(el("p", { class: "story-summary" }, lead.summary));
  const outlets = el("div", { class: "story-outlets" });
  // One link per outlet: its report closest to the others.
  const linked = new Set();
  for (const item of story.headlines) {
    const url = safeUrl(item.url);
    if (!url || linked.has(item.source_id)) continue;
    linked.add(item.source_id);
    const off = !item.readable || item.thin || item.same_text_as;
    const why = !item.readable ? "Only its feed summary can be read" : item.thin ? "A video or a short item" : item.same_text_as ? `Carries ${item.same_text_as}'s text` : "";
    outlets.append(el("a", { class: off ? "outlet off" : "outlet", href: url, target: "_blank", rel: "noopener noreferrer", title: why ? `${item.title} — ${why}` : item.title }, item.source));
  }
  card.append(outlets);
  const copies = storyCopies(story);
  if (studies.length || copies.length) {
    const facts = el("div", { class: "story-facts" });
    for (const name of studies) facts.append(el("a", { href: studyUrl(name), target: "_blank", rel: "noopener noreferrer" }, name));
    for (const [name, other] of copies) facts.append(el("span", {}, `${name} carries ${other}'s text`));
    card.append(facts);
  }
  const foot = el("div", { class: "story-foot" });
  if (reports.length) {
    const open = el("button", { type: "button", class: "story-open with-icon" });
    open.append(reports.length > 1 ? `Compare ${reports.length} outlets and the research` : "Check against the research", icon("arrow"));
    open.addEventListener("click", () => openStory(story));
    foot.append(open);
  } else {
    foot.append(el("span", { class: "muted" }, "Only feed summaries are available for this story; open a link to read it."));
  }
  card.append(foot);
  return card;
}

function renderNews() {
  const root = $("news");
  if (!root) return;
  root.replaceChildren();
  const data = news.data;
  if (data?.kept && !data.refreshed_at && !news.loading) {
    // Feeds are read only when asked: nothing has been read into the store yet.
    const callout = el("div", { class: "callout" });
    callout.append(el("p", {}, news.error || `No news has been read yet. Refresh reads the science feeds of ${count(data.outlets.length, "outlet")} and keeps what they list on this computer.`));
    const first = el("button", { type: "button", class: "primary with-icon" });
    first.append(icon("refresh"), "Refresh");
    first.addEventListener("click", () => loadNews(true));
    callout.append(first);
    root.append(callout);
    return;
  }
  if (!data) {
    if (news.error) {
      const callout = el("div", { class: "callout" });
      const retry = el("button", { type: "button" }, "Try again");
      retry.addEventListener("click", () => loadNews(true));
      callout.append(el("p", {}, news.error), retry);
      root.append(callout);
      return;
    }
    const list = el("div", { class: "stories", "aria-busy": "true", "aria-label": "Reading the news" });
    for (let n = 0; n < 4; n += 1) {
      const card = el("div", { class: "story skeleton" });
      card.append(el("i"), el("i"), el("i"), el("i"));
      list.append(card);
    }
    root.append(list);
    return;
  }
  const shared = data.stories.filter((story) => story.outlets > 1);
  const latest = [...data.stories].sort((a, b) => b.published_at.localeCompare(a.published_at));
  const view = news.view || (shared.length ? "shared" : "latest");
  const bar = el("div", { class: "news-bar" });
  const tabs = el("div", { class: "segmented" });
  for (const [key, label, size] of [["shared", "In several outlets", shared.length], ["latest", "Latest", latest.length]]) {
    const tab = el("button", { type: "button", class: "news-tab", "aria-pressed": String(view === key) }, label);
    tab.append(el("span", { class: "count" }, String(size)));
    tab.addEventListener("click", () => { news.view = key; renderNews(); });
    tabs.append(tab);
  }
  bar.append(tabs, el("span", { class: "grow" }));
  if (data.kept) {
    // Kept reports outlast their feeds, so a longer period can be shown.
    const period = el("select", { "aria-label": "Period shown" });
    for (const days of [...new Set([1, 3, 7, 14, 30, 90, data.days])].sort((a, b) => a - b)) {
      const option = el("option", { value: String(days) }, days === 1 ? "Last day" : `Last ${days} days`);
      option.selected = days === data.days;
      period.append(option);
    }
    period.addEventListener("change", () => { news.days = Number(period.value); news.text = null; loadNews(); });
    bar.append(period);
  }
  const refresh = el("button", { type: "button", class: "with-icon", title: "Read the outlets' feeds again" });
  refresh.append(icon("refresh"), "Refresh");
  refresh.disabled = news.loading;
  refresh.addEventListener("click", () => loadNews(true));
  bar.append(refresh);
  root.append(bar, statusLine(data));
  if (data.kept && news.text) root.append(fetchPanel());
  const stories = (view === "shared" ? shared : latest).slice(0, 40);
  if (!stories.length) root.append(el("p", { class: "muted" }, view === "shared" ? "No story is carried by more than one outlet in this period; see Latest." : "No reports in this period. Refresh, or choose a longer period."));
  const list = el("div", { class: "stories" });
  for (const story of stories) list.append(storyCard(story));
  root.append(list);
  if (news.error) root.append(el("p", { class: "muted small" }, news.error));
  if (data.problems.length) root.append(el("p", { class: "muted small" }, `Could not read: ${data.problems.join(" ")}`));
}

// Show the news in an empty chat, reading it once and reusing it afterwards.
function showNews() {
  if (!$("news")) return;
  if (news.data || news.loading) renderNews(); else loadNews();
}

// ---- Model: which OpenRouter model answers, and how hard it reasons -----------

const EFFORTS = ["default", "minimal", "low", "medium", "high", "xhigh"];
let modelList = null;

function showModel(model, effort) {
  state.model = model || "";
  state.effort = effort || null;
  const pill = $("model");
  pill.textContent = model ? `${model.split("/").pop()}${effort ? ` · ${effort}` : ""}` : "Choose a model";
  pill.title = model ? `${model} — choose the model and reasoning effort` : "Choose the model and reasoning effort";
  pill.classList.toggle("unset", !model);
}

function closePicker() {
  $("model-picker")?.remove();
  $("model").setAttribute("aria-expanded", "false");
}

async function chooseModel(model, effort) {
  if (state.busy) { toast("Stop the running answer before changing the model."); return; }
  try {
    const set = await (await api(sessionPath("/model"), { method: "PUT", body: { model, reasoning_effort: effort } })).json();
    showModel(set.model, set.reasoning_effort);
    toast(`Using ${set.model}${set.reasoning_effort ? ` at ${set.reasoning_effort} effort` : ""} for this chat and new ones`);
  } catch (error) { toast(error.message); }
}

function price(model) {
  if (model.input === null || model.output === null) return "";
  if (!model.input && !model.output) return "free";
  return `$${model.input} in · $${model.output} out`;
}

async function openPicker() {
  if ($("model-picker")) { closePicker(); return; }
  const pill = $("model");
  const card = el("div", { id: "model-picker", role: "dialog", "aria-label": "Model and reasoning effort" });
  const search = el("input", { type: "search", placeholder: "Search models, or type provider/model", "aria-label": "Search models" });
  const list = el("div", { class: "model-list" });
  const effort = el("div", { class: "segmented effort", role: "group", "aria-label": "Reasoning effort" });
  const note = el("p", { class: "picker-note" }, "Prices are per million tokens. The choice applies to this chat and to new chats until the app is restarted.");
  card.append(search, list, el("div", { class: "picker-label" }, "Reasoning effort"), effort, note);

  function drawEffort() {
    const known = modelList?.find((item) => item.id === state.model);
    effort.replaceChildren();
    for (const name of EFFORTS) {
      const value = name === "default" ? null : name;
      const button = el("button", { type: "button", class: "news-tab", "aria-pressed": String(state.effort === value) }, name);
      button.disabled = !state.model || (known && !known.effort && value !== null);
      button.addEventListener("click", async () => { await chooseModel(state.model, value); drawEffort(); });
      effort.append(button);
    }
  }

  function drawList() {
    list.replaceChildren();
    if (!modelList) { list.append(el("p", { class: "picker-note" }, "Reading the model list…")); return; }
    const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const found = modelList.filter((item) => words.every((word) => `${item.id} ${item.name}`.toLowerCase().includes(word)));
    // The model in use first, so it is visible without a search.
    found.sort((a, b) => (b.id === state.model) - (a.id === state.model));
    const typed = search.value.trim();
    if (/^[^\s/]+\/\S+$/.test(typed) && !found.some((item) => item.id === typed)) found.unshift({ id: typed, name: `Use “${typed}”`, input: null, output: null });
    for (const item of found.slice(0, 60)) {
      const row = el("button", { type: "button", class: "model-row", "aria-current": String(item.id === state.model) });
      row.append(el("span", { class: "name" }, item.name), el("span", { class: "price" }, price(item)), el("span", { class: "id" }, item.id));
      row.addEventListener("click", async () => {
        // An effort the new model does not take is dropped with the change.
        await chooseModel(item.id, item.effort === false ? null : state.effort);
        closePicker();
      });
      list.append(row);
    }
    if (!found.length) list.append(el("p", { class: "picker-note" }, "No model matches. Type a full provider/model name to use it anyway."));
    else if (found.length > 60) list.append(el("p", { class: "picker-note" }, `${found.length - 60} more; search to narrow the list.`));
  }

  search.addEventListener("input", drawList);
  document.body.append(card);
  pill.setAttribute("aria-expanded", "true");
  const at = pill.getBoundingClientRect();
  card.style.left = `${Math.max(8, Math.min(at.left, window.innerWidth - card.offsetWidth - 8))}px`;
  card.style.top = `${at.bottom + 6}px`;
  drawList();
  drawEffort();
  search.focus();
  if (!modelList) {
    try {
      modelList = (await (await api("/api/models")).json()).models;
    } catch (error) {
      list.replaceChildren(el("p", { class: "picker-note" }, `${error.message} Type a full provider/model name to use it.`));
      modelList = [];
      return;
    }
    if ($("model-picker") === card) { drawList(); drawEffort(); }
  }
}

// ---- Conversations -----------------------------------------------------------

function remember(key, value) {
  try {
    if (value === null) sessionStorage.removeItem(key); else sessionStorage.setItem(key, value);
  } catch { /* storage unavailable: the page still works until reloaded */ }
}
function recall(key) { try { return sessionStorage.getItem(key); } catch { return null; } }

function showConversation(data) {
  state.session = data.id;
  remember("session", data.id);
  state.sources = data.sources;
  state.references = new Map();
  state.turns = 0;
  closePanel();
  $("title").textContent = data.title || "New chat";
  showModel(data.model, data.reasoning_effort);
  transcript.replaceChildren();
  // Known before the turns are drawn, so each can tell whether it was kept.
  state.artifacts = data.artifacts;
  if (data.turns.length) data.turns.forEach(renderTurn);
  else { transcript.append($("empty-state").content.cloneNode(true)); showNews(); }
  setArtifacts(data.artifacts);
  // A conversation opens at its latest answer; the news opens at its top.
  scroller.scrollTop = data.turns.length ? scroller.scrollHeight : 0;
  markCurrent();
  $("prompt").focus();
}

async function openConversation(body) {
  if (state.busy) { toast("Stop the running answer before switching chats."); return; }
  try {
    showConversation(await (await api("/api/sessions", { method: "POST", body })).json());
    document.body.classList.remove("side-open");
  } catch (error) { toast(error.message); }
}

// The list is newest first; its headings say roughly when.
function dayGroup(value) {
  const days = Math.floor((new Date().setHours(0, 0, 0, 0) - new Date(value).setHours(0, 0, 0, 0)) / 86400000);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days < 7 ? "This week" : "Earlier";
}

function markCurrent() {
  for (const row of $("conversations").querySelectorAll(".conversation")) row.classList.toggle("current", row.dataset.id === state.session);
}

function conversationRow(item) {
  const row = el("div", { class: "conversation", "data-id": item.id });
  const open = el("button", { type: "button", class: "conversation-open" });
  const detail = [formatWhen(item.updated_at), item.turns > 1 ? count(item.turns, "turn") : null, item.artifacts ? `${item.artifacts} artifact${item.artifacts === 1 ? "" : "s"}` : null];
  open.append(el("span", { class: "conversation-title" }, item.title || "Untitled"), el("span", { class: "conversation-meta" }, detail.filter(Boolean).join(" · ")));
  open.addEventListener("click", () => openConversation({ conversation: item.id }));
  const rename = el("button", { type: "button", class: "ghost row-tool", "aria-label": "Rename" }, "Rename");
  const remove = el("button", { type: "button", class: "ghost row-tool", "aria-label": "Delete" }, "Delete");
  rename.addEventListener("click", () => {
    const field = el("input", { type: "text", class: "rename", value: item.title, maxlength: "120", "aria-label": "Conversation name" });
    let done = false;
    const finish = async (save) => {
      if (done) return;
      done = true;
      const title = field.value.trim();
      if (save && title && title !== item.title) {
        try {
          await api(`/api/sessions/${encodeURIComponent(item.id)}`, { method: "PATCH", body: { title } });
          if (item.id === state.session) $("title").textContent = title;
        } catch (error) { toast(error.message); }
      }
      refreshConversations();
    };
    field.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); finish(true); }
      if (event.key === "Escape") finish(false);
    });
    field.addEventListener("blur", () => finish(true));
    open.replaceWith(field);
    field.focus();
    field.select();
  });
  // Deleting asks once more in place, because it removes the saved files.
  remove.addEventListener("click", async () => {
    if (!remove.classList.contains("confirm")) {
      remove.classList.add("confirm");
      remove.textContent = "Delete forever?";
      setTimeout(() => { remove.classList.remove("confirm"); remove.textContent = "Delete"; }, 4000);
      return;
    }
    if (item.id === state.session && state.busy) { toast("Stop the running answer before deleting."); return; }
    try {
      await api(`/api/sessions/${encodeURIComponent(item.id)}`, { method: "DELETE" });
      if (item.id === state.session) await openConversation({});
      refreshConversations();
    } catch (error) { toast(error.message); }
  });
  row.append(open, rename, remove);
  return row;
}

// Show the chats whose name holds the words typed, and only headings with any.
function filterConversations() {
  const words = $("side-search").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  let heading = null;
  for (const row of $("conversations").children) {
    if (row.classList.contains("side-group")) { heading = row; row.hidden = true; continue; }
    const name = row.querySelector(".conversation-title")?.textContent.toLowerCase() ?? "";
    row.hidden = !words.every((word) => name.includes(word));
    if (!row.hidden && heading) heading.hidden = false;
  }
}

async function refreshConversations() {
  if (!state.saving) return;
  try {
    const data = await (await api("/api/conversations")).json();
    const rows = [];
    let group = "";
    for (const item of data.conversations) {
      const name = dayGroup(item.updated_at);
      if (name !== group) rows.push(el("div", { class: "side-group" }, name));
      group = name;
      rows.push(conversationRow(item));
    }
    $("conversations").replaceChildren(...rows);
    $("side-search").hidden = data.conversations.length < 6;
    filterConversations();
    $("side-note").hidden = data.conversations.length > 0;
    $("side-note").textContent = "Saved chats appear here.";
    markCurrent();
  } catch (error) { toast(error.message); }
}

// Reopen this tab's conversation after a reload, or start one.
async function start() {
  const info = await (await api("/api/info")).json();
  state.saving = info.saving;
  state.formats = info.export_formats;
  if (!state.saving) {
    $("side-note").hidden = false;
    $("side-note").textContent = "Chats are kept in memory only (started with --no-save).";
  }
  let data = null;
  const known = recall("session");
  if (known) {
    try { data = await (await api(`/api/sessions/${encodeURIComponent(known)}`)).json(); } catch { data = null; }
  }
  data ??= await (await api("/api/sessions", { method: "POST", body: { resume: true } })).json();
  showConversation(data);
  await refreshConversations();
}

// ---- Input -------------------------------------------------------------------

const input = $("prompt");
function resize() { input.style.height = "auto"; input.style.height = `${Math.min(input.scrollHeight, 200)}px`; }
function submit() {
  const prompt = input.value;
  if (state.busy || !state.session || !prompt.trim()) return;
  input.value = "";
  resize();
  send(prompt);
}
input.addEventListener("input", resize);
$("composer").addEventListener("submit", (event) => {
  event.preventDefault();
  if (state.busy) state.abort?.abort(); else submit();
});
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); }
});
document.addEventListener("click", (event) => {
  const chip = event.target.closest("[data-cite]");
  // Inside an artifact a citation points at that artifact's own reference list.
  if (chip?.closest("#panel")) flash($("panel-body"), chip.dataset.cite);
  else if (chip) showPreview(chip);
  else if (!event.target.closest("#cite-preview")) closePreview();
  const card = event.target.closest("[data-artifact]");
  if (card) showArtifact(card.dataset.artifact, card.dataset.version);
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !$("cite-preview")) return;
  const chip = document.querySelector('.cite[aria-expanded="true"]');
  closePreview();
  chip?.focus();
});
// The card is placed against the page once; it would drift from its number.
$("scroller").addEventListener("scroll", closePreview, { passive: true });
window.addEventListener("resize", closePreview);
$("btn-sources").addEventListener("click", showSources);
$("btn-evidence").addEventListener("click", () => showEvidence());
$("btn-artifacts").addEventListener("click", () => showArtifact(state.shown));
$("panel-close").addEventListener("click", closePanel);
$("btn-new").addEventListener("click", () => openConversation({}));
// The list of chats: an overlay on a narrow window, a column that can be put
// away on a wide one. The wide choice stays in this browser.
const narrow = window.matchMedia("(max-width: 1100px)");
function toggleSidebar() {
  if (narrow.matches) { document.body.classList.toggle("side-open"); return; }
  const closed = document.body.classList.toggle("side-closed");
  try { localStorage.setItem("sidebar", closed ? "closed" : "open"); } catch { /* lasts until reload */ }
}
try { document.body.classList.toggle("side-closed", localStorage.getItem("sidebar") === "closed"); } catch { /* shown */ }
$("btn-side").addEventListener("click", toggleSidebar);
$("side-search").addEventListener("input", filterConversations);
$("model").addEventListener("click", openPicker);
$("btn-latest").addEventListener("click", () => { scroller.scrollTop = scroller.scrollHeight; });
scroller.addEventListener("scroll", () => { $("btn-latest").hidden = nearBottom() || !state.turns; }, { passive: true });
document.addEventListener("keydown", (event) => {
  const typing = event.target.closest?.("input, textarea, select, [contenteditable]");
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "b") { event.preventDefault(); toggleSidebar(); }
  else if (event.key === "/" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) { event.preventDefault(); $("prompt").focus(); }
  else if (event.key === "Escape" && $("model-picker")) { closePicker(); $("model").focus(); }
});
document.addEventListener("click", (event) => {
  if ($("model-picker") && !event.target.closest("#model-picker, #model")) closePicker();
});
window.addEventListener("resize", closePicker);

// Theme: the system's unless one is chosen here; the choice stays in this browser.
const THEMES = ["system", "light", "dark"];
function applyTheme(theme) {
  if (theme === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", theme);
  $("btn-theme").textContent = `Theme: ${theme}`;
}
function savedTheme() {
  try { const theme = localStorage.getItem("theme"); return THEMES.includes(theme) ? theme : "system"; } catch { return "system"; }
}
applyTheme(savedTheme());
$("btn-theme").addEventListener("click", () => {
  const next = THEMES[(THEMES.indexOf(savedTheme()) + 1) % THEMES.length];
  try { localStorage.setItem("theme", next); } catch { /* the choice lasts until reload */ }
  applyTheme(next);
});

// The launch link carries the token in its fragment, which is never sent to a server.
const fromLink = location.hash.slice(1);
if (fromLink) {
  remember("token", fromLink);
  history.replaceState(null, "", location.pathname);
}
state.token = fromLink || recall("token") || "";
// Pasting the launch link into a tab that is already open only changes the fragment.
window.addEventListener("hashchange", () => { if (location.hash.length > 1) location.reload(); });
start().catch((error) => {
  transcript.replaceChildren(el("div", { class: "empty" }));
  transcript.firstChild.append(el("h2", {}, "Not connected"), el("p", { class: "muted" }, error.message));
  $("send").disabled = true;
});
