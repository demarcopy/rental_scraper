const PAGE_SIZE = 24;
const VOTES_STORAGE_KEY = "montevideo_rentals_votes_v2";
const NOTES_STORAGE_KEY = "montevideo_rentals_notes_v1";
const PRESETS_STORAGE_KEY = "montevideo_rentals_filter_presets_v1";
const FAV_LISTS_STORAGE_KEY = "montevideo_rentals_fav_lists_v1";
const AI_CRITERIA_STORAGE_KEY = "montevideo_rentals_ai_criteria_v1";
const DEFAULT_AI_CRITERIA =
  "Evaluá exigente para vivir cómodo en Montevideo:\n" +
  "1) Cocina y baño: ¿modernos/reciclados o viejos/gastados? (valorá buena mesada, muebles, mampara en ducha).\n" +
  "2) Luminosidad real: ¿entra luz natural de verdad por ventanas amplias o se ve interior/oscuro/pozo de aire?\n" +
  "3) Estado general y amplitud: pintura, pisos, aberturas, distribución real (espacio cómodo para cama y escritorio).\n" +
  "4) Red flags visuales: humedad, cables a la vista, baño/cocina de época sin reciclar, fotos engañosas o solo renders.";
const DEFAULT_FAV_LISTS = ["Favoritas", "Para visitar", "Finalistas"];

const DEFAULT_SEED_PRESET = {
  name: "Mi búsqueda base (GC ≤4k · AA + Terraza)",
  is_default: true,
  activePrefs: ["good_condition", "bright", "best_price", "low_expenses", "terrace"],
  filters: {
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
  },
  extraFilters: {
    minPrice: "",
    maxGc: "4000",
    minArea: "",
    maxArea: "",
    condition: "",
    disposition: "",
    minYear: "",
    excludeNeigh: "",
    maxPoiM: "",
    minEstado: "",
    minLuz: "",
    minMatch: "",
    minPhotos: "5",
    guarantees: [],
    amenities: ["Aire acond.", "Terraza / Balcón"],
    onlyNew: false,
    onlyPriceDrop: false,
    onlyWithGc: false,
    noAlerts: false,
    onlyWithCoords: true,
    multiPortal: false,
  },
};

const CONTACT_STATUSES = [
  ["por_contactar", "📌 Por contactar"],
  ["contactado", "💬 Contactado"],
  ["visita_agendada", "📅 Visita agendada"],
  ["visitado", "✅ Visitado"],
  ["descartado_visita", "❌ Descartado tras visita"],
];

const state = {
  activeStep: "explore", // "sources" | "geo" | "explore" | "favorites"
  setupMode: "avoid", // "avoid" | "poi" (Step 2)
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
  selectedMapKey: null,
  lastFilteredItems: [],
  hasAutoFittedMap: false,
  hasInitializedStep: false,
  dedupStats: null,
  avoidZones: { circles: [], polygons: [], total: 0 },
  pois: [],
  draftPoi: null, // { lat, lon }
  geoMode: "circle",
  draftCircle: null, // { lat, lon }
  draftPolygonPts: [], // [[lat, lon], ...]
  page: 1,
  allItems: [],
  searches: [],
  sources: [],
  activePrefs: new Set(["good_condition", "bright", "best_price", "low_expenses"]),
  votes: loadVotes(), // { "source:external_id": "fav" | "disc" }
  notes: loadNotes(), // { "source:external_id": { status, note, list } }
  favLists: loadFavLists(),
  activeFavList: "", // "" = todas (Paso 4)
  exploreFavList: "", // "" = todas (Paso 3 cuando tier === "favs")
  filterPresets: [],
  activePresetName: null,
  aiStatus: { configured: false, model: "gemini-2.5-flash", key_source: null, default_criteria: DEFAULT_AI_CRITERIA },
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
    maxPoiM: "",
    minEstado: "",
    minLuz: "",
    minMatch: "",
    minPhotos: "",
    guarantees: new Set(),
    amenities: new Set(),
    onlyNew: false,
    onlyPriceDrop: false,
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

// Explore map (Paso 3)
let leafletMap = null;
let listingsLayer = null;
let zonesLayer = null;
let poisLayer = null;
let mapMarkersByKey = new Map();

// Setup map (Paso 2: zonas a evitar + puntos clave)
let setupMap = null;
let setupBgListingsLayer = null;
let setupZonesLayer = null;
let setupPoisLayer = null;
let setupDraftLayer = null;

const els = {
  statTotal: document.querySelector("#stat-total"),
  statNeighborhoods: document.querySelector("#stat-neighborhoods"),
  statSnapshots: document.querySelector("#stat-snapshots"),
  favCounter: document.querySelector("#fav-counter"),
  heroStatListings: document.querySelector("#hero-stat-listings"),
  heroFavBtn: document.querySelector("#hero-fav-btn"),
  heroGeoBtn: document.querySelector("#hero-geo-btn"),
  heroGeoCount: document.querySelector("#hero-geo-count"),
  stepperTabs: document.querySelector("#stepper-tabs"),
  stepSources: document.querySelector("#step-sources"),
  stepGeo: document.querySelector("#step-geo"),
  stepExplore: document.querySelector("#step-explore"),
  stepFavorites: document.querySelector("#step-favorites"),
  stepGeoMeta: document.querySelector("#step-geo-meta"),
  stepExploreMeta: document.querySelector("#step-explore-meta"),
  stepFavBadge: document.querySelector("#step-fav-badge"),
  exploreGeoCount: document.querySelector("#explore-geo-count"),
  runMaxPages: document.querySelector("#run-max-pages"),
  runAllBtn: document.querySelector("#run-all-btn"),
  runStatus: document.querySelector("#run-status"),
  searchesCards: document.querySelector("#searches-cards"),
  toggleNewProfileBtn: document.querySelector("#toggle-new-profile-btn"),
  cancelNewProfileBtn: document.querySelector("#cancel-new-profile-btn"),
  newProfileForm: document.querySelector("#new-profile-form"),
  npName: document.querySelector("#np-name"),
  npSourcesChecks: document.querySelector("#np-sources-checks"),
  npType: document.querySelector("#np-type"),
  npBedrooms: document.querySelector("#np-bedrooms"),
  npNeighborhood: document.querySelector("#np-neighborhood"),
  npMaxPrice: document.querySelector("#np-max-price"),
  npExcludeNeigh: document.querySelector("#np-exclude-neigh"),
  npMaxPages: document.querySelector("#np-max-pages"),
  clearDbBtn: document.querySelector("#clear-db-btn"),
  togglePrefsBtn: document.querySelector("#toggle-prefs-btn"),
  prefsActiveCount: document.querySelector("#prefs-active-count"),
  prefsArrow: document.querySelector("#prefs-arrow"),
  prefsDrawer: document.querySelector("#prefs-drawer"),
  prefChips: document.querySelector("#pref-chips"),
  resetPrefsBtn: document.querySelector("#reset-prefs-btn"),
  filterPresetsList: document.querySelector("#filter-presets-list"),
  toggleSavePresetBtn: document.querySelector("#toggle-save-preset-btn"),
  savePresetForm: document.querySelector("#save-preset-form"),
  presetNameInput: document.querySelector("#preset-name-input"),
  presetDefaultCheck: document.querySelector("#preset-default-check"),
  cancelSavePresetBtn: document.querySelector("#cancel-save-preset-btn"),
  tierTabs: document.querySelector("#tier-tabs"),
  exploreFavListsBar: document.querySelector("#explore-fav-lists-bar"),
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
  efMaxPoiM: document.querySelector("#ef-max-poi-m"),
  efMinEstado: document.querySelector("#ef-min-estado"),
  efMinLuz: document.querySelector("#ef-min-luz"),
  efMinMatch: document.querySelector("#ef-min-match"),
  efMinPhotos: document.querySelector("#ef-min-photos"),
  efGuarantees: document.querySelector("#ef-guarantees"),
  efAmenities: document.querySelector("#ef-amenities"),
  efOnlyNew: document.querySelector("#ef-only-new"),
  efOnlyPriceDrop: document.querySelector("#ef-only-price-drop"),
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
  geoPanel: document.querySelector("#geo-panel"),
  setupModeTabs: document.querySelector("#setup-mode-tabs"),
  setupFitBtn: document.querySelector("#setup-fit-btn"),
  setupMapEl: document.querySelector("#setup-map"),
  setupMapHint: document.querySelector("#setup-map-hint"),
  mapPoiCount: document.querySelector("#map-poi-count"),
  mapAvoidCount: document.querySelector("#map-avoid-count"),
  mapFitBtn: document.querySelector("#map-fit-btn"),
  mapDetailPanel: document.querySelector("#map-detail-panel"),
  geoPoiTools: document.querySelector("#geo-poi-tools"),
  poiForm: document.querySelector("#poi-form"),
  poiName: document.querySelector("#poi-name"),
  poiCategory: document.querySelector("#poi-category"),
  poiLat: document.querySelector("#poi-lat"),
  poiLon: document.querySelector("#poi-lon"),
  poiNotes: document.querySelector("#poi-notes"),
  poiSaveBtn: document.querySelector("#poi-save-btn"),
  poiStatus: document.querySelector("#poi-status"),
  poiSavedCount: document.querySelector("#poi-saved-count"),
  poiList: document.querySelector("#poi-list"),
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
  openExportFilteredBtn: document.querySelector("#open-export-filtered-btn"),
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
  compareTitle: document.querySelector("#compare-title"),
  compareBody: document.querySelector("#compare-body"),
  toggleNewFavListBtn: document.querySelector("#toggle-new-fav-list-btn"),
  newFavListForm: document.querySelector("#new-fav-list-form"),
  newFavListInput: document.querySelector("#new-fav-list-input"),
  cancelNewFavListBtn: document.querySelector("#cancel-new-fav-list-btn"),
  favListsTabs: document.querySelector("#fav-lists-tabs"),
  exportAiPanel: document.querySelector("#export-ai-panel"),
  exportTabs: document.querySelector("#export-tabs"),
  aiReviewsCount: document.querySelector("#ai-reviews-count"),
  exportTabAudit: document.querySelector("#export-tab-audit"),
  exportTabExport: document.querySelector("#export-tab-export"),
  exportTabImport: document.querySelector("#export-tab-import"),
  aiStatusBanner: document.querySelector("#ai-status-banner"),
  aiCriteriaInput: document.querySelector("#ai-criteria-input"),
  aiResetCriteriaBtn: document.querySelector("#ai-reset-criteria-btn"),
  aiSkipExisting: document.querySelector("#ai-skip-existing"),
  aiMaxPhotos: document.querySelector("#ai-max-photos"),
  runAiAuditBtn: document.querySelector("#run-ai-audit-btn"),
  aiAuditStatus: document.querySelector("#ai-audit-status"),
  expLabelFavList: document.querySelector("#exp-label-fav-list"),
  expCountFavList: document.querySelector("#exp-count-fav-list"),
  expCountFavs: document.querySelector("#exp-count-favs"),
  expCountFiltered: document.querySelector("#exp-count-filtered"),
  expDownloadPhotos: document.querySelector("#exp-download-photos"),
  expMaxPhotos: document.querySelector("#exp-max-photos"),
  runExportBtn: document.querySelector("#run-export-btn"),
  exportStatus: document.querySelector("#export-status"),
  exportResultBox: document.querySelector("#export-result-box"),
  aiImportTextarea: document.querySelector("#ai-import-textarea"),
  importAiBtn: document.querySelector("#import-ai-btn"),
  clearAiBtn: document.querySelector("#clear-ai-btn"),
  aiImportStatus: document.querySelector("#ai-import-status"),
};

let searchDebounce = null;
let extraFilterDebounce = null;

init();

async function init() {
  bindEvents();
  updateVoteCounters();
  updatePrefsCount();
  setViewMode(state.viewMode, { initOnly: true });
  setSetupMode(state.setupMode);
  await loadConfig();
  await Promise.all([loadAvoidZones(), loadPois(), loadFilterPresets(), loadAiStatus()]);
  const defaultPreset = state.filterPresets.find((p) => p.is_default);
  if (defaultPreset) {
    applyFilterPreset(defaultPreset, { reload: false });
  }
  await refreshAll();
  const initialStep = state.allItems.length > 0 ? "explore" : "sources";
  state.hasInitializedStep = true;
  setActiveStep(initialStep, { scroll: false });
}

function setActiveStep(step, { scroll = true } = {}) {
  state.activeStep = step;
  for (const btn of els.stepperTabs.querySelectorAll("button[data-step]")) {
    btn.classList.toggle("active", btn.dataset.step === step);
  }
  els.stepSources.hidden = step !== "sources";
  els.stepGeo.hidden = step !== "geo";
  els.stepExplore.hidden = step !== "explore";
  els.stepFavorites.hidden = step !== "favorites";

  if (step === "geo") {
    requestAnimationFrame(() => {
      ensureSetupMapInitialized();
      if (setupMap) {
        setupMap.invalidateSize(true);
        renderSetupMapLayers();
      }
      setTimeout(() => {
        if (setupMap) {
          setupMap.invalidateSize(true);
          renderSetupMapLayers();
        }
      }, 200);
    });
  } else if (step === "explore" && state.viewMode !== "cards") {
    requestAnimationFrame(() => {
      ensureMapInitialized();
      if (leafletMap) {
        leafletMap.invalidateSize(true);
        renderMapLayers();
        renderMapDetailPanel();
      }
      setTimeout(() => {
        if (leafletMap) {
          leafletMap.invalidateSize(true);
          renderMapLayers();
        }
      }, 200);
    });
  } else if (step === "favorites") {
    renderFavoritesStep();
  }

  if (scroll) {
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
}

function updatePrefsCount() {
  if (els.prefsActiveCount) {
    els.prefsActiveCount.textContent = String(state.activePrefs.size);
  }
}

function updateGeoBadges() {
  const totalGeo = state.avoidZones.total + state.pois.length;
  if (els.exploreGeoCount) els.exploreGeoCount.textContent = formatInt(totalGeo);
  if (els.stepGeoMeta) {
    els.stepGeoMeta.textContent = `${state.avoidZones.total} evitar · ${state.pois.length} clave`;
  }
}

function bindEvents() {
  els.stepperTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-step]");
    if (!btn) return;
    setActiveStep(btn.dataset.step);
  });

  document.body.addEventListener("click", (event) => {
    const gotoBtn = event.target.closest("[data-goto-step]");
    if (!gotoBtn) return;
    setActiveStep(gotoBtn.dataset.gotoStep);
  });

  els.heroStatListings?.addEventListener("click", () => setActiveStep("explore"));
  els.heroFavBtn?.addEventListener("click", () => setActiveStep("favorites"));
  els.heroGeoBtn?.addEventListener("click", () => {
    setActiveStep("explore", { scroll: false });
    if (state.viewMode === "cards") setViewMode("map");
    els.geoPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  });

  els.runAllBtn.addEventListener("click", handleRunAll);
  els.clearDbBtn.addEventListener("click", handleClearDb);
  els.searchesCards.addEventListener("click", handleSearchCardClick);

  els.toggleNewProfileBtn.addEventListener("click", () => {
    els.newProfileForm.hidden = !els.newProfileForm.hidden;
    if (!els.newProfileForm.hidden) els.npName.focus();
  });
  els.cancelNewProfileBtn.addEventListener("click", () => {
    els.newProfileForm.hidden = true;
  });
  els.newProfileForm.addEventListener("submit", handleSaveProfile);

  els.togglePrefsBtn.addEventListener("click", () => {
    const willOpen = els.prefsDrawer.hidden;
    els.prefsDrawer.hidden = !willOpen;
    els.togglePrefsBtn.setAttribute("aria-expanded", String(willOpen));
    els.prefsArrow.textContent = willOpen ? "▴" : "▾";
  });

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
    updatePrefsCount();
    state.page = 1;
    renderCurrentListings();
  });

  els.resetPrefsBtn.addEventListener("click", () => {
    state.activePrefs.clear();
    for (const btn of els.prefChips.querySelectorAll(".pref-chip")) {
      btn.classList.remove("active");
    }
    updatePrefsCount();
    state.page = 1;
    renderCurrentListings();
  });

  els.tierTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-tier]");
    if (!btn) return;
    state.tier = btn.dataset.tier;
    if (state.tier !== "favs") state.exploreFavList = "";
    state.page = 1;
    for (const tab of els.tierTabs.querySelectorAll(".tier-btn")) {
      tab.classList.toggle("active", tab === btn);
    }
    renderCurrentListings();
  });

  els.exploreFavListsBar.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-explore-fav-list]");
    if (!btn) return;
    state.exploreFavList = btn.dataset.exploreFavList;
    state.page = 1;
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

  els.setupModeTabs.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-setup-mode]");
    if (!btn) return;
    setSetupMode(btn.dataset.setupMode);
  });

  els.setupFitBtn.addEventListener("click", () => {
    ensureSetupMapInitialized();
    if (setupMap) setupMap.setView([-34.9011, -56.1645], 12, { animate: true });
  });

  els.mapFitBtn.addEventListener("click", fitMapToResults);

  els.openExportFilteredBtn.addEventListener("click", () => {
    setActiveStep("favorites", { scroll: false });
    const radio = els.exportAiPanel.querySelector('input[name="export-scope"][value="filtered"]');
    if (radio) radio.checked = true;
    els.exportAiPanel.scrollIntoView({ behavior: "smooth", block: "start" });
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
    updateSetupMapHint();
    renderSetupDraftOnMap();
  });

  els.geoRadius.addEventListener("input", () => {
    els.geoRadiusLabel.textContent = `${els.geoRadius.value} m`;
    renderSetupDraftOnMap();
  });

  for (const coordInput of [els.geoLat, els.geoLon]) {
    coordInput.addEventListener("change", () => {
      const lat = Number(els.geoLat.value);
      const lon = Number(els.geoLon.value);
      if (!Number.isNaN(lat) && !Number.isNaN(lon) && els.geoLat.value && els.geoLon.value) {
        state.draftCircle = { lat, lon };
        renderSetupDraftOnMap();
      }
    });
  }

  els.geoPolyUndo.addEventListener("click", () => {
    state.draftPolygonPts.pop();
    updatePolyCount();
    renderSetupDraftOnMap();
  });

  els.geoPolyClear.addEventListener("click", () => {
    state.draftPolygonPts = [];
    updatePolyCount();
    renderSetupDraftOnMap();
  });

  els.geoForm.addEventListener("submit", handleSaveAvoidZone);
  els.geoZonesList.addEventListener("click", handleDeleteAvoidZoneClick);

  els.poiForm.addEventListener("submit", handleSavePoi);
  els.poiList.addEventListener("click", handleDeletePoiClick);
  for (const coordInput of [els.poiLat, els.poiLon]) {
    coordInput.addEventListener("change", () => {
      const lat = Number(els.poiLat.value);
      const lon = Number(els.poiLon.value);
      if (!Number.isNaN(lat) && !Number.isNaN(lon) && els.poiLat.value && els.poiLon.value) {
        state.draftPoi = { lat, lon };
        renderSetupDraftOnMap();
      }
    });
  }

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
    [els.efMaxPoiM, "maxPoiM"],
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

  els.efGuarantees.addEventListener("click", (event) => {
    const btn = event.target.closest("button[data-guarantee]");
    if (!btn) return;
    const label = btn.dataset.guarantee;
    if (state.extraFilters.guarantees.has(label)) {
      state.extraFilters.guarantees.delete(label);
      btn.classList.remove("active");
    } else {
      state.extraFilters.guarantees.add(label);
      btn.classList.add("active");
    }
    state.page = 1;
    updateExtraFiltersBadge();
    renderCurrentListings();
  });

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
    [els.efOnlyNew, "onlyNew"],
    [els.efOnlyPriceDrop, "onlyPriceDrop"],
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

  els.toggleSavePresetBtn.addEventListener("click", () => {
    els.savePresetForm.hidden = !els.savePresetForm.hidden;
    if (!els.savePresetForm.hidden) {
      els.presetNameInput.value = state.activePresetName || "";
      const existing = state.filterPresets.find((p) => p.name === state.activePresetName);
      els.presetDefaultCheck.checked = Boolean(existing?.is_default);
      els.presetNameInput.focus();
    }
  });
  els.cancelSavePresetBtn.addEventListener("click", () => {
    els.savePresetForm.hidden = true;
  });
  els.savePresetForm.addEventListener("submit", handleSaveFilterPreset);
  els.filterPresetsList.addEventListener("click", handlePresetBarClick);

  els.clearExtraFiltersBtn.addEventListener("click", () => {
    state.activePresetName = null;
    clearExtraFilters();
    renderFilterPresetsList();
    state.page = 1;
    renderCurrentListings();
  });

  els.resetFiltersBtn.addEventListener("click", async () => {
    state.activePresetName = null;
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
    renderFilterPresetsList();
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
  els.listingsGrid.addEventListener("change", handleNoteChange);
  els.listingsGrid.addEventListener("input", handleNoteInput);
  els.mapDetailPanel.addEventListener("change", handleNoteChange);
  els.mapDetailPanel.addEventListener("input", handleNoteInput);

  // Paso 4: Listas de favoritas + Export & AI visual review inline panel + inline Favorites comparator
  els.toggleNewFavListBtn.addEventListener("click", () => {
    els.newFavListForm.hidden = !els.newFavListForm.hidden;
    if (!els.newFavListForm.hidden) els.newFavListInput.focus();
  });
  els.cancelNewFavListBtn.addEventListener("click", () => {
    els.newFavListForm.hidden = true;
  });
  els.newFavListForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const name = els.newFavListInput.value.trim();
    if (!name) return;
    addFavList(name);
    state.activeFavList = name;
    els.newFavListInput.value = "";
    els.newFavListForm.hidden = true;
    renderFavoritesStep();
    renderCurrentListings();
  });
  els.favListsTabs.addEventListener("click", (event) => {
    const delBtn = event.target.closest("button[data-fav-list-del]");
    if (delBtn) {
      deleteFavList(delBtn.dataset.favListDel);
      renderFavoritesStep();
      renderCurrentListings();
      return;
    }
    const selBtn = event.target.closest("button[data-fav-list-select]");
    if (selBtn) {
      state.activeFavList = selBtn.dataset.favListSelect;
      renderFavoritesStep();
    }
  });

  els.exportTabs.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-export-tab]");
    if (!btn) return;
    const tab = btn.dataset.exportTab;
    for (const b of els.exportTabs.querySelectorAll("button[data-export-tab]")) {
      b.classList.toggle("active", b === btn);
    }
    els.exportTabAudit.hidden = tab !== "audit";
    els.exportTabExport.hidden = tab !== "export";
    els.exportTabImport.hidden = tab !== "import";
  });
  els.runAiAuditBtn.addEventListener("click", handleRunAiAudit);
  els.aiCriteriaInput.addEventListener("input", () => {
    localStorage.setItem(AI_CRITERIA_STORAGE_KEY, els.aiCriteriaInput.value);
  });
  els.aiResetCriteriaBtn.addEventListener("click", () => {
    const def = state.aiStatus.default_criteria || "";
    els.aiCriteriaInput.value = def;
    localStorage.setItem(AI_CRITERIA_STORAGE_KEY, def);
  });
  els.runExportBtn.addEventListener("click", handleRunExport);
  els.importAiBtn.addEventListener("click", handleImportAiReviews);
  els.clearAiBtn.addEventListener("click", handleClearAiReviews);
  els.compareBody.addEventListener("change", handleNoteChange);
  els.compareBody.addEventListener("input", handleNoteInput);
  els.compareBody.addEventListener("click", (e) => {
    const focusBtn = e.target.closest("[data-compare-focus]");
    if (focusBtn) {
      setActiveStep("explore", { scroll: false });
      focusListingOnMap(focusBtn.dataset.compareFocus, { scroll: true });
      return;
    }
    const unfavBtn = e.target.closest("[data-compare-unfav]");
    if (unfavBtn) {
      const key = unfavBtn.dataset.compareUnfav;
      const item = state.allItems.find((i) => itemKey(i) === key);
      if (item) {
        applyClusterVote(item, null);
        saveVotes(state.votes);
        renderCurrentListings();
        renderFavoritesStep();
      }
      return;
    }
    handleCardClick(e);
  });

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

async function loadConfig() {
  const res = await fetch("/api/config");
  const data = await res.json();
  state.searches = data.searches || [];
  state.sources = data.sources || [];

  els.npSourcesChecks.innerHTML = state.sources
    .map(
      (s) => `
      <label class="dedupe-toggle">
        <input type="checkbox" name="np-source-check" value="${escapeHtml(s.name)}" checked />
        <span>${escapeHtml(s.name)}</span>
      </label>
    `,
    )
    .join("");

  const enabledAvailable = state.searches.filter((s) => s.available && s.enabled);
  els.runAllBtn.disabled = enabledAvailable.length === 0;
  els.runAllBtn.textContent = `🔄 Actualizar activas (${enabledAvailable.length})`;
  renderSearchesCards();
}

function renderSearchesCards() {
  if (!els.searchesCards) return;
  if (!state.searches.length) {
    els.searchesCards.innerHTML = `<p class="muted">No hay búsquedas configuradas todavía. Hacé clic en "+ Nueva búsqueda".</p>`;
    return;
  }

  els.searchesCards.innerHTML = state.searches
    .map((profile) => {
      const chips = [];
      const f = profile.filters || {};
      const p = profile.params || {};
      if (f.property_types?.length) chips.push(f.property_types.join(", "));
      if (f.bedrooms_min != null || f.bedrooms_max != null) {
        const lbl =
          f.bedrooms_min === f.bedrooms_max
            ? Number(f.bedrooms_min) === 0
              ? "Monoambiente"
              : `${f.bedrooms_min} dorm.`
            : `${f.bedrooms_min ?? 0}–${f.bedrooms_max ?? "+"} dorm.`;
        chips.push(lbl);
      }
      if (f.max_price_uyu != null) chips.push(`Hasta $ ${formatInt(f.max_price_uyu)}`);
      if (f.neighborhoods?.length) {
        chips.push(f.neighborhoods.length > 3 ? `${f.neighborhoods.length} barrios` : f.neighborhoods.join(", "));
      } else if (p.neighborhood) {
        chips.push(p.neighborhood);
      }
      if (p.max_pages) chips.push(`máx. ${p.max_pages} págs.`);

      return `
        <article class="search-card ${profile.enabled ? "is-enabled" : ""}">
          <div class="search-card-head">
            <div>
              <strong>${escapeHtml(profile.name)}</strong>
              <div class="geo-zone-meta">Portal: <strong>${escapeHtml(profile.source)}</strong></div>
            </div>
            <button type="button"
                    class="search-status-pill ${profile.enabled ? "on" : "off"}"
                    data-toggle-search="${escapeHtml(profile.name)}"
                    data-next-enabled="${profile.enabled ? "0" : "1"}"
                    title="${profile.enabled ? "Clic para pausar (no correrá con Actualizar activas)" : "Clic para activar (correrá con Actualizar activas)"}">
              ${profile.enabled ? "✓ Activa" : "⏸ Pausada"}
            </button>
          </div>
          <div class="chips">${chips.map((c) => `<span class="chip chip-accent">${escapeHtml(c)}</span>`).join("")}</div>
          <div class="search-card-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-run-search="${escapeHtml(profile.name)}" ${profile.available ? "" : "disabled"}>
              ▶ Correr solo esta
            </button>
            <button type="button" class="btn btn-danger-ghost btn-sm" data-del-search="${escapeHtml(profile.name)}" title="Eliminar búsqueda">🗑️</button>
          </div>
        </article>
      `;
    })
    .join("");
}

async function handleSearchCardClick(event) {
  const toggleBtn = event.target.closest("button[data-toggle-search]");
  if (toggleBtn) {
    const name = toggleBtn.dataset.toggleSearch;
    const enabled = toggleBtn.dataset.nextEnabled === "1";
    try {
      const res = await fetch("/api/profiles/toggle", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, enabled }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "No se pudo actualizar el estado.");
      await loadConfig();
      setStatus(`Búsqueda "${name}" ${enabled ? "activada" : "pausada"}.`, "ok");
    } catch (err) {
      setStatus(err.message, "error");
    }
    return;
  }
  const runBtn = event.target.closest("button[data-run-search]");
  if (runBtn) {
    await runSingleSearch(runBtn.dataset.runSearch);
    return;
  }
  const delBtn = event.target.closest("button[data-del-search]");
  if (delBtn) {
    const name = delBtn.dataset.delSearch;
    if (!confirm(`¿Eliminar la búsqueda "${name}" de configs/searches.yaml?`)) return;
    try {
      const res = await fetch("/api/profiles/delete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "No se pudo eliminar.");
      await loadConfig();
      setStatus(`Búsqueda "${name}" eliminada.`, "ok");
    } catch (err) {
      setStatus(err.message, "error");
    }
  }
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
  params.set("limit", "500");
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
  els.efMaxPoiM.value = "";
  els.efMinEstado.value = "";
  els.efMinLuz.value = "";
  els.efMinMatch.value = "";
  els.efMinPhotos.value = "";
  els.efOnlyNew.checked = false;
  els.efOnlyPriceDrop.checked = false;
  els.efOnlyWithGc.checked = false;
  els.efNoAlerts.checked = false;
  els.efOnlyWithCoords.checked = false;
  els.efMultiPortal.checked = false;
  for (const btn of els.efGuarantees.querySelectorAll("button[data-guarantee]")) {
    btn.classList.remove("active");
  }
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
    "maxPoiM",
    "minEstado",
    "minLuz",
    "minMatch",
    "minPhotos",
  ]) {
    if (ef[k] !== "" && ef[k] != null) count += 1;
  }
  count += ef.guarantees.size;
  count += ef.amenities.size;
  if (ef.onlyNew) count += 1;
  if (ef.onlyPriceDrop) count += 1;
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
  if (ef.maxPoiM !== "") {
    if (ev.nearest_poi_m == null || Number(ev.nearest_poi_m) > Number(ef.maxPoiM)) return false;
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
  if (ef.guarantees.size > 0) {
    const presentG = new Set((ev.guarantees || []).map((g) => String(g)));
    let matchedAny = false;
    for (const g of ef.guarantees) {
      if (presentG.has(g)) {
        matchedAny = true;
        break;
      }
    }
    if (!matchedAny) return false;
  }
  if (ef.amenities.size > 0) {
    const present = new Set((ev.detected_amenities || []).map((a) => String(a)));
    for (const req of ef.amenities) {
      if (!present.has(req)) return false;
    }
  }
  if (ef.onlyNew && !ev.is_new) {
    return false;
  }
  if (ef.onlyPriceDrop && !(Number(ev.price_drop_uyu || 0) > 0)) {
    return false;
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
  } else if (state.sort === "ai_desc") {
    items.sort((a, b) => (b.ai_review?.visual_score ?? -1) - (a.ai_review?.visual_score ?? -1) || b._match - a._match);
  } else if (state.sort === "score") {
    items.sort((a, b) => (b.evaluation?.overall_score || 0) - (a.evaluation?.overall_score || 0));
  } else if (state.sort === "price_asc") {
    items.sort((a, b) => (a.evaluation?.total_monthly_uyu ?? 1e12) - (b.evaluation?.total_monthly_uyu ?? 1e12));
  } else if (state.sort === "price_desc") {
    items.sort((a, b) => (b.evaluation?.total_monthly_uyu ?? -1) - (a.evaluation?.total_monthly_uyu ?? -1));
  } else if (state.sort === "area_desc") {
    items.sort((a, b) => (b.area_m2 ?? -1) - (a.area_m2 ?? -1));
  } else if (state.sort === "poi_asc") {
    items.sort((a, b) => (a.evaluation?.nearest_poi_m ?? 1e12) - (b.evaluation?.nearest_poi_m ?? 1e12));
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
    items = allPrepared.filter(
      (item) =>
        state.votes[item._key] === "fav"
        && (!state.exploreFavList || getItemFavList(item._key) === state.exploreFavList),
    );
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
  if (els.stepExploreMeta) els.stepExploreMeta.textContent = `${formatInt(items.length)} activos`;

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
  renderExploreFavListsBar(allPrepared);
  updateVoteCounters();

  if (state.activeStep === "explore" && state.viewMode !== "cards") {
    ensureMapInitialized();
    renderMapLayers();
    renderMapDetailPanel();
    updateMapHint();
    if (!state.hasAutoFittedMap && withCoordsCount > 0 && leafletMap) {
      state.hasAutoFittedMap = true;
      fitMapToResults();
    }
  }
  if (state.activeStep === "geo" && setupMap) {
    renderSetupMapLayers();
  }
  if (state.activeStep === "favorites") {
    renderFavoritesStep();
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

        ${renderOpportunityBadges(ev)}
        <div class="scores-grid">
          ${renderBar("✨ Estado & Calidad", scores.estado)}
          ${renderBar("☀️ Luz & Disposición", scores.luz)}
          ${renderBar("💸 Precio justo", scores.precio_barrio)}
          ${renderBar("🧾 Gastos comunes", scores.gastos)}
          ${renderBar("🛋️ Comodidades", scores.comodidades)}
          ${renderBar("📐 Precio / m²", scores.precio_m2)}
        </div>

        ${renderPoiStripHtml(ev)}
        ${renderGuaranteesHtml(ev)}
        ${renderAiReviewHtml(item)}
        ${insightsHtml ? `<div class="insights">${insightsHtml}</div>` : ""}
        ${chipsHtml}
        ${dupHtml}
        ${vote === "fav" ? renderFavTrackerHtml(item) : ""}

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

function renderOpportunityBadges(ev) {
  const badges = [];
  if (ev.is_new) {
    badges.push(`<span class="opp-badge is-new">🆕 Nuevo</span>`);
  }
  if (ev.price_drop_uyu && Number(ev.price_drop_uyu) > 0) {
    const pct = ev.price_drop_pct ? ` (-${Math.round(Number(ev.price_drop_pct))}%)` : "";
    badges.push(`<span class="opp-badge is-drop">📉 Bajó $ ${formatInt(ev.price_drop_uyu)}${pct}</span>`);
  }
  return badges.length ? `<div class="opp-badges">${badges.join("")}</div>` : "";
}

function renderGuaranteesHtml(ev) {
  const list = ev.guarantees || [];
  if (!list.length) return "";
  return `
    <div class="guarantees-strip">
      <strong>🛡️ Garantías:</strong>
      ${list.map((g) => `<span class="chip-guarantee">${escapeHtml(g)}</span>`).join("")}
    </div>
  `;
}

function renderPoiStripHtml(ev) {
  const pois = (ev.poi_distances || []).slice(0, 2);
  if (!pois.length) return "";
  return `
    <div class="poi-strip">
      ${pois
        .map((p) => {
          const distLabel = p.distance_m >= 1000 ? `${p.distance_km} km` : `${p.distance_m} m`;
          return `<span class="poi-chip">⭐ ${escapeHtml(p.nombre)}: ${distLabel} (~${p.walk_min} min a pie)</span>`;
        })
        .join("")}
    </div>
  `;
}

function loadFavLists() {
  try {
    const raw = JSON.parse(localStorage.getItem(FAV_LISTS_STORAGE_KEY) || "null");
    if (Array.isArray(raw) && raw.length) {
      const cleaned = raw.map((x) => String(x || "").trim()).filter(Boolean);
      if (!cleaned.includes("Favoritas")) cleaned.unshift("Favoritas");
      return Array.from(new Set(cleaned));
    }
  } catch {
    // fallback
  }
  return [...DEFAULT_FAV_LISTS];
}

function saveFavLists() {
  localStorage.setItem(FAV_LISTS_STORAGE_KEY, JSON.stringify(state.favLists));
}

function addFavList(rawName) {
  const name = String(rawName || "").trim();
  if (!name) return null;
  const existing = state.favLists.find((l) => l.toLowerCase() === name.toLowerCase());
  if (existing) return existing;
  state.favLists.push(name);
  saveFavLists();
  return name;
}

function deleteFavList(name) {
  if (!name || name === "Favoritas") return;
  state.favLists = state.favLists.filter((l) => l !== name);
  for (const [k, entry] of Object.entries(state.notes)) {
    if (entry && entry.list === name) {
      state.notes[k] = { ...entry, list: "Favoritas" };
    }
  }
  if (state.activeFavList === name) state.activeFavList = "";
  if (state.exploreFavList === name) state.exploreFavList = "";
  saveFavLists();
  saveNotes(state.notes);
}

function getItemFavList(key) {
  const assigned = state.notes[key]?.list;
  if (assigned && state.favLists.includes(assigned)) return assigned;
  return "Favoritas";
}

function renderExploreFavListsBar(allPrepared) {
  if (!els.exploreFavListsBar) return;
  if (state.tier !== "favs") {
    els.exploreFavListsBar.hidden = true;
    return;
  }
  const favItems = allPrepared.filter((i) => state.votes[i._key] === "fav");
  const counts = {};
  for (const name of state.favLists) counts[name] = 0;
  for (const i of favItems) {
    const l = getItemFavList(i._key);
    counts[l] = (counts[l] || 0) + 1;
  }
  els.exploreFavListsBar.hidden = false;
  els.exploreFavListsBar.innerHTML = `
    <span class="presets-label">📁 Lista en mapa y tarjetas:</span>
    <span class="fav-list-pill ${state.exploreFavList === "" ? "active" : ""}">
      <button type="button" class="fav-list-pill-btn" data-explore-fav-list="">Todas <span class="tier-count">${favItems.length}</span></button>
    </span>
    ${state.favLists
      .map(
        (name) => `
      <span class="fav-list-pill ${state.exploreFavList === name ? "active" : ""}">
        <button type="button" class="fav-list-pill-btn" data-explore-fav-list="${escapeHtml(name)}">📁 ${escapeHtml(name)} <span class="tier-count">${counts[name] || 0}</span></button>
      </span>
    `,
      )
      .join("")}
  `;
}

function getItemNote(key) {
  return state.notes[key] || { status: "por_contactar", note: "", list: "Favoritas" };
}

function renderAiReviewHtml(item) {
  const ai = item.ai_review;
  if (!ai || ai.visual_score == null) return "";
  const rec = String(ai.recommendation || "").toLowerCase();
  const recLabel = rec === "visitar" ? "✅ Visitar" : rec === "descartar" ? "✕ Descartar" : "⚖️ Duda";
  const subParts = [];
  if (ai.kitchen_bath != null) subParts.push(`Cocina/Baño ${Number(ai.kitchen_bath).toFixed(1)}`);
  if (ai.natural_light != null) subParts.push(`Luz real ${Number(ai.natural_light).toFixed(1)}`);
  if (ai.condition_visual != null) subParts.push(`Estado ${Number(ai.condition_visual).toFixed(1)}`);
  const flags = (ai.red_flags || [])
    .slice(0, 3)
    .map((f) => `<div class="ai-red-flags">⚠ ${escapeHtml(f)}</div>`)
    .join("");
  return `
    <div class="ai-review-box">
      <div class="ai-review-head">
        <strong>🤖 Visual IA: ${Number(ai.visual_score).toFixed(1)}/10</strong>
        <span class="ai-rec-pill ${escapeHtml(rec || "duda")}">${recLabel}</span>
      </div>
      ${subParts.length ? `<div class="ai-subscores">${escapeHtml(subParts.join(" · "))}</div>` : ""}
      ${ai.verdict ? `<div>${escapeHtml(ai.verdict)}</div>` : ""}
      ${flags}
    </div>
  `;
}

function buildWhatsappInquiry(item) {
  const price = formatPrice(item.price_amount, item.currency);
  const gc = item.common_expenses_amount
    ? ` (+ ${formatPrice(item.common_expenses_amount, item.common_expenses_currency || "UYU")} GC)`
    : "";
  return `Hola! Vi el apartamento en ${item.neighborhood || "Montevideo"} publicado a ${price}${gc}: ${item.url}. ¿Sigue disponible? ¿Qué garantías aceptan y se podría coordinar visita?`;
}

function renderFavTrackerHtml(item) {
  const entry = getItemNote(item._key);
  const currentList = getItemFavList(item._key);
  return `
    <div class="fav-tracker">
      <div class="fav-tracker-row">
        <select data-note-list="1" data-key="${escapeHtml(item._key)}" aria-label="Lista de favoritas">
          ${state.favLists
            .map((name) => `<option value="${escapeHtml(name)}" ${currentList === name ? "selected" : ""}>📁 ${escapeHtml(name)}</option>`)
            .join("")}
          <option value="__new__">+ Nueva lista...</option>
        </select>
        <select data-note-status="1" data-key="${escapeHtml(item._key)}" aria-label="Estado del contacto">
          ${CONTACT_STATUSES.map(
            ([val, label]) => `<option value="${val}" ${entry.status === val ? "selected" : ""}>${label}</option>`,
          ).join("")}
        </select>
        <input type="text" data-note-text="1" data-key="${escapeHtml(item._key)}"
               value="${escapeHtml(entry.note || "")}"
               placeholder="Nota personal: ej. escribí por WhatsApp, pide Porto..." />
        <button type="button" class="btn-wa-copy" data-action="copy-wa" data-key="${escapeHtml(item._key)}" title="Copiar mensaje de consulta para WhatsApp">💬 Copiar consulta</button>
      </div>
    </div>
  `;
}

function handleNoteChange(event) {
  const listSel = event.target.closest("select[data-note-list]");
  if (listSel) {
    const key = listSel.dataset.key;
    const item = state.allItems.find((i) => itemKey(i) === key);
    if (!item) return;
    let chosen = listSel.value;
    if (chosen === "__new__") {
      const created = prompt("Nombre de la nueva lista de favoritas (ej. Cerca de Facu, Visitar sábado):");
      if (!created || !created.trim()) {
        listSel.value = getItemFavList(key);
        return;
      }
      chosen = addFavList(created.trim());
    }
    applyClusterNote(item, { list: chosen });
    saveNotes(state.notes);
    renderCurrentListings();
    if (state.activeStep === "favorites") renderFavoritesStep();
    return;
  }

  const sel = event.target.closest("select[data-note-status]");
  if (!sel) return;
  const key = sel.dataset.key;
  const item = state.allItems.find((i) => itemKey(i) === key);
  if (!item) return;
  applyClusterNote(item, { status: sel.value });
  saveNotes(state.notes);
}

function handleNoteInput(event) {
  const inp = event.target.closest("input[data-note-text]");
  if (!inp) return;
  const key = inp.dataset.key;
  const item = state.allItems.find((i) => itemKey(i) === key);
  if (!item) return;
  applyClusterNote(item, { note: inp.value });
  saveNotes(state.notes);
}

function applyClusterNote(item, patch) {
  const keys = [itemKey(item)];
  for (const dup of item.duplicates || []) {
    if (dup.source && dup.external_id) {
      keys.push(`${dup.source}:${dup.external_id}`);
    }
  }
  const base = getItemNote(keys[0]);
  const updated = { ...base, ...patch };
  for (const k of keys) {
    state.notes[k] = updated;
  }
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

  if (action === "copy-wa") {
    const text = buildWhatsappInquiry(item);
    navigator.clipboard?.writeText(text).catch(() => {});
    const prev = target.textContent;
    target.textContent = "✓ Copiado";
    setTimeout(() => {
      target.textContent = prev;
    }, 1500);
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
    if (!currentlySame && voteType === "fav" && !state.notes[key]?.list) {
      const targetList = state.exploreFavList || state.activeFavList || "Favoritas";
      applyClusterNote(item, { list: targetList });
      saveNotes(state.notes);
    }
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
  const baseName = els.npName.value.trim();
  const checkedSources = Array.from(
    els.npSourcesChecks.querySelectorAll('input[name="np-source-check"]:checked'),
  ).map((el) => el.value);

  if (!baseName) return;
  if (!checkedSources.length) {
    setStatus("Elegí al menos un portal (InfoCasas, Gallito o CasasWeb).", "error");
    return;
  }

  try {
    const created = [];
    for (const source of checkedSources) {
      const profileName = checkedSources.length === 1 ? baseName : `${baseName}_${source}`;
      const payload = {
        name: profileName,
        source,
        property_type: els.npType.value,
        bedrooms: els.npBedrooms.value === "" ? null : Number(els.npBedrooms.value),
        neighborhood: els.npNeighborhood.value.trim(),
        max_price_uyu: els.npMaxPrice.value === "" ? null : Number(els.npMaxPrice.value),
        exclude_neighborhoods: els.npExcludeNeigh.value,
        max_pages: Number(els.npMaxPages.value || 5),
        enabled: true,
      };
      const res = await fetch("/api/profiles", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || `No se pudo guardar ${profileName}.`);
      created.push(profileName);
    }

    els.newProfileForm.reset();
    els.newProfileForm.hidden = true;
    await loadConfig();
    setStatus(`Guardada${created.length > 1 ? "s" : ""}: ${created.join(", ")}.`, "ok");
  } catch (err) {
    setStatus(err.message, "error");
  }
}

async function runSingleSearch(search) {
  if (!search) return;
  const maxPages = Number(els.runMaxPages.value || 5);
  setStatus(`Actualizando "${search}" (hasta ${maxPages} páginas)...`, "");
  els.runAllBtn.disabled = true;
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
      `OK run #${data.run_id} (${search}): ${data.summaries_found} encontrados, ${data.filtered_out} filtrados, ${data.listings_inserted} nuevos, ${data.listings_updated} actualizados, ${data.errors_count} errores.`,
      "ok",
    );
    state.page = 1;
    await refreshAll();
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    els.runAllBtn.disabled = false;
    els.clearDbBtn.disabled = false;
  }
}

async function handleRunAll() {
  const maxPages = Number(els.runMaxPages.value || 5);
  setStatus(`Actualizando TODOS los portales activos (hasta ${maxPages} págs. c/u)...`, "");
  els.runAllBtn.disabled = true;
  els.clearDbBtn.disabled = true;

  try {
    const res = await fetch("/api/runs/all", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ max_pages: maxPages }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Falló la corrida masiva.");

    setStatus(
      `OK (${data.profiles_run} búsquedas): ${data.summaries_found} encontrados, ${data.filtered_out} filtrados, ${data.listings_inserted} nuevos, ${data.listings_updated} actualizados, ${data.errors_count} errores.`,
      "ok",
    );
    state.page = 1;
    await refreshAll();
  } catch (err) {
    setStatus(err.message, "error");
  } finally {
    els.runAllBtn.disabled = false;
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
  const activeFavItems = state.allItems.filter((i) => state.votes[itemKey(i)] === "fav");
  const favCount = activeFavItems.length;
  els.favCounter.textContent = `❤️ ${favCount}`;
  if (els.stepFavBadge) els.stepFavBadge.textContent = String(favCount);
  if (els.expCountFavs) els.expCountFavs.textContent = formatInt(favCount);
  if (els.expCountFiltered) els.expCountFiltered.textContent = formatInt(Math.min((state.lastFilteredItems || []).length, 45));
  if (els.aiReviewsCount) {
    const aiCnt = state.allItems.filter((i) => i.ai_review && i.ai_review.visual_score != null).length;
    els.aiReviewsCount.textContent = formatInt(aiCnt);
  }
}

function loadNotes() {
  try {
    return JSON.parse(localStorage.getItem(NOTES_STORAGE_KEY) || "{}");
  } catch {
    return {};
  }
}

function saveNotes(notes) {
  localStorage.setItem(NOTES_STORAGE_KEY, JSON.stringify(notes));
}

function renderFavoritesStep() {
  const allFavs = getSortedPreparedItems().filter((i) => state.votes[i._key] === "fav");
  const listCounts = {};
  for (const name of state.favLists) listCounts[name] = 0;
  for (const item of allFavs) {
    const l = getItemFavList(item._key);
    listCounts[l] = (listCounts[l] || 0) + 1;
  }

  if (els.favListsTabs) {
    els.favListsTabs.innerHTML = `
      <span class="fav-list-pill ${state.activeFavList === "" ? "active" : ""}">
        <button type="button" class="fav-list-pill-btn" data-fav-list-select="">
          ❤️ Todas <span class="tier-count">${allFavs.length}</span>
        </button>
      </span>
      ${state.favLists
        .map(
          (name) => `
        <span class="fav-list-pill ${state.activeFavList === name ? "active" : ""}">
          <button type="button" class="fav-list-pill-btn" data-fav-list-select="${escapeHtml(name)}">
            📁 ${escapeHtml(name)} <span class="tier-count">${listCounts[name] || 0}</span>
          </button>
          ${name !== "Favoritas" ? `<button type="button" class="fav-list-del-btn" data-fav-list-del="${escapeHtml(name)}" title="Eliminar lista (los avisos vuelven a Favoritas)">✕</button>` : ""}
        </span>
      `,
        )
        .join("")}
    `;
  }

  const favs = state.activeFavList
    ? allFavs.filter((i) => getItemFavList(i._key) === state.activeFavList)
    : allFavs;

  const listLabel = state.activeFavList ? `Lista "${state.activeFavList}"` : "Todas las favoritas";
  els.compareTitle.textContent = `❤️ Paso 4 · ${listLabel} (${favs.length})`;
  if (els.expLabelFavList) {
    els.expLabelFavList.innerHTML = `📁 ${escapeHtml(listLabel)} (<span id="exp-count-fav-list">${formatInt(favs.length)}</span>)`;
  }
  updateVoteCounters();

  if (!favs.length) {
    const emptyMsg = allFavs.length
      ? `No hay propiedades en la lista <strong>"${escapeHtml(state.activeFavList)}"</strong> todavía. Podés mover cualquier favorita acá usando el selector <strong>📁 Lista</strong>.`
      : `Todavía no marcaste ninguna propiedad como <strong>❤️ Favorita</strong>.`;
    els.compareBody.innerHTML = `
      <div class="empty-state" style="padding:28px 18px">
        <p style="margin:0 0 12px">${emptyMsg}</p>
        <div class="header-actions" style="justify-content:center;flex-wrap:wrap">
          <button type="button" class="btn btn-primary btn-sm" data-goto-step="explore">🔍 Ir a Explorar avisos</button>
        </div>
        <p class="panel-sub" style="margin:12px 0 0">Tip: igual podés usar el bloque de abajo para exportar <strong>Resultados filtrados actuales</strong> y que la IA te ayude a elegir.</p>
      </div>
    `;
    const filtRadio = els.exportAiPanel?.querySelector('input[name="export-scope"][value="filtered"]');
    if (filtRadio && !allFavs.length) filtRadio.checked = true;
    return;
  }

  const totals = favs.map((i) => i.evaluation?.total_monthly_uyu).filter((v) => v != null);
  const minTotal = totals.length ? Math.min(...totals) : null;
  const m2Costs = favs.map((i) => i.evaluation?.cost_per_m2_uyu).filter((v) => v != null);
  const minM2 = m2Costs.length ? Math.min(...m2Costs) : null;
  const maxMatch = Math.max(...favs.map((i) => i._match || 0));

  const headerCells = favs
    .map((item) => {
      const photo = getPhotos(item)[0];
      const ev = item.evaluation || {};
      return `
        <th>
          ${photo ? `<img class="compare-photo" src="${escapeHtml(photo)}" referrerpolicy="no-referrer" alt="" />` : ""}
          <div class="card-zone">${escapeHtml(item.neighborhood || "Montevideo")} · ${escapeHtml(item.source)}</div>
          <div style="font-size:13.5px;color:var(--navy);line-height:1.25;margin-bottom:4px">${escapeHtml(item.title || "Sin título")}</div>
          <span class="tier-badge ${ev.tier_tone || "mid"}" style="font-size:11px;padding:3px 8px">${escapeHtml(ev.tier_badge || "")}</span>
        </th>
      `;
    })
    .join("");

  const row = (label, fn) => `<tr><td>${label}</td>${favs.map(fn).join("")}</tr>`;

  els.compareBody.innerHTML = `
    <table class="compare-table">
      <thead>
        <tr>
          <th>Propiedad</th>
          ${headerCells}
        </tr>
      </thead>
      <tbody>
        ${row("🎯 Afinidad", (i) => `<td class="${i._match === maxMatch ? "compare-best" : ""}">${i._match}% (Base ${i.evaluation?.overall_score || 0}/100)</td>`)}
        ${row("💸 Alquiler + GC", (i) => {
          const ev = i.evaluation || {};
          const gc = i.common_expenses_amount ? `+ ${formatPrice(i.common_expenses_amount, i.common_expenses_currency || "UYU")} GC` : "GC s/d";
          const isBest = minTotal != null && ev.total_monthly_uyu === minTotal;
          return `<td class="${isBest ? "compare-best" : ""}"><strong>${escapeHtml(formatPrice(i.price_amount, i.currency))}</strong><br/><span class="muted">${escapeHtml(gc)}</span>${ev.total_monthly_uyu ? `<br/>Total: $ ${formatInt(ev.total_monthly_uyu)}` : ""}</td>`;
        })}
        ${row("📐 Superficie y $/m²", (i) => {
          const ev = i.evaluation || {};
          const isBest = minM2 != null && ev.cost_per_m2_uyu === minM2;
          return `<td class="${isBest ? "compare-best" : ""}">${i.area_m2 ? `${Math.round(i.area_m2)} m²` : "s/d"}${ev.cost_per_m2_uyu ? `<br/>$${formatInt(ev.cost_per_m2_uyu)}/m²` : ""}</td>`;
        })}
        ${row("✨ Evaluación", (i) => {
          const s = i.evaluation?.scores || {};
          return `<td>Estado: <strong>${(s.estado ?? 5).toFixed(1)}</strong> · Luz: <strong>${(s.luz ?? 5).toFixed(1)}</strong><br/>Precio: <strong>${(s.precio_barrio ?? 5).toFixed(1)}</strong> · Gastos: <strong>${(s.gastos ?? 5).toFixed(1)}</strong></td>`;
        })}
        ${row("🤖 Visual IA", (i) => {
          const ai = i.ai_review;
          if (!ai || ai.visual_score == null) return `<td><span class="muted">Sin evaluar</span></td>`;
          return `<td><strong>${Number(ai.visual_score).toFixed(1)}/10</strong> (${escapeHtml(ai.recommendation || "")})${ai.verdict ? `<div style="font-size:12px;margin-top:3px">${escapeHtml(ai.verdict)}</div>` : ""}</td>`;
        })}
        ${row("🛡️ Garantías", (i) => {
          const g = i.evaluation?.guarantees || [];
          return `<td>${g.length ? g.map((x) => `<span class="chip-guarantee">${escapeHtml(x)}</span>`).join(" ") : '<span class="muted">No especificadas</span>'}</td>`;
        })}
        ${row("⭐ Puntos clave", (i) => {
          const pois = (i.evaluation?.poi_distances || []).slice(0, 3);
          return `<td>${
            pois.length
              ? pois.map((p) => `<div>⭐ ${escapeHtml(p.nombre)}: <strong>${p.distance_m >= 1000 ? `${p.distance_km} km` : `${p.distance_m} m`}</strong> (~${p.walk_min} min)</div>`).join("")
              : '<span class="muted">Sin puntos clave cargados</span>'
          }</td>`;
        })}
        ${row("📝 Seguimiento", (i) => `<td>${renderFavTrackerHtml(i)}</td>`)}
        ${row("🔗 Acciones", (i) => `
          <td>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              ${i.latitude != null ? `<button type="button" class="btn btn-secondary btn-sm" data-compare-focus="${escapeHtml(i._key)}">🗺️ Ver en mapa</button>` : ""}
              <a class="btn-link primary" href="${escapeHtml(i.url)}" target="_blank" rel="noreferrer">Abrir aviso ↗</a>
              <button type="button" class="btn btn-danger-ghost btn-sm" data-compare-unfav="${escapeHtml(i._key)}" title="Quitar de favoritas">✕ Quitar</button>
            </div>
          </td>
        `)}
      </tbody>
    </table>
  `;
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

/* INTERACTIVE MAP EXPLORER (PASO 3) & SETUP MAP (PASO 2) */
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
    if (els.mapAvoidCount) els.mapAvoidCount.textContent = formatInt(state.avoidZones.total);
    if (els.geoSavedCount) els.geoSavedCount.textContent = formatInt(state.avoidZones.total);
    updateGeoBadges();
    renderAvoidZonesList();
    renderMapLayers();
    renderSetupMapLayers();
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

  if (showMap && !initOnly && state.activeStep === "explore") {
    requestAnimationFrame(() => {
      ensureMapInitialized();
      if (leafletMap) {
        leafletMap.invalidateSize(true);
        renderMapLayers();
        renderMapDetailPanel();
        updateMapHint();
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

function setSetupMode(mode) {
  state.setupMode = mode;
  for (const btn of els.setupModeTabs.querySelectorAll("button[data-setup-mode]")) {
    btn.classList.toggle("active", btn.dataset.setupMode === mode);
  }
  els.geoAvoidTools.hidden = mode !== "avoid";
  els.geoPoiTools.hidden = mode !== "poi";
  updateSetupMapHint();
  renderSetupDraftOnMap();
}

function updateSetupMapHint() {
  if (!els.setupMapHint) return;
  if (state.setupMode === "poi") {
    els.setupMapHint.textContent = "Hacé clic en el mapa para ubicar tu trabajo, facultad, rambla o referencia clave.";
    return;
  }
  els.setupMapHint.textContent =
    state.geoMode === "circle"
      ? "Hacé clic en el mapa para ubicar el centro de la zona a evitar."
      : "Hacé clic en 3 o más puntos del mapa para trazar el polígono a evitar.";
}

function updateMapHint() {
  if (!els.geoMapHint) return;
  const totalFiltered = state.lastFilteredItems.length;
  const onMap = state.lastFilteredItems.filter((i) => i.latitude != null && i.longitude != null).length;
  const missing = totalFiltered - onMap;
  const suffix = missing > 0 ? ` (${missing} sin coordenadas)` : "";
  els.geoMapHint.textContent = `Mostrando ${formatInt(onMap)} alquileres en el mapa${suffix} · Pasá el cursor por un precio para ver las barritas de evaluación o hacé clic para ver fotos y detalles.`;
}

function focusListingOnMap(key, { scroll = true } = {}) {
  if (state.activeStep !== "explore") {
    setActiveStep("explore", { scroll: false });
  }
  if (state.viewMode === "cards") {
    setViewMode("both");
  }
  state.selectedMapKey = key;
  ensureMapInitialized();
  renderMapLayers();
  renderMapDetailPanel();

  const item = state.lastFilteredItems.find((i) => i._key === key);
  if (item && item.latitude != null && item.longitude != null && leafletMap) {
    setTimeout(() => {
      leafletMap.invalidateSize(true);
      leafletMap.setView([item.latitude, item.longitude], Math.max(leafletMap.getZoom(), 15), { animate: true });
    }, 120);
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

function _createBaseLeafletMap(containerEl) {
  const map = window.L.map(containerEl, { zoomControl: true }).setView([-34.9011, -56.1645], 13);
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
  osmStreets.addTo(map);
  window.L.control.layers({ "Calles (OSM)": osmStreets, "Satélite": esriSatellite }, null, { position: "topright" }).addTo(map);
  return map;
}

function ensureMapInitialized() {
  if (leafletMap) return;
  if (typeof window.L === "undefined") {
    els.geoMapHint.textContent = "No se pudo cargar Leaflet (/vendor/leaflet.js). Reiniciá el servidor local y recargá con Ctrl+F5.";
    return;
  }
  leafletMap = _createBaseLeafletMap(els.geoMapEl);
  zonesLayer = window.L.layerGroup().addTo(leafletMap);
  poisLayer = window.L.layerGroup().addTo(leafletMap);
  listingsLayer = window.L.layerGroup().addTo(leafletMap);
}

function ensureSetupMapInitialized() {
  if (setupMap) return;
  if (typeof window.L === "undefined") {
    els.setupMapHint.textContent = "No se pudo cargar Leaflet (/vendor/leaflet.js). Reiniciá el servidor local y recargá con Ctrl+F5.";
    return;
  }
  setupMap = _createBaseLeafletMap(els.setupMapEl);
  setupBgListingsLayer = window.L.layerGroup().addTo(setupMap);
  setupZonesLayer = window.L.layerGroup().addTo(setupMap);
  setupPoisLayer = window.L.layerGroup().addTo(setupMap);
  setupDraftLayer = window.L.layerGroup().addTo(setupMap);

  setupMap.on("click", (e) => {
    if (state.setupMode === "poi") {
      placeDraftPoi(e.latlng.lat, e.latlng.lng);
    } else {
      placeDraftPoint(e.latlng.lat, e.latlng.lng);
    }
  });
}

function placeDraftPoi(rawLat, rawLon) {
  const lat = Number(Number(rawLat).toFixed(6));
  const lon = Number(Number(rawLon).toFixed(6));
  state.draftPoi = { lat, lon };
  els.poiLat.value = String(lat);
  els.poiLon.value = String(lon);
  renderSetupDraftOnMap();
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
  renderSetupDraftOnMap();
}

function drawAvoidAndPoiLayers(targetZonesLayer, targetPoisLayer) {
  targetZonesLayer.clearLayers();
  targetPoisLayer.clearLayers();

  for (const c of state.avoidZones.circles) {
    window.L.circle([c.latitud, c.longitud], {
      radius: c.radio_m,
      color: "#be2e3e",
      weight: 2,
      fillColor: "#be2e3e",
      fillOpacity: 0.2,
    })
      .bindTooltip(`🚫 ${c.nombre} (${Math.round(c.radio_m)} m)${c.motivo ? ` — ${c.motivo}` : ""}`)
      .addTo(targetZonesLayer);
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
      .addTo(targetZonesLayer);
  }

  for (const poi of state.pois) {
    window.L.circle([poi.latitud, poi.longitud], {
      radius: 1000,
      color: "#c98a12",
      weight: 1.5,
      dashArray: "5 5",
      fillColor: "#e5ad31",
      fillOpacity: 0.06,
      interactive: false,
    }).addTo(targetPoisLayer);

    const poiIcon = window.L.divIcon({
      className: "price-pin-icon",
      html: `<div class="poi-pin">⭐ ${escapeHtml(poi.nombre)}</div>`,
      iconSize: null,
    });
    window.L.marker([poi.latitud, poi.longitud], { icon: poiIcon, zIndexOffset: 900 })
      .bindTooltip(`⭐ ${poi.nombre} (${poi.categoria})${poi.notas ? ` — ${poi.notas}` : ""}`)
      .addTo(targetPoisLayer);
  }
}

function renderSetupMapLayers() {
  if (!setupMap || typeof window.L === "undefined") return;
  setupBgListingsLayer.clearLayers();
  for (const item of state.allItems) {
    if (item.latitude == null || item.longitude == null) continue;
    const inAvoid = Boolean(item.evaluation?.in_avoid_zone);
    window.L.circleMarker([item.latitude, item.longitude], {
      radius: 4,
      color: "#fff",
      weight: 1,
      fillColor: inAvoid ? "#be2e3e" : "#0c7b93",
      fillOpacity: 0.55,
      interactive: false,
    }).addTo(setupBgListingsLayer);
  }
  drawAvoidAndPoiLayers(setupZonesLayer, setupPoisLayer);
  renderSetupDraftOnMap();
}

function renderSetupDraftOnMap() {
  if (!setupDraftLayer || typeof window.L === "undefined") return;
  setupDraftLayer.clearLayers();

  if (state.setupMode === "poi" && state.draftPoi) {
    const { lat, lon } = state.draftPoi;
    const label = els.poiName.value.trim() || "Nuevo punto";
    const draftIcon = window.L.divIcon({
      className: "price-pin-icon",
      html: `<div class="poi-pin is-draft">⭐ ${escapeHtml(label)}</div>`,
      iconSize: null,
    });
    window.L.marker([lat, lon], { icon: draftIcon, zIndexOffset: 950 }).addTo(setupDraftLayer);
    return;
  }

  if (state.setupMode !== "avoid") return;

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
    }).addTo(setupDraftLayer);
    window.L.circleMarker([lat, lon], { radius: 5, color: "#d96b43", fillColor: "#fff", fillOpacity: 1 }).addTo(setupDraftLayer);
  }

  if (state.geoMode === "polygon" && state.draftPolygonPts.length > 0) {
    for (const pt of state.draftPolygonPts) {
      window.L.circleMarker(pt, { radius: 4, color: "#d96b43", fillColor: "#fff", fillOpacity: 1 }).addTo(setupDraftLayer);
    }
    if (state.draftPolygonPts.length >= 3) {
      window.L.polygon(state.draftPolygonPts, {
        color: "#d96b43",
        weight: 2,
        dashArray: "6 4",
        fillColor: "#d96b43",
        fillOpacity: 0.2,
      }).addTo(setupDraftLayer);
    } else if (state.draftPolygonPts.length === 2) {
      window.L.polyline(state.draftPolygonPts, { color: "#d96b43", weight: 2, dashArray: "6 4" }).addTo(setupDraftLayer);
    }
  }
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

  const nearestPoi = (ev.poi_distances || [])[0];
  const poiLine = nearestPoi
    ? `<div class="map-tip-sub" style="color:#7c5206;font-weight:700">⭐ ${escapeHtml(nearestPoi.nombre)}: ${nearestPoi.distance_m >= 1000 ? `${nearestPoi.distance_km} km` : `${nearestPoi.distance_m} m`} (~${nearestPoi.walk_min} min)</div>`
    : "";
  const aiLine =
    item.ai_review && item.ai_review.visual_score != null
      ? `<div class="map-tip-sub" style="color:#3730a3;font-weight:800">🤖 Visual IA: ${Number(item.ai_review.visual_score).toFixed(1)}/10 (${escapeHtml(item.ai_review.recommendation || "")})</div>`
      : "";

  const footHtml = ev.in_avoid_zone
    ? `<div class="map-tip-foot danger">🚫 En zona a evitar</div>`
    : ev.price_drop_uyu
      ? `<div class="map-tip-foot" style="color:#136c3e;font-weight:700">📉 Bajó $ ${formatInt(ev.price_drop_uyu)} · Clic para detalles</div>`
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
        ${poiLine}
        ${aiLine}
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
  mapMarkersByKey = new Map();
  drawAvoidAndPoiLayers(zonesLayer, poisLayer);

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
      state.selectedMapKey = item._key;
      marker.closeTooltip();
      renderMapLayers();
      renderMapDetailPanel();
    });

    marker.addTo(listingsLayer);
    mapMarkersByKey.set(item._key, marker);
  }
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

        ${renderOpportunityBadges(ev)}
        <div class="scores-grid">
          ${renderBar("✨ Estado", scores.estado)}
          ${renderBar("☀️ Luz", scores.luz)}
          ${renderBar("💸 Precio", scores.precio_barrio)}
          ${renderBar("🧾 Gastos", scores.gastos)}
          ${renderBar("🛋️ Comod.", scores.comodidades)}
          ${renderBar("📐 $/m²", scores.precio_m2)}
        </div>

        ${renderPoiStripHtml(ev)}
        ${renderGuaranteesHtml(ev)}
        ${renderAiReviewHtml(selected)}
        ${insightsHtml ? `<div class="insights">${insightsHtml}</div>` : ""}
        ${chipsHtml}
        ${dupHtml}
        ${vote === "fav" ? renderFavTrackerHtml(selected) : ""}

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

/* POINTS OF INTEREST (PUNTOS CLAVE) */
async function loadPois() {
  try {
    const res = await fetch("/api/geo/poi");
    if (!res.ok) return;
    const contentType = res.headers.get("content-type") || "";
    if (!contentType.includes("application/json")) return;
    const data = await res.json();
    state.pois = data.points || [];
    if (els.mapPoiCount) els.mapPoiCount.textContent = formatInt(state.pois.length);
    if (els.poiSavedCount) els.poiSavedCount.textContent = formatInt(state.pois.length);
    updateGeoBadges();
    renderPoisList();
    renderMapLayers();
    renderSetupMapLayers();
  } catch {
    // Mantiene la app operativa si el servidor aún no fue reiniciado.
  }
}

function renderPoisList() {
  if (!els.poiList) return;
  els.poiList.innerHTML = state.pois.length
    ? state.pois
        .map(
          (p) => `
          <li class="geo-zone-item">
            <div>
              <strong>⭐ ${escapeHtml(p.nombre)}</strong>
              <div class="geo-zone-meta">${escapeHtml(p.categoria)}${p.notas ? ` · ${escapeHtml(p.notas)}` : ""}</div>
            </div>
            <button type="button" class="btn btn-danger-ghost btn-sm" data-del-poi="${escapeHtml(p.nombre)}">✕</button>
          </li>
        `,
        )
        .join("")
    : `<li class="muted">Todavía no cargaste puntos clave.</li>`;
}

async function handleSavePoi(event) {
  event.preventDefault();
  const nombre = els.poiName.value.trim();
  const lat = Number(els.poiLat.value);
  const lon = Number(els.poiLon.value);
  if (!nombre) return;
  if (!els.poiLat.value || !els.poiLon.value || Number.isNaN(lat) || Number.isNaN(lon)) {
    els.poiStatus.textContent = "Hacé clic en el mapa (o ingresá latitud y longitud) primero.";
    els.poiStatus.className = "status-line error";
    return;
  }
  try {
    const res = await fetch("/api/geo/poi", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        nombre,
        latitud: lat,
        longitud: lon,
        categoria: els.poiCategory.value || "Otro",
        notas: els.poiNotes.value.trim(),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo guardar el punto clave.");
    els.poiName.value = "";
    els.poiNotes.value = "";
    state.draftPoi = null;
    els.poiStatus.textContent = `Punto "${nombre}" guardado. Distancias actualizadas.`;
    els.poiStatus.className = "status-line ok";
    await loadPois();
    await loadListings();
  } catch (err) {
    els.poiStatus.textContent = err.message;
    els.poiStatus.className = "status-line error";
  }
}

async function handleDeletePoiClick(event) {
  const btn = event.target.closest("button[data-del-poi]");
  if (!btn) return;
  const nombre = btn.dataset.delPoi;
  try {
    const res = await fetch("/api/geo/poi/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nombre }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo eliminar el punto clave.");
    els.poiStatus.textContent = `Punto "${nombre}" eliminado.`;
    els.poiStatus.className = "status-line ok";
    await loadPois();
    await loadListings();
  } catch (err) {
    els.poiStatus.textContent = err.message;
    els.poiStatus.className = "status-line error";
  }
}

/* FILTER PRESETS (PERFILES DE FILTROS) */
function loadLocalPresets() {
  try {
    const raw = localStorage.getItem(PRESETS_STORAGE_KEY);
    if (raw === null) return [DEFAULT_SEED_PRESET];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [DEFAULT_SEED_PRESET];
  }
}

function saveLocalPresets(presets) {
  try {
    localStorage.setItem(PRESETS_STORAGE_KEY, JSON.stringify(presets));
  } catch {
    // Ignore storage quota errors.
  }
}

async function loadFilterPresets() {
  let loaded = null;
  try {
    const res = await fetch("/api/filter-presets");
    const contentType = res.headers.get("content-type") || "";
    if (res.ok && contentType.includes("application/json")) {
      const data = await res.json();
      if (Array.isArray(data.presets)) {
        loaded = data.presets;
      }
    }
  } catch {
    // Fallback a localStorage si el servidor aún no fue reiniciado.
  }
  state.filterPresets = loaded !== null ? loaded : loadLocalPresets();
  saveLocalPresets(state.filterPresets);
  renderFilterPresetsList();
}

function renderFilterPresetsList() {
  if (!els.filterPresetsList) return;
  if (!state.filterPresets.length) {
    els.filterPresetsList.innerHTML = `<span class="muted" style="font-size:12.5px">Ninguno guardado todavía</span>`;
    return;
  }
  els.filterPresetsList.innerHTML = state.filterPresets
    .map((p) => {
      const isActive = state.activePresetName === p.name;
      const star = p.is_default ? "⭐ " : "";
      return `
        <span class="preset-pill ${isActive ? "active" : ""}">
          <button type="button" class="preset-apply-btn" data-preset-apply="${escapeHtml(p.name)}"
                  title="${p.is_default ? "Perfil predeterminado (se aplica al abrir)" : "Aplicar perfil de filtros"}">
            ${star}${escapeHtml(p.name)}
          </button>
          <button type="button" class="preset-del-btn" data-preset-del="${escapeHtml(p.name)}" title="Eliminar perfil">✕</button>
        </span>
      `;
    })
    .join("");
}

function snapshotCurrentFilters(name, isDefault) {
  const ef = state.extraFilters;
  return {
    name,
    is_default: Boolean(isDefault),
    activePrefs: Array.from(state.activePrefs),
    filters: {
      tier: state.tier,
      source: state.source,
      neighborhood: state.neighborhood,
      propertyType: state.propertyType,
      bedrooms: state.bedrooms,
      currency: state.currency,
      maxPrice: state.maxPrice,
      q: state.q,
      sort: state.sort,
      dedupe: state.dedupe,
      hideAvoid: state.hideAvoid,
    },
    extraFilters: {
      ...ef,
      guarantees: Array.from(ef.guarantees),
      amenities: Array.from(ef.amenities),
    },
  };
}

function applyFilterPreset(preset, { reload = true } = {}) {
  const prefs = Array.isArray(preset.activePrefs) ? preset.activePrefs : [];
  state.activePrefs = new Set(prefs);
  for (const btn of els.prefChips.querySelectorAll(".pref-chip")) {
    btn.classList.toggle("active", state.activePrefs.has(btn.dataset.pref));
  }

  const f = preset.filters || {};
  state.tier = f.tier ?? "";
  state.source = f.source ?? "";
  state.neighborhood = f.neighborhood ?? "";
  state.propertyType = f.propertyType ?? "";
  state.bedrooms = f.bedrooms ?? "";
  state.currency = f.currency ?? "";
  state.maxPrice = f.maxPrice ?? "";
  state.q = f.q ?? "";
  state.sort = f.sort || "match";
  state.dedupe = f.dedupe !== undefined ? Boolean(f.dedupe) : true;
  state.hideAvoid = f.hideAvoid !== undefined ? Boolean(f.hideAvoid) : true;
  state.page = 1;

  els.filterQ.value = state.q;
  els.filterSource.value = state.source;
  els.filterNeighborhood.value = state.neighborhood;
  els.filterType.value = state.propertyType;
  els.filterBedrooms.value = state.bedrooms;
  els.filterCurrency.value = state.currency;
  els.filterMaxPrice.value = state.maxPrice;
  els.filterSort.value = state.sort;
  els.toggleDedupe.checked = state.dedupe;
  els.toggleHideAvoid.checked = state.hideAvoid;

  for (const tab of els.tierTabs.querySelectorAll(".tier-btn")) {
    tab.classList.toggle("active", tab.dataset.tier === state.tier);
  }

  const rawEf = preset.extraFilters || {};
  const ef = createEmptyExtraFilters();
  for (const k of [
    "minPrice",
    "maxGc",
    "minArea",
    "maxArea",
    "condition",
    "disposition",
    "minYear",
    "excludeNeigh",
    "maxPoiM",
    "minEstado",
    "minLuz",
    "minMatch",
    "minPhotos",
  ]) {
    ef[k] = rawEf[k] != null ? String(rawEf[k]) : "";
  }
  ef.guarantees = new Set(Array.isArray(rawEf.guarantees) ? rawEf.guarantees : []);
  ef.amenities = new Set(Array.isArray(rawEf.amenities) ? rawEf.amenities : []);
  for (const b of ["onlyNew", "onlyPriceDrop", "onlyWithGc", "noAlerts", "onlyWithCoords", "multiPortal"]) {
    ef[b] = Boolean(rawEf[b]);
  }
  state.extraFilters = ef;

  els.efMinPrice.value = ef.minPrice;
  els.efMaxGc.value = ef.maxGc;
  els.efMinArea.value = ef.minArea;
  els.efMaxArea.value = ef.maxArea;
  els.efCondition.value = ef.condition;
  els.efDisposition.value = ef.disposition;
  els.efMinYear.value = ef.minYear;
  els.efExcludeNeigh.value = ef.excludeNeigh;
  els.efMaxPoiM.value = ef.maxPoiM;
  els.efMinEstado.value = ef.minEstado;
  els.efMinLuz.value = ef.minLuz;
  els.efMinMatch.value = ef.minMatch;
  els.efMinPhotos.value = ef.minPhotos;
  els.efOnlyNew.checked = ef.onlyNew;
  els.efOnlyPriceDrop.checked = ef.onlyPriceDrop;
  els.efOnlyWithGc.checked = ef.onlyWithGc;
  els.efNoAlerts.checked = ef.noAlerts;
  els.efOnlyWithCoords.checked = ef.onlyWithCoords;
  els.efMultiPortal.checked = ef.multiPortal;

  for (const btn of els.efGuarantees.querySelectorAll("button[data-guarantee]")) {
    btn.classList.toggle("active", ef.guarantees.has(btn.dataset.guarantee));
  }
  for (const btn of els.efAmenities.querySelectorAll("button[data-amenity]")) {
    btn.classList.toggle("active", ef.amenities.has(btn.dataset.amenity));
  }

  state.activePresetName = preset.name;
  updatePrefsCount();
  updateExtraFiltersBadge();
  renderFilterPresetsList();
  if (reload) {
    loadListings();
  }
}

async function handleSaveFilterPreset(event) {
  event.preventDefault();
  const name = els.presetNameInput.value.trim();
  if (!name) return;
  const isDefault = els.presetDefaultCheck.checked;
  const preset = snapshotCurrentFilters(name, isDefault);

  // Actualizar estado local inmediatamente
  if (isDefault) {
    for (const p of state.filterPresets) p.is_default = false;
  }
  state.filterPresets = state.filterPresets.filter((p) => p.name.toLowerCase() !== name.toLowerCase());
  state.filterPresets.push(preset);
  state.activePresetName = name;
  saveLocalPresets(state.filterPresets);
  els.savePresetForm.hidden = true;
  renderFilterPresetsList();

  // Persistir también en configs/filter_presets.json si el servidor tiene la ruta activa
  try {
    const res = await fetch("/api/filter-presets", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(preset),
    });
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data.presets)) {
        state.filterPresets = data.presets;
        saveLocalPresets(state.filterPresets);
        renderFilterPresetsList();
      }
    }
  } catch {
    // Ya quedó guardado en localStorage.
  }
}

async function handlePresetBarClick(event) {
  const applyBtn = event.target.closest("button[data-preset-apply]");
  if (applyBtn) {
    const name = applyBtn.dataset.presetApply;
    const found = state.filterPresets.find((p) => p.name === name);
    if (found) applyFilterPreset(found, { reload: true });
    return;
  }

  const delBtn = event.target.closest("button[data-preset-del]");
  if (!delBtn) return;
  const name = delBtn.dataset.presetDel;
  state.filterPresets = state.filterPresets.filter((p) => p.name !== name);
  if (state.activePresetName === name) state.activePresetName = null;
  saveLocalPresets(state.filterPresets);
  renderFilterPresetsList();

  try {
    await fetch("/api/filter-presets/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
  } catch {
    // Ya fue eliminado de localStorage.
  }
}

/* EXPORT SHORTLIST & INTEGRATED GEMINI AI AUDIT (INLINE EN PASO 4) */
async function loadAiStatus() {
  const applyCriteriaAndBanner = () => {
    const savedCriteria = localStorage.getItem(AI_CRITERIA_STORAGE_KEY);
    if (els.aiCriteriaInput) {
      els.aiCriteriaInput.value =
        savedCriteria !== null ? savedCriteria : state.aiStatus.default_criteria || DEFAULT_AI_CRITERIA;
    }
    renderAiStatusBanner();
  };

  try {
    const res = await fetch("/api/ai-reviews/status");
    const ctype = res.headers.get("content-type") || "";
    if (res.ok && ctype.includes("application/json")) {
      const data = await res.json();
      state.aiStatus = {
        ...data,
        default_criteria: data.default_criteria || DEFAULT_AI_CRITERIA,
      };
    }
  } catch {
    // Usar estado por defecto si el servidor aún no tiene la ruta.
  } finally {
    applyCriteriaAndBanner();
  }
}

function renderAiStatusBanner() {
  if (!els.aiStatusBanner) return;
  const st = state.aiStatus || {};
  if (st.configured) {
    els.aiStatusBanner.className = "ai-status-banner ok";
    els.aiStatusBanner.innerHTML = `
      <div>
        <strong>🟢 Gemini Vision listo</strong> · Modelo: <code>${escapeHtml(st.model || "gemini-2.5-flash")}</code>
        ${st.key_source ? ` · Clave detectada desde <code>${escapeHtml(st.key_source)}</code>` : ""}
      </div>
    `;
    if (els.runAiAuditBtn) els.runAiAuditBtn.disabled = false;
  } else {
    els.aiStatusBanner.className = "ai-status-banner warn";
    els.aiStatusBanner.innerHTML = `
      <div>
        <strong>🟠 Falta configurar <code>GEMINI_API_KEY</code></strong><br/>
        Agregala en <code>.env</code> (en la raíz del proyecto) o en <code>.venv\\Scripts\\Activate.ps1</code> como <code>$env:GEMINI_API_KEY="tu-key"</code> y reiniciá el servidor.
      </div>
    `;
    if (els.runAiAuditBtn) els.runAiAuditBtn.disabled = true;
  }
}

function getSelectedScopeItems(maxFiltered = 45) {
  const checked = els.exportAiPanel.querySelector('input[name="export-scope"]:checked');
  const scope = checked ? checked.value : "fav_list";
  const allFavs = getSortedPreparedItems().filter((i) => state.votes[i._key] === "fav");
  const items =
    scope === "fav_list"
      ? state.activeFavList
        ? allFavs.filter((i) => getItemFavList(i._key) === state.activeFavList)
        : allFavs
      : scope === "favs"
        ? allFavs
        : (state.lastFilteredItems || []).slice(0, maxFiltered);
  return { scope, items };
}

async function handleRunAiAudit() {
  const { scope, items } = getSelectedScopeItems(30);
  if (!items.length) {
    els.aiAuditStatus.textContent =
      scope === "filtered"
        ? "No hay resultados filtrados para auditar."
        : "No hay favoritas en esa lista. Marcá alguna o elegí 'Resultados filtrados actuales'.";
    els.aiAuditStatus.className = "status-line error";
    return;
  }

  const skipExisting = els.aiSkipExisting.checked;
  const maxPhotos = Number(els.aiMaxPhotos.value || 5);
  const criteria = els.aiCriteriaInput.value.trim();

  els.runAiAuditBtn.disabled = true;
  els.aiAuditStatus.textContent = `Auditando fotos de hasta ${items.length} propiedades con Gemini Vision... (puede demorar unos segundos)`;
  els.aiAuditStatus.className = "status-line";

  try {
    const res = await fetch("/api/ai-reviews/audit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        item_keys: items.map((i) => i._key),
        dedupe: state.dedupe,
        skip_existing: skipExisting,
        max_photos_per_listing: maxPhotos,
        criteria,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Falló la auditoría visual con IA.");

    const errNote = data.errors > 0 ? ` · ${data.errors} con error (${data.error_details?.[0]?.error || ""})` : "";
    els.aiAuditStatus.textContent = `✅ Listo (${data.model}): ${data.audited} auditadas, ${data.skipped} ya evaluadas omitidas${errNote}. Total con puntaje IA: ${data.total_reviews}.`;
    els.aiAuditStatus.className = data.errors > 0 && data.audited === 0 ? "status-line error" : "status-line ok";
    await loadListings();
    if (state.activeStep === "favorites") renderFavoritesStep();
  } catch (err) {
    els.aiAuditStatus.textContent = err.message;
    els.aiAuditStatus.className = "status-line error";
  } finally {
    els.runAiAuditBtn.disabled = !state.aiStatus.configured;
  }
}

async function handleRunExport() {
  const { scope, items } = getSelectedScopeItems(45);

  const exportLabel =
    scope === "fav_list" && state.activeFavList
      ? `lista_${state.activeFavList}`
      : scope === "filtered"
        ? "filtrados"
        : "favoritas";

  if (!items.length) {
    els.exportStatus.textContent =
      scope === "filtered"
        ? "No hay resultados filtrados para exportar."
        : "No hay favoritas en esa lista. Marcá alguna o elegí 'Resultados filtrados actuales'.";
    els.exportStatus.className = "status-line error";
    return;
  }

  const downloadPhotos = els.expDownloadPhotos.checked;
  const maxPhotos = Number(els.expMaxPhotos.value || 5);
  els.runExportBtn.disabled = true;
  els.exportResultBox.hidden = true;
  els.exportStatus.textContent = downloadPhotos
    ? `Generando paquete y descargando fotos de ${items.length} propiedades...`
    : `Generando paquete de ${items.length} propiedades...`;
  els.exportStatus.className = "status-line";

  try {
    const res = await fetch("/api/export", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        label: exportLabel,
        item_keys: items.map((i) => i._key),
        dedupe: state.dedupe,
        download_photos: downloadPhotos,
        max_photos_per_listing: maxPhotos,
        notes: state.notes,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo generar la exportación.");

    els.exportStatus.textContent = `¡Listo! ${data.listings_count} propiedades y ${data.photos_downloaded} fotos empaquetadas.`;
    els.exportStatus.className = "status-line ok";
    els.exportResultBox.innerHTML = `
      <div><strong>📁 Guardado localmente en:</strong> <code>${escapeHtml(data.folder_path)}</code></div>
      <div class="header-actions" style="flex-wrap:wrap">
        <a class="btn-link primary" href="${escapeHtml(data.download_zip_url)}" download>⬇️ Descargar .zip completo (IA + fotos + HTML)</a>
        <a class="btn-link secondary" href="${escapeHtml(data.open_html_url)}" target="_blank" rel="noreferrer">📄 Abrir comparativo.html</a>
      </div>
      <div style="font-size:12px">
        <strong>Cómo evaluarlo con IA:</strong> 1) Subí la carpeta o <code>.zip</code> junto con <code>prompt_evaluacion.md</code> a Gemini, ChatGPT o Claude.
        2) Copiá la respuesta de la IA. 3) Pegala en la pestaña <strong>🤖 Importar resultado IA</strong>.
      </div>
    `;
    els.exportResultBox.hidden = false;
  } catch (err) {
    els.exportStatus.textContent = err.message;
    els.exportStatus.className = "status-line error";
  } finally {
    els.runExportBtn.disabled = false;
  }
}

async function handleImportAiReviews() {
  const rawText = els.aiImportTextarea.value.trim();
  if (!rawText) {
    els.aiImportStatus.textContent = "Pegá primero la respuesta de la IA con el bloque JSON.";
    els.aiImportStatus.className = "status-line error";
    return;
  }
  els.importAiBtn.disabled = true;
  try {
    const res = await fetch("/api/ai-reviews", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_text: rawText }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo importar la evaluación IA.");
    els.aiImportStatus.textContent = `¡Importadas ${data.imported} evaluaciones visuales IA! (Total guardadas: ${data.total})`;
    els.aiImportStatus.className = "status-line ok";
    els.aiImportTextarea.value = "";
    await loadListings();
  } catch (err) {
    els.aiImportStatus.textContent = err.message;
    els.aiImportStatus.className = "status-line error";
  } finally {
    els.importAiBtn.disabled = false;
  }
}

async function handleClearAiReviews() {
  if (!confirm("¿Seguro que querés borrar todas las evaluaciones visuales IA guardadas?")) return;
  try {
    const res = await fetch("/api/ai-reviews/clear", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "No se pudo borrar.");
    els.aiAuditStatus.textContent = "Evaluaciones IA borradas.";
    els.aiAuditStatus.className = "status-line ok";
    els.aiImportStatus.textContent = "Evaluaciones IA borradas.";
    els.aiImportStatus.className = "status-line ok";
    await loadListings();
    if (state.activeStep === "favorites") renderFavoritesStep();
  } catch (err) {
    els.aiImportStatus.textContent = err.message;
    els.aiImportStatus.className = "status-line error";
  }
}
