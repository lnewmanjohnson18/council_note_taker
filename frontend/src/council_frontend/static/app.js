"use strict";

const stateSelect = document.getElementById("state");
const councilQ = document.getElementById("council-q");
const tagQ = document.getElementById("tag-q");
const statsLine = document.getElementById("stats");
const results = document.getElementById("results");
const meetingsPanel = document.getElementById("meetings");
const meetingsTitle = document.getElementById("meetings-title");
const meetingsList = document.getElementById("meetings-list");
const overlay = document.getElementById("transcript-overlay");
const transcriptTitle = document.getElementById("transcript-title");
const transcriptBody = document.getElementById("transcript-body");

async function getJSON(url) {
  const resp = await fetch(url);
  if (!resp.ok) {
    const body = await resp.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${resp.status})`);
  }
  return resp.json();
}

function showError(container, err) {
  container.innerHTML = "";
  const p = document.createElement("p");
  p.className = "hint";
  p.textContent = `Something went wrong: ${err.message}`;
  container.appendChild(p);
}

function fmtDate(iso) {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, {
    year: "numeric", month: "long", day: "numeric",
  });
}

async function loadInitial() {
  try {
    const [stats, states, tags] = await Promise.all([
      getJSON("/api/stats"), getJSON("/api/states"), getJSON("/api/tags"),
    ]);
    statsLine.textContent =
      stats.total_meetings === 0
        ? "The database is empty — run the ETL to add meetings."
        : `${stats.total_meetings} meetings from ${stats.total_councils} ` +
          `council${stats.total_councils === 1 ? "" : "s"}, ` +
          `${stats.earliest_meeting} to ${stats.latest_meeting}.`;
    for (const s of states) {
      const opt = document.createElement("option");
      opt.value = s.state;
      opt.textContent = `${s.state} — ${s.councils} council${s.councils === 1 ? "" : "s"}, ${s.meetings} meeting${s.meetings === 1 ? "" : "s"}`;
      stateSelect.appendChild(opt);
    }
    if (tags.available) tagQ.disabled = false; // lights up once analysis lands
  } catch (err) {
    statsLine.textContent = `Something went wrong: ${err.message}`;
  }
}

async function loadCouncils() {
  const state = stateSelect.value;
  closeMeetings();
  if (!state) {
    councilQ.disabled = true;
    results.innerHTML = '<p class="hint">Pick a state to see the municipalities we have meetings for.</p>';
    return;
  }
  councilQ.disabled = false;
  try {
    const q = encodeURIComponent(councilQ.value);
    const councils = await getJSON(`/api/councils?state=${state}&q=${q}`);
    results.innerHTML = "";
    if (councils.length === 0) {
      results.innerHTML = '<p class="hint">No municipalities match.</p>';
      return;
    }
    for (const c of councils) {
      const btn = document.createElement("button");
      btn.className = "council";
      btn.innerHTML =
        `<span class="name"></span>` +
        `<span class="meta">${c.meeting_count} meeting${c.meeting_count === 1 ? "" : "s"} · ${fmtDate(c.first_meeting)} – ${fmtDate(c.last_meeting)}</span>`;
      btn.querySelector(".name").textContent = `${c.name}, ${c.state}`;
      btn.addEventListener("click", () => loadMeetings(c));
      results.appendChild(btn);
    }
  } catch (err) {
    showError(results, err);
  }
}

async function loadMeetings(council) {
  try {
    const meetings = await getJSON(
      `/api/meetings?state=${council.state}&name=${encodeURIComponent(council.name)}`
    );
    meetingsTitle.textContent = `${council.name}, ${council.state} — ${meetings.length} meeting${meetings.length === 1 ? "" : "s"}`;
    meetingsList.innerHTML = "";
    for (const m of meetings.slice().reverse()) { // newest first for reading
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.innerHTML =
        `<span class="date">${fmtDate(m.meeting_date)}</span>` +
        `<span class="meta">view transcript</span>`;
      btn.addEventListener("click", () => loadTranscript(m));
      li.appendChild(btn);
      meetingsList.appendChild(li);
    }
    results.classList.add("hidden");
    meetingsPanel.classList.remove("hidden");
  } catch (err) {
    showError(results, err);
  }
}

function closeMeetings() {
  meetingsPanel.classList.add("hidden");
  results.classList.remove("hidden");
}

async function loadTranscript(meeting) {
  try {
    const full = await getJSON(`/api/meetings/${meeting.id}`);
    transcriptTitle.textContent =
      `${full.council_name}, ${full.council_state} — ${fmtDate(full.meeting_date)}`;
    transcriptBody.textContent = full.transcript;
    overlay.classList.remove("hidden");
  } catch (err) {
    alert(err.message);
  }
}

// --- "Don't see yours?" request form -----------------------------------

const USPS_STATES = [
  "AL","AK","AS","AZ","AR","CA","CO","CT","DE","DC","FL","GA","GU","HI","ID",
  "IL","IN","IA","KS","KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE",
  "NV","NH","NJ","NM","NY","NC","ND","MP","OH","OK","OR","PA","PR","RI","SC",
  "SD","TN","TX","UT","VT","VA","VI","WA","WV","WI","WY",
];

const requestForm = document.getElementById("request-form");
const requestName = document.getElementById("request-name");
const requestState = document.getElementById("request-state");
const requestMsg = document.getElementById("request-msg");

for (const st of USPS_STATES) {
  const opt = document.createElement("option");
  opt.value = st;
  opt.textContent = st;
  requestState.appendChild(opt);
}

requestForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const name = requestName.value.trim();
  const state = requestState.value;
  requestMsg.classList.remove("hidden", "ok");
  try {
    const resp = await fetch("/api/council-requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, state }),
    });
    const body = await resp.json();
    if (!resp.ok) throw new Error(body.detail || `Request failed (${resp.status})`);
    if (body.status === "queued") {
      requestMsg.classList.add("ok");
      requestMsg.textContent =
        `Got it — ${body.name}, ${body.state} is queued for collection.`;
      requestForm.reset();
    } else if (body.status === "already_requested") {
      requestMsg.textContent =
        `${body.name}, ${body.state} is already on the request list.`;
    } else {
      requestMsg.textContent =
        `Good news — we already have ${body.meeting_count} meeting${body.meeting_count === 1 ? "" : "s"} ` +
        `for ${body.name}, ${body.state}. Pick ${body.state} above to browse them.`;
    }
  } catch (err) {
    requestMsg.textContent = `Something went wrong: ${err.message}`;
  }
});

// ------------------------------------------------------------------------

stateSelect.addEventListener("change", loadCouncils);

let debounce;
councilQ.addEventListener("input", () => {
  clearTimeout(debounce);
  debounce = setTimeout(loadCouncils, 200);
});

document.getElementById("meetings-close").addEventListener("click", closeMeetings);
document.getElementById("transcript-close").addEventListener("click", () => {
  overlay.classList.add("hidden");
});
overlay.addEventListener("click", (e) => {
  if (e.target === overlay) overlay.classList.add("hidden");
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") overlay.classList.add("hidden");
});

loadInitial();
