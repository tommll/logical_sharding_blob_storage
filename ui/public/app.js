/**
 * Blob Console — a standalone UI for the logical sharding blob gateway.
 *
 * Talks to the gateway over its plain HTTP API:
 *   GET    /health, /api/overview          dashboard data
 *   GET    /{bucket}/?prefix=&max_keys=    list objects
 *   PUT    /{bucket}/{key}                 upload (multipart field "file")
 *   GET    /{bucket}/{key}                 download
 *   DELETE /{bucket}/{key}                 delete
 */

const ENDPOINT_KEY = "blobui.endpoint";
const PAGE_SIZE = 200;

const state = {
  endpoint: resolveEndpoint(),
  bucket: null,
  prefix: "",
  nextToken: null,
  buckets: [],
};

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ */
/* endpoint + fetch helpers                                            */
/* ------------------------------------------------------------------ */

function resolveEndpoint() {
  const saved = localStorage.getItem(ENDPOINT_KEY);
  if (saved) return saved.replace(/\/+$/, "");
  // Served by our own nginx container: /gateway is proxied to the gateway.
  // Opened straight off disk: fall back to a local gateway.
  return location.protocol === "file:" ? "http://localhost:8000" : "/gateway";
}

/** Encode a blob key while keeping "/" separators intact. */
function encodeKey(key) {
  return key.split("/").map(encodeURIComponent).join("/");
}

function objectUrl(bucket, key) {
  return `${state.endpoint}/${encodeURIComponent(bucket)}/${encodeKey(key)}`;
}

async function api(path, options = {}) {
  const res = await fetch(`${state.endpoint}${path}`, options);
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      if (body && body.detail) detail = body.detail;
    } catch (_) {
      /* non-JSON error body */
    }
    throw new Error(detail);
  }
  return res.json();
}

/* ------------------------------------------------------------------ */
/* formatting                                                          */
/* ------------------------------------------------------------------ */

function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "–";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB", "PB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

function formatCount(n) {
  return n >= 10000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

function formatDate(iso) {
  if (!iso) return "–";
  // The gateway emits naive UTC timestamps; mark them as UTC before parsing.
  const utc = /(Z|[+-]\d{2}:\d{2})$/.test(iso) ? iso : `${iso}Z`;
  const date = new Date(utc);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    year: "numeric", month: "short", day: "2-digit",
    hour: "2-digit", minute: "2-digit",
  });
}

function toast(message, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = message;
  $("toasts").appendChild(el);
  setTimeout(() => el.remove(), kind === "err" ? 7000 : 3500);
}

/* ------------------------------------------------------------------ */
/* dashboard (health, buckets, shards)                                 */
/* ------------------------------------------------------------------ */

async function refreshHealth() {
  const pill = $("health-pill");
  const text = $("health-text");
  try {
    const health = await api("/health");
    const ok = health.status === "healthy";
    pill.className = `pill ${ok ? "pill-ok" : "pill-bad"}`;
    text.textContent = ok ? "healthy" : "unhealthy";
  } catch (err) {
    pill.className = "pill pill-bad";
    text.textContent = "unreachable";
  }
}

async function refreshOverview() {
  let data;
  try {
    data = await api("/api/overview");
  } catch (err) {
    toast(`Could not load overview: ${err.message}`, "err");
    return;
  }

  state.buckets = data.buckets;

  $("stat-buckets").textContent = formatCount(data.totals.buckets);
  $("stat-objects").textContent = formatCount(data.totals.objects);
  $("stat-bytes").textContent = formatBytes(data.totals.bytes);

  renderBuckets(data.buckets);
  renderShards(data.shards);
  updateBucketSummary();
}

function renderBuckets(buckets) {
  const list = $("bucket-list");
  list.textContent = "";
  $("bucket-empty").hidden = buckets.length > 0;

  for (const bucket of buckets) {
    const li = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = bucket.name === state.bucket ? "active" : "";

    const name = document.createElement("span");
    name.className = "bucket-name";
    name.textContent = bucket.name;

    const meta = document.createElement("span");
    meta.className = "bucket-meta";
    meta.textContent = `${formatCount(bucket.object_count)} objects · ${formatBytes(bucket.total_bytes)}`;

    button.append(name, meta);
    button.addEventListener("click", () => selectBucket(bucket.name));
    li.appendChild(button);
    list.appendChild(li);
  }
}

function renderShards(shards) {
  const list = $("shard-list");
  list.textContent = "";

  const totalObjects = shards.reduce((sum, shard) => sum + shard.object_count, 0);

  for (const shard of shards) {
    const li = document.createElement("li");

    const head = document.createElement("div");
    head.className = "shard-head";

    const left = document.createElement("div");
    const id = document.createElement("div");
    id.className = "shard-id";
    id.textContent = shard.id;
    const region = document.createElement("div");
    region.className = "shard-region";
    region.textContent = shard.region || "no region";
    left.append(id, region);

    const badge = document.createElement("span");
    if (shard.circuit_open) {
      badge.className = "badge badge-bad";
      badge.textContent = `open ${Math.round(shard.seconds_until_close)}s`;
    } else if (!shard.is_electable) {
      badge.className = "badge";
      badge.textContent = "not electable";
    } else {
      badge.className = "badge badge-ok";
      badge.textContent = "ready";
    }

    head.append(left, badge);

    const meta = document.createElement("div");
    meta.className = "shard-meta";
    meta.textContent =
      `${formatCount(shard.object_count)} objects · ${formatBytes(shard.total_bytes)} · ` +
      `${shard.size_used_pct.toFixed(2)}% capacity`;

    const bar = document.createElement("div");
    bar.className = "bar";
    const fill = document.createElement("span");
    // Capacity use is a rounding error at this scale, so the bar shows each
    // shard's share of stored objects — that makes placement spread visible.
    const share = totalObjects ? (shard.object_count / totalObjects) * 100 : 0;
    fill.style.width = `${share}%`;
    bar.appendChild(fill);

    li.append(head, meta, bar);
    list.appendChild(li);
  }
}

/* ------------------------------------------------------------------ */
/* object browser                                                      */
/* ------------------------------------------------------------------ */

function selectBucket(name) {
  state.bucket = name;
  state.nextToken = null;
  $("current-bucket").textContent = name;
  $("empty-state").hidden = true;
  $("browser").hidden = false;
  renderBuckets(state.buckets);
  updateBucketSummary();
  updateUploadTarget();
  loadObjects({ reset: true });
}

function updateBucketSummary() {
  if (!state.bucket) return;
  const bucket = state.buckets.find((b) => b.name === state.bucket);
  $("bucket-summary").textContent = bucket
    ? `${formatCount(bucket.object_count)} objects · ${formatBytes(bucket.total_bytes)}`
    : "empty — upload a file to create it";
}

function updateUploadTarget() {
  $("upload-target").textContent = `/${state.bucket || ""}/${state.prefix}`;
}

async function loadObjects({ reset = false } = {}) {
  if (!state.bucket) return;

  const tbody = $("object-rows");
  if (reset) {
    tbody.textContent = "";
    state.nextToken = null;
  }

  const params = new URLSearchParams({ max_keys: String(PAGE_SIZE) });
  if (state.prefix) params.set("prefix", state.prefix);
  if (state.nextToken) params.set("continuation-token", state.nextToken);

  let data;
  try {
    data = await api(`/${encodeURIComponent(state.bucket)}/?${params}`);
  } catch (err) {
    toast(`Could not list ${state.bucket}: ${err.message}`, "err");
    return;
  }

  for (const blob of data.blobs) {
    tbody.appendChild(objectRow(blob));
  }

  state.nextToken = data.is_truncated ? data.next_continuation_token : null;
  $("load-more").hidden = !state.nextToken;
  $("objects-empty").hidden = tbody.childElementCount > 0;
}

function objectRow(blob) {
  const tr = document.createElement("tr");

  const key = document.createElement("td");
  key.className = "key-cell";
  key.textContent = blob.key;

  const size = document.createElement("td");
  size.className = "num";
  size.textContent = formatBytes(blob.size);

  const shard = document.createElement("td");
  const tag = document.createElement("span");
  tag.className = "shard-tag";
  tag.textContent = blob.shard;
  shard.appendChild(tag);

  const modified = document.createElement("td");
  modified.textContent = formatDate(blob.last_modified);

  const actions = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "row-actions";

  const download = document.createElement("a");
  download.className = "icon-btn";
  download.href = objectUrl(state.bucket, blob.key);
  download.download = blob.key.split("/").pop();
  download.textContent = "Download";

  const copy = document.createElement("button");
  copy.className = "icon-btn";
  copy.type = "button";
  copy.textContent = "Copy URL";
  copy.addEventListener("click", async () => {
    const url = new URL(objectUrl(state.bucket, blob.key), location.href).href;
    try {
      await navigator.clipboard.writeText(url);
      toast("URL copied", "ok");
    } catch (_) {
      toast(url);
    }
  });

  const remove = document.createElement("button");
  remove.className = "icon-btn danger";
  remove.type = "button";
  remove.textContent = "Delete";
  remove.addEventListener("click", () => deleteObject(blob.key, tr));

  wrap.append(download, copy, remove);
  actions.appendChild(wrap);

  tr.append(key, size, shard, modified, actions);
  return tr;
}

async function deleteObject(key, row) {
  if (!confirm(`Delete ${state.bucket}/${key}?`)) return;
  try {
    await api(`/${encodeURIComponent(state.bucket)}/${encodeKey(key)}`, { method: "DELETE" });
    row.remove();
    $("objects-empty").hidden = $("object-rows").childElementCount > 0;
    toast(`Deleted ${key}`, "ok");
    refreshOverview();
  } catch (err) {
    toast(`Delete failed: ${err.message}`, "err");
  }
}

/* ------------------------------------------------------------------ */
/* uploads                                                             */
/* ------------------------------------------------------------------ */

function uploadFiles(files) {
  if (!state.bucket) {
    toast("Pick a bucket first", "err");
    return;
  }
  const list = Array.from(files);
  if (!list.length) return;

  Promise.all(list.map(uploadOne)).then(() => {
    loadObjects({ reset: true });
    refreshOverview();
  });
}

function uploadOne(file) {
  const key = `${state.prefix}${file.webkitRelativePath || file.name}`;
  const { row, bar, status } = uploadRow(key);

  return new Promise((resolve) => {
    const form = new FormData();
    form.append("file", file);

    const xhr = new XMLHttpRequest();
    xhr.open("PUT", objectUrl(state.bucket, key));

    xhr.upload.addEventListener("progress", (event) => {
      if (!event.lengthComputable) return;
      bar.style.width = `${(event.loaded / event.total) * 100}%`;
    });

    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        bar.style.width = "100%";
        status.textContent = "uploaded";
        status.className = "up-state ok";
        setTimeout(() => row.remove(), 2500);
      } else {
        let detail = `HTTP ${xhr.status}`;
        try {
          detail = JSON.parse(xhr.responseText).detail || detail;
        } catch (_) { /* ignore */ }
        status.textContent = detail;
        status.className = "up-state err";
      }
      resolve();
    });

    xhr.addEventListener("error", () => {
      status.textContent = "network error";
      status.className = "up-state err";
      resolve();
    });

    xhr.send(form);
  });
}

function uploadRow(key) {
  const row = document.createElement("li");

  const label = document.createElement("span");
  label.className = "up-key";
  label.textContent = key;

  const status = document.createElement("span");
  status.className = "up-state";
  status.textContent = "uploading…";

  const barWrap = document.createElement("div");
  barWrap.className = "bar";
  const bar = document.createElement("span");
  bar.style.width = "0%";
  barWrap.appendChild(bar);

  row.append(label, status, barWrap);
  $("upload-list").appendChild(row);
  return { row, bar, status };
}

/* ------------------------------------------------------------------ */
/* wiring                                                              */
/* ------------------------------------------------------------------ */

function debounce(fn, ms) {
  let handle;
  return (...args) => {
    clearTimeout(handle);
    handle = setTimeout(() => fn(...args), ms);
  };
}

function setEndpointLabel() {
  $("endpoint-value").textContent = state.endpoint;
}

function init() {
  setEndpointLabel();

  $("refresh-btn").addEventListener("click", () => {
    refreshHealth();
    refreshOverview();
    if (state.bucket) loadObjects({ reset: true });
  });

  $("bucket-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const name = $("bucket-input").value.trim().replace(/^\/+|\/+$/g, "");
    if (!name) return;
    $("bucket-input").value = "";
    selectBucket(name);
  });

  $("prefix-input").addEventListener(
    "input",
    debounce((event) => {
      state.prefix = event.target.value;
      updateUploadTarget();
      loadObjects({ reset: true });
    }, 300)
  );

  $("upload-btn").addEventListener("click", () => $("file-input").click());
  $("file-input").addEventListener("change", (event) => {
    uploadFiles(event.target.files);
    event.target.value = "";
  });

  $("load-more").addEventListener("click", () => loadObjects());

  // Drag & drop onto the workspace
  const workspace = $("workspace");
  let dragDepth = 0;
  workspace.addEventListener("dragenter", (event) => {
    event.preventDefault();
    dragDepth += 1;
    if (state.bucket) $("drop-overlay").hidden = false;
  });
  workspace.addEventListener("dragover", (event) => event.preventDefault());
  workspace.addEventListener("dragleave", () => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (!dragDepth) $("drop-overlay").hidden = true;
  });
  workspace.addEventListener("drop", (event) => {
    event.preventDefault();
    dragDepth = 0;
    $("drop-overlay").hidden = true;
    uploadFiles(event.dataTransfer.files);
  });

  // Endpoint dialog
  const dialog = $("endpoint-dialog");
  $("endpoint-chip").addEventListener("click", () => {
    $("endpoint-input").value = state.endpoint;
    dialog.showModal();
  });
  dialog.addEventListener("close", () => {
    if (dialog.returnValue !== "save") return;
    const value = $("endpoint-input").value.trim().replace(/\/+$/, "");
    if (!value) return;
    state.endpoint = value;
    localStorage.setItem(ENDPOINT_KEY, value);
    setEndpointLabel();
    refreshHealth();
    refreshOverview();
    if (state.bucket) loadObjects({ reset: true });
  });

  refreshHealth();
  refreshOverview();
  setInterval(() => {
    refreshHealth();
    refreshOverview();
  }, 20000);
}

init();
