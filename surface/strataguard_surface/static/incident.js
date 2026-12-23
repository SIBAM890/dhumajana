const anchorPoints = { portal: [106, 146], crosscut: [320, 146], face: [547, 82] };
const demoRoute = Object.keys(anchorPoints);
const mapStatus = document.getElementById("map-status");
const mapNodes = document.getElementById("map-nodes");
const markers = document.getElementById("handheld-markers");
const demoButton = document.getElementById("tunnel-demo");
const slider = document.getElementById("replay-position");
const replayRecord = document.getElementById("replay-record");
let mapData = { observations: [] };
let replayData = { records: [] };
let demoStep = null;

function renderTunnel(data) {
  mapData = data;
  const byNode = new Map();
  const score = (reading) => Object.hasOwn(anchorPoints, reading.receiver_id)
    ? (reading.rssi ?? -128) : -129;
  for (const entry of data.observations) {
    const current = byNode.get(entry.packet.node_id);
    if (!current || score(entry) > score(current)
        || (score(entry) === score(current) && entry.received_at_ms >= current.received_at_ms)) {
      byNode.set(entry.packet.node_id, entry);
    }
  }
  const nodes = demoStep === null ? Array.from(byNode.values()) : [{
    receiver_id: demoRoute[demoStep % 3],
    rssi: [-79, -65, -49][demoStep % 3],
    packet: { node_id: 1, mode: 1, alert_flags: [0, 1, 4][demoStep % 3] },
  }];
  mapNodes.replaceChildren();
  markers.replaceChildren();
  for (const entry of nodes) {
    const node = document.createElement("li");
    const label = entry.packet.mode === 1 ? "Handheld" : "Static";
    const alert = [entry.packet.alert_flags & 1 ? "MQ-4 surge" : "", entry.packet.alert_flags & 4 ? "Shock" : ""]
      .filter(Boolean).join(", ");
    node.textContent = label + " " + entry.packet.node_id.toString(16).toUpperCase()
      + " · " + (entry.receiver_id || "unmapped scanner") + " · " + (entry.rssi ?? "--") + " dBm"
      + (alert ? " · " + alert : "");
    mapNodes.append(node);
  }
  for (const group of document.querySelectorAll("[data-receiver]")) {
    const near = nodes.filter((entry) => entry.receiver_id === group.dataset.receiver);
    group.toggleAttribute("data-alert", near.some((entry) => entry.packet.alert_flags & 5));
    group.querySelector(".map-count").textContent = near.length ? String(near.length) : "";
    const handhelds = near.filter((entry) => entry.packet.mode === 1);
    handhelds.forEach((entry, index) => {
      const circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      const [x, y] = anchorPoints[entry.receiver_id];
      const angle = index * 2 * Math.PI / handhelds.length;
      circle.setAttribute("cx", x + 13 * Math.cos(angle));
      circle.setAttribute("cy", y + 13 * Math.sin(angle));
      circle.setAttribute("r", 6);
      markers.append(circle);
    });
  }
  mapStatus.textContent = demoStep !== null ? "Simulated movement"
    : nodes.length ? "Live BLE · Zone shows the strongest mapped receiver, an estimate of proximity."
      : "Waiting for recent BLE observations.";
}

demoButton.addEventListener("click", () => {
  demoStep = demoStep === null ? 0 : null;
  demoButton.setAttribute("aria-pressed", String(demoStep !== null));
  demoButton.textContent = demoStep === null ? "Simulate movement" : "Show live receivers";
  renderTunnel(mapData);
});
setInterval(() => {
  if (demoStep !== null) {
    demoStep += 1;
    renderTunnel(mapData);
  }
}, 2000);

function renderReplay(data) {
  replayData = data;
  slider.max = Math.max(0, data.records.length - 1);
  slider.disabled = data.records.length === 0;
  showReplayRecord();
}

function showReplayRecord() {
  const position = Number(slider.value);
  const { records, broken_position: broken, origin } = replayData;
  const record = records[position];
  const failed = record && position === broken;
  replayRecord.toggleAttribute("data-broken", Boolean(failed));
  if (!record) {
    replayRecord.textContent = "Sync a blackbox or seed the demo chain.";
    return;
  }
  const verdict = failed ? "CHAIN BREAK" : broken !== null && position > broken ? "UNCHECKED" : "VERIFIED";
  const timestamp = origin === "demo" ? new Date(record.timestamp_ms).toISOString()
    : record.timestamp_ms + " ms since firmware boot";
  replayRecord.textContent = verdict + " · Record #" + record.index + " · " + timestamp + " · "
    + record.event_type + " · " + record.peak_g_mg + " mg"
    + (failed ? " · " + replayData.reason : "");
}
slider.addEventListener("input", showReplayRecord);

function renderIncident(data) {
  document.getElementById("incident-summary").textContent = data.summary;
  const checklist = document.getElementById("incident-checklist");
  checklist.replaceChildren(...data.checklist.map((text) => {
    const item = document.createElement("li");
    item.textContent = text;
    return item;
  }));
  const sources = document.getElementById("incident-sources");
  sources.replaceChildren(...data.sources.map((source) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = source.url;
    link.textContent = source.title;
    item.append(link, " · " + source.summary);
    return item;
  }));
}
