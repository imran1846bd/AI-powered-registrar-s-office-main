"use strict";

const $ = (selector) => document.querySelector(selector);
const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);

const AGENT_NAMES = {
  coordinator: "Coordinator",
  records: "Student Records Agent",
  scheduling: "Course & Scheduling Agent",
  registration: "Registration Agent",
  planning: "Academic Planning Agent",
  compliance: "Policy & Compliance Agent",
};
const KNOWLEDGE_TOOLS = new Set(["search_policies"]);
const EXTERNAL_TOOLS = new Set(["order_official_transcript", "notify_student", "list_notifications"]);

let me = null;
let busy = false;
let dashboardData = null;
let activeTerm = "current";

/* ---------- helpers ---------- */

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, { credentials: "same-origin", ...options });
  if (response.status === 401) {
    showLogin();
    throw new Error("signed out");
  }
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return response.json();
}

const inline = (text) => esc(text)
  .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
  .replace(/`([^`]+)`/g, "<code>$1</code>");

/** Safe Markdown for model answers: escape first, then paragraphs, lists, headings, tables. */
function md(text) {
  const lines = String(text).split("\n");
  const out = [];
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) continue;
    if (line.startsWith("|") && lines[i + 1]?.trim().match(/^\|?\s*:?-{2,}/)) {
      const cells = (row) => row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(cells(lines[i++]));
      i--;
      out.push(`<div class="table-wrap"><table><thead><tr>${head.map((h) => `<th>${inline(h)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`);
    } else if (/^([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\d+\./.test(line);
      const items = [];
      while (i < lines.length && /^([-*]|\d+\.)\s+/.test(lines[i].trim())) {
        items.push(`<li>${inline(lines[i].trim().replace(/^([-*]|\d+\.)\s+/, ""))}</li>`);
        i++;
      }
      i--;
      out.push(ordered ? `<ol>${items.join("")}</ol>` : `<ul>${items.join("")}</ul>`);
    } else if (/^#{1,6}\s/.test(line)) {
      out.push(`<p><strong>${inline(line.replace(/^#+\s*/, ""))}</strong></p>`);
    } else {
      out.push(`<p>${inline(line)}</p>`);
    }
  }
  return out.join("");
}

/** A button that sends a natural-language request to the coordinator. */
function ask(label, request, extraClass = "") {
  return `<button class="btn btn-sm ${extraClass}" type="button" data-suggest="${esc(request)}">${esc(label)}</button>`;
}

function renderTable(columns, rows, numeric = []) {
  if (!rows.length) return `<p class="empty">Nothing to show.</p>`;
  const head = columns.map((c) => `<th>${esc(c)}</th>`).join("");
  const body = rows.map((row) => `<tr>${row.map((cell, i) =>
    `<td class="${numeric.includes(i) ? "num" : ""}">${cell?.html ?? esc(cell)}</td>`).join("")}</tr>`).join("");
  return `<div class="table-wrap"><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
}

const html = (markup) => ({ html: markup });
const gpa = (value) => (value === null || value === undefined ? "—" : value.toFixed(2));
const when = (iso) => {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "—" : new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/Denver",
  }).format(date);
};
const errorOf = (panel) => (panel && panel.error ? `<p class="empty">${esc(panel.error)}</p>` : null);

function card(title, content, { wide = false, note = "" } = {}) {
  return `<section class="card ${wide ? "wide" : ""}">
    <div class="card-head"><h2>${esc(title)}</h2>${note ? `<span class="card-note">${esc(note)}</span>` : ""}</div>
    ${content}</section>`;
}

/* ---------- sign in ---------- */

async function showLogin() {
  $("#app").hidden = true;
  $("#session").hidden = true;
  $("#login").hidden = false;
  $("#sidebar").hidden = true;
  $("#assistant-launcher").hidden = true;
  document.body.classList.remove("authenticated", "assistant-open");
  $("#assistant-panel").hidden = true;
  $("#login-password").value = "";
  $("#login-password").type = "password";
  $("#toggle-password").textContent = "Show";
  $("#toggle-password").setAttribute("aria-label", "Show password");
  $("#toggle-password").setAttribute("aria-pressed", "false");
  $("#login-error").hidden = true;
}

async function login(username, password) {
  const response = await fetch("/api/login", {
    method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(typeof body.detail === "string" ? body.detail : "Unable to sign in. Please check your details.");
  }
  $("#login-password").value = "";
  await start();
}

/* ---------- app shell ---------- */

async function start() {
  try {
    me = await api("/api/me");
  } catch {
    return;
  }
  $("#login").hidden = true;
  $("#app").hidden = false;
  $("#session").hidden = false;
  document.body.classList.add("authenticated");
  document.body.dataset.role = me.role;
  $("#analytics-nav").hidden = me.role === "student";
  $("#sidebar").hidden = false;
  $("#assistant-launcher").hidden = false;
  $("#session-avatar").textContent = initials(me.name);
  $("#nav-courses").textContent = me.role === "admin" ? "Enrollment" : me.role === "faculty" ? "Teaching schedule" : "My courses";
  $("#nav-progress").textContent = me.role === "admin" ? "Agent workflows" : me.role === "faculty" ? "My advisees" : "Academic progress";
  $("#nav-records").textContent = me.role === "admin" ? "Student records" : me.role === "faculty" ? "Advisee records" : "Student records";
  document.querySelectorAll("[data-nav]").forEach((nav) => {
    const label=nav.querySelectorAll("span")[1]?.textContent.trim();
    if (label) nav.setAttribute("aria-label",label);
  });
  activeTerm = "current";
  document.querySelectorAll("[data-nav]").forEach((nav) => nav.classList.toggle("selected", nav.dataset.nav === "overview"));
  $("#workspace-label").textContent = "Overview";
  $("#session-name").textContent = me.name;
  $("#session-role").textContent = me.role;
  $("#planner-mode").textContent = "Requests use a local or API model, chosen per question.";
  resetChatView();
  $("#suggestions").innerHTML = me.examples.slice(0, 4)
    .map((e) => `<button class="chip" type="button" data-suggest="${esc(e)}"><span>${esc(e)}</span><span aria-hidden="true">↗</span></button>`).join("");
  try {
    const previous = await api("/api/chat/history");
    for (const message of previous.messages) {
      if (message.role === "user") addUser(message.content);
      else if (message.role === "assistant") addBot(message.content);
    }
  } catch (error) {
    $("#messages").classList.add("has-conversation");
    addBot("Your conversation could not be loaded. If a request is still running, refresh after it completes.");
  }
  highlight([]);
  await loadDashboard();
}

/* ---------- dashboard ---------- */

async function loadDashboard() {
  const data = await api("/api/dashboard");
  const render = { student: studentDashboard, faculty: facultyDashboard, admin: adminDashboard }[me.role];
  dashboardData = data;
  $("#dashboard").innerHTML = render(data);
  if (data.analytics) $("#dashboard").insertAdjacentHTML("beforeend", analyticsDashboard(data));
  else if (data.advising_plan && !data.advising_plan.error) {
    $("#dashboard").insertAdjacentHTML("beforeend", card("Your proposed course plan", advisingCard(data.advising_plan), {wide:true, note:"Conflict-checked · not enrolled"}));
  }
  if (me.role !== "student") {
    const cards = $("#dashboard").querySelectorAll(".card");
    const heading = (card) => card.querySelector("h2")?.textContent || "";
    if (cards[0]) cards[0].id = "schedule";
    const progressCard = [...cards].find((card) => me.role === "admin"
      ? heading(card) === "Recent agent workflows" : heading(card) === "Advisees");
    const recordCard = [...cards].find((card) => /^(Students|Advisees)$/.test(heading(card)));
    if (progressCard) progressCard.id = "degree";
    if (recordCard === progressCard && recordCard) recordCard.insertAdjacentHTML("afterbegin", '<span id="profile" class="section-anchor"></span>');
    else if (recordCard) recordCard.id = "profile";
  }
  paintIcons();
  const requested=document.getElementById(location.hash.slice(1));
  if (requested) requested.scrollIntoView({behavior:"instant",block:"start"});
}

function scheduleRows(sections, withDrop) {
  return sections.map((s) => [
    `${s.course_code}-${s.section_no}`, s.title, `${s.days} ${s.start_time}-${s.end_time}`, s.room,
    s.status === "enrolled" ? "Enrolled" : html(`<span class="badge warn">Waitlist #${s.waitlist_position}</span>`),
    ...(withDrop ? [html(ask("Drop", `Drop ${s.course_code}`, "btn-danger"))] : []),
  ]);
}

const ICONS = {
  overview: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18m-13 4h2m4 0h2m-8 3h2"/>',
  records: '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 7h6M9 16h6m-6-4h6"/>',
  degree: '<path d="m2 9 10-5 10 5-10 5L2 9Zm4 3v5c4 3 8 3 12 0v-5m4-3v8"/>',
  network: '<circle cx="12" cy="5" r="3"/><circle cx="5" cy="18" r="3"/><circle cx="19" cy="18" r="3"/><path d="m10.5 7.5-4 8m7-8 4 8M8 18h8"/>',
  shield: '<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6l8-3Z"/><path d="m8 12 3 3 5-6"/>',
  check: '<rect x="4" y="4" width="16" height="17" rx="3"/><path d="M9 4V2h6v2m-7 9 3 3 5-6"/>',
  refresh: '<path d="M20 7v5h-5M4 17v-5h5m-4-4a8 8 0 0 1 13-3l2 3M4 16l2 3a8 8 0 0 0 13-3"/>',
  logout: '<path d="M9 4H5v16h4m5-12 4 4-4 4m-4-4h11"/>',
  arrow: '<path d="M5 12h14m-6-6 6 6-6 6"/>',
  spark: '<path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5L12 3Z"/>',
};
function icon(name) { return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ICONS.spark}</svg>`; }
function paintIcons() { document.querySelectorAll("[data-icon]").forEach((element) => { element.innerHTML = icon(element.dataset.icon); }); }
function initials(name) { return String(name).replace(/^Dr\.\s*/, "").replace(/\([^)]*\)/g, "").split(/\s+/).filter(Boolean).slice(0, 2).map((n) => n[0]).join(""); }
function openAssistant(open) {
  $("#assistant-panel").hidden = !open;
  document.body.classList.toggle("assistant-open", open);
  $("#assistant-launcher").setAttribute("aria-expanded", String(open));
  if (open) {
    resizeComposer();
    $("#chat-input").focus({ preventScroll: true });
  }
  else $("#assistant-launcher").focus({ preventScroll: true });
}
function hero(title, subtitle, term) {
  const date = new Intl.DateTimeFormat("en-US", {weekday:"long", month:"long", day:"numeric", year:"numeric"}).format(new Date());
  return `<section class="welcome" id="overview"><div class="welcome-copy"><div class="welcome-top"><span class="eyebrow">YOUR ${esc(me.role.toUpperCase())} OVERVIEW</span><span class="term-tag">${icon("calendar")}${esc(term)}</span></div><p class="welcome-name">Welcome, ${esc(me.name.replace(/^Dr\.\s*/, "").split(" ")[0])} <span>✦</span></p><h1>${title}</h1><p class="welcome-sub">${subtitle}</p><div class="welcome-bottom"><span>${date}</span><button class="text-action" data-chat-toggle>Academic assistance ${icon("arrow")}</button></div></div><div class="campus-art" aria-hidden="true"><div class="art-orbit orbit-one"></div><div class="art-orbit orbit-two"></div><span class="art-star star-one">✦</span><span class="art-star star-two">✧</span><div class="art-building"><i></i><i></i><i></i><i></i><span></span></div><div class="art-label">A WORLD OF<br>POSSIBILITIES.</div></div></section>`;
}
function metric(label, value, note, symbol, color) {
  return `<section class="metric ${color}"><div class="metric-top"><span>${esc(label)}</span><span class="metric-icon">${icon(symbol)}</span></div><strong>${esc(value)}</strong><div class="metric-bottom"><span>${esc(note)}</span><i></i></div></section>`;
}
function courseWidget(d) {
  const courses = activeTerm === "current" ? d.current_schedule : d.next_schedule;
  if (!Array.isArray(courses)) return errorOf(courses) || "";
  const codeMap = {M:"Mon", T:"Tue", W:"Wed", Th:"Thu", F:"Fri"};
  const week = ["Mon", "Tue", "Wed", "Thu", "Fri"].map((day) => {
    const count = courses.filter((course) => (String(course.days).match(/Th|M|T|W|F/g) || []).some((code) => codeMap[code] === day)).length;
    return `<div class="week-day ${count ? "has-class" : ""}"><span>${day}</span><strong>${count ? String(count).padStart(2,"0") : "—"}</strong><small>${count === 1 ? "class" : count ? "classes" : "Free day"}</small></div>`;
  }).join("");
  return `<div class="course-tabs" role="group" aria-label="Schedule term"><button class="${activeTerm === "current" ? "selected" : ""}" data-term-tab="current">${esc(d.terms.current.name)}</button><button class="${activeTerm === "next" ? "selected" : ""}" data-term-tab="next">${esc(d.terms.next.name)}</button></div><div class="week-strip">${week}</div><div class="course-list">${courses.length ? courses.map((course, i) => `<article class="course-tile tone-${i % 3}"><div class="course-tile-top"><span class="course-code">${esc(course.course_code)}</span><span class="badge ${course.status === "enrolled" ? "ok" : "warn"}">${course.status === "enrolled" ? "Enrolled" : `Waitlist #${course.waitlist_position}`}</span></div><h3>${esc(course.title)}</h3><p>${esc(course.instructor)} <span>·</span> ${course.credits} credits</p><div class="course-meeting">${icon("calendar")}<span>${esc(course.days)} <b>${esc(course.start_time)}–${esc(course.end_time)}</b></span></div><div class="course-tile-footer"><span>${esc(course.room)}</span>${activeTerm === "next" ? ask("Drop course", `Drop ${course.course_code}`, "btn-danger") : ask("Course details ↗", `Tell me about ${course.course_code}`)}</div></article>`).join("") : `<div class="empty-state">${icon("calendar")}<h3>No registered courses.</h3><p>No courses registered for this term.</p>${ask("Explore courses", "Show available courses for next term", "btn-primary")}</div>`}</div>`;
}
function studentDashboard(d) {
  if (d.profile.error || d.audit.error) return legacyStudentDashboard(d);
  const p = d.profile, a = d.audit, t = a.totals;
  const current = Array.isArray(d.current_schedule) ? d.current_schedule : [];
  const recs = Array.isArray(d.recommendations) ? d.recommendations : [];
  return [hero("Your academic overview.", "Review your academic record, enrolled courses, and degree requirements.", d.terms.current.name),
    `<div class="metric-grid">${metric("Cumulative GPA", gpa(p.gpa), "On a 4.00 scale", "degree", "blue")}${metric("Credits earned", p.credits_earned, p.standing + " standing", "check", "peach")}${metric("Current courses", current.length, current.reduce((n,c) => n + c.credits, 0) + " credits this term", "calendar", "mint")}${metric("Degree progress", a.percent_complete + "%", t.completed + " of " + t.required + " required courses", "network", "lilac")}</div>`,
    `<section class="card schedule-card" id="schedule"><div class="card-head"><div><span class="eyebrow">COURSE REGISTRATION</span><h2>Class schedule</h2></div><span class="section-number">01 /</span></div><div id="course-widget">${courseWidget(d)}</div></section>`,
    `<section class="card degree-card" id="degree"><div class="card-head"><div><span class="eyebrow">PROGRAM REQUIREMENTS</span><h2>Degree progress</h2></div><span class="degree-star">✧</span></div><div class="degree-overview"><div class="degree-ring" style="--progress:${a.percent_complete}%" role="img" aria-label="${a.percent_complete} percent of required courses completed"><div><strong>${a.percent_complete}<small>%</small></strong><span>completed</span></div></div><div class="degree-program"><span class="degree-code">${esc(p.program_code)}</span><h3>${esc(a.program)}</h3><p>${t.in_progress} in progress · ${t.planned} registered</p><span class="degree-caption">${t.remaining === 0 ? "All remaining requirements are completed, in progress, or registered." : t.remaining + " required courses still to schedule."}</span></div></div><div class="requirement-bars">${a.groups.map((group) => `<div><span>${esc(group.label)}</span><strong>${group.completed}<small> / ${group.required}</small></strong><div class="requirement-track"><i style="width:${Math.min(100,group.completed/group.required*100)}%"></i></div></div>`).join("")}</div>${ask("View my degree audit ↗", "Run my degree audit and tell me what is still missing", "degree-button")}</section>`,
    `<section class="card profile-card" id="profile"><div class="card-head"><div><span class="eyebrow">STUDENT INFORMATION</span><h2>Student profile</h2></div>${icon("records")}</div><div class="profile-identity"><span class="profile-avatar">${esc(initials(p.name))}</span><div><h3>${esc(p.name)}</h3><span>${esc(p.student_id)} <i>·</i> ${esc(p.standing)}</span></div><span class="badge ${p.academic_status === "Good standing" ? "ok" : "warn"}">${esc(p.academic_status)}</span></div><dl class="profile-grid"><div><dt>Degree program</dt><dd>${esc(p.program)}</dd></div><div><dt>Academic advisor</dt><dd>${esc(p.advisor)}</dd></div><div><dt>Catalog year</dt><dd>${esc(p.catalog_year)}</dd></div><div><dt>Account holds</dt><dd>${p.holds.length ? p.holds.map((hold) => esc(hold.kind)).join(", ") : '<span class="clear-status">✓ All clear</span>'}</dd></div></dl></section>`,
    `<section class="card quick-card"><div class="card-head"><div><span class="eyebrow">QUICK ACCESS</span><h2>Academic services</h2></div></div><div class="quick-grid">${[["records","Request a transcript","Official and unofficial academic records","How can I request an official transcript?"],["calendar","Explore next term","Course offerings and enrollment eligibility","Show available courses for next term"],["degree","Explore a different major","Compare program requirements","What if I switched to physics?"],["shield","Get a policy answer","University policies and procedures","What is the withdrawal policy?"]].map(([symbol,title,subtitle,request]) => `<button class="quick-action" data-suggest="${esc(request)}"><span class="quick-icon">${icon(symbol)}</span><span><strong>${title}</strong><small>${subtitle}</small></span><b>↗</b></button>`).join("")}</div></section>`,
    `<section class="card recommendations-card wide"><div class="card-head"><div><span class="eyebrow">LOOKING AHEAD · ${esc(d.terms.next.name.toUpperCase())}</span><h2>Registration planning</h2></div><span class="open-tag"><i></i> Registration open</span></div>${recs.length ? `<div class="recommendation-grid">${recs.slice(0,6).map((course) => `<article class="recommendation"><span>${esc(course.code)} <b>${course.credits} credits</b></span><h3>${esc(course.title)}</h3><p>Counts toward ${esc(course.requirement)}</p><div>${ask("Check eligibility",`Can I take ${course.code} next term?`)}${ask("Add course +",`Add ${course.code}`,"btn-primary")}</div></article>`).join("")}</div>` : `<div class="on-track"><span>${icon("check")}</span><div><h3>Registration requirements reviewed.</h3><p>No additional eligible requirement courses were found for next term. Explore the catalog or ask your advisor about your next step.</p></div>${ask("Explore the catalog ↗", "Show available courses for next term")}</div>`}</section>`
  ].join("");
}

function legacyStudentDashboard(d) {
  const p = d.profile;
  const profile = errorOf(p) ?? `
    <div class="stat-row">
      <div><div class="stat-value">${gpa(p.gpa)}</div><div class="stat-label">Cumulative GPA</div></div>
      <div><div class="stat-value">${p.credits_earned}</div><div class="stat-label">Credits earned</div></div>
      <div><div class="stat-value">${esc(p.standing)}</div><div class="stat-label">Class standing</div></div>
    </div>
    <dl class="kv">
      <dt>Program</dt><dd>${esc(p.program)} (catalog ${esc(p.catalog_year)})</dd>
      <dt>Advisor</dt><dd>${esc(p.advisor)}</dd>
      <dt>Status</dt><dd><span class="badge ${p.academic_status === "Good standing" ? "ok" : "warn"}">${esc(p.academic_status)}</span></dd>
      <dt>Holds</dt><dd>${p.holds.map((h) => `<span class="badge bad">${esc(h.kind)} hold</span>`).join(" ") || "None"}</dd>
    </dl>`;

  const a = d.audit;
  let audit = errorOf(a);
  if (!audit) {
    const t = a.totals;
    const pct = (n) => `${(100 * n) / t.required}%`;
    audit = `
      <div class="stat-row"><div><div class="stat-value">${a.percent_complete}%</div>
        <div class="stat-label">${esc(a.program)} requirements complete</div></div></div>
      <div class="progress" role="img" aria-label="${t.completed} completed, ${t.in_progress} in progress, ${t.planned} registered of ${t.required}">
        <span class="p-done" style="width:${pct(t.completed)}"></span>
        <span class="p-now" style="width:${pct(t.in_progress)}"></span>
        <span class="p-plan" style="width:${pct(t.planned)}"></span>
      </div>
      <div class="legend">
        <span><i style="background:var(--ok)"></i>Completed ${t.completed}</span>
        <span><i style="background:var(--planning);opacity:.75"></i>In progress ${t.in_progress}</span>
        <span><i style="background:var(--planning);opacity:.35"></i>Registered ${t.planned}</span>
        <span>Remaining ${t.remaining}</span>
      </div>
      <ul class="groups">${a.groups.map((g) =>
        `<li><span>${esc(g.label)}</span><strong>${g.completed}/${g.required}</strong></li>`).join("")}</ul>
      <p style="margin-top:10px">${ask("Explain my audit", "Run my degree audit and tell me what is still missing")}</p>`;
  }

  const recs = d.recommendations;
  return [
    card("Profile", profile),
    card("Degree progress", audit),
    card(`This term · ${d.terms.current.name}`, errorOf(d.current_schedule) ?? renderTable(
      ["Section", "Title", "Meets", "Room", "Status"], scheduleRows(d.current_schedule, false)), { wide: true }),
    card(`Next term · ${d.terms.next.name}`, errorOf(d.next_schedule) ?? renderTable(
      ["Section", "Title", "Meets", "Room", "Status", ""], scheduleRows(d.next_schedule, true)),
      { wide: true, note: "Registration is open" }),
    card("Recommended for next term", errorOf(recs) ?? (recs.length ? renderTable(
      ["Course", "Title", "Credits", "Counts toward", ""],
      recs.map((r) => [r.code, r.title, r.credits, r.requirement, html(
        ask("Check", `Can I take ${r.code} next term?`) + " " +
        ask("Add", `Add ${r.code}`, "btn-primary"))]), [2])
      : `<p class="empty">No unmet requirement courses are open to you next term.</p>`), { wide: true }),
  ].join("");
}

function teachingCard(title, sections, termWord) {
  return card(title, errorOf(sections) ?? renderTable(
    ["Section", "Title", "Meets", "Room", "Enrolled", ""],
    sections.map((s) => [`${s.course_code}-${s.section_no}`, s.title, `${s.days} ${s.start_time}-${s.end_time}`,
      s.room, `${s.enrolled}/${s.capacity}${s.waitlisted ? ` +${s.waitlisted} wl` : ""}`,
      html(ask("Roster", `Show the roster for ${s.course_code} section ${s.section_no} ${termWord}`))]), [4]),
    { wide: true });
}

function studentActions(id) {
  return html(ask("Profile", `Show the profile for ${id}`) + " " + ask("Audit", `Run a degree audit for ${id}`));
}

function facultyDashboard(d) {
  const advisees = d.advisees;
  const current = Array.isArray(d.teaching_current) ? d.teaching_current : [];
  const next = Array.isArray(d.teaching_next) ? d.teaching_next : [];
  return [hero("Faculty academic services.", "Teaching assignments, class rosters, and academic advising.", d.terms.current.name),
    `<div class="metric-grid">${metric("Teaching this term", current.length, "Scheduled sections", "calendar", "blue")}${metric("Your advisees", Array.isArray(advisees) ? advisees.length : "—", "Students you support", "records", "peach")}${metric("Next term", next.length, "Upcoming sections", "degree", "mint")}${metric("Current enrollment", current.reduce((n, c) => n + c.enrolled, 0), "Across your sections", "check", "lilac")}</div>`,
    teachingCard(`Teaching this term · ${d.terms.current.name}`, d.teaching_current, "this term"),
    teachingCard(`Teaching next term · ${d.terms.next.name}`, d.teaching_next, "next term"),
    card("Advisees", errorOf(advisees) ?? renderTable(
      ["ID", "Name", "Standing", "GPA", "Holds", ""],
      advisees.map((s) => [s.student_id, s.name, s.standing, gpa(s.gpa),
        s.holds === "None" ? "None" : html(`<span class="badge bad">${esc(s.holds)}</span>`),
        studentActions(s.student_id)]), [3]), { wide: true, note: "Advisor access (FERPA legitimate interest)" }),
  ].join("");
}

function workflowBadge(w) {
  if (w.state !== "completed") return `<span class="badge bad">${esc(w.state)}</span>`;
  if (w.outcomes.every(Boolean)) return `<span class="badge ok">completed</span>`;
  if (!w.outcomes.some(Boolean)) return `<span class="badge warn">declined</span>`;
  return `<span class="badge warn">partial</span>`;
}

function adminDashboard(d) {
  const summary = d.enrollment.error ? [] : d.enrollment;
  const tiles = summary.map((r) => `<div><div class="stat-value">${r.enrolled}<span class="muted small">/${r.seats}</span></div>
    <div class="stat-label">${esc(r.dept)} seats filled · ${r.waitlisted} waitlisted · ${r.full_sections} full</div></div>`).join("");
  const enrolled = summary.reduce((n, r) => n + r.enrolled, 0);
  const seats = summary.reduce((n, r) => n + r.seats, 0);
  return [hero("Registrar administration.", "Enrollment, student records, and academic service requests.", d.terms.next.name),
    `<div class="metric-grid">${metric("Students", Array.isArray(d.students) ? d.students.length : "—", "Across all programs", "records", "blue")}${metric("Enrolled seats", enrolled, `${seats} seats available in total`, "calendar", "peach")}${metric("Open staff tickets", d.handoffs.filter((t) => t.state === "open").length, "Ready for your attention", "shield", "mint")}${metric("Recent workflows", d.workflows.length, "Tracked agent requests", "network", "lilac")}</div>`,
    card("Enrollment by department", `<div class="department-chart">${summary.map((row) => `<div class="department-row"><div><strong>${esc(row.dept)}</strong><span>${row.enrolled} / ${row.seats} seats</span></div><div class="department-track"><i style="width:${row.seats ? Math.min(100, row.enrolled / row.seats * 100) : 0}%"></i></div><small>${row.waitlisted} waitlisted · ${row.sections} sections</small></div>`).join("")}</div>`, {wide:true}),
    card(`Enrollment · ${d.terms.next.name}`, errorOf(d.enrollment) ?? `<div class="stat-row">${tiles}</div>`, { wide: true }),
    card("Recent agent workflows", d.workflows.length ? renderTable(
      ["When", "User", "Request", "Agents", "Result"],
      d.workflows.map((w) => [when(w.updated_at), w.user_id, (w.message || "").slice(0, 60),
        w.agents.map((a) => AGENT_NAMES[a] || a).join(", ") || "Coordinator only", html(workflowBadge(w))])
    ) : `<p class="empty">No chat requests yet.</p>`, { wide: true, note: "Coordinator → agent handoffs" }),
    card("Staff handoff queue", d.handoffs.length ? renderTable(
      ["Ticket", "User", "Reason", "Request", "Status", ""],
      d.handoffs.map((t) => [t.id, t.user_id, t.reason, t.request, t.state,
        t.state === "open" ? html(`<button class="btn btn-sm" data-resolve="${esc(t.id)}">Resolve</button>`) : "Resolved"])
    ) : `<p class="empty">No staff tickets.</p>`, { wide: true }),
    card("Students", errorOf(d.students) ?? renderTable(
      ["ID", "Name", "Program", "Standing", "GPA", "Holds", ""],
      d.students.map((s) => [s.student_id, s.name, s.program, s.standing, gpa(s.gpa),
        s.holds === "None" ? "None" : html(`<span class="badge bad">${esc(s.holds)}</span>`),
        studentActions(s.student_id)]), [4]), { wide: true }),
    card("Audit log", errorOf(d.audit_log) ?? renderTable(
      ["When", "Actor", "Agent", "Tool", "Student", "Outcome", "Basis"],
      d.audit_log.map((e) => [when(e.ts), e.actor_id, e.agent, e.tool, e.student_id || "",
        html(`<span class="badge ${e.outcome === "success" ? "ok" : "bad"}">${esc(e.outcome)}</span>`), e.basis])),
      { wide: true, note: "Append-only (data/audit.jsonl)" }),
    card("Notification service outbox", errorOf(d.notifications) ?? renderTable(
      ["When", "To", "Subject"], d.notifications.map((n) => [when(n.created_at), n.to_address, n.subject])),
      { wide: true, note: "External system (simulated)" }),
  ].join("");
}

function reportMetric(label, value, note = "") {
  return `<div class="report-metric"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`;
}
function reportOptions(items, placeholder, selected = "") {
  return `<option value="">${esc(placeholder)}</option>` + items.map(([value, label]) => `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(label)}</option>`).join("");
}
function analyticsDashboard(d) {
  const filters = d.report_filters;
  const terms = filters.terms.map((term) => [term.code, term.name]);
  const programs = filters.programs.map((program) => [program.code, program.name]);
  const courses = d.analytics.grades.courses?.map((course) => [course.course_code, course.course_code + " · " + course.title]) || [];
  const upcoming = [[d.terms.current.code, d.terms.current.name], [d.terms.next.code, d.terms.next.name]];
  return `<section class="academic-analytics wide" id="academic-analytics"><div class="section-heading"><div><span class="eyebrow">ACADEMIC INTELLIGENCE</span><h2>${me.role === "faculty" ? "Teaching & advising reports" : "Registrar academic reports"}</h2></div><span class="analytics-scope">${me.role === "faculty" ? "Your teaching & your advisees only" : "Institution-wide · authorized staff"}</span></div><div class="analytics-tabs" role="group" aria-label="Academic report"><button class="selected" data-report-tab="grades">Grade distribution</button><button data-report-tab="graduation">Graduation readiness</button><button data-report-tab="risk">Academic risk</button>${d.analytics.advising ? '<button data-report-tab="advising">Advisor plans</button>' : ""}</div>
    ${["grades", "graduation", "risk", ...(d.analytics.advising ? ["advising"] : [])].map((kind) => `<section class="analytics-panel" id="report-${kind}" ${kind === "grades" ? "" : "hidden"}><form class="report-filters" data-report-form="${kind}">${kind === "grades" ? `<label>Term<select name="term">${reportOptions(terms,"All posted terms")}</select></label><label>Department<select name="dept">${reportOptions([["CS","Computer Science"],["MATH","Mathematics"],["PHYS","Physics"]],"All departments")}</select></label><label>Course<select name="course_code">${reportOptions(courses,"All courses")}</select></label>` : `<label>Term<select name="term">${(kind === "graduation" ? upcoming : kind === "advising" ? [upcoming[1]] : terms).map(([code,name]) => `<option value="${esc(code)}" ${code === (kind === "advising" ? d.terms.next.code : d.terms.current.code) ? "selected" : ""}>${esc(name)}</option>`).join("")}</select></label><label>Program<select name="program_code">${reportOptions(programs,"All programs")}</select></label>`}<button class="btn btn-primary" type="submit">Update report</button><span class="report-loading" role="status"></span></form><div data-report-content="${kind}">${renderAcademicReport(kind,d.analytics[kind])}</div></section>`).join("")}</section>`;
}
function renderAcademicReport(kind, report) {
  if (report?.error) return `<p class="report-note report-error">${esc(report.error)}</p>`;
  if (kind === "grades") {
    const families = ["A", "B", "C", "D", "F"];
    const count = (distribution, family) => Object.entries(distribution).filter(([grade]) => grade.startsWith(family)).reduce((sum,[,n]) => sum+n,0);
    const values = families.map((family) => count(report.distribution,family));
    const largest = Math.max(...values,1);
    const breakdown = Object.entries(report.distribution).map(([grade,n]) => `<span>${esc(grade)} <b>${n}</b></span>`).join("");
    return `<div class="report-metrics">${reportMetric("Graded attempts",report.graded_attempts,"Completed A–F results")}${reportMetric("Weighted GPA",gpa(report.average_gpa),"Weighted by course credits")}${reportMetric("F rate",report.failure_rate === null ? "N/A" : report.failure_rate + "%","F grades / graded attempts")}${reportMetric("Pending results",report.pending,report.non_gpa_results + " non-GPA results excluded")}</div><div class="grade-chart" role="img" aria-label="Grade distribution ${families.map((family,i) => family+': '+values[i]).join(', ')}">${families.map((family,i) => `<div class="grade-column"><strong>${values[i]}</strong><div class="grade-track"><i style="height:${values[i]/largest*100}%" class="grade-${family.toLowerCase()}"></i></div><span>${family}${family === "F" ? "" : " family"}</span></div>`).join("")}</div><div class="grade-breakdown">${breakdown}</div><p class="report-note">Counts include each completed attempt, including repeats. A/B/C/D families include +/− grades. Withdrawals, pass/fail codes and missing grades are excluded from A–F calculations.${report.graded_attempts ? "" : " No GPA-bearing grades have been posted for this selection."}</p>${renderTable(["Course","Graded","A family","B family","C family","D family","F","GPA","F rate"],report.courses.map((course) => [course.course_code,course.graded_attempts,...families.map((family) => count(course.distribution,family)),gpa(course.average_gpa),course.failure_rate === null ? "N/A" : course.failure_rate+"%"]))}`;
  }
  if (kind === "graduation") {
    const counts=report.counts;
    return `<div class="report-metrics">${reportMetric("Ready for staff review",counts.ready_for_review || 0,"Recorded academic checks met")}${reportMetric("Verification required",counts.verification_required || 0,"General education not verified")}${reportMetric("On track, pending grades",counts.on_track_pending_grades || 0,"Assumes passing enrolled courses")}${reportMetric("Requirements outstanding",counts.requirements_outstanding || 0,report.total_students+" students reviewed")}</div><p class="report-note">Minimums: 120 earned credits, GPA ≥ 2.0, all major requirements and verified general education. Projections exclude waitlists. Staff must verify applications and final approval; this report does not confer degrees.</p>${renderTable(["Student","Program","GPA","Earned / projected credits","Readiness","Review notes"],report.students.map((student) => [html(`<strong>${esc(student.name)}</strong><small class="student-id">${esc(student.student_id)}</small>`),student.program_code,gpa(student.gpa),`${student.credits_earned} / ${student.projected_credits}`,html(reportStatus(student.status)),html(`<details class="review-notes"><summary>View checks</summary><ul>${student.reasons.map((reason) => `<li>${esc(reason)}</li>`).join("")}</ul>${ask("Individual audit",`Run a degree audit for ${student.student_id}`)}</details>`)]))}`;
  }
  if (kind === "risk") {
    const counts=report.counts;
    return `<div class="report-metrics">${reportMetric("Need advisor review",report.review_count,"All review indicators")}${reportMetric("Cumulative GPA < 2.0",(counts.probation||0)+(counts.priority_review||0),"Published probation threshold")}${reportMetric("Recent-term watch",counts.advising_watch||0,"Recent term below 2.0")}${reportMetric("No graded history",counts.no_graded_history||0,"Not classified as at risk")}</div><p class="report-note">${esc(report.note)}</p>${renderTable(["Student","Program","Cumulative GPA","Recent graded terms","Review flag","Reason"],report.students.map((student) => [html(`<strong>${esc(student.name)}</strong><small class="student-id">${esc(student.student_id)}</small>`),student.program_code,gpa(student.gpa),student.recent_terms.map((term) => `${term.term}: ${gpa(term.gpa)}`).join(" · ")||"No grades",html(reportStatus(student.status)),html(`<span class="risk-reason">${esc(student.reason)}</span>`)]))}`;
  }
  if (kind === "advising") {
    return `<p class="report-note">Suggestions are checked against prerequisites, holds, available seats, existing registration, the credit limit, and other courses in each proposed plan. No student is enrolled automatically.</p><div class="advising-grid">${report.students.length ? report.students.map(advisingCard).join("") : '<p class="empty">No advisees match this program.</p>'}</div>`;
  }
  return "";
}
function reportStatus(status) {
  const good=["ready_for_review","good_standing"];
  const neutral=["no_graded_history"];
  const labels={ready_for_review:"Ready for review",verification_required:"Verification required",on_track_pending_grades:"On track · pending grades",requirements_outstanding:"Requirements outstanding",good_standing:"Good standing",no_graded_history:"No graded history",priority_review:"Priority staff review",probation:"Academic probation",advising_watch:"Advisor watch"};
  return `<span class="badge ${good.includes(status) ? "ok" : neutral.includes(status) ? "" : "warn"}">${esc(labels[status] || status)}</span>`;
}
function advisingCard(plan) {
  return `<article class="advising-card"><div class="advising-card-head"><div><h3>${esc(plan.name)}</h3><span>${esc(plan.student_id)} · ${esc(plan.program_code)}</span></div><span class="degree-code">${plan.degree_percent_complete}% complete</span></div><div class="advising-stats"><span>GPA <b>${gpa(plan.gpa)}</b></span><span>Current enrollment <b>${plan.existing_credits} cr.</b></span><span>With proposal <b>${plan.proposed_total_credits} cr.</b></span></div>${plan.holds.length ? `<p class="report-note">Holds: ${plan.holds.map((hold) => esc(hold.kind)).join(", ")}</p>` : ""}${plan.selected_courses.length ? `<ul class="plan-course-list">${plan.selected_courses.map((course) => `<li><strong>${esc(course.course_code)} · ${esc(course.title)}</strong><span>${esc(course.section_id)} · ${course.credits} credits</span><small>${esc(course.days)} ${esc(course.start_time)}–${esc(course.end_time)} · ${esc(course.requirement)}</small></li>`).join("")}</ul>` : '<p class="empty">No additional conflict-free requirement courses can currently be proposed.</p>'}${plan.blocked_courses.length ? `<details class="review-notes"><summary>${plan.blocked_courses.length} courses require attention</summary><ul>${plan.blocked_courses.map((course) => `<li><strong>${esc(course.course_code)}</strong>: ${esc(course.reason)}</li>`).join("")}</ul></details>` : ""}<div class="advising-actions">${ask("Discuss course plan ↗",`Create an advising course plan for ${plan.student_id} for ${plan.term}`)}<small>Proposal only · enrollment unchanged</small></div></article>`;
}
async function updateAcademicReport(form) {
  const kind=form.dataset.reportForm;
  const button=form.querySelector("button[type=submit]");
  const status=form.querySelector(".report-loading");
  const content=document.querySelector(`[data-report-content="${kind}"]`);
  const params=new URLSearchParams();
  for (const [key,value] of new FormData(form)) if (value) params.set(key,value);
  button.disabled=true; status.textContent="Updating…";
  try {
    const response=await fetch(`/api/analytics/${kind}?${params}`,{credentials:"same-origin"});
    const body=await response.json();
    if (!response.ok) throw new Error(body.detail || "Unable to load report");
    content.innerHTML=renderAcademicReport(kind,body);
    status.textContent="Report updated";
  } catch(error) { status.textContent=error.message; }
  finally { button.disabled=false; }
}

/* ---------- chat ---------- */

function scrollChat() {
  const box = $("#messages");
  box.scrollTop = box.scrollHeight;
}

function resetChatView() {
  $("#messages").querySelectorAll(".msg-user, .msg-bot, .typing").forEach((element) => element.remove());
  $("#messages").classList.remove("has-conversation");
  $("#chat-input").value = "";
  resizeComposer();
}

function resizeComposer() {
  const input = $("#chat-input");
  input.style.height = "auto";
  input.style.height = `${Math.max(26, Math.min(input.scrollHeight, 160))}px`;
}

function addUser(text) {
  $("#messages").classList.add("has-conversation");
  $("#messages").insertAdjacentHTML("beforeend", `<div class="msg-user">${esc(text)}</div>`);
  scrollChat();
}

function renderDetails(response) {
  const agents = response.agent_results || [];
  const trace = response.trace || [];
  if (!agents.length && !trace.length) return "";
  return `<details class="trace"><summary>How this was handled (${agents.length} specialist answer${agents.length === 1 ? "" : "s"}, ${trace.length} steps)</summary>
    ${agents.map((a) => `<div class="result c-${esc(a.agent)}">
      <div class="agent-tag">${esc(AGENT_NAMES[a.agent] || a.agent)}${a.ok ? "" : " · not completed"}</div>
      <div class="small muted">Asked: ${esc(a.request)}</div>
      <div class="result-text small">${md(a.message)}</div></div>`).join("")}
    <ol>${trace.map((e) => `<li class="${e.ok ? "" : "fail"}"><span class="layer">${esc(e.layer)}</span> · ${esc(e.name)} — ${esc(e.detail)}</li>`).join("")}</ol>
  </details>`;
}

function addBot(reply, response = {}) {
  $("#messages").insertAdjacentHTML("beforeend", `<div class="msg-bot">
    <div class="chat-avatar" aria-hidden="true">✦</div><div class="message-content">
      <div class="agent-tag">UniRegAI</div><div class="result-text">${md(reply)}</div>
      ${renderDetails(response)}</div></div>`);
  scrollChat();
}

function highlight(trace) {
  const active = new Set();
  for (const e of trace) {
    if (e.layer === "coordinator") active.add("coordinator");
    if (e.layer === "agent") active.add(e.name);
    if (e.layer === "tool") {
      active.add("tools");
      active.add(KNOWLEDGE_TOOLS.has(e.name) ? "knowledge" : EXTERNAL_TOOLS.has(e.name) ? "external" : "data");
      if (e.detail.startsWith("access denied")) active.add("compliance");
    }
  }
  document.querySelectorAll(".arch-node").forEach((node) =>
    node.classList.toggle("active", active.has(node.dataset.node)));
}

async function streamChat(message, onTrace) {
  const response = await fetch("/api/chat/stream", {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message }),
  });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const trace = [];
  let buffer = "", result = null;
  while (true) {
    const { value, done } = await reader.read();
    buffer += decoder.decode(value || new Uint8Array(), { stream: !done });
    let end;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const kind = block.split("\n").find((l) => l.startsWith("event: "))?.slice(7);
      const payload = block.split("\n").find((l) => l.startsWith("data: "))?.slice(6);
      if (!payload) continue;
      const data = JSON.parse(payload);
      if (kind === "trace") { trace.push(data); onTrace(trace); }
      if (kind === "result") result = data;
      if (kind === "error") throw new Error(data.message);
    }
    if (done) break;
  }
  if (!result) throw new Error("Connection ended before the request completed. Check the workflow before retrying a change.");
  return result;
}

async function send(text) {
  if (busy) return;
  busy = true;
  openAssistant(true);
  $("#chat-form button").disabled = true;
  $("#new-chat").disabled = true;
  addUser(text);
  const typing = document.createElement("div");
  typing.className = "typing";
  typing.textContent = "The coordinator is working with the specialist agents…";
  $("#messages").appendChild(typing);
  scrollChat();
  try {
    const response = await streamChat(text, (trace) => {
      highlight(trace);
      const latest = trace[trace.length - 1];
      typing.textContent = latest.layer === "agent"
        ? `${AGENT_NAMES[latest.name] || latest.name}: ${latest.detail}`
        : `${AGENT_NAMES[latest.layer] || latest.layer}: ${latest.detail}`;
    });
    typing.remove();
    addBot(response.reply, response);
    highlight(response.trace);
    await loadDashboard();
  } catch (error) {
    typing.textContent = error.message;
  } finally {
    busy = false;
    $("#chat-form button").disabled = false;
    $("#new-chat").disabled = false;
    $("#chat-input").focus({ preventScroll: true });
  }
}

/* ---------- events ---------- */

document.addEventListener("submit", (event) => {
  if (event.target.matches("[data-report-form]")) { event.preventDefault(); updateAcademicReport(event.target); }
});
document.addEventListener("click", (event) => {
  const reportTab=event.target.closest("[data-report-tab]");
  if (reportTab) {
    document.querySelectorAll("[data-report-tab]").forEach((button) => button.classList.toggle("selected",button===reportTab));
    document.querySelectorAll(".analytics-panel").forEach((panel) => panel.hidden=panel.id!==`report-${reportTab.dataset.reportTab}`);
    return;
  }
  if (event.target.closest("[data-chat-toggle]")) {
    openAssistant($("#assistant-panel").hidden);
    return;
  }
  const tab = event.target.closest("[data-term-tab]");
  if (tab && dashboardData) {
    activeTerm = tab.dataset.termTab;
    $("#course-widget").innerHTML = courseWidget(dashboardData);
    paintIcons();
    return;
  }
  const nav = event.target.closest("[data-nav]");
  if (nav) {
    event.preventDefault();
    history.replaceState(null,"",`#${nav.dataset.nav}`);
    document.getElementById(nav.dataset.nav)?.scrollIntoView({behavior:"smooth",block:"start"});
    document.querySelectorAll("[data-nav]").forEach((item) => item.classList.toggle("selected", item === nav));
    $("#workspace-label").textContent = nav.querySelectorAll("span")[1].textContent;
  }
  const resolve = event.target.closest("[data-resolve]");
  if (resolve) {
    const note = prompt("Record how this request was resolved:");
    if (note?.trim()) api(`/api/handoffs/${resolve.dataset.resolve}/resolve`, { note })
      .then(loadDashboard).catch((error) => alert(error.message));
    return;
  }
  const target = event.target.closest("[data-suggest]");
  if (target) send(target.dataset.suggest);
});

$("#login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#login-submit");
  const error = $("#login-error");
  button.disabled = true;
  button.querySelector("span").textContent = "Signing in…";
  error.hidden = true;
  try {
    await login($("#login-username").value.trim(), $("#login-password").value);
  } catch (failure) {
    error.textContent = failure.message;
    error.hidden = false;
  } finally {
    button.disabled = false;
    button.querySelector("span").textContent = "Sign in";
  }
});
$("#toggle-password").addEventListener("click", () => {
  const input = $("#login-password");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  $("#toggle-password").textContent = show ? "Hide" : "Show";
  $("#toggle-password").setAttribute("aria-label", show ? "Hide password" : "Show password");
  $("#toggle-password").setAttribute("aria-pressed", String(show));
});

$("#chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = $("#chat-input");
  const text = input.value.trim();
  if (!text || busy) return;
  input.value = "";
  resizeComposer();
  send(text);
});
$("#chat-input").addEventListener("input", resizeComposer);
$("#chat-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("#chat-form").requestSubmit();
  }
});
$("#new-chat").addEventListener("click", async () => {
  if (busy) return;
  const button = $("#new-chat");
  button.disabled = true;
  try {
    await api("/api/chat/reset", {});
    resetChatView();
    highlight([]);
    $("#chat-input").focus({ preventScroll: true });
  } catch (error) {
    $("#messages").classList.add("has-conversation");
    addBot(`Could not start a new conversation: ${error.message}`);
  } finally { button.disabled = false; }
});

$("#logout").addEventListener("click", async () => {
  await fetch("/api/logout", { method: "POST", credentials: "same-origin" });
  me = null;
  showLogin();
});

$("#refresh").addEventListener("click", async () => {
  const button = $("#refresh");
  button.classList.add("refreshing");
  try { await loadDashboard(); } finally { button.classList.remove("refreshing"); }
});
document.addEventListener("keydown", (event) => { if (event.key === "Escape") openAssistant(false); });
paintIcons();
start().catch(() => {});
