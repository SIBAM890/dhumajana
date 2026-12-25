"use strict";

const element = id => document.getElementById(id);
const zones = {
  portal: "Mine entrance", crosscut: "Connecting tunnel",
  face: "Coal cutting area", unmapped: "Unknown zone"
};
const definitions = {
  portal: "The portal is the opening where the tunnel meets the surface.",
  crosscut: "A crosscut is a passage linking two mine tunnels.",
  face: "The working face is where miners are currently cutting coal.",
  unmapped: "The event has no assigned zone. The receiver ID may be missing or unrecognized, or the reporter may have selected Unknown zone."
};
const kinds = {
  mq4: "MQ-4 spike", co: "CO trend + wobble", shock: "Sudden shock",
  sos: "Motionless SOS", release: "Reported gas release", collapse: "Reported collapse"
};
const flags = [[1, "mq4"], [2, "co"], [4, "shock"], [8, "sos"]];
const pageSize = 10;
const localFile = location.protocol === "file:";
const liveAddress = "http://127.0.0.1:8000/";
const timeFormat = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
});
const dateFormat = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit", month: "short", year: "numeric"
});
const time = ms => timeFormat.format(ms);
const stamp = ms => dateFormat.format(ms) + " " + time(ms);
const nodeId = packet => "0x" + packet.node_id.toString(16).toUpperCase().padStart(8, "0");
const zoneKey = entry => Object.hasOwn(zones, entry.receiver_id) ? entry.receiver_id : "unmapped";
const signal = entry => entry.rssi == null ? "—" : entry.rssi + " dBm";
const activeFlags = packet => flags.filter(([bit]) => packet.alert_flags & bit).map(([, key]) => kinds[key]);
const empty = () => ({now: Date.now(), events: [], nodes: [], fresh_ms: 15000});
let data = empty();
let sample = localFile;
let online = false;
let sessionOnly = false;
const session = empty();
let nextEventId = 1;
let page = 0;
let chosen = null;
let filtered = [];
let timer;
let requestVersion = 0;
let lastHistory = "";

function sampleShift() {
  const shift = empty();
  const reading = (node, receiver_id, age, alert_flags, mq4_delta, co_trend, peak_g_mg, rssi) => ({
    receiver_id, rssi, received_at_ms: shift.now - age * 1000,
    packet: {node_id: 0x53470000 + node, mode: Number(node === 3), alert_flags, mq4_delta, co_trend, peak_g_mg}
  });
  shift.nodes = [
    reading(1, "portal", 2, 0, 21, 114, 1008, -58),
    reading(2, "crosscut", 4, 0, 46, 150, 1031, -65),
    reading(3, "face", 1, 1, 622, 289, 1083, -71)
  ];
  const alerts = [
    shift.nodes[2], reading(2, "crosscut", 304, 4, 22, 105, 2960, -66),
    reading(3, "face", 1380, 2, 33, 1712, 1460, -75),
    reading(1, "portal", 3100, 4, 27, 90, 2450, -62),
    reading(3, "face", 6900, 1, 582, 210, 1030, -68)
  ];
  shift.events = alerts.map(row => ({
    ...row, kind: flags.find(([bit]) => bit === row.packet.alert_flags)[1],
    source: "BLE", occurred_at_ms: row.received_at_ms
  }));
  shift.events.push({
    kind: "collapse", receiver_id: "crosscut", source: "Operator",
    location: "Gallery B · Support 14", reporter: "Shift lead",
    notes: "Sample report of a roof fall between supports 14 and 15.",
    occurred_at_ms: shift.now - 7400000
  }, {
    kind: "release", receiver_id: "face", source: "Operator",
    location: "Face approach · Bay 6", reporter: "Team 2",
    notes: "Sample gas release report from the working face.",
    occurred_at_ms: shift.now - 8500000
  });
  shift.events.forEach((row, index) => { row.id = index + 1; });
  return shift;
}

function make(tag, text, className) {
  const item = document.createElement(tag);
  item.textContent = text;
  if (className) item.className = className;
  return item;
}

function message(body, columns, text) {
  const cell = body.insertRow().insertCell();
  cell.colSpan = columns;
  cell.className = "empty";
  cell.textContent = text;
}

function displayNodes() {
  const body = element("sensors");
  body.replaceChildren();
  const alerts = [];
  let staleCount = 0;
  for (const entry of data.nodes) {
    const packet = entry.packet;
    const stale = (!sample && !online) || data.now - entry.received_at_ms >= data.fresh_ms;
    const label = activeFlags(packet).join(", ");
    const zone = zones[zoneKey(entry)];
    const row = body.insertRow();
    if (stale) {
      row.className = "stale";
      staleCount++;
    } else if (label) {
      alerts.push(zone + " · " + nodeId(packet) + " · " + label);
    }
    const mode = ["Mounted", "Wearable"][packet.mode] || "Unknown";
    const cells = [
      nodeId(packet) + " · " + mode, zone, packet.mq4_delta, packet.co_trend,
      packet.peak_g_mg + " mg", signal(entry), stale ? stamp(entry.received_at_ms) : time(entry.received_at_ms),
      stale ? "Stale · " + (label || "No flags at last contact") : label || "No flags"
    ];
    for (const value of cells) row.insertCell().textContent = value;
    if (label && !stale) row.lastChild.className = "warn";
  }
  if (!data.nodes.length) message(body, 8, online ? "Waiting for a BLE scanner to send readings." : "No readings available.");
  element("active").textContent = alerts.length ? (sample ? "Sample alerts" : "Active alerts") + " — " + alerts.join("   /   ") : "";
  element("last").textContent = data.nodes.length + (data.nodes.length === 1 ? " node" : " nodes") + " · " + staleCount + " stale";
}

function readingText(row) {
  if (!row.packet) return row.location;
  if (row.kind === "mq4") return "Δ " + row.packet.mq4_delta;
  if (row.kind === "co") return "Trend " + row.packet.co_trend;
  return row.packet.peak_g_mg + " mg";
}

function details(row) {
  const panel = element("selected");
  panel.replaceChildren();
  element("origin").textContent = row ? row.source : "";
  if (!row) {
    panel.append(make("p", "Select an incident from the history to see its original readings or report.", "muted"));
    return;
  }
  const mapped = zoneKey(row) !== "unmapped";
  const packet = row.packet;
  const area = zones[zoneKey(row)];
  const location = packet && mapped ? area + " receiver" : area;
  panel.append(make("h3", kinds[row.kind]), make("p", location + " · " + stamp(row.occurred_at_ms)));
  const fields = document.createElement("dl");
  const items = packet ? [
    ["Node", nodeId(packet)], ["BLE signal", signal(row)],
    ["MQ-4 delta", packet.mq4_delta], ["MQ-7 trend", packet.co_trend],
    ["Acceleration", packet.peak_g_mg + " mg"], ["Packet", packet.seq ?? "Sample"]
  ] : [["Location reference", row.location], ["Reported by", row.reporter]];
  for (const [label, value] of items) {
    const field = document.createElement("div");
    field.append(make("dt", label), make("dd", value));
    fields.append(field);
  }
  panel.append(fields);
  const explanations = {
    mq4: "A raw gas signal rose at the device. The release point is unknown.",
    co: "The node flagged a CO signal trend with movement. The release point is unknown.",
    shock: "The device registered an impact. A collapse requires a separate report.",
    sos: "The device reported stillness. The receiver only indicates a zone."
  };
  panel.append(make("p", packet ? explanations[row.kind] : row.notes, "muted"));
}

function showHistory() {
  const hours = Number(element("range").value);
  const kind = element("kind").value;
  const search = element("search").value.trim().toLowerCase();
  const zone = element("zone").value;
  const counts = {portal: 0, crosscut: 0, face: 0, unmapped: 0};
  filtered = data.events.filter(row => {
    if (hours && data.now - row.occurred_at_ms > hours * 3600000) return false;
    if (kind && row.kind !== kind) return false;
    if (search && (!row.packet || !nodeId(row.packet).toLowerCase().includes(search))) return false;
    counts[zoneKey(row)]++;
    return !zone || zoneKey(row) === zone;
  });
  const total = filtered.length;
  page = Math.min(page, Math.max(0, Math.ceil(total / pageSize) - 1));
  const offset = page * pageSize;
  const rows = filtered.slice(offset, offset + pageSize);
  const selection = filtered.find(row => row.id === chosen) || rows[0];
  if (chosen && selection?.id !== chosen) chosen = null;
  const waiting = online && !data.nodes.length;
  const signature = JSON.stringify([counts, rows, selection, page, total, zone, hours, data.truncated, online, sample, waiting]);
  if (signature === lastHistory) return;
  lastHistory = signature;
  details(selection);
  const unavailable = !sample && !online;
  element("mapHelp").textContent = unavailable
    ? "Disconnected. Counts are unavailable until the surface server reconnects."
    : (waiting ? "Waiting for sensor readings. " : "") +
      "Counts show logged events. BLE events use the receiver’s zone. Select a zone to filter history.";
  element("location").textContent = selection?.location
    ? "Reported location · " + zones[zoneKey(selection)] + " · " + selection.location : "";
  for (const button of document.querySelectorAll("[data-zone]")) {
    const name = button.dataset.zone;
    const count = counts[name];
    button.dataset.level = count >= 3 ? 2 : count ? 1 : 0;
    button.querySelector("b").textContent = unavailable ? "—" : count;
    if (unavailable) button.dataset.level = 0;
    button.setAttribute("aria-pressed", name === zone);
    button.classList.toggle("pin", !!selection && name === zoneKey(selection));
    button.title = definitions[name];
  }
  element("scope").textContent = element("range").selectedOptions[0].text + (data.truncated ? " · latest 1,000 only" : "");
  element("count").textContent = total;
  const body = element("history");
  const focusId = document.activeElement.dataset.event;
  body.replaceChildren();
  if (!total) message(body, 6, !online && !sample ? "Surface history unavailable." : "No events match these filters.");
  for (const event of rows) {
    const row = body.insertRow();
    row.classList.toggle("chosen", selection?.id === event.id);
    row.insertCell().textContent = stamp(event.occurred_at_ms);
    const button = make("button", kinds[event.kind]);
    button.dataset.event = event.id;
    button.setAttribute("aria-pressed", selection?.id === event.id);
    row.insertCell().append(button);
    for (const value of [zones[zoneKey(event)], event.packet ? nodeId(event.packet) : event.reporter, readingText(event), event.source]) {
      row.insertCell().textContent = value;
    }
    row.onclick = () => {
      chosen = event.id;
      showHistory();
      element("selected").closest("section").scrollIntoView({block: "nearest"});
    };
    if (String(event.id) === focusId) button.focus({preventScroll:true});
  }
  element("page").textContent = total ? (offset + 1) + "–" + (offset + rows.length) + " of " + total : "0 events";
  element("prev").disabled = page === 0;
  element("next").disabled = offset + pageSize >= total;
  element("export").disabled = !total;
}

function render() {
  element("connection").textContent = sample ? "Sample shift" : online ? "Connected · " + time(data.now) : "Disconnected";
  element("connection").dataset.ok = online && !sample;
  element("report").disabled = !online || sample || sessionOnly;
  element("source").textContent = sample ? "Open live monitor" : "View sample shift";
  const notice = element("notice");
  notice.textContent = sample ? "Sample data only · Frozen shift for review. Live monitoring is paused."
    : !online ? "Surface connection lost. Last received data may be outdated. Retrying…"
    : sessionOnly ? "Session history only · Showing alerts observed while this page is open. This server does not support saved reports."
    : data.truncated ? "History and map cover the most recent 1,000 events." : "";
  notice.hidden = !notice.textContent;
  displayNodes();
  showHistory();
}

// Older surface servers expose only the latest observations per receiver.
function sessionSnapshot(observations) {
  const nodes = new Map(session.nodes.map(entry => [entry.packet.node_id, entry]));
  const latest = new Map();
  for (const entry of observations) {
    const id = entry.packet.node_id;
    const prior = latest.get(id);
    if (!prior || entry.received_at_ms >= prior.received_at_ms) latest.set(id, entry);
  }
  for (const [id, entry] of latest) {
    const previous = nodes.get(id);
    const fresh = previous && entry.received_at_ms - previous.received_at_ms < session.fresh_ms;
    const raised = entry.packet.alert_flags & ~(fresh ? previous.packet.alert_flags : 0);
    for (const [bit, kind] of flags) {
      if (raised & bit) {
        session.events.unshift({...entry, id: nextEventId++, kind, source: "BLE",
          occurred_at_ms: entry.received_at_ms});
      }
    }
    nodes.set(id, entry);
  }
  session.events.sort((a, b) => b.occurred_at_ms - a.occurred_at_ms);
  if (session.events.length > 1000) {
    session.events.length = 1000;
    session.truncated = true;
  }
  session.nodes = [...nodes.values()];
  session.now = Date.now();
  return session;
}

async function refresh() {
  clearTimeout(timer);
  const version = ++requestVersion;
  try {
    const options = {cache: "no-store", signal: AbortSignal.timeout(5000)};
    let response = await fetch(sessionOnly ? "/api/tunnel" : "/api/monitor", options);
    if (!sessionOnly && response.status === 404) {
      sessionOnly = true;
      response = await fetch("/api/tunnel", options);
    }
    if (!response.ok) throw new Error("Surface unavailable");
    const snapshot = await response.json();
    if (version !== requestVersion) return;
    data = sessionOnly ? sessionSnapshot(snapshot.observations) : snapshot;
    online = true;
  } catch {
    if (version !== requestVersion) return;
    online = false;
  }
  render();
  timer = setTimeout(refresh, 2000);
}

function resetFilters() {
  element("zone").value = "";
  element("kind").value = "";
  element("search").value = "";
  element("range").value = "24";
  page = 0;
  chosen = null;
}

for (const [key, name] of Object.entries(zones)) {
  document.querySelector('[data-zone="' + key + '"] span').textContent = name;
  const definition = make("div", "");
  definition.append(make("dt", name), make("dd", definitions[key]));
  element("definitions").append(definition);
  for (const id of ["zone", "reportZone"]) element(id).add(new Option(name, key));
}
for (const [key, name] of Object.entries(kinds)) element("kind").add(new Option(name, key));
for (const control of document.querySelectorAll(".filters select, .filters input")) {
  control.oninput = () => {
    page = 0;
    chosen = null;
    showHistory();
  };
}
for (const button of document.querySelectorAll("[data-zone]")) {
  button.onclick = () => {
    const select = element("zone");
    select.value = select.value === button.dataset.zone ? "" : button.dataset.zone;
    select.oninput();
  };
}
element("clear").onclick = () => { resetFilters(); showHistory(); };
for (const id of ["prev", "next"]) {
  element(id).onclick = () => {
    page += id === "prev" ? -1 : 1;
    chosen = null;
    showHistory();
  };
}

element("export").onclick = () => {
  const header = ["Time UTC", "Event", "Zone", "Receiver ID", "Node", "MQ4 delta", "MQ7 trend", "Peak mg", "Source", "Location", "Reporter", "Notes"];
  const rows = filtered.map(row => [
    new Date(row.occurred_at_ms).toISOString(), kinds[row.kind], zones[zoneKey(row)], row.receiver_id,
    row.packet && nodeId(row.packet), row.packet?.mq4_delta, row.packet?.co_trend, row.packet?.peak_g_mg,
    sample ? "Sample " + row.source : row.source, row.location, row.reporter, row.notes
  ]);
  function quote(value) {
    let text = String(value ?? "");
    if (typeof value === "string" && /^[=+@-]/.test(text.trimStart())) text = "'" + text;
    return '"' + text.replaceAll('"', '""') + '"';
  }
  const csv = [header, ...rows].map(row => row.map(quote).join(",")).join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], {type:"text/csv;charset=utf-8"}));
  a.download = sample ? "sample-incidents.csv" : "dhumajana-incidents.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
};

const form = element("entry");
const dialog = element("formBox");
element("report").onclick = () => {
  const now = new Date(data.now);
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  form.elements.when.value = local.toISOString().slice(0,16);
  element("reportZone").value = element("zone").value;
  element("error").textContent = "";
  dialog.showModal();
};
element("cancel").onclick = () => dialog.close();
form.onsubmit = async event => {
  event.preventDefault();
  const report = Object.fromEntries(new FormData(form));
  const occurred = new Date(report.when).getTime();
  delete report.when;
  if (!Number.isFinite(occurred) || occurred <= 0 || occurred > Date.now()) {
    element("error").textContent = "Enter a valid incident time in the past.";
    return;
  }
  if (report.reporter.trim().length < 2 || report.location.trim().length < 3 || report.notes.trim().length < 3) {
    element("error").textContent = "Enter a reporter, location reference and details using more than spaces.";
    return;
  }
  element("save").disabled = true;
  element("cancel").disabled = true;
  try {
    const response = await fetch("/api/monitor/reports", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({...report, occurred_at_ms: occurred}), signal:AbortSignal.timeout(8000)
    });
    if (!response.ok) {
      element("error").textContent = response.status === 422 ? "Check the incident time and required fields." : "Unable to save report.";
      return;
    }
    const result = await response.json();
    dialog.close();
    form.reset();
    resetFilters();
    element("range").value = "0";
    chosen = result.id;
    await refresh();
    const position = filtered.findIndex(row => row.id === result.id);
    if (position >= 0) {
      page = Math.floor(position / pageSize);
      showHistory();
    } else {
      element("notice").hidden = false;
      element("notice").textContent = "Report saved as #" + result.id + ". It is outside the displayed history.";
    }
  } catch {
    element("error").textContent = "Save unconfirmed. Check the connection and history before retrying.";
  } finally {
    element("save").disabled = false;
    element("cancel").disabled = false;
  }
};

function openSample() {
  ++requestVersion;
  clearTimeout(timer);
  sample = true;
  online = false;
  data = sampleShift();
  resetFilters();
  render();
}
element("source").onclick = () => {
  if (localFile) location.href = liveAddress;
  else if (sample) {
    sample = false;
    data = empty();
    resetFilters();
    render();
    refresh();
  } else openSample();
};
if (localFile) {
  element("audit").href = liveAddress + "assets/audit.html";
  openSample();
} else refresh();
