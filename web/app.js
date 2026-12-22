const PAGE_SIZE = 24;
const VOTES_STORAGE_KEY = "montevideo_rentals_votes_v2";

const state = {
  tier: "",
  source: "",
  neighborhood: "",
  propertyType: "",
  bedrooms: "",
  currency: "",
  maxPrice: "",
  q: "",
  sort: "match",
  dedupe: true,
  dedupStats: null,
  page: 1,
  allItems: [],
  searches: [],
  sources: [],
  activePrefs: new Set(["good_condition", "bright", "best_price", "low_expenses"]),
  votes: loadVotes(), // { "source:external_id": "fav" | "disc" }
};

let lbPhotos = [];
let lbTitle = "";
let lbIndex = 0;

let triageQueue = [];
let triagePos = 0;
let triagePhotoIdx = 0;

const els = {
  statTotal: document.querySelector("#stat-total"),
  statNeighborhoods: document.querySelector("#stat-neighborhoods"),
  statSnapshots: document.querySelector("#stat-snapshots"),
  favCounter: document.querySelector("#fav-counter"),
  runForm: document.querySelector("#run-form"),
  runSearch: document.querySelector("#run-search"),
  runMaxPages: document.querySelector("#run-max-pages"),
  runSubmit: document.querySelector("#run-submit"),
  runStatus: document.querySelector("#run-status"),
  profileSummary: document.querySelector("#profile-summary"),
  toggleNewProfileBtn: document.querySelector("#toggle-new-profile-btn"),
  cancelNewProfileBtn: document.querySelector("#cancel-new-profile-btn"),
  newProfileForm: document.querySelector("#new-profile-form"),
  npName: document.querySelector("#np-name"),
  npSource: document.querySelector("#np-source"),
  npType: document.querySelector("#np-type"),
  npBedrooms: document.querySelector("#np-bedrooms"),
  npNeighborhood: document.querySelector("#np-neighborhood"),
  npMaxPrice: document.querySelector("#np-max-price"),
  npExcludeNeigh: document.querySelector("#np-exclude-neigh"),
  npMaxPages: document.querySelector("#np-max-pages"),
  clearDbBtn: document.querySelector("#clear-db-btn"),
  prefChips: document.querySelector("#pref-chips"),
  resetPrefsBtn: document.querySelector("#reset-prefs-btn"),
  tierTabs: document.querySelector("#tier-tabs"),
  tcOptimo: document.querySelector("#tc-optimo"),
  tcBueno: document.querySelector("#tc-bueno"),
  tcAceptable: document.querySelector("#tc-aceptable"),
  tcRevisar: document.querySelector("#tc-revisar"),
  tcFavs: document.querySelector("#tc-favs"),
  tcDisc: document.querySelector("#tc-disc"),
  filterQ: document.querySelector("#filter-q"),
  filterSource: document.querySelector("#filter-source"),
  filterNeighborhood: document.querySelector("#filter-neighborhood"),
  filterType: document.querySelector("#filter-type"),
  filterBedrooms: document.querySelector("#filter-bedrooms"),
  filterCurrency: document.querySelector("#filter-currency"),
  filterMaxPrice: document.querySelector("#filter-max-price"),
  filterSort: document.querySelector("#filter-sort"),
  resetFiltersBtn: document.querySelector("#reset-filters-btn"),
  resultsInfo: document.querySelector("#results-info"),
  toggleDedupe: document.querySelector("#toggle-dedupe"),
  openTriageBtn: document.querySelector("#open-triage-btn"),
  prevPage: document.querySelector("#prev-page"),
  nextPage: document.querySelector("#next-page"),
  pageIndicator: document.querySelector("#page-indicator"),
  listingsGrid: document.querySelector("#listings-grid"),
  emptyState: document.querySelector("#empty-state"),
  runsTbody: document.querySelector("#runs-tbody"),
  lightbox: document.querySelector("#lightbox"),
  lbImg: document.querySelector("#lb-img"),
  lbCaption: document.querySelector("#lb-caption"),
  lbClose: document.querySelector("#lb-close"),
  lbPrev: document.querySelector("#lb-prev"),
  lbNext: document.querySelector("#lb-next"),
  triageModal: document.querySelector("#triage-modal"),
  triageProgress: document.querySelector("#triage-progress"),
  triageBody: document.querySelector("#triage-body"),
  triageClose: document.querySelector("#triage-close"),
  triageDiscard: document.querySelector("#triage-discard"),
  triageSkip: document.querySelector("#triage-skip"),
  triageFav: document.querySelector("#triage-fav"),
};

let searchDebounce = null;

init();

async function init() {
  bindEvents();
  updateVoteCounters();
  await loadConfig();
  await refreshAll();
}

function bindEvents() {
  els.runForm.addEventListener("submit", handleRunSubmit);
  els.runSearch.addEventListener("change", renderSelectedProfileSummary);
  els.clearDbBtn.addEventListener("click", handleClearDb);

  els.toggleNewProfileBtn.addEventListener("click", () => {
    els.newProfileForm.hidden = !els.newProfileForm.hidden;
    if (!els.newProfileForm.hidden) els.npName.focus();
  });
  els.cancelNewProfileBtn.addEventListener("click", () => {
    els.newProfileForm.hidden = true;
  });
  els.newProfileForm.addEventListener("submit", handleSaveProfile);

  els.prefChips.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-pref]");
    if (!btn) return;
    const key = btn.dataset.pref;
    if (state.activePrefs.has(key)) {
      state.activePrefs.delete(key);
      btn.classList.remove("active");
    } else {
      state.activePrefs.add(key);
      btn.classList.add("active");
    }
    state.page = 1;
    renderCurrentListings();
  });

  els.resetPrefsBtn.addEventListener("click", () => {
    state.activePrefs.clear();
    for (const btn of els.prefChips.querySelectorAll(".pref-chip")) {
      btn.classList.remove("active");
    }
    state.page = 1;
    renderCurrentListings();
  });

  els.tierTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-tier]");
    if (!btn) return;
    state.tier = btn.dataset.tier;
    state.page = 1;
    for (const tab of els.tierTabs.querySelectorAll(".tier-btn")) {
      tab.classList.toggle("active", tab === btn);
    }
    renderCurrentListings();
  });

  els.filterQ.addEventListener("input", () => {
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => {
      state.q = els.filterQ.value.trim();
      state.page = 1;
      loadListings();
    }, 250);
  });

  for (const [el, key] of [
    [els.filterSource, "source"],
    [els.filterNeighborhood, "neighborhood"],
    [els.filterType, "propertyType"],
    [els.filterBedrooms, "bedrooms"],
    [els.filterCurrency, "currency"],
  ]) {
    el.addEventListener("change", () => {
      state[key] = el.value;
      state.page = 1;
      loadListings();
    });
  }

  els.filterMaxPrice.addEventListener("change", () => {
    state.maxPrice = els.filterMaxPrice.value.trim();
    state.page = 1;
    loadListings();
  });

  els.filterSort.addEventListener("change", () => {
    state.sort = els.filterSort.value;
    state.page = 1;
    renderCurrentListings();
  });

  els.toggleDedupe.addEventListener("change", () => {
    state.dedupe = els.toggleDedupe.checked;
    state.page = 1;
    loadListings();
  });

  els.resetFiltersBtn.addEventListener("click", async () => {
    state.tier = "";
    state.source = "";
    state.neighborhood = "";
    state.propertyType = "";
    state.bedrooms = "";
    state.currency = "";
    state.maxPrice = "";
    state.q = "";
    state.sort = "match";
    state.page = 1;
    els.filterQ.value = "";
    els.filterSource.value = "";
    els.filterNeighborhood.value = "";
    els.filterType.value = "";
    els.filterBedrooms.value = "";
    els.filterCurrency.value = "";
    els.filterMaxPrice.value = "";
    els.filterSort.value = "match";
    for (const tab of els.tierTabs.querySelectorAll(".tier-btn")) {
      tab.classList.toggle("active", tab.dataset.tier === "");
    }
    await loadListings();
  });

  els.prevPage.addEventListener("click", () => {
    if (state.page <= 1) return;
    state.page -= 1;
    renderCurrentListings();
    window.scrollTo({ top: 320, behavior: "smooth" });
  });

  els.nextPage.addEventListener("click", () => {
    state.page += 1;
    renderCurrentListings();
    window.scrollTo({ top: 320, behavior: "smooth" });
  });

  els.listingsGrid.addEventListener("click", handleCardClick);

  // Lightbox
  els.lbClose.addEventListener("click", closeLightbox);
  els.lbPrev.addEventListener("click", () => stepLightbox(-1));
  els.lbNext.addEventListener("click", () => stepLightbox(1));
  els.lightbox.addEventListener("click", (e) => {
    if (e.target === els.lightbox) closeLightbox();
  });

  // Triage modal
  els.openTriageBtn.addEventListener("click", openTriage);
  els.triageClose.addEventListener("click", closeTriage);
  els.triageDiscard.addEventListener("click", () => triageVote("disc"));
  els.triageFav.addEventListener("click", () => triageVote("fav"));
  els.triageSkip.addEventListener("click", triageNext);
  els.triageModal.addEventListener("click", (e) => {
    if (e.target === els.triageModal) closeTriage();
  });
  els.triageBody.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-triage-photo]");
    if (!btn) return;
    const val = btn.dataset.triagePhoto;
    const item = triageQueue[triagePos];
    if (!item) return;
    const photos = getPhotos(item);
    if (!photos.length) return;
    if (val === "prev") triagePhotoIdx = (triagePhotoIdx - 1 + photos.length) % photos.length;
    else if (val === "next") triagePhotoIdx = (triagePhotoIdx + 1) % photos.length;
    else triagePhotoIdx = Number(val);
    renderTriageStep();
  });

  document.addEventListener("keydown", (e) => {
    if (els.lightbox.classList.contains("open")) {
      if (e.key === "Escape") closeLightbox();
      if (e.key === "ArrowLeft") stepLightbox(-1);
      if (e.key === "ArrowRight") stepLightbox(1);
      return;
    }
    if (els.triageModal.classList.contains("open")) {
      if (e.key === "Escape") closeTriage();
      else if (e.key === "ArrowLeft") {
        e.preventDefault();
        triageVote("disc");
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        triageNext();
      } else if (e.key === "ArrowUp" || e.key.toLowerCase() === "f") {
        e.preventDefault();
        triageVote("fav");
      } else if (e.key === " ") {
        e.preventDefault();
        const item = triageQueue[triagePos];
        const photos = item ? getPhotos(item) : [];
        if (photos.length > 1) {
          triagePhotoIdx = (triagePhotoIdx + 1) % photos.length;
          renderTriageStep();
        }
      }
    }
  });
}

async function loadConfig(selectProfileName = null) {
  const res = await fetch("/api/config");
  const data = await res.json();
  state.searches = data.searches || [];
  state.sources = data.sources || [];

  els.npSource.innerHTML = state.sources
    .map((s) => `<option value="${escapeHtml(s.name)}">${escapeHtml(s.name)}</option>`)
    .join("");

  const available = state.searches.filter((s) => s.available);
  els.runSearch.innerHTML = available.length
    ? available
        .map((s) => `<option value="${escapeHtml(s.name)}">${escapeHtml(s.name)} (${escapeHtml(s.source)})</option>`)
        .join("")
    : `<option value="">Sin perfiles con conector activo</option>`;

  if (selectProfileName && available.some((s) => s.name === selectProfileName)) {
    els.runSearch.value = selectProfileName;
  }

  els.runSubmit.disabled = available.length === 0;
  renderSelectedProfileSummary();
}

function renderSelectedProfileSummary() {
  const profile = state.searches.find((s) => s.name === els.runSearch.value);
  if (!profile) {
    els.profileSummary.innerHTML = "";
    return;
  }
  if (profile.params?.max_pages) {
    els.runMaxPages.value = profile.params.max_pages;
  }
  const chips = [];
  const f = profile.filters || {};
  const p = profile.params || {};
  if (f.cities?.length) chips.push(`Ciudad: ${f.cities.join(", ")}`);
  if (f.neighborhoods?.length) chips.push(`Barrios: ${f.neighborhoods.join(", ")}`);
  else if (p.neighborhood) chips.push(`Barrio búsqueda: ${p.neighborhood}`);
  if (f.property_types?.length) chips.push(`Tipo: ${f.property_types.join(", ")}`);
  if (f.bedrooms_min != null || f.bedrooms_max != null) {
    const label = f.bedrooms_min === f.bedrooms_max ? `${f.bedrooms_min} dorm.` : `${f.bedrooms_min ?? 0}–${f.bedrooms_max ?? "+"} dorm.`;
    chips.push(label);
  }
  if (f.max_price_uyu != null) chips.push(`Hasta $ ${formatInt(f.max_price_uyu)}`);
  if (f.exclude_neighborhoods?.length) chips.push(`Excluye: ${f.exclude_neighborhoods.join(", ")}`);

  els.profileSummary.innerHTML = chips.map((c) => `<span class="chip chip-accent">${escapeHtml(c)}</span>`).join("");
}

async function refreshAll() {
  await Promise.all([loadStats(), loadFilters(), loadListings()]);
}

async function loadStats() {
  const res = await fetch("/api/stats");
  const data = await res.json();
  let total = 0;
  for (const g of data.groups || []) {
    total += Number(g.total || 0);
  }
  els.statTotal.textContent = formatInt(total);
  els.statSnapshots.textContent = formatInt(data.snapshots_total || 0);

  const runs = data.recent_runs || [];
  els.runsTbody.innerHTML = runs.length
    ? runs
        .map(
          (r) => `
          <tr>
            <td>#${r.id}</td>
            <td>${escapeHtml(r.search_name)}</td>
            <td>${escapeHtml(r.source)}</td>
            <td>${escapeHtml(r.status)}</td>
            <td>${formatInt(r.summaries_found || 0)}</td>
            <td>${formatInt(r.filtered_out || 0)}</td>
            <td>${formatInt(r.listings_inserted || 0)}</td>
            <td>${formatInt(r.errors_count || 0)}</td>
            <td>${formatDate(r.started_at)}</td>
          </tr>
        `,
        )
        .join("")
    : `<tr><td colspan="9" class="muted">Sin corridas registradas.</td></tr>`;
}

async function loadFilters() {
  const res = await fetch("/api/filters");
  const data = await res.json();
  els.statNeighborhoods.textContent = formatInt((data.neighborhoods || []).length);
  fillSelect(els.filterSource, data.sources || [], "Todos", state.source);
  fillSelect(els.filterNeighborhood, data.neighborhoods || [], "Todos", state.neighborhood);
  fillSelect(els.filterType, data.property_types || [], "Todos", state.propertyType);
  fillSelect(
    els.filterBedrooms,
    (data.bedrooms || []).map((b) => String(Math.round(b))),
    "Todos",
    state.bedrooms,
  );
  fillSelect(els.filterCurrency, data.currencies || [], "Todas", state.currency);
}

async function loadListings() {
  const params = new URLSearchParams();
  if (state.source) params.set("source", state.source);
  if (state.neighborhood) params.set("neighborhood", state.neighborhood);
  if (state.propertyType) params.set("property_type", state.propertyType);
  if (state.bedrooms) params.set("bedrooms", state.bedrooms);
  if (state.currency) params.set("currency", state.currency);
  if (state.maxPrice) params.set("max_price", state.maxPrice);
  if (state.q) params.set("q", state.q);
  params.set("dedupe", state.dedupe ? "1" : "0");
  params.set("sort", "score");
  params.set("limit", "200");
  params.set("offset", "0");

  const res = await fetch(`/api/listings?${params.toString()}`);
  const data = await res.json();
  state.allItems = data.items || [];
  state.dedupStats = data.dedup_stats || null;
  renderCurrentListings();
}

function computeMatch(item) {
  const ev = item.evaluation || {};
  if (state.activePrefs.size === 0) {
    return Number(ev.overall_score || 50);
  }
  const traits = ev.traits || {};
  let sum = 0;
  for (const key of state.activePrefs) {
    sum += Number(traits[key] ?? 5);
  }
  return Math.round((sum / (state.activePrefs.size * 10)) * 100);
}

function getSortedPreparedItems() {
  const items = state.allItems.map((item) => ({
    ...item,
    _key: itemKey(item),
    _match: computeMatch(item),
  }));

  if (state.sort === "match") {
    items.sort((a, b) => b._match - a._match || (b.evaluation?.overall_score || 0) - (a.evaluation?.overall_score || 0));
  } else if (state.sort === "score") {
    items.sort((a, b) => (b.evaluation?.overall_score || 0) - (a.evaluation?.overall_score || 0));
  } else if (state.sort === "price_asc") {
    items.sort((a, b) => (a.evaluation?.total_monthly_uyu ?? 1e12) - (b.evaluation?.total_monthly_uyu ?? 1e12));
  } else if (state.sort === "price_desc") {
    items.sort((a, b) => (b.evaluation?.total_monthly_uyu ?? -1) - (a.evaluation?.total_monthly_uyu ?? -1));
  } else if (state.sort === "area_desc") {
    items.sort((a, b) => (b.area_m2 ?? -1) - (a.area_m2 ?? -1));
  } else {
    items.sort((a, b) => String(b.last_seen_at || "").localeCompare(String(a.last_seen_at || "")));
  }
  return items;
}

function renderCurrentListings() {
  const allPrepared = getSortedPreparedItems();

  // Contar niveles excluyendo descartadas
  const counts = { optimo: 0, bueno: 0, aceptable: 0, revisar: 0, favs: 0, disc: 0 };
  for (const item of allPrepared) {
    const v = state.votes[item._key];
    if (v === "disc") {
      counts.disc += 1;
      continue;
    }
    if (v === "fav") counts.favs += 1;
    const t = item.evaluation?.tier;
    if (t && counts[t] !== undefined) counts[t] += 1;
  }
  els.tcOptimo.textContent = formatInt(counts.optimo);
  els.tcBueno.textContent = formatInt(counts.bueno);
  els.tcAceptable.textContent = formatInt(counts.aceptable);
  els.tcRevisar.textContent = formatInt(counts.revisar);
  els.tcFavs.textContent = formatInt(counts.favs);
  els.tcDisc.textContent = formatInt(counts.disc);

  let items;
  if (state.tier === "disc") {
    items = allPrepared.filter((item) => state.votes[item._key] === "disc");
  } else if (state.tier === "favs") {
    items = allPrepared.filter((item) => state.votes[item._key] === "fav");
  } else if (state.tier) {
    items = allPrepared.filter((item) => state.votes[item._key] !== "disc" && item.evaluation?.tier === state.tier);
  } else {
    // Vista principal oculta automáticamente las descartadas
    items = allPrepared.filter((item) => state.votes[item._key] !== "disc");
  }

  const total = items.length;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (state.page > totalPages) state.page = totalPages;

  const start = (state.page - 1) * PAGE_SIZE;
  const pageItems = items.slice(start, start + PAGE_SIZE);

  const dedupNote =
    state.dedupe && state.dedupStats && state.dedupStats.duplicates_removed > 0
      ? ` · ${formatInt(state.dedupStats.duplicates_removed)} duplicados agrupados`
      : "";
  els.resultsInfo.textContent =
    state.tier === "disc"
      ? `${formatInt(total)} avisos descartados`
      : `${formatInt(total)} inmuebles activos (${formatInt(counts.disc)} descartados ocultos${dedupNote})`;
  els.pageIndicator.textContent = `Página ${state.page} de ${totalPages}`;
  els.prevPage.disabled = state.page <= 1;
  els.nextPage.disabled = state.page >= totalPages;

  const unvotedCount = allPrepared.filter((i) => !state.votes[i._key]).length;
  els.openTriageBtn.disabled = unvotedCount === 0;
  els.openTriageBtn.textContent =
    unvotedCount > 0 ? `⚡ Revisar fotos rápido (${unvotedCount})` : "⚡ Todo revisado";

  els.emptyState.hidden = pageItems.length > 0;
  els.listingsGrid.innerHTML = pageItems.map(renderCard).join("");
  updateVoteCounters();
}

function renderCard(item) {
  const ev = item.evaluation || {};
  const scores = ev.scores || {};
  const vote = state.votes[item._key];
  const cardCls = vote === "fav" ? "is-fav" : vote === "disc" ? "is-discarded" : "";

  const photos = getPhotos(item);
  const mainPhoto = photos[0];
  const thumbs = photos.slice(0, 5);

  const mediaHtml = mainPhoto
    ? `
      <img class="main-photo" data-action="open-lb" data-key="${escapeHtml(item._key)}" data-idx="0"
           src="${escapeHtml(mainPhoto)}" alt="${escapeHtml(item.title || "Propiedad")}" loading="lazy" referrerpolicy="no-referrer" />
      ${
        thumbs.length > 1
          ? `<div class="thumbs-strip">
               ${thumbs
                 .map(
                   (url, idx) =>
                     `<img src="${escapeHtml(url)}" class="${idx === 0 ? "active" : ""}" loading="lazy" referrerpolicy="no-referrer"
                           data-action="select-thumb" data-key="${escapeHtml(item._key)}" data-idx="${idx}" alt="Foto ${idx + 1}" />`,
                 )
                 .join("")}
             </div>`
          : ""
      }
      <button type="button" class="photo-count-btn" data-action="open-lb" data-key="${escapeHtml(item._key)}" data-idx="0">
        🔍 ${photos.length} foto${photos.length === 1 ? "" : "s"}
      </button>
    `
    : `<div class="no-photo-placeholder">Sin fotos disponibles</div>`;

  const mainPrice = formatPrice(item.price_amount, item.currency);
  const gcText = item.common_expenses_amount
    ? `+ ${formatPrice(item.common_expenses_amount, item.common_expenses_currency || "UYU")} GC`
    : "GC sin dato";
  const totalSub = ev.total_monthly_uyu
    ? `Total: $ ${formatInt(ev.total_monthly_uyu)}${ev.cost_per_m2_uyu ? ` · $${formatInt(ev.cost_per_m2_uyu)}/m²` : ""}`
    : "";

  const metaParts = buildMetaParts(item);
  const insightsHtml = [
    ...(ev.pros || []).slice(0, 2).map((p) => `<div class="insight-pro">✓ ${escapeHtml(p)}</div>`),
    ...(ev.alerts || []).slice(0, 2).map((a) => `<div class="insight-alert">⚠ ${escapeHtml(a)}</div>`),
  ].join("");

  const detected = (ev.detected_amenities || []).slice(0, 5);
  const chipsHtml = detected.length
    ? `<div class="chips">${detected.map((a) => `<span class="chip">${escapeHtml(a)}</span>`).join("")}</div>`
    : "";

  const dupCount = Number(item.duplicate_count || 1);
  const dupSources = item.sources_present || [item.source];
  const dupHtml =
    dupCount > 1
      ? `<div class="dup-strip">
           <strong>🔗 ${dupCount} avisos (${dupSources.length} portal${dupSources.length === 1 ? "" : "es"}):</strong>
           ${(item.duplicates || [])
             .map(
               (d, idx) =>
                 `<a class="dup-link" href="${escapeHtml(d.url)}" target="_blank" rel="noreferrer">${escapeHtml(d.source)} #${idx + 1} (${escapeHtml(formatPrice(d.price_amount, d.currency))}) ↗</a>`,
             )
             .join("")}
         </div>`
      : "";

  const mapsLink =
    item.latitude != null && item.longitude != null
      ? `<a class="btn-link secondary" href="https://www.google.com/maps?q=${item.latitude},${item.longitude}" target="_blank" rel="noreferrer">📍 Mapa</a>`
      : "";

  return `
    <article class="listing-card ${cardCls}" data-card-key="${escapeHtml(item._key)}">
      <div class="card-media">
        ${mediaHtml}
        <div class="media-badges-top">
          <span class="tier-badge ${ev.tier_tone || "mid"}">${escapeHtml(ev.tier_badge || "⚖️ Aceptable")}</span>
          <span class="match-pill ${matchTone(item._match)}">${item._match}% afinidad</span>
        </div>
      </div>

      <div class="card-body">
        <div class="card-header">
          <div>
            <div class="card-zone">${escapeHtml(item.neighborhood || "Montevideo")} · ${escapeHtml(item.property_type || "Inmueble")} · ${escapeHtml(item.source)}</div>
            <h3 class="card-title">${escapeHtml(item.title || "Publicación sin título")}</h3>
            <div class="card-meta">${escapeHtml(metaParts.join(" · "))}</div>
          </div>
          <div class="price-box">
            <div class="price-main">${escapeHtml(mainPrice)}</div>
            <div class="price-extra ${item.common_expenses_amount ? "ok" : "warn"}">${escapeHtml(gcText)}</div>
            ${totalSub ? `<div class="price-sub">${escapeHtml(totalSub)}</div>` : ""}
          </div>
        </div>

        <div class="scores-grid">
          ${renderBar("✨ Estado & Calidad", scores.estado)}
          ${renderBar("☀️ Luz & Disposición", scores.luz)}
          ${renderBar("💸 Precio justo", scores.precio_barrio)}
          ${renderBar("🧾 Gastos comunes", scores.gastos)}
          ${renderBar("🛋️ Comodidades", scores.comodidades)}
          ${renderBar("📐 Precio / m²", scores.precio_m2)}
        </div>

        ${insightsHtml ? `<div class="insights">${insightsHtml}</div>` : ""}
        ${chipsHtml}
        ${dupHtml}

        <div class="card-footer">
          <div class="vote-btns">
            <button type="button" class="vote-btn ${vote === "fav" ? "fav-active" : ""}" data-action="vote" data-vote="fav" data-key="${escapeHtml(item._key)}">
              ${vote === "fav" ? "❤️ Favorita" : "🤍 Favorita"}
            </button>
            <button type="button" class="vote-btn ${vote === "disc" ? "disc-active" : ""}" data-action="vote" data-vote="disc" data-key="${escapeHtml(item._key)}">
              ${vote === "disc" ? "↩ Restaurar" : "✕ Descartar"}
            </button>
          </div>
          <div class="link-btns">
            ${mapsLink}
            <a class="btn-link primary" href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">Abrir aviso ↗</a>
          </div>
        </div>
      </div>
    </article>
  `;
}

function buildMetaParts(item) {
  const parts = [];
  if (item.condition) parts.push(item.condition);
  if (item.disposition) parts.push(item.disposition);
  if (item.floor) parts.push(`Piso ${item.floor}`);
  if (item.construction_year) parts.push(`${item.construction_year}`);
  if (item.bedrooms != null) parts.push(item.bedrooms === 0 ? "Monoambiente" : `${item.bedrooms} dorm.`);
  if (item.area_m2 != null) parts.push(`${Math.round(item.area_m2)} m²`);
  return parts;
}

function renderBar(label, value, wide = false) {
  const num = Number(value ?? 5);
  const cls = num >= 7.8 ? "high" : num >= 5.8 ? "mid" : "low";
  return `
    <div class="score-item ${wide ? "wide" : ""}">
      <div class="score-label"><span>${escapeHtml(label)}</span><span>${num.toFixed(1)}/10</span></div>
      <div class="bar-track"><div class="bar-fill ${cls}" style="width:${Math.min(100, Math.max(4, num * 10))}%"></div></div>
    </div>
  `;
}

/* QUICK VISUAL TRIAGE */
function openTriage() {
  const prepared = getSortedPreparedItems();
  triageQueue = prepared.filter((item) => !state.votes[item._key]);
  triagePos = 0;
  triagePhotoIdx = 0;
  if (!triageQueue.length) return;
  els.triageModal.classList.add("open");
  renderTriageStep();
}

function closeTriage() {
  els.triageModal.classList.remove("open");
  renderCurrentListings();
}

function triageVote(voteType) {
  const item = triageQueue[triagePos];
  if (!item) return;
  applyClusterVote(item, voteType);
  saveVotes(state.votes);
  triageQueue.splice(triagePos, 1);
  triagePhotoIdx = 0;
  if (triagePos >= triageQueue.length) triagePos = 0;
  if (!triageQueue.length) {
    closeTriage();
    return;
  }
  renderTriageStep();
}

function triageNext() {
  if (!triageQueue.length) return;
  triagePos = (triagePos + 1) % triageQueue.length;
  triagePhotoIdx = 0;
  renderTriageStep();
}

function renderTriageStep() {
  const item = triageQueue[triagePos];
  if (!item) {
    closeTriage();
    return;
  }
  const ev = item.evaluation || {};
  const scores = ev.scores || {};
  const photos = getPhotos(item);
  if (triagePhotoIdx >= photos.length) triagePhotoIdx = 0;

  els.triageProgress.textContent = `Pendiente ${triagePos + 1} de ${triageQueue.length}`;

  const photoHtml = photos.length
    ? `
      <img class="triage-main-img" src="${escapeHtml(photos[triagePhotoIdx])}" referrerpolicy="no-referrer" alt="Foto propiedad" />
      ${
        photos.length > 1
          ? `<button type="button" class="triage-photo-nav prev" data-triage-photo="prev">‹</button>
             <button type="button" class="triage-photo-nav next" data-triage-photo="next">›</button>
             <div class="triage-thumbs">
               ${photos
                 .map(
                   (url, idx) =>
                     `<img src="${escapeHtml(url)}" class="${idx === triagePhotoIdx ? "active" : ""}" referrerpolicy="no-referrer"
                           data-triage-photo="${idx}" alt="Mini ${idx + 1}" />`,
                 )
                 .join("")}
             </div>`
          : ""
      }
    `
    : `<div class="no-photo-placeholder" style="color:#fff">Sin fotos disponibles</div>`;

  const mainPrice = formatPrice(item.price_amount, item.currency);
  const gcText = item.common_expenses_amount
    ? `+ ${formatPrice(item.common_expenses_amount, item.common_expenses_currency || "UYU")} GC`
    : "GC sin dato";
  const insightsHtml = [
    ...(ev.pros || []).map((p) => `<div class="insight-pro">✓ ${escapeHtml(p)}</div>`),
    ...(ev.alerts || []).map((a) => `<div class="insight-alert">⚠ ${escapeHtml(a)}</div>`),
  ].join("");

  els.triageBody.innerHTML = `
    <div class="triage-media">${photoHtml}</div>
    <div class="triage-info">
      <div class="card-zone">${escapeHtml(item.neighborhood || "Montevideo")} · ${escapeHtml(ev.tier_badge || "")} · ${item._match}% afinidad</div>
      <h3 class="card-title">${escapeHtml(item.title || "Sin título")}</h3>
      <div class="card-meta">${escapeHtml(buildMetaParts(item).join(" · "))}</div>
      <div class="price-box" style="text-align:left">
        <div class="price-main">${escapeHtml(mainPrice)} <span class="price-extra ${item.common_expenses_amount ? "ok" : "warn"}">${escapeHtml(gcText)}</span></div>
        ${ev.total_monthly_uyu ? `<div class="price-sub">Total mensual: $ ${formatInt(ev.total_monthly_uyu)}</div>` : ""}
      </div>
      <div class="scores-grid">
        ${renderBar("✨ Estado", scores.estado)}
        ${renderBar("☀️ Luz", scores.luz)}
        ${renderBar("💸 Precio", scores.precio_barrio)}
        ${renderBar("🧾 Gastos", scores.gastos)}
      </div>
      ${insightsHtml ? `<div class="insights">${insightsHtml}</div>` : ""}
      <div>
        <a class="btn-link primary" href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">Abrir aviso en InfoCasas ↗</a>
      </div>
    </div>
  `;
}

function handleCardClick(event) {
  const target = event.target.closest("[data-action]");
  if (!target) return;
  const action = target.dataset.action;
  const key = target.dataset.key;
  const item = state.allItems.find((i) => itemKey(i) === key);
  if (!item) return;

  if (action === "select-thumb") {
    const idx = Number(target.dataset.idx || 0);
    const photos = getPhotos(item);
    const card = target.closest(".listing-card");
    const mainImg = card?.querySelector(".main-photo");
    if (mainImg && photos[idx]) {
      mainImg.src = photos[idx];
      mainImg.dataset.idx = String(idx);
      for (const thumb of card.querySelectorAll(".thumbs-strip img")) {
        thumb.classList.toggle("active", Number(thumb.dataset.idx) === idx);
      }
    }
    return;
  }

  if (action === "open-lb") {
    const idx = Number(target.dataset.idx || 0);
    const photos = getPhotos(item);
    if (!photos.length) return;
    openLightbox(photos, `${item.title || "Propiedad"} (${item.neighborhood || "Montevideo"})`, idx);
    return;
  }

  if (action === "vote") {
    const voteType = target.dataset.vote;
    const currentlySame = state.votes[key] === voteType;
    applyClusterVote(item, currentlySame ? null : voteType);
    saveVotes(state.votes);
    renderCurrentListings();
  }
}

function applyClusterVote(item, voteType) {
  const keys = [itemKey(item)];
  for (const dup of item.duplicates || []) {
    if (dup.source && dup.external_id) {
      keys.push(`${dup.source}:${dup.external_id}`);
    }
  }
  for (const k of keys) {
    if (voteType === null) delete state.votes[k];
    else state.votes[k] = voteType;
  }
}

function openLightbox(photos, title, index) {
  lbPhotos = photos;
  lbTitle = title;
  lbIndex = Math.max(0, Math.min(index, photos.length - 1));
  updateLightbox();
  els.lightbox.classList.add("open");
}

function updateLightbox() {
  els.lbImg.src = lbPhotos[lbIndex];
  els.lbImg.referrerPolicy = "no-referrer";
  els.lbCaption.textContent = `${lbTitle} · Foto ${lbIndex + 1} de ${lbPhotos.length}`;
}

function stepLightbox(dir) {
  if (!lbPhotos.length) return;
  lbIndex = (lbIndex + dir + lbPhotos.length) % lbPhotos.length;
  updateLightbox();
}

function closeLightbox() {
  els.lightbox.classList.remove("open");
}

async function handleSaveProfile(event) {
  event.preventDefault();
  const payload = {
    name: els.npName.value.trim(),
    source: els.npSource.value || "infocasas",
    property_type: els.npType.value,
    bedrooms: els.npBedrooms.value === "" ? null : Number(els.npBedrooms.value),
    neighborhood: els.npNeighborhood.value.trim(),
    max_price_uyu: els.npMaxPrice.value === "" ? null : Number(els.npMaxPrice.value),
    exclude_neighborhoods: els.npExcludeNeigh.value,
    max_pages: Number(els.npMaxPages.value || 5),
    enabled: true,
  };

  try {
    const res = await fetch("/api/profiles", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo guardar el perfil.");

    els.newProfileForm.reset();
    els.newProfileForm.hidden = true;
    await loadConfig(payload.name);
    setStatus(`Perfil "${payload.name}" guardado en configs/searches.yaml.`, "ok");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

async function handleRunSubmit(event) {
  event.preventDefault();
  const search = els.runSearch.value;
  if (!search) return;

  const maxPages = Number(els.runMaxPages.value || 3);
  setStatus(`Ejecutando perfil "${search}" (hasta ${maxPages} páginas)...`, "");
  els.runSubmit.disabled = true;
  els.clearDbBtn.disabled = true;

  try {
    const res = await fetch("/api/runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ search, max_pages: maxPages }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Falló la corrida.");

    setStatus(
      `OK run #${data.run_id}: ${data.summaries_found} encontrados, ${data.filtered_out} filtrados, ${data.listings_inserted} nuevos, ${data.listings_updated} actualizados, ${data.errors_count} errores.`,
      "ok",
    );
    state.page = 1;
    await refreshAll();
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    els.runSubmit.disabled = false;
    els.clearDbBtn.disabled = false;
  }
}

async function handleClearDb() {
  if (!confirm("¿Seguro que querés vaciar la base local (avisos, snapshots y corridas)?")) return;
  setStatus("Vaciando base local...", "");
  try {
    const res = await fetch("/api/db/clear", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo vaciar la DB.");
    setStatus("Base de datos vaciada.", "ok");
    state.page = 1;
    await refreshAll();
  } catch (err) {
    setStatus(err.message, "error");
  }
}

function getPhotos(item) {
  if (item.images && item.images.length) return item.images;
  return item.image_url ? [item.image_url] : [];
}

function updateVoteCounters() {
  const favCount = Object.values(state.votes).filter((v) => v === "fav").length;
  els.favCounter.textContent = `❤️ ${favCount}`;
}

function itemKey(item) {
  return `${item.source}:${item.external_id}`;
}

function matchTone(pct) {
  if (pct >= 78) return "high";
  if (pct >= 58) return "mid";
  return "low";
}

function loadVotes() {
  try {
    return JSON.parse(localStorage.getItem(VOTES_STORAGE_KEY) || "{}");
  } catch {
    return {};
  }
}

function saveVotes(votes) {
  localStorage.setItem(VOTES_STORAGE_KEY, JSON.stringify(votes));
}

function fillSelect(select, values, emptyLabel, currentValue) {
  const options = [`<option value="">${emptyLabel}</option>`];
  for (const val of values) {
    const selected = val === currentValue ? "selected" : "";
    options.push(`<option value="${escapeHtml(val)}" ${selected}>${escapeHtml(val)}</option>`);
  }
  select.innerHTML = options.join("");
}

function setStatus(message, kind) {
  els.runStatus.textContent = message;
  els.runStatus.className = `status-line ${kind || ""}`.trim();
}

function formatPrice(amount, currency) {
  if (amount == null || Number.isNaN(Number(amount))) return "Consultar";
  const prefix = currency === "UYU" ? "$" : currency ? `${currency}` : "";
  const formatted = new Intl.NumberFormat("es-UY", { maximumFractionDigits: 0 }).format(Number(amount));
  return `${prefix} ${formatted}`.trim();
}

function formatInt(value) {
  return new Intl.NumberFormat("es-UY").format(Number(value || 0));
}

function formatDate(iso) {
  if (!iso) return "-";
  return String(iso).replace("T", " ").replace("+00:00", " UTC");
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[ch]);
}
