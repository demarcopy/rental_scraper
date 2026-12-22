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
  hideAvoid: true,
  viewMode: "both", // "cards" | "map" | "both"
  mapMode: "explore", // "explore" | "avoid"
  selectedMapKey: null,
  lastFilteredItems: [],
  hasAutoFittedMap: false,
  dedupStats: null,
  avoidZones: { circles: [], polygons: [], total: 0 },
  geoMode: "circle",
  draftCircle: null, // { lat, lon }
  draftPolygonPts: [], // [[lat, lon], ...]
  page: 1,
  allItems: [],
  searches: [],
  sources: [],
  activePrefs: new Set(["good_condition", "bright", "best_price", "low_expenses"]),
  votes: loadVotes(), // { "source:external_id": "fav" | "disc" }
  extraFilters: createEmptyExtraFilters(),
};

function createEmptyExtraFilters() {
  return {
    minPrice: "",
    maxGc: "",
    minArea: "",
    maxArea: "",
    condition: "",
    disposition: "",
    minYear: "",
    excludeNeigh: "",
    minEstado: "",
    minLuz: "",
    minMatch: "",
    minPhotos: "",
    amenities: new Set(),
    onlyWithGc: false,
    noAlerts: false,
    onlyWithCoords: false,
    multiPortal: false,
  };
}

let lbPhotos = [];
let lbTitle = "";
let lbIndex = 0;

let triageQueue = [];
let triagePos = 0;
let triagePhotoIdx = 0;

let leafletMap = null;
let listingsLayer = null;
let zonesLayer = null;
let draftLayer = null;
let mapMarkersByKey = new Map();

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
  toggleMoreFiltersBtn: document.querySelector("#toggle-more-filters-btn"),
  moreFiltersBadge: document.querySelector("#more-filters-badge"),
  moreFiltersArrow: document.querySelector("#more-filters-arrow"),
  moreFiltersDrawer: document.querySelector("#more-filters-drawer"),
  efMinPrice: document.querySelector("#ef-min-price"),
  efMaxGc: document.querySelector("#ef-max-gc"),
  efMinArea: document.querySelector("#ef-min-area"),
  efMaxArea: document.querySelector("#ef-max-area"),
  efCondition: document.querySelector("#ef-condition"),
  efDisposition: document.querySelector("#ef-disposition"),
  efMinYear: document.querySelector("#ef-min-year"),
  efExcludeNeigh: document.querySelector("#ef-exclude-neigh"),
  efMinEstado: document.querySelector("#ef-min-estado"),
  efMinLuz: document.querySelector("#ef-min-luz"),
  efMinMatch: document.querySelector("#ef-min-match"),
  efMinPhotos: document.querySelector("#ef-min-photos"),
  efAmenities: document.querySelector("#ef-amenities"),
  efOnlyWithGc: document.querySelector("#ef-only-with-gc"),
  efNoAlerts: document.querySelector("#ef-no-alerts"),
  efOnlyWithCoords: document.querySelector("#ef-only-with-coords"),
  efMultiPortal: document.querySelector("#ef-multi-portal"),
  clearExtraFiltersBtn: document.querySelector("#clear-extra-filters-btn"),
  resultsInfo: document.querySelector("#results-info"),
  viewModeTabs: document.querySelector("#view-mode-tabs"),
  pager: document.querySelector("#pager"),
  toggleDedupe: document.querySelector("#toggle-dedupe"),
  toggleHideAvoid: document.querySelector("#toggle-hide-avoid"),
  heroGeoBtn: document.querySelector("#hero-geo-btn"),
  heroGeoCount: document.querySelector("#hero-geo-count"),
  toggleGeoBtn: document.querySelector("#toggle-geo-btn"),
  geoBtnCount: document.querySelector("#geo-btn-count"),
  geoPanel: document.querySelector("#geo-panel"),
  mapModeTabs: document.querySelector("#map-mode-tabs"),
  mapAvoidCount: document.querySelector("#map-avoid-count"),
  mapFitBtn: document.querySelector("#map-fit-btn"),
  mapDetailPanel: document.querySelector("#map-detail-panel"),
  geoAvoidTools: document.querySelector("#geo-avoid-tools"),
  geoMapEl: document.querySelector("#geo-map"),
  geoMapHint: document.querySelector("#geo-map-hint"),
  geoModeTabs: document.querySelector("#geo-mode-tabs"),
  geoForm: document.querySelector("#geo-form"),
  geoName: document.querySelector("#geo-name"),
  geoCircleFields: document.querySelector("#geo-circle-fields"),
  geoRadius: document.querySelector("#geo-radius"),
  geoRadiusLabel: document.querySelector("#geo-radius-label"),
  geoLat: document.querySelector("#geo-lat"),
  geoLon: document.querySelector("#geo-lon"),
  geoPolygonFields: document.querySelector("#geo-polygon-fields"),
  geoPolyCount: document.querySelector("#geo-poly-count"),
  geoPolyUndo: document.querySelector("#geo-poly-undo"),
  geoPolyClear: document.querySelector("#geo-poly-clear"),
  geoReason: document.querySelector("#geo-reason"),
  geoStatus: document.querySelector("#geo-status"),
  geoSavedCount: document.querySelector("#geo-saved-count"),
  geoZonesList: document.querySelector("#geo-zones-list"),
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
let extraFilterDebounce = null;

init();

async function init() {
  bindEvents();
  updateVoteCounters();
  setViewMode(state.viewMode, { initOnly: true });
  setMapMode(state.mapMode);
  await loadConfig();
  await loadAvoidZones();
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

  els.toggleHideAvoid.addEventListener("change", () => {
    state.hideAvoid = els.toggleHideAvoid.checked;
    state.page = 1;
    renderCurrentListings();
  });

  els.viewModeTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-view]");
    if (!btn) return;
    setViewMode(btn.dataset.view);
  });

  els.mapModeTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-map-mode]");
    if (!btn) return;
    setMapMode(btn.dataset.mapMode);
  });

  els.mapFitBtn.addEventListener("click", fitMapToResults);

  els.toggleGeoBtn.addEventListener("click", () => {
    if (state.viewMode === "cards") setViewMode("both");
    setMapMode("avoid");
    els.geoPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  els.heroGeoBtn?.addEventListener("click", () => {
    if (state.viewMode === "cards") setViewMode("map");
    setMapMode("explore");
    els.geoPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  els.mapDetailPanel.addEventListener("click", handleCardClick);

  els.geoModeTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-geo-mode]");
    if (!btn) return;
    state.geoMode = btn.dataset.geoMode;
    for (const tab of els.geoModeTabs.querySelectorAll("button[data-geo-mode]")) {
      tab.classList.toggle("active", tab === btn);
    }
    els.geoCircleFields.hidden = state.geoMode !== "circle";
    els.geoPolygonFields.hidden = state.geoMode !== "polygon";
    updateMapHint();
    renderDraftOnMap();
  });

  els.geoRadius.addEventListener("input", () => {
    els.geoRadiusLabel.textContent = `${els.geoRadius.value} m`;
    renderDraftOnMap();
  });

  for (const coordInput of [els.geoLat, els.geoLon]) {
    coordInput.addEventListener("change", () => {
      const lat = Number(els.geoLat.value);
      const lon = Number(els.geoLon.value);
      if (!Number.isNaN(lat) && !Number.isNaN(lon) && els.geoLat.value && els.geoLon.value) {
        state.draftCircle = { lat, lon };
        renderDraftOnMap();
      }
    });
  }

  els.geoPolyUndo.addEventListener("click", () => {
    state.draftPolygonPts.pop();
    updatePolyCount();
    renderDraftOnMap();
  });

  els.geoPolyClear.addEventListener("click", () => {
    state.draftPolygonPts = [];
    updatePolyCount();
    renderDraftOnMap();
  });

  els.geoForm.addEventListener("submit", handleSaveAvoidZone);
  els.geoZonesList.addEventListener("click", handleDeleteAvoidZoneClick);

  els.toggleMoreFiltersBtn.addEventListener("click", () => {
    const willOpen = els.moreFiltersDrawer.hidden;
    els.moreFiltersDrawer.hidden = !willOpen;
    els.toggleMoreFiltersBtn.setAttribute("aria-expanded", String(willOpen));
    els.moreFiltersArrow.textContent = willOpen ? "▴" : "▾";
  });

  for (const [el, key] of [
    [els.efMinPrice, "minPrice"],
    [els.efMaxGc, "maxGc"],
    [els.efMinArea, "minArea"],
    [els.efMaxArea, "maxArea"],
    [els.efMinYear, "minYear"],
    [els.efExcludeNeigh, "excludeNeigh"],
  ]) {
    el.addEventListener("input", () => {
      clearTimeout(extraFilterDebounce);
      extraFilterDebounce = setTimeout(() => {
        state.extraFilters[key] = el.value.trim();
        state.page = 1;
        updateExtraFiltersBadge();
        renderCurrentListings();
      }, 180);
    });
  }

  for (const [el, key] of [
    [els.efCondition, "condition"],
    [els.efDisposition, "disposition"],
    [els.efMinEstado, "minEstado"],
    [els.efMinLuz, "minLuz"],
    [els.efMinMatch, "minMatch"],
    [els.efMinPhotos, "minPhotos"],
  ]) {
    el.addEventListener("change", () => {
      state.extraFilters[key] = el.value;
      state.page = 1;
      updateExtraFiltersBadge();
      renderCurrentListings();
    });
  }

  els.efAmenities.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-amenity]");
    if (!btn) return;
    const label = btn.dataset.amenity;
    if (state.extraFilters.amenities.has(label)) {
      state.extraFilters.amenities.delete(label);
      btn.classList.remove("active");
    } else {
      state.extraFilters.amenities.add(label);
      btn.classList.add("active");
    }
    state.page = 1;
    updateExtraFiltersBadge();
    renderCurrentListings();
  });

  for (const [el, key] of [
    [els.efOnlyWithGc, "onlyWithGc"],
    [els.efNoAlerts, "noAlerts"],
    [els.efOnlyWithCoords, "onlyWithCoords"],
    [els.efMultiPortal, "multiPortal"],
  ]) {
    el.addEventListener("change", () => {
      state.extraFilters[key] = el.checked;
      state.page = 1;
      updateExtraFiltersBadge();
      renderCurrentListings();
    });
  }

  els.clearExtraFiltersBtn.addEventListener("click", () => {
    clearExtraFilters();
    state.page = 1;
    renderCurrentListings();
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
    clearExtraFilters();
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
  populateExtraFilterSelects();
  renderCurrentListings();
}

function populateExtraFilterSelects() {
  const condSet = new Set();
  const dispSet = new Set(["Al frente", "Contrafrente", "Lateral", "Interior"]);
  for (const item of state.allItems) {
    if (item.condition && String(item.condition).trim()) condSet.add(String(item.condition).trim());
    if (item.disposition && String(item.disposition).trim()) dispSet.add(String(item.disposition).trim());
  }
  const conditions = Array.from(condSet).sort((a, b) => a.localeCompare(b, "es"));
  const dispositions = Array.from(dispSet).sort((a, b) => a.localeCompare(b, "es"));
  if (state.extraFilters.condition && !condSet.has(state.extraFilters.condition)) {
    conditions.unshift(state.extraFilters.condition);
  }
  if (state.extraFilters.disposition && !dispSet.has(state.extraFilters.disposition)) {
    dispositions.unshift(state.extraFilters.disposition);
  }
  fillSelect(els.efCondition, conditions, "Cualquiera", state.extraFilters.condition);
  fillSelect(els.efDisposition, dispositions, "Cualquiera", state.extraFilters.disposition);
}

function clearExtraFilters() {
  state.extraFilters = createEmptyExtraFilters();
  els.efMinPrice.value = "";
  els.efMaxGc.value = "";
  els.efMinArea.value = "";
  els.efMaxArea.value = "";
  els.efCondition.value = "";
  els.efDisposition.value = "";
  els.efMinYear.value = "";
  els.efExcludeNeigh.value = "";
  els.efMinEstado.value = "";
  els.efMinLuz.value = "";
  els.efMinMatch.value = "";
  els.efMinPhotos.value = "";
  els.efOnlyWithGc.checked = false;
  els.efNoAlerts.checked = false;
  els.efOnlyWithCoords.checked = false;
  els.efMultiPortal.checked = false;
  for (const btn of els.efAmenities.querySelectorAll("button[data-amenity]")) {
    btn.classList.remove("active");
  }
  updateExtraFiltersBadge();
}

function countActiveExtraFilters() {
  const ef = state.extraFilters;
  let count = 0;
  for (const k of [
    "minPrice",
    "maxGc",
    "minArea",
    "maxArea",
    "condition",
    "disposition",
    "minYear",
    "excludeNeigh",
    "minEstado",
    "minLuz",
    "minMatch",
    "minPhotos",
  ]) {
    if (ef[k] !== "" && ef[k] != null) count += 1;
  }
  count += ef.amenities.size;
  if (ef.onlyWithGc) count += 1;
  if (ef.noAlerts) count += 1;
  if (ef.onlyWithCoords) count += 1;
  if (ef.multiPortal) count += 1;
  return count;
}

function updateExtraFiltersBadge() {
  const active = countActiveExtraFilters();
  els.moreFiltersBadge.textContent = String(active);
  els.moreFiltersBadge.hidden = active === 0;
  els.toggleMoreFiltersBtn.classList.toggle("has-active-filters", active > 0);
}

function normalizeStr(val) {
  return String(val || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function getCommonExpensesUyu(item) {
  if (item.common_expenses_amount == null || Number(item.common_expenses_amount) <= 0) return null;
  const val = Number(item.common_expenses_amount);
  const curr = String(item.common_expenses_currency || "UYU").toUpperCase();
  return curr === "USD" || curr === "U$S" ? val * 40 : val;
}

function matchesExtraFilters(item) {
  const ef = state.extraFilters;
  const ev = item.evaluation || {};
  const scores = ev.scores || {};

  if (ef.minPrice !== "") {
    const minP = Number(ef.minPrice);
    if (ev.total_monthly_uyu == null || Number(ev.total_monthly_uyu) < minP) return false;
  }
  if (ef.maxGc !== "") {
    const gcUyu = getCommonExpensesUyu(item);
    if (gcUyu == null || gcUyu > Number(ef.maxGc)) return false;
  }
  if (ef.minArea !== "") {
    if (item.area_m2 == null || Number(item.area_m2) < Number(ef.minArea)) return false;
  }
  if (ef.maxArea !== "") {
    if (item.area_m2 == null || Number(item.area_m2) > Number(ef.maxArea)) return false;
  }
  if (ef.condition && normalizeStr(item.condition) !== normalizeStr(ef.condition)) {
    return false;
  }
  if (ef.disposition) {
    const wanted = normalizeStr(ef.disposition);
    const exactDisp = normalizeStr(item.disposition);
    const textBlob = normalizeStr(`${item.title || ""} ${item.description || ""}`);
    const matchesText =
      wanted === "al frente"
        ? /\b(?:al frente|frente)\b/.test(textBlob) && !/\bcontrafrente\b/.test(textBlob)
        : textBlob.includes(wanted);
    if (exactDisp !== wanted && !matchesText) {
      return false;
    }
  }
  if (ef.minYear !== "") {
    if (item.construction_year == null || Number(item.construction_year) < Number(ef.minYear)) return false;
  }
  if (ef.excludeNeigh) {
    const excluded = ef.excludeNeigh
      .split(",")
      .map(normalizeStr)
      .filter(Boolean);
    if (excluded.length) {
      const neigh = normalizeStr(item.neighborhood);
      if (neigh && excluded.some((token) => neigh.includes(token))) return false;
    }
  }
  if (ef.minEstado !== "") {
    if (Number(scores.estado ?? 0) < Number(ef.minEstado)) return false;
  }
  if (ef.minLuz !== "") {
    if (Number(scores.luz ?? 0) < Number(ef.minLuz)) return false;
  }
  if (ef.minMatch !== "") {
    if (Number(item._match ?? 0) < Number(ef.minMatch)) return false;
  }
  if (ef.minPhotos !== "") {
    if (getPhotos(item).length < Number(ef.minPhotos)) return false;
  }
  if (ef.amenities.size > 0) {
    const present = new Set((ev.detected_amenities || []).map((a) => String(a)));
    for (const req of ef.amenities) {
      if (!present.has(req)) return false;
    }
  }
  if (ef.onlyWithGc && getCommonExpensesUyu(item) == null) {
    return false;
  }
  if (ef.noAlerts && (ev.alerts || []).length > 0) {
    return false;
  }
  if (ef.onlyWithCoords && (item.latitude == null || item.longitude == null)) {
    return false;
  }
  if (ef.multiPortal && (item.sources_present || []).length < 2) {
    return false;
  }

  return true;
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

function getFilteredListingsState() {
  const allPrepared = getSortedPreparedItems().filter(matchesExtraFilters);

  // Contar niveles excluyendo descartadas (y zonas a evitar si está tildado ocultar)
  const counts = { optimo: 0, bueno: 0, aceptable: 0, revisar: 0, favs: 0, disc: 0, avoidHidden: 0 };
  for (const item of allPrepared) {
    const v = state.votes[item._key];
    if (v === "disc") {
      counts.disc += 1;
      continue;
    }
    if (state.hideAvoid && item.evaluation?.in_avoid_zone) {
      counts.avoidHidden += 1;
      continue;
    }
    if (v === "fav") counts.favs += 1;
    const t = item.evaluation?.tier;
    if (t && counts[t] !== undefined) counts[t] += 1;
  }

  let items;
  if (state.tier === "disc") {
    items = allPrepared.filter((item) => state.votes[item._key] === "disc");
  } else if (state.tier === "favs") {
    items = allPrepared.filter((item) => state.votes[item._key] === "fav");
  } else if (state.tier) {
    items = allPrepared.filter(
      (item) =>
        state.votes[item._key] !== "disc"
        && !(state.hideAvoid && item.evaluation?.in_avoid_zone)
        && item.evaluation?.tier === state.tier,
    );
  } else {
    items = allPrepared.filter(
      (item) => state.votes[item._key] !== "disc" && !(state.hideAvoid && item.evaluation?.in_avoid_zone),
    );
  }

  return { allPrepared, items, counts };
}

function renderCurrentListings() {
  const { allPrepared, items, counts } = getFilteredListingsState();
  state.lastFilteredItems = items;

  els.tcOptimo.textContent = formatInt(counts.optimo);
  els.tcBueno.textContent = formatInt(counts.bueno);
  els.tcAceptable.textContent = formatInt(counts.aceptable);
  els.tcRevisar.textContent = formatInt(counts.revisar);
  els.tcFavs.textContent = formatInt(counts.favs);
  els.tcDisc.textContent = formatInt(counts.disc);

  const withCoordsCount = items.filter((i) => i.latitude != null && i.longitude != null).length;
  if (els.heroGeoCount) els.heroGeoCount.textContent = formatInt(withCoordsCount);

  if (state.selectedMapKey && !items.some((i) => i._key === state.selectedMapKey)) {
    state.selectedMapKey = null;
  }

  const total = items.length;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (state.page > totalPages) state.page = totalPages;

  const start = (state.page - 1) * PAGE_SIZE;
  const pageItems = items.slice(start, start + PAGE_SIZE);

  const notes = [`${formatInt(counts.disc)} descartados ocultos`];
  const extraActive = countActiveExtraFilters();
  if (extraActive > 0) notes.push(`⚙️ ${extraActive} filtro${extraActive === 1 ? "" : "s"} extra`);
  if (counts.avoidHidden > 0) notes.push(`🚫 ${formatInt(counts.avoidHidden)} en zonas a evitar ocultos`);
  if (state.dedupe && state.dedupStats && state.dedupStats.duplicates_removed > 0) {
    notes.push(`${formatInt(state.dedupStats.duplicates_removed)} duplicados agrupados`);
  }
  els.resultsInfo.textContent =
    state.tier === "disc"
      ? `${formatInt(total)} avisos descartados`
      : `${formatInt(total)} inmuebles activos (${notes.join(" · ")})`;
  els.pageIndicator.textContent = `Página ${state.page} de ${totalPages}`;
  els.prevPage.disabled = state.page <= 1;
  els.nextPage.disabled = state.page >= totalPages;

  const unvotedCount = allPrepared.filter(
    (i) => !state.votes[i._key] && !(state.hideAvoid && i.evaluation?.in_avoid_zone),
  ).length;
  els.openTriageBtn.disabled = unvotedCount === 0;
  els.openTriageBtn.textContent =
    unvotedCount > 0 ? `⚡ Revisar fotos rápido (${unvotedCount})` : "⚡ Todo revisado";

  els.emptyState.hidden = pageItems.length > 0;
  els.listingsGrid.innerHTML = pageItems.map(renderCard).join("");
  updateVoteCounters();

  if (state.viewMode !== "cards") {
    ensureMapInitialized();
    renderMapLayers();
    renderMapDetailPanel();
    updateMapHint();
    if (!state.hasAutoFittedMap && withCoordsCount > 0 && leafletMap) {
      state.hasAutoFittedMap = true;
      fitMapToResults();
    }
  }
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
    ...(ev.alerts || [])
      .slice(0, 2)
      .map((a) =>
        String(a).includes("Zona a evitar")
          ? `<div class="insight-danger">${escapeHtml(a)}</div>`
          : `<div class="insight-alert">⚠ ${escapeHtml(a)}</div>`,
      ),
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
      ? `<button type="button" class="btn-link secondary" style="border:none;cursor:pointer" data-action="focus-map" data-key="${escapeHtml(item._key)}">🗺️ Ver en mapa</button>`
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
  const { allPrepared } = getFilteredListingsState();
  triageQueue = allPrepared.filter(
    (item) => !state.votes[item._key] && !(state.hideAvoid && item.evaluation?.in_avoid_zone),
  );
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

  if (action === "close-map-detail") {
    state.selectedMapKey = null;
    renderMapLayers();
    renderMapDetailPanel();
    return;
  }

  if (action === "select-top-map") {
    const firstWithCoords = state.lastFilteredItems.find((i) => i.latitude != null && i.longitude != null);
    if (firstWithCoords) {
      focusListingOnMap(firstWithCoords._key, { scroll: false });
    }
    return;
  }

  const key = target.dataset.key;
  const item = state.lastFilteredItems.find((i) => i._key === key) || state.allItems.find((i) => itemKey(i) === key);
  if (!item) return;

  if (action === "focus-map") {
    focusListingOnMap(itemKey(item), { scroll: true });
    return;
  }

  if (action === "select-thumb") {
    const idx = Number(target.dataset.idx || 0);
    const photos = getPhotos(item);
    const card = target.closest(".listing-card, .map-detail-card");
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

/* INTERACTIVE MAP EXPLORER & GEO AVOID ZONES */
async function loadAvoidZones() {
  try {
    const res = await fetch("/api/geo/avoid");
    if (!res.ok) return;
    const data = await res.json();
    state.avoidZones = {
      circles: data.circles || [],
      polygons: data.polygons || [],
      total: Number(data.total || 0),
    };
    els.geoBtnCount.textContent = formatInt(state.avoidZones.total);
    if (els.mapAvoidCount) els.mapAvoidCount.textContent = formatInt(state.avoidZones.total);
    els.geoSavedCount.textContent = formatInt(state.avoidZones.total);
    renderAvoidZonesList();
    renderMapLayers();
  } catch {
    // Mantiene la app funcionando incluso si el servidor no fue reiniciado aún.
  }
}

function setViewMode(mode, { initOnly = false } = {}) {
  state.viewMode = mode;
  for (const btn of els.viewModeTabs.querySelectorAll("button[data-view]")) {
    btn.classList.toggle("active", btn.dataset.view === mode);
  }
  const showMap = mode === "map" || mode === "both";
  const showCards = mode === "cards" || mode === "both";

  els.geoPanel.hidden = !showMap;
  els.listingsGrid.hidden = !showCards;
  if (els.pager) els.pager.hidden = !showCards;

  if (showMap) {
    requestAnimationFrame(() => {
      ensureMapInitialized();
      if (leafletMap) {
        leafletMap.invalidateSize(true);
        if (!initOnly) {
          renderMapLayers();
          renderMapDetailPanel();
          updateMapHint();
        }
      }
      setTimeout(() => {
        if (leafletMap) {
          leafletMap.invalidateSize(true);
          renderMapLayers();
        }
      }, 220);
    });
  }
}

function setMapMode(mode) {
  state.mapMode = mode;
  for (const btn of els.mapModeTabs.querySelectorAll("button[data-map-mode]")) {
    btn.classList.toggle("active", btn.dataset.mapMode === mode);
  }
  els.mapDetailPanel.hidden = mode !== "explore";
  els.geoAvoidTools.hidden = mode !== "avoid";
  els.geoMapEl.classList.toggle("drawing-mode", mode === "avoid");
  updateMapHint();
  renderDraftOnMap();
  if (mode === "explore") {
    renderMapDetailPanel();
  }
}

function updateMapHint() {
  if (state.mapMode === "avoid") {
    els.geoMapHint.textContent =
      state.geoMode === "circle"
        ? "Modo edición: hacé clic en el mapa para ubicar el centro de la zona a evitar."
        : "Modo edición: hacé clic en 3 o más puntos del mapa para trazar el polígono a evitar.";
    return;
  }
  const totalFiltered = state.lastFilteredItems.length;
  const onMap = state.lastFilteredItems.filter((i) => i.latitude != null && i.longitude != null).length;
  const missing = totalFiltered - onMap;
  const suffix = missing > 0 ? ` (${missing} sin coordenadas)` : "";
  els.geoMapHint.textContent = `Mostrando ${formatInt(onMap)} alquileres en el mapa${suffix} · Pasá el cursor por un precio para ver las barritas de evaluación o hacé clic para ver fotos y detalles.`;
}

function focusListingOnMap(key, { scroll = true } = {}) {
  if (state.viewMode === "cards") {
    setViewMode("both");
  }
  setMapMode("explore");
  state.selectedMapKey = key;
  renderMapLayers();
  renderMapDetailPanel();

  const item = state.lastFilteredItems.find((i) => i._key === key);
  if (item && item.latitude != null && item.longitude != null) {
    ensureMapInitialized();
    if (leafletMap) {
      setTimeout(() => {
        leafletMap.invalidateSize(true);
        leafletMap.setView([item.latitude, item.longitude], Math.max(leafletMap.getZoom(), 15), { animate: true });
      }, 120);
    }
  }
  if (scroll) {
    els.geoPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function fitMapToResults() {
  ensureMapInitialized();
  if (!leafletMap || typeof window.L === "undefined") return;
  const pts = state.lastFilteredItems
    .filter((i) => i.latitude != null && i.longitude != null)
    .map((i) => [i.latitude, i.longitude]);
  if (!pts.length) {
    leafletMap.setView([-34.9011, -56.1645], 13, { animate: true });
    return;
  }
  if (pts.length === 1) {
    leafletMap.setView(pts[0], 16, { animate: true });
    return;
  }
  leafletMap.fitBounds(window.L.latLngBounds(pts), { padding: [42, 42], maxZoom: 16 });
}

function ensureMapInitialized() {
  if (leafletMap) return;
  if (typeof window.L === "undefined") {
    els.geoMapHint.textContent = "No se pudo cargar Leaflet (/vendor/leaflet.js). Reiniciá el servidor local y recargá con Ctrl+F5.";
    return;
  }

  leafletMap = window.L.map(els.geoMapEl, { zoomControl: true }).setView([-34.9011, -56.1645], 13);

  const osmStreets = window.L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; OpenStreetMap contributors",
  });
  const esriSatellite = window.L.tileLayer(
    "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    {
      maxZoom: 19,
      attribution: "&copy; Esri World Imagery",
    },
  );
  osmStreets.addTo(leafletMap);
  window.L.control.layers({ "Calles (OSM)": osmStreets, "Satélite": esriSatellite }, null, { position: "topright" }).addTo(leafletMap);

  zonesLayer = window.L.layerGroup().addTo(leafletMap);
  draftLayer = window.L.layerGroup().addTo(leafletMap);
  listingsLayer = window.L.layerGroup().addTo(leafletMap);

  leafletMap.on("click", (e) => {
    if (state.mapMode !== "avoid") return;
    placeDraftPoint(e.latlng.lat, e.latlng.lng);
  });
}

function placeDraftPoint(rawLat, rawLon) {
  const lat = Number(Number(rawLat).toFixed(6));
  const lon = Number(Number(rawLon).toFixed(6));
  if (state.geoMode === "circle") {
    state.draftCircle = { lat, lon };
    els.geoLat.value = String(lat);
    els.geoLon.value = String(lon);
  } else {
    state.draftPolygonPts.push([lat, lon]);
    updatePolyCount();
  }
  renderDraftOnMap();
}

function formatShortPrice(item) {
  const amount = Number(item.price_amount);
  if (item.price_amount == null || Number.isNaN(amount)) return "Cons.";
  if (item.currency === "USD") {
    return `US$${Math.round(amount)}`;
  }
  if (amount >= 1000) {
    const k = amount / 1000;
    if (Math.abs(k - Math.round(k)) < 0.05) return `$${Math.round(k)}k`;
    return `$${k.toFixed(1).replace(/\.0$/, "")}k`;
  }
  return `$${Math.round(amount)}`;
}

function buildMiniScoreBar(label, value) {
  const num = Number(value ?? 5);
  const cls = num >= 7.8 ? "high" : num >= 5.8 ? "mid" : "low";
  const pct = Math.min(100, Math.max(6, num * 10));
  return `
    <div class="map-tip-bar">
      <div class="map-tip-bar-row"><span>${label}</span><strong>${num.toFixed(1)}</strong></div>
      <div class="map-tip-track"><div class="bar-fill ${cls}" style="width:${pct}%"></div></div>
    </div>
  `;
}

function buildMapHoverTooltip(item) {
  const ev = item.evaluation || {};
  const scores = ev.scores || {};
  const photos = getPhotos(item);
  const photo = photos[0];
  const mainPrice = formatPrice(item.price_amount, item.currency);
  const gcPart = item.common_expenses_amount
    ? `+ ${formatPrice(item.common_expenses_amount, item.common_expenses_currency || "UYU")} GC`
    : "GC s/d";
  const subParts = [gcPart];
  if (item.area_m2 != null) subParts.push(`${Math.round(item.area_m2)} m²`);
  if (item.condition) subParts.push(item.condition);
  else if (item.disposition) subParts.push(item.disposition);

  const footHtml = ev.in_avoid_zone
    ? `<div class="map-tip-foot danger">🚫 En zona a evitar</div>`
    : `<div class="map-tip-foot">Clic para ver fotos, pros y acciones</div>`;

  return `
    <div class="map-tip-card">
      <div class="map-tip-media">
        ${photo ? `<img src="${escapeHtml(photo)}" referrerpolicy="no-referrer" alt="" />` : ""}
        <div class="map-tip-badges">
          <span class="tier-badge ${ev.tier_tone || "mid"}">${escapeHtml(ev.tier_badge || "⚖️ Aceptable")}</span>
          <span class="match-pill ${matchTone(item._match)}">${item._match}%</span>
        </div>
      </div>
      <div class="map-tip-body">
        <div class="map-tip-head">
          <span class="map-tip-zone">${escapeHtml(item.neighborhood || "Montevideo")}</span>
          <span class="map-tip-price">${escapeHtml(mainPrice)}</span>
        </div>
        <div class="map-tip-sub">${escapeHtml(subParts.join(" · "))}</div>
        <div class="map-tip-bars">
          ${buildMiniScoreBar("✨ Estado", scores.estado)}
          ${buildMiniScoreBar("☀️ Luz", scores.luz)}
          ${buildMiniScoreBar("💸 Precio", scores.precio_barrio)}
          ${buildMiniScoreBar("🧾 Gastos", scores.gastos)}
        </div>
        ${footHtml}
      </div>
    </div>
  `;
}

function renderMapLayers() {
  if (!leafletMap || typeof window.L === "undefined") return;
  listingsLayer.clearLayers();
  zonesLayer.clearLayers();
  mapMarkersByKey = new Map();

  // Dibujar zonas a evitar guardadas (debajo de los pins)
  for (const c of state.avoidZones.circles) {
    window.L.circle([c.latitud, c.longitud], {
      radius: c.radio_m,
      color: "#be2e3e",
      weight: 2,
      fillColor: "#be2e3e",
      fillOpacity: 0.2,
    })
      .bindTooltip(`🚫 ${c.nombre} (${Math.round(c.radio_m)} m)${c.motivo ? ` — ${c.motivo}` : ""}`)
      .addTo(zonesLayer);
  }

  for (const p of state.avoidZones.polygons) {
    if (!p.coordinates_latlon?.length) continue;
    window.L.polygon(p.coordinates_latlon, {
      color: "#be2e3e",
      weight: 2,
      fillColor: "#be2e3e",
      fillOpacity: 0.22,
    })
      .bindTooltip(`🚫 ${p.nombre}${p.motivo ? ` — ${p.motivo}` : ""}`)
      .addTo(zonesLayer);
  }

  // Dibujar pins Opción B (etiqueta con precio + color de nivel) sincronizados con filtros activos
  for (const item of state.lastFilteredItems) {
    if (item.latitude == null || item.longitude == null) continue;
    const vote = state.votes[item._key];
    const inAvoid = Boolean(item.evaluation?.in_avoid_zone);
    const tier = item.evaluation?.tier || "aceptable";
    const isSelected = state.selectedMapKey === item._key;

    let pinCls = "pin-aceptable";
    let prefix = "";
    let baseZ = 100;

    if (inAvoid) {
      pinCls = "pin-avoid";
      prefix = "🚫 ";
      baseZ = 60;
    } else if (vote === "fav") {
      pinCls = "pin-fav";
      prefix = "❤️ ";
      baseZ = 500;
    } else if (tier === "optimo") {
      pinCls = "pin-optimo";
      baseZ = 300;
    } else if (tier === "bueno") {
      pinCls = "pin-bueno";
      baseZ = 200;
    } else if (tier === "revisar") {
      pinCls = "pin-revisar";
      baseZ = 50;
    }

    if (isSelected) {
      pinCls += " is-selected";
      baseZ = 1000;
    }

    const label = `${prefix}${formatShortPrice(item)}`;
    const icon = window.L.divIcon({
      className: "price-pin-icon",
      html: `<div class="price-pin ${pinCls}"><span>${escapeHtml(label)}</span></div>`,
      iconSize: null,
    });

    const marker = window.L.marker([item.latitude, item.longitude], {
      icon,
      zIndexOffset: baseZ,
    });

    marker.bindTooltip(buildMapHoverTooltip(item), {
      direction: "top",
      offset: [0, -34],
      opacity: 1,
      className: "map-preview-tooltip",
    });

    marker.on("mouseover", () => {
      marker.setZIndexOffset(1300);
    });
    marker.on("mouseout", () => {
      marker.setZIndexOffset(state.selectedMapKey === item._key ? 1000 : baseZ);
    });
    marker.on("click", (ev) => {
      window.L.DomEvent.stopPropagation(ev);
      if (state.mapMode === "avoid") {
        placeDraftPoint(ev.latlng.lat, ev.latlng.lng);
        return;
      }
      state.selectedMapKey = item._key;
      marker.closeTooltip();
      renderMapLayers();
      renderMapDetailPanel();
    });

    marker.addTo(listingsLayer);
    mapMarkersByKey.set(item._key, marker);
  }

  renderDraftOnMap();
}

function renderMapDetailPanel() {
  if (!els.mapDetailPanel) return;

  const selected = state.selectedMapKey
    ? state.lastFilteredItems.find((i) => i._key === state.selectedMapKey)
    : null;

  if (!selected) {
    const onMap = state.lastFilteredItems.filter((i) => i.latitude != null && i.longitude != null);
    const optimoCount = onMap.filter((i) => i.evaluation?.tier === "optimo").length;
    const buenoCount = onMap.filter((i) => i.evaluation?.tier === "bueno").length;
    const favCount = onMap.filter((i) => state.votes[i._key] === "fav").length;

    els.mapDetailPanel.innerHTML = `
      <div class="map-detail-empty">
        <h3>🧭 Explorador de alquileres</h3>
        <ul>
          <li><strong>Pasá el cursor</strong> por cualquier precio para ver la foto, GC y las 4 barritas de evaluación (verde / amarillo / rojo).</li>
          <li><strong>Hacé clic en un precio</strong> para abrir acá la galería completa, pros/alertas y marcar <strong>❤️ Favorita</strong> o <strong>✕ Descartar</strong>.</li>
          <li>Los filtros, prioridades y niveles de arriba actualizan el mapa en vivo.</li>
        </ul>
        <div class="map-quick-stats">
          <div class="map-quick-stat"><span>En el mapa</span><strong>${formatInt(onMap.length)}</strong></div>
          <div class="map-quick-stat"><span>🥇 Muy óptimo</span><strong>${formatInt(optimoCount)}</strong></div>
          <div class="map-quick-stat"><span>✓ Buena opción</span><strong>${formatInt(buenoCount)}</strong></div>
          <div class="map-quick-stat"><span>❤️ Favoritas</span><strong>${formatInt(favCount)}</strong></div>
        </div>
        ${
          onMap.length
            ? `<button type="button" class="btn btn-primary" data-action="select-top-map">⭐ Ver el mejor puntuado en el mapa</button>`
            : `<p class="muted" style="margin:0;font-size:13px">No hay inmuebles con ubicación para los filtros actuales.</p>`
        }
      </div>
    `;
    return;
  }

  const ev = selected.evaluation || {};
  const scores = ev.scores || {};
  const vote = state.votes[selected._key];
  const photos = getPhotos(selected);
  const mainPhoto = photos[0];
  const thumbs = photos.slice(0, 4);

  const mediaHtml = mainPhoto
    ? `
      <img class="main-photo" data-action="open-lb" data-key="${escapeHtml(selected._key)}" data-idx="0"
           src="${escapeHtml(mainPhoto)}" alt="${escapeHtml(selected.title || "Propiedad")}" referrerpolicy="no-referrer" />
      ${
        thumbs.length > 1
          ? `<div class="thumbs-strip">
               ${thumbs
                 .map(
                   (url, idx) =>
                     `<img src="${escapeHtml(url)}" class="${idx === 0 ? "active" : ""}" referrerpolicy="no-referrer"
                           data-action="select-thumb" data-key="${escapeHtml(selected._key)}" data-idx="${idx}" alt="Foto ${idx + 1}" />`,
                 )
                 .join("")}
             </div>`
          : ""
      }
      <button type="button" class="photo-count-btn" data-action="open-lb" data-key="${escapeHtml(selected._key)}" data-idx="0">
        🔍 ${photos.length} foto${photos.length === 1 ? "" : "s"}
      </button>
    `
    : `<div class="no-photo-placeholder">Sin fotos disponibles</div>`;

  const mainPrice = formatPrice(selected.price_amount, selected.currency);
  const gcText = selected.common_expenses_amount
    ? `+ ${formatPrice(selected.common_expenses_amount, selected.common_expenses_currency || "UYU")} GC`
    : "GC sin dato";
  const totalSub = ev.total_monthly_uyu
    ? `Total: $ ${formatInt(ev.total_monthly_uyu)}${ev.cost_per_m2_uyu ? ` · $${formatInt(ev.cost_per_m2_uyu)}/m²` : ""}`
    : "";

  const insightsHtml = [
    ...(ev.pros || []).slice(0, 3).map((p) => `<div class="insight-pro">✓ ${escapeHtml(p)}</div>`),
    ...(ev.alerts || [])
      .slice(0, 3)
      .map((a) =>
        String(a).includes("Zona a evitar")
          ? `<div class="insight-danger">${escapeHtml(a)}</div>`
          : `<div class="insight-alert">⚠ ${escapeHtml(a)}</div>`,
      ),
  ].join("");

  const detected = (ev.detected_amenities || []).slice(0, 6);
  const chipsHtml = detected.length
    ? `<div class="chips">${detected.map((a) => `<span class="chip">${escapeHtml(a)}</span>`).join("")}</div>`
    : "";

  const dupCount = Number(selected.duplicate_count || 1);
  const dupSources = selected.sources_present || [selected.source];
  const dupHtml =
    dupCount > 1
      ? `<div class="dup-strip">
           <strong>🔗 ${dupCount} avisos (${dupSources.length} portal${dupSources.length === 1 ? "" : "es"}):</strong>
           ${(selected.duplicates || [])
             .map(
               (d, idx) =>
                 `<a class="dup-link" href="${escapeHtml(d.url)}" target="_blank" rel="noreferrer">${escapeHtml(d.source)} #${idx + 1} (${escapeHtml(formatPrice(d.price_amount, d.currency))}) ↗</a>`,
             )
             .join("")}
         </div>`
      : "";

  const gmapsLink =
    selected.latitude != null && selected.longitude != null
      ? `<a class="btn-link secondary" href="https://www.google.com/maps?q=${selected.latitude},${selected.longitude}" target="_blank" rel="noreferrer">📍 Street</a>`
      : "";

  els.mapDetailPanel.innerHTML = `
    <article class="map-detail-card ${vote === "fav" ? "is-fav" : ""}">
      <div class="card-media">
        ${mediaHtml}
        <div class="media-badges-top">
          <span class="tier-badge ${ev.tier_tone || "mid"}">${escapeHtml(ev.tier_badge || "⚖️ Aceptable")}</span>
          <span class="match-pill ${matchTone(selected._match)}">${selected._match}% afinidad</span>
        </div>
        <button type="button" class="map-detail-close" data-action="close-map-detail" title="Cerrar detalle">✕</button>
      </div>
      <div class="card-body">
        <div class="card-header">
          <div>
            <div class="card-zone">${escapeHtml(selected.neighborhood || "Montevideo")} · ${escapeHtml(selected.source)}</div>
            <h3 class="card-title">${escapeHtml(selected.title || "Publicación sin título")}</h3>
            <div class="card-meta">${escapeHtml(buildMetaParts(selected).join(" · "))}</div>
          </div>
          <div class="price-box">
            <div class="price-main">${escapeHtml(mainPrice)}</div>
            <div class="price-extra ${selected.common_expenses_amount ? "ok" : "warn"}">${escapeHtml(gcText)}</div>
            ${totalSub ? `<div class="price-sub">${escapeHtml(totalSub)}</div>` : ""}
          </div>
        </div>

        <div class="scores-grid">
          ${renderBar("✨ Estado", scores.estado)}
          ${renderBar("☀️ Luz", scores.luz)}
          ${renderBar("💸 Precio", scores.precio_barrio)}
          ${renderBar("🧾 Gastos", scores.gastos)}
          ${renderBar("🛋️ Comod.", scores.comodidades)}
          ${renderBar("📐 $/m²", scores.precio_m2)}
        </div>

        ${insightsHtml ? `<div class="insights">${insightsHtml}</div>` : ""}
        ${chipsHtml}
        ${dupHtml}

        <div class="card-footer">
          <div class="vote-btns">
            <button type="button" class="vote-btn ${vote === "fav" ? "fav-active" : ""}" data-action="vote" data-vote="fav" data-key="${escapeHtml(selected._key)}">
              ${vote === "fav" ? "❤️ Favorita" : "🤍 Favorita"}
            </button>
            <button type="button" class="vote-btn ${vote === "disc" ? "disc-active" : ""}" data-action="vote" data-vote="disc" data-key="${escapeHtml(selected._key)}">
              ${vote === "disc" ? "↩ Restaurar" : "✕ Descartar"}
            </button>
          </div>
          <div class="link-btns">
            ${gmapsLink}
            <a class="btn-link primary" href="${escapeHtml(selected.url)}" target="_blank" rel="noreferrer">Abrir aviso ↗</a>
          </div>
        </div>
      </div>
    </article>
  `;
}

function renderDraftOnMap() {
  if (!draftLayer || typeof window.L === "undefined") return;
  draftLayer.clearLayers();
  if (state.mapMode !== "avoid") return;

  if (state.geoMode === "circle" && state.draftCircle) {
    const { lat, lon } = state.draftCircle;
    const radius = Number(els.geoRadius.value || 400);
    window.L.circle([lat, lon], {
      radius,
      color: "#d96b43",
      weight: 2,
      dashArray: "6 4",
      fillColor: "#d96b43",
      fillOpacity: 0.22,
    }).addTo(draftLayer);
    window.L.circleMarker([lat, lon], { radius: 5, color: "#d96b43", fillColor: "#fff", fillOpacity: 1 }).addTo(draftLayer);
  }

  if (state.geoMode === "polygon" && state.draftPolygonPts.length > 0) {
    for (const pt of state.draftPolygonPts) {
      window.L.circleMarker(pt, { radius: 4, color: "#d96b43", fillColor: "#fff", fillOpacity: 1 }).addTo(draftLayer);
    }
    if (state.draftPolygonPts.length >= 3) {
      window.L.polygon(state.draftPolygonPts, {
        color: "#d96b43",
        weight: 2,
        dashArray: "6 4",
        fillColor: "#d96b43",
        fillOpacity: 0.2,
      }).addTo(draftLayer);
    } else if (state.draftPolygonPts.length === 2) {
      window.L.polyline(state.draftPolygonPts, { color: "#d96b43", weight: 2, dashArray: "6 4" }).addTo(draftLayer);
    }
  }
}

function updatePolyCount() {
  els.geoPolyCount.textContent = `Puntos marcados: ${state.draftPolygonPts.length} (mínimo 3 clics en el mapa)`;
}

function renderAvoidZonesList() {
  const all = [
    ...state.avoidZones.circles.map((c) => ({
      kind: "circle",
      nombre: c.nombre,
      meta: `Círculo · ${Math.round(c.radio_m)} m${c.motivo ? ` · ${c.motivo}` : ""}`,
    })),
    ...state.avoidZones.polygons.map((p) => ({
      kind: "polygon",
      nombre: p.nombre,
      meta: `Polígono · ${p.coordinates_latlon?.length || 0} pts${p.motivo ? ` · ${p.motivo}` : ""}`,
    })),
  ];

  els.geoZonesList.innerHTML = all.length
    ? all
        .map(
          (z) => `
          <li class="geo-zone-item">
            <div>
              <strong>🚫 ${escapeHtml(z.nombre)}</strong>
              <div class="geo-zone-meta">${escapeHtml(z.meta)}</div>
            </div>
            <button type="button" class="btn btn-danger-ghost btn-sm"
                    data-del-geo-kind="${escapeHtml(z.kind)}" data-del-geo-name="${escapeHtml(z.nombre)}">✕</button>
          </li>
        `,
        )
        .join("")
    : `<li class="muted">Todavía no cargaste zonas a evitar.</li>`;
}

async function handleSaveAvoidZone(event) {
  event.preventDefault();
  const nombre = els.geoName.value.trim();
  const motivo = els.geoReason.value.trim();
  if (!nombre) return;

  let payload;
  if (state.geoMode === "circle") {
    const lat = Number(els.geoLat.value);
    const lon = Number(els.geoLon.value);
    if (!els.geoLat.value || !els.geoLon.value || Number.isNaN(lat) || Number.isNaN(lon)) {
      els.geoStatus.textContent = "Hacé clic en el mapa (o ingresá latitud y longitud) primero.";
      els.geoStatus.className = "status-line error";
      return;
    }
    payload = {
      kind: "circle",
      nombre,
      latitud: lat,
      longitud: lon,
      radio_m: Number(els.geoRadius.value || 400),
      peso: 10,
      motivo,
    };
  } else {
    if (state.draftPolygonPts.length < 3) {
      els.geoStatus.textContent = "Marcá al menos 3 puntos en el mapa para formar un polígono.";
      els.geoStatus.className = "status-line error";
      return;
    }
    payload = {
      kind: "polygon",
      nombre,
      points: state.draftPolygonPts,
      peso: 10,
      motivo,
    };
  }

  try {
    const res = await fetch("/api/geo/avoid", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo guardar la zona.");

    els.geoName.value = "";
    els.geoReason.value = "";
    state.draftCircle = null;
    state.draftPolygonPts = [];
    updatePolyCount();
    els.geoStatus.textContent = `Zona "${nombre}" guardada en configs/geo/.`;
    els.geoStatus.className = "status-line ok";
    await loadAvoidZones();
    await loadListings();
  } catch (err) {
    els.geoStatus.textContent = err.message;
    els.geoStatus.className = "status-line error";
  }
}

async function handleDeleteAvoidZoneClick(event) {
  const btn = event.target.closest("button[data-del-geo-kind]");
  if (!btn) return;
  const kind = btn.dataset.delGeoKind;
  const nombre = btn.dataset.delGeoName;
  try {
    const res = await fetch("/api/geo/avoid/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind, nombre }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo eliminar la zona.");
    els.geoStatus.textContent = `Zona "${nombre}" eliminada.`;
    els.geoStatus.className = "status-line ok";
    await loadAvoidZones();
    await loadListings();
  } catch (err) {
    els.geoStatus.textContent = err.message;
    els.geoStatus.className = "status-line error";
  }
}
