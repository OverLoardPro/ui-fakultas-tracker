/*
 * Strictly data-driven indoor/campus navigator controller.
 * Dynamically discovers buildings, floor overlays, POIs, and routes from the API.
 */
(function () {
  "use strict";

  var EMPTY_FC = { type: "FeatureCollection", features: [] };

  var config = NavMap.readConfig("map-config");
  var map = NavMap.createMap("map", config);

  var formEl = document.getElementById("route-form");
  var startInput = document.getElementById("start-input");
  var endInput = document.getElementById("end-input");
  var startResults = document.getElementById("start-results");
  var endResults = document.getElementById("end-results");
  var swapBtn = document.getElementById("swap-btn");
  var stepFreeEl = document.getElementById("step-free");
  var summaryTimeEl = document.getElementById("summary-time");
  var summaryMetaEl = document.getElementById("summary-meta");
  var altListEl = document.getElementById("route-alternatives");
  var errorEl = document.getElementById("route-error");
  var stepsListEl = document.getElementById("route-steps");
  var stepsEmptyEl = document.getElementById("steps-empty");
  var buildingSwitcherEl = document.getElementById("building-switcher");
  var floorSwitcherEl = document.getElementById("floor-switcher");
  var badgeEl = document.getElementById("floor-badge");

  var state = {
    floors: [],
    buildings: [],
    buildingMap: {},
    activeBuilding: null,
    activeFloor: null,
    start: null,
    end: null,
    lastRoute: null,
    routeOptions: [],
    activeRouteIdx: 0,
    popup: null,
  };

  function getJSON(url) {
    return fetch(url, { headers: { Accept: "application/json" } }).then(function (resp) {
      return resp.json().then(function (data) {
        return { ok: resp.ok, status: resp.status, data: data };
      });
    });
  }

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.hidden = false;
  }

  function clearError() {
    errorEl.textContent = "";
    errorEl.hidden = true;
  }

  function clearChildren(el) {
    while (el.firstChild) {
      el.removeChild(el.firstChild);
    }
  }

  function floorKey(f) {
    return (f.building_id || "") + "::" + f.floor_index;
  }

  function findFloor(buildingId, floorIndex) {
    return state.floors.find(function (f) {
      return f.building_id === (buildingId || "") && f.floor_index === floorIndex;
    });
  }

  function formatFloorDisplay(floorLabel, floorIndex) {
    var raw = (floorLabel || "").trim();
    if (!raw) return "Lantai " + floorIndex;
    var low = raw.toLowerCase();
    if (low.indexOf("lantai") === 0 || low === "outdoor") return raw;
    if (/^(-?\d+|g)f$/i.test(raw)) return raw;
    return "Lantai " + raw;
  }

  function formatPointInput(props) {
    var name = props.label || props.name || props.node_id;
    return props.floor_label ? name + " [" + props.floor_label + "]" : name;
  }

  function formatPoiMeta(props) {
    var parts = [];
    if (state.buildings.length > 1 && props.building_id) {
      var b = state.buildingMap[props.building_id];
      parts.push(b ? b.building_name : props.building_id);
    }
    if (props.floor_label || props.floor_index !== undefined) {
      parts.push(formatFloorDisplay(props.floor_label, props.floor_index));
    }
    if (props.type_label || props.node_type) {
      parts.push(props.type_label || props.node_type);
    }
    return parts.join(" · ");
  }

  function updateRouteFloorIndicators(routeData) {
    var activeKeys = {};
    if (routeData) {
      if (routeData.start) {
        activeKeys[(routeData.start.building_id || "") + "::" + routeData.start.floor_index] = true;
      }
      if (routeData.end) {
        activeKeys[(routeData.end.building_id || "") + "::" + routeData.end.floor_index] = true;
      }
      (routeData.transitions || []).forEach(function (tr) {
        activeKeys[(tr.from_building_id || "") + "::" + tr.from_floor_index] = true;
        activeKeys[(tr.building_id || "") + "::" + tr.floor_index] = true;
      });
      ((routeData.route && routeData.route.features) || []).forEach(function (feat) {
        var p = feat.properties || {};
        activeKeys[(p.building_id || "") + "::" + p.floor_index] = true;
      });
    }
    state.floors.forEach(function (f) {
      if (f._button) {
        f._button.classList.toggle("has-route", Boolean(activeKeys[floorKey(f)]));
      }
    });
  }

  function resetRouteDisplay() {
    state.lastRoute = null;
    state.routeOptions = [];
    state.activeRouteIdx = 0;
    updateRouteFloorIndicators(null);
    if (map.getSource("route")) {
      map.getSource("route").setData(EMPTY_FC);
    }
    if (map.getSource("alt-routes")) {
      map.getSource("alt-routes").setData(EMPTY_FC);
    }
    if (map.getSource("route-ends")) {
      map.getSource("route-ends").setData(EMPTY_FC);
    }
    summaryTimeEl.textContent = "– mnt";
    summaryMetaEl.textContent = "Pilih titik awal & tujuan";
    if (altListEl) {
      clearChildren(altListEl);
      altListEl.hidden = true;
    }
    clearChildren(stepsListEl);
    stepsEmptyEl.hidden = false;
  }

  function applyRouteFilter(floor) {
    var indoorMatch = [
      "all",
      ["==", ["get", "floor_index"], floor.floor_index],
      ["==", ["get", "building_id"], floor.building_id],
    ];
    // Show active floor's indoor leg plus any outdoor (building_id == "") leg
    var filter = ["any", indoorMatch, ["==", ["get", "building_id"], ""]];
    ["alt-routes-casing", "alt-routes-line", "route-casing", "route-line", "route-ends"].forEach(
      function (layerId) {
        if (map.getLayer(layerId)) {
          map.setFilter(layerId, filter);
        }
      }
    );
  }

  function renderBuildingSwitcher() {
    clearChildren(buildingSwitcherEl);
    if (state.buildings.length <= 1) {
      buildingSwitcherEl.hidden = true;
      return;
    }

    state.buildings.forEach(function (b) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip chip--light";
      btn.textContent = b.building_name || b.building_id;
      btn.addEventListener("click", function () {
        selectBuilding(b, null, true);
      });
      b._button = btn;
      buildingSwitcherEl.appendChild(btn);
    });
    buildingSwitcherEl.hidden = false;
  }

  function renderFloorSwitcher(building) {
    clearChildren(floorSwitcherEl);
    if (!building) return;

    building.floors.forEach(function (floor) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "floor-switcher__btn";
      btn.textContent = floor.floor_label;
      btn.title = floor.floor_label + " · " + (building.building_name || building.building_id);
      btn.setAttribute("aria-pressed", "false");
      btn.addEventListener("click", function () {
        setActiveFloor(floor);
      });
      floor._button = btn;
      floorSwitcherEl.appendChild(btn);
    });
  }

  function selectBuilding(building, preferredFloorIndex, fitToBuilding) {
    if (!building) return;
    var changedBuilding = !state.activeBuilding || state.activeBuilding.building_id !== building.building_id;
    state.activeBuilding = building;

    state.buildings.forEach(function (b) {
      if (b._button) {
        var active = b.building_id === building.building_id;
        b._button.classList.toggle("is-active", active);
        b._button.setAttribute("aria-pressed", active ? "true" : "false");
      }
    });

    if (changedBuilding) {
      renderFloorSwitcher(building);
    }

    var targetIndex =
      preferredFloorIndex !== null && preferredFloorIndex !== undefined
        ? preferredFloorIndex
        : building.default_floor_index;
    var targetFloor =
      building.floors.find(function (f) {
        return f.floor_index === targetIndex;
      }) || building.floors[0];

    setActiveFloor(targetFloor);
    if (fitToBuilding && building.bounds) {
      map.fitBounds(building.bounds, { padding: 40 });
    }
  }

  function setActiveFloor(floor) {
    if (!floor) return;

    var parentBuilding = state.buildingMap[floor.building_id];
    if (parentBuilding && (!state.activeBuilding || state.activeBuilding.building_id !== parentBuilding.building_id)) {
      selectBuilding(parentBuilding, floor.floor_index, false);
      return;
    }

    state.activeFloor = floor;

    state.floors.forEach(function (f) {
      var isCurrent = floorKey(f) === floorKey(floor);
      if (map.getLayer(f._layerId)) {
        map.setLayoutProperty(f._layerId, "visibility", isCurrent ? "visible" : "none");
      }
      if (f._button) {
        f._button.classList.toggle("is-active", isCurrent);
        f._button.setAttribute("aria-pressed", isCurrent ? "true" : "false");
      }
    });

    badgeEl.textContent =
      formatFloorDisplay(floor.floor_label, floor.floor_index) +
      " · " +
      (floor.building_name || floor.building_id);
    applyRouteFilter(floor);

    var params = new URLSearchParams({
      floor: String(floor.floor_index),
      building: floor.building_id || "",
    });
    getJSON(config.api.pois + "?" + params.toString())
      .then(function (res) {
        if (res.ok && map.getSource("pois")) {
          map.getSource("pois").setData(res.data);
        }
      })
      .catch(function () {
        showError("Gagal memuat daftar POI lantai ini.");
      });
  }

  function hideResults(inputEl, listEl) {
    listEl.hidden = true;
    inputEl.setAttribute("aria-expanded", "false");
  }

  function setPoint(role, props, coords) {
    var inputEl = role === "start" ? startInput : endInput;
    var listEl = role === "start" ? startResults : endResults;
    state[role] = {
      node_id: props.node_id,
      label: props.label || props.name || props.node_id,
      floor_index: Number(props.floor_index),
      floor_label: props.floor_label || "",
      building_id: props.building_id || "",
      coords: coords,
    };
    inputEl.value = formatPointInput(props);
    hideResults(inputEl, listEl);
    clearError();

    if (state.start && state.end) {
      requestRoute();
    }
  }

  function renderResults(role, inputEl, listEl, features) {
    clearChildren(listEl);
    var slice = features || [];
    if (!slice.length) {
      hideResults(inputEl, listEl);
      return;
    }

    slice.forEach(function (feat) {
      var props = feat.properties;
      var coords = feat.geometry.coordinates;
      var li = document.createElement("li");
      li.setAttribute("role", "option");

      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "poi-results__btn";

      var nameSpan = document.createElement("span");
      nameSpan.className = "poi-results__name";
      nameSpan.textContent = props.label || props.name || props.node_id;

      var metaSpan = document.createElement("span");
      metaSpan.className = "poi-results__meta";
      metaSpan.textContent = formatPoiMeta(props);

      btn.append(nameSpan, metaSpan);
      btn.addEventListener("mousedown", function (ev) {
        ev.preventDefault();
        setPoint(role, props, coords);
      });

      li.appendChild(btn);
      listEl.appendChild(li);
    });

    listEl.hidden = false;
    inputEl.setAttribute("aria-expanded", "true");
  }

  function setupSearch(role, inputEl, listEl) {
    var timer = null;
    var latestFeatures = [];

    function runQuery(showAllIfSelected) {
      var q =
        showAllIfSelected && state[role]
          ? ""
          : inputEl.value.replace(/\s*\[[^\]]+\]\s*$/, "").trim();
      var url = config.api.pois + (q ? "?q=" + encodeURIComponent(q) : "");
      getJSON(url)
        .then(function (res) {
          if (!res.ok) return;
          latestFeatures = res.data.features || [];
          renderResults(role, inputEl, listEl, latestFeatures);
        })
        .catch(function () {});
    }

    inputEl.addEventListener("input", function () {
      state[role] = null;
      if (timer) clearTimeout(timer);
      timer = setTimeout(function () {
        runQuery(false);
      }, 200);
    });

    inputEl.addEventListener("focus", function () {
      if (timer) clearTimeout(timer);
      runQuery(true);
    });

    inputEl.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") {
        hideResults(inputEl, listEl);
      } else if (ev.key === "Enter" && !listEl.hidden && latestFeatures.length > 0) {
        ev.preventDefault();
        var first = latestFeatures[0];
        setPoint(role, first.properties, first.geometry.coordinates);
      }
    });

    inputEl.addEventListener("blur", function () {
      setTimeout(function () {
        hideResults(inputEl, listEl);
      }, 150);
    });
  }

  function buildLegTrail(routeData) {
    var features = (routeData.route && routeData.route.features) || [];
    var transitions = routeData.transitions || [];
    var multiBuilding = state.buildings.length > 1;
    var trail = [];

    function pushFloor(buildingId, floorLabel, floorIndex) {
      var label = formatFloorDisplay(floorLabel, floorIndex);
      if (!buildingId) {
        label = "Outdoor";
      } else if (multiBuilding) {
        var b = state.buildingMap[buildingId];
        label = (b ? b.building_name : buildingId) + " " + label;
      }
      if (!trail.length || trail[trail.length - 1] !== label) {
        trail.push(label);
      }
    }

    if (routeData.start) {
      pushFloor(routeData.start.building_id, routeData.start.floor_label, routeData.start.floor_index);
    }

    if (features.length || transitions.length) {
      features.forEach(function (feat) {
        var p = feat.properties || {};
        pushFloor(p.building_id, p.floor_label, p.floor_index);
      });
      transitions.forEach(function (tr) {
        pushFloor(tr.from_building_id, tr.from_floor_label, tr.from_floor_index);
        pushFloor(tr.building_id, tr.floor_label, tr.floor_index);
      });
    }

    if (routeData.end) {
      pushFloor(routeData.end.building_id, routeData.end.floor_label, routeData.end.floor_index);
    }
    return trail;
  }

  function fitRouteOnFloor(routeData, floor) {
    var coords = [];
    var features = (routeData.route && routeData.route.features) || [];
    features.forEach(function (feat) {
      if (
        feat.properties.floor_index === floor.floor_index &&
        feat.properties.building_id === floor.building_id
      ) {
        feat.geometry.coordinates.forEach(function (c) {
          coords.push(c);
        });
      }
    });
    if (!coords.length) {
      if (
        routeData.start &&
        routeData.start.floor_index === floor.floor_index &&
        (routeData.start.building_id || "") === floor.building_id
      ) {
        coords.push([routeData.start.lng, routeData.start.lat]);
      }
      if (
        routeData.end &&
        routeData.end.floor_index === floor.floor_index &&
        (routeData.end.building_id || "") === floor.building_id
      ) {
        coords.push([routeData.end.lng, routeData.end.lat]);
      }
      (routeData.transitions || []).forEach(function (tr) {
        if (tr.from_floor_index === floor.floor_index && (tr.from_building_id || "") === floor.building_id) {
          coords.push([tr.from_lng, tr.from_lat]);
        }
        if (tr.floor_index === floor.floor_index && (tr.building_id || "") === floor.building_id) {
          coords.push([tr.lng, tr.lat]);
        }
      });
    }
    if (!coords.length) return;

    var bounds = new maplibregl.LngLatBounds(coords[0], coords[0]);
    coords.forEach(function (c) {
      bounds.extend(c);
    });
    map.fitBounds(bounds, { padding: 80, maxZoom: 20.5 });
  }

  function formatDuration(secs) {
    var s = Number(secs || 0);
    return s < 60 ? "< 1 mnt" : Math.round(s / 60) + " mnt";
  }

  function routeVisitsFloor(routeData, floor) {
    if (!routeData || !floor) return false;
    var fIdx = floor.floor_index;
    var bId = floor.building_id || "";
    if (routeData.start && routeData.start.floor_index === fIdx && (routeData.start.building_id || "") === bId) {
      return true;
    }
    if (routeData.end && routeData.end.floor_index === fIdx && (routeData.end.building_id || "") === bId) {
      return true;
    }
    var trHit = (routeData.transitions || []).some(function (tr) {
      return (
        (tr.from_floor_index === fIdx && (tr.from_building_id || "") === bId) ||
        (tr.floor_index === fIdx && (tr.building_id || "") === bId)
      );
    });
    if (trHit) return true;
    return ((routeData.route && routeData.route.features) || []).some(function (feat) {
      var p = feat.properties || {};
      return p.floor_index === fIdx && (p.building_id || "") === bId;
    });
  }

  function buildAltRoutesFC(options, activeIdx) {
    var features = [];
    (options || []).forEach(function (opt, idx) {
      if (idx === activeIdx) return;
      ((opt.route && opt.route.features) || []).forEach(function (feat) {
        var props = Object.assign({}, feat.properties || {}, { route_index: idx });
        features.push({
          type: "Feature",
          geometry: feat.geometry,
          properties: props,
        });
      });
    });
    return { type: "FeatureCollection", features: features };
  }

  function renderAlternativeCards() {
    if (!altListEl) return;
    clearChildren(altListEl);
    if (state.routeOptions.length <= 1) {
      altListEl.hidden = true;
      return;
    }

    var baseSecs = Number(state.routeOptions[0].estimated_time_s || 0);
    state.routeOptions.forEach(function (opt, idx) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.className = "alt-routes__btn" + (idx === state.activeRouteIdx ? " is-active" : "");
      btn.setAttribute("aria-selected", idx === state.activeRouteIdx ? "true" : "false");

      var main = document.createElement("span");
      main.className = "alt-routes__main";

      var badge = document.createElement("span");
      badge.className = "alt-routes__badge";
      badge.textContent = idx === 0 ? "Tercepat" : "Alternatif " + idx;

      var via = document.createElement("span");
      via.className = "alt-routes__via";
      via.textContent = opt.via_label || (idx === 0 ? "Rute utama" : "Rute alternatif");
      main.append(badge, via);

      var stats = document.createElement("span");
      stats.className = "alt-routes__stats";

      var metric = document.createElement("span");
      metric.textContent =
        formatDuration(opt.estimated_time_s) + " · " + Math.round(Number(opt.distance_m || 0)) + " m";
      stats.appendChild(metric);

      var diffSecs = Math.round(Number(opt.estimated_time_s || 0) - baseSecs);
      if (idx > 0 && diffSecs > 0) {
        var delta = document.createElement("span");
        delta.className = "alt-routes__delta";
        delta.textContent = "+" + diffSecs + " dtk";
        stats.appendChild(delta);
      }

      btn.append(main, stats);
      btn.addEventListener("click", function () {
        selectRouteOption(idx, true);
      });
      altListEl.appendChild(btn);
    });

    altListEl.hidden = false;
  }

  function selectRouteOption(idx, preserveFloor) {
    if (!state.lastRoute || !state.routeOptions.length) return;
    if (idx < 0 || idx >= state.routeOptions.length) idx = 0;

    state.activeRouteIdx = idx;
    var opt = state.routeOptions[idx];
    var activeData = Object.assign({}, opt, {
      start: state.lastRoute.start,
      end: state.lastRoute.end,
      step_free: state.lastRoute.step_free,
    });

    if (map.getSource("alt-routes")) {
      map.getSource("alt-routes").setData(buildAltRoutesFC(state.routeOptions, idx));
    }
    if (map.getSource("route")) {
      map.getSource("route").setData(activeData.route || EMPTY_FC);
    }

    var endFeatures = [];
    if (activeData.start) {
      endFeatures.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: [activeData.start.lng, activeData.start.lat] },
        properties: {
          role: "start",
          building_id: activeData.start.building_id || "",
          floor_index: activeData.start.floor_index,
        },
      });
    }
    if (activeData.end) {
      endFeatures.push({
        type: "Feature",
        geometry: { type: "Point", coordinates: [activeData.end.lng, activeData.end.lat] },
        properties: {
          role: "end",
          building_id: activeData.end.building_id || "",
          floor_index: activeData.end.floor_index,
        },
      });
    }
    var startId = activeData.start ? activeData.start.node_id : "";
    var endId = activeData.end ? activeData.end.node_id : "";
    (activeData.transitions || []).forEach(function (tr) {
      if (tr.from_node_id !== startId && tr.from_node_id !== endId) {
        endFeatures.push({
          type: "Feature",
          geometry: { type: "Point", coordinates: [tr.from_lng, tr.from_lat] },
          properties: {
            role: "connector",
            building_id: tr.from_building_id || "",
            floor_index: tr.from_floor_index,
          },
        });
      }
      if (tr.origin_node_id !== startId && tr.origin_node_id !== endId) {
        endFeatures.push({
          type: "Feature",
          geometry: { type: "Point", coordinates: [tr.lng, tr.lat] },
          properties: {
            role: "connector",
            building_id: tr.building_id || "",
            floor_index: tr.floor_index,
          },
        });
      }
    });
    if (map.getSource("route-ends")) {
      map.getSource("route-ends").setData({
        type: "FeatureCollection",
        features: endFeatures,
      });
    }

    summaryTimeEl.textContent = formatDuration(activeData.estimated_time_s);
    var trail = buildLegTrail(activeData);
    var metaParts = [Math.round(Number(activeData.distance_m || 0)) + " m"];
    if (trail.length) metaParts.push(trail.join(" → "));
    if (activeData.via_label) metaParts.push(activeData.via_label);
    summaryMetaEl.textContent = metaParts.join(" · ");

    if (altListEl) {
      altListEl.querySelectorAll(".alt-routes__btn").forEach(function (btn, bIdx) {
        var active = bIdx === idx;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });
    }

    clearChildren(stepsListEl);
    var steps = activeData.steps || [];
    var multiFloorRoute = (activeData.floors && activeData.floors.length > 1) || state.buildings.length > 1;
    steps.forEach(function (step, stepIdx) {
      var li = document.createElement("li");
      li.className = "steps__item";

      var num = document.createElement("span");
      num.className = "steps__num";
      num.textContent = String(stepIdx + 1);

      var text = document.createElement("span");
      text.className = "steps__text";
      text.textContent = step.text;

      li.append(num, text);

      if (multiFloorRoute && (step.floor_label || step.floor_index !== undefined)) {
        var fTag = document.createElement("span");
        fTag.className = "steps__floor";
        fTag.textContent = step.floor_label || String(step.floor_index);
        li.appendChild(fTag);
      }

      var targetFloor = findFloor(step.building_id, step.floor_index);
      if (targetFloor) {
        li.classList.add("steps__item--clickable");
        li.addEventListener("click", function () {
          setActiveFloor(targetFloor);
          fitRouteOnFloor(activeData, targetFloor);
        });
      }

      stepsListEl.appendChild(li);
    });
    stepsEmptyEl.hidden = steps.length > 0;
    updateRouteFloorIndicators(activeData);

    if (preserveFloor && state.activeFloor && routeVisitsFloor(activeData, state.activeFloor)) {
      applyRouteFilter(state.activeFloor);
      return;
    }

    var startFloor = activeData.start
      ? findFloor(activeData.start.building_id, activeData.start.floor_index)
      : null;
    if (startFloor) {
      setActiveFloor(startFloor);
      fitRouteOnFloor(activeData, startFloor);
    } else if (state.activeFloor) {
      applyRouteFilter(state.activeFloor);
    }
  }

  function requestRoute() {
    if (!state.start || !state.end) {
      showError("Pilih titik awal dan tujuan dari daftar pencarian atau klik POI di peta.");
      return;
    }

    var params = new URLSearchParams({
      start: state.start.node_id,
      end: state.end.node_id,
      step_free: stepFreeEl.checked ? "true" : "false",
    });

    getJSON(config.api.route + "?" + params.toString())
      .then(function (res) {
        if (!res.ok) {
          resetRouteDisplay();
          showError((res.data && res.data.error) || "Gagal menghitung rute.");
          return;
        }

        clearError();
        var data = res.data;
        state.lastRoute = data;

        var primaryOpt = {
          rank: 1,
          is_primary: true,
          via_label: data.via_label || "",
          distance_m: data.distance_m,
          estimated_time_s: data.estimated_time_s,
          floors: data.floors || [],
          node_ids: data.node_ids || [],
          transitions: data.transitions || [],
          steps: data.steps || [],
          route: data.route || EMPTY_FC,
        };
        state.routeOptions = [primaryOpt].concat(data.alternatives || []);
        state.activeRouteIdx = 0;

        renderAlternativeCards();
        selectRouteOption(0, false);
      })
      .catch(function () {
        resetRouteDisplay();
        showError("Terjadi kesalahan jaringan saat menghitung rute.");
      });
  }

  function openPoiPopup(props, coords) {
    if (state.popup) {
      state.popup.remove();
    }

    var wrap = document.createElement("div");
    wrap.className = "poi-popup";

    var title = document.createElement("div");
    title.className = "poi-popup__title";
    title.textContent = props.label || props.name || props.node_id;

    var meta = document.createElement("div");
    meta.className = "poi-popup__meta";
    meta.textContent = formatPoiMeta(props);

    var actions = document.createElement("div");
    actions.className = "poi-popup__actions";

    var startBtn = document.createElement("button");
    startBtn.type = "button";
    startBtn.className = "poi-popup__btn poi-popup__btn--primary";
    startBtn.textContent = "Jadikan asal";
    startBtn.addEventListener("click", function () {
      setPoint("start", props, coords);
      if (state.popup) state.popup.remove();
    });

    var endBtn = document.createElement("button");
    endBtn.type = "button";
    endBtn.className = "poi-popup__btn poi-popup__btn--outline";
    endBtn.textContent = "Jadikan tujuan";
    endBtn.addEventListener("click", function () {
      setPoint("end", props, coords);
      if (state.popup) state.popup.remove();
    });

    actions.append(startBtn, endBtn);
    wrap.append(title, meta, actions);

    state.popup = new maplibregl.Popup({ offset: 14 })
      .setLngLat(coords)
      .setDOMContent(wrap)
      .addTo(map);
  }

  setupSearch("start", startInput, startResults);
  setupSearch("end", endInput, endResults);

  formEl.addEventListener("submit", function (ev) {
    ev.preventDefault();
    requestRoute();
  });

  stepFreeEl.addEventListener("change", function () {
    if (state.start && state.end) {
      requestRoute();
    }
  });

  swapBtn.addEventListener("click", function () {
    var tmpPoint = state.start;
    state.start = state.end;
    state.end = tmpPoint;

    var tmpVal = startInput.value;
    startInput.value = endInput.value;
    endInput.value = tmpVal;

    if (state.start && state.end) {
      requestRoute();
    }
  });

  map.on("load", function () {
    getJSON(config.api.floors)
      .then(function (res) {
        if (!res.ok) {
          showError("Gagal memuat data lantai.");
          return;
        }

        state.floors = res.data.floors || [];
        state.buildings = res.data.buildings || [];
        state.buildingMap = {};

        // Index floor references inside each building to share the same floor objects
        var floorObjByKey = {};
        state.floors.forEach(function (floor, idx) {
          floor._srcId = "overlay-" + idx;
          floor._layerId = "overlay-layer-" + idx;
          floorObjByKey[floorKey(floor)] = floor;

          map.addSource(floor._srcId, {
            type: "image",
            url: floor.image_url,
            coordinates: floor.corners,
          });
          map.addLayer({
            id: floor._layerId,
            type: "raster",
            source: floor._srcId,
            paint: { "raster-opacity": 0.9 },
            layout: { visibility: "none" },
          });
        });

        state.buildings.forEach(function (b) {
          b.floors = (b.floors || []).map(function (f) {
            return floorObjByKey[floorKey(f)] || f;
          });
          state.buildingMap[b.building_id] = b;
        });

        // Alternative routes layer (underneath the active route, clickable to switch)
        map.addSource("alt-routes", { type: "geojson", data: EMPTY_FC });
        map.addLayer({
          id: "alt-routes-casing",
          type: "line",
          source: "alt-routes",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": "#ffffff", "line-width": 7, "line-opacity": 0.75 },
        });
        map.addLayer({
          id: "alt-routes-line",
          type: "line",
          source: "alt-routes",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: {
            "line-color": "#64748b",
            "line-width": 4,
            "line-opacity": 0.75,
            "line-dasharray": [2, 1.5],
          },
        });

        // Route line layers (above floor PNG overlays, below POI circles)
        map.addSource("route", { type: "geojson", data: EMPTY_FC });
        map.addLayer({
          id: "route-casing",
          type: "line",
          source: "route",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": "#ffffff", "line-width": 9 },
        });
        map.addLayer({
          id: "route-line",
          type: "line",
          source: "route",
          layout: { "line-join": "round", "line-cap": "round" },
          paint: { "line-color": "#1f6feb", "line-width": 5 },
        });

        // POI marker & zoom-aware label layers
        map.addSource("pois", { type: "geojson", data: EMPTY_FC });
        map.addLayer({
          id: "poi-circles",
          type: "circle",
          source: "pois",
          paint: {
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 17, 3, 20, 7],
            "circle-color": [
              "match",
              ["get", "node_type"],
              "lift", "#7c3aed",
              "stairs", "#f59e0b",
              "room", "#0ea5e9",
              "poi", "#10b981",
              "facility", "#10b981",
              "#6b7280",
            ],
            "circle-stroke-color": "#ffffff",
            "circle-stroke-width": 1.5,
          },
        });

        var labelLayout = {
          "text-field": ["get", "label"],
          "text-font": ["Noto Sans Regular"],
          "text-size": 12,
          "text-offset": [0, 1.1],
          "text-anchor": "top",
        };
        var labelPaint = {
          "text-color": "#111827",
          "text-halo-color": "#ffffff",
          "text-halo-width": 1.5,
        };

        map.addLayer({
          id: "poi-labels-always",
          type: "symbol",
          source: "pois",
          minzoom: 17.5,
          filter: ["==", ["get", "display_setting"], "always"],
          layout: labelLayout,
          paint: labelPaint,
        });

        map.addLayer({
          id: "poi-labels-zoomed",
          type: "symbol",
          source: "pois",
          minzoom: 19.5,
          filter: ["==", ["get", "display_setting"], "zoomed"],
          layout: labelLayout,
          paint: labelPaint,
        });

        // Start / destination endpoint markers
        map.addSource("route-ends", { type: "geojson", data: EMPTY_FC });
        map.addLayer({
          id: "route-ends",
          type: "circle",
          source: "route-ends",
          paint: {
            "circle-radius": 7,
            "circle-color": [
              "match",
              ["get", "role"],
              "start", "#1f6feb",
              "end", "#ef4444",
              "connector", "#7c3aed",
              "#1f6feb",
            ],
            "circle-stroke-color": "#ffffff",
            "circle-stroke-width": 3,
          },
        });

        // Clickable alternative routes on map
        map.on("mouseenter", "alt-routes-line", function () {
          map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", "alt-routes-line", function () {
          map.getCanvas().style.cursor = "";
        });
        map.on("click", "alt-routes-line", function (ev) {
          var poiHits = map.queryRenderedFeatures(ev.point, { layers: ["poi-circles"] });
          if (poiHits && poiHits.length) return;
          if (!ev.features || !ev.features.length) return;
          var rIdx = ev.features[0].properties && ev.features[0].properties.route_index;
          if (rIdx !== undefined && rIdx !== null) {
            selectRouteOption(Number(rIdx), true);
          }
        });

        // Map POI click & hover
        map.on("mouseenter", "poi-circles", function () {
          map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", "poi-circles", function () {
          map.getCanvas().style.cursor = "";
        });
        map.on("click", "poi-circles", function (ev) {
          if (!ev.features || !ev.features.length) return;
          var feat = ev.features[0];
          openPoiPopup(feat.properties, feat.geometry.coordinates.slice());
        });

        renderBuildingSwitcher();

        var init = config.initial || {};
        if (init.step_free) {
          stepFreeEl.checked = true;
        }

        if (state.buildings.length > 0) {
          var chosenBuilding = state.buildings[0];
          if (init.building) {
            var bMatch = state.buildings.find(function (b) {
              return b.building_id.toLowerCase() === init.building.toLowerCase();
            });
            if (bMatch) chosenBuilding = bMatch;
          }
          var preferredFloor = chosenBuilding.default_floor_index;
          if (init.floor !== undefined && init.floor !== "") {
            var parsedFloor = parseInt(init.floor, 10);
            if (!isNaN(parsedFloor)) preferredFloor = parsedFloor;
          }
          selectBuilding(chosenBuilding, preferredFloor, false);
          if (chosenBuilding.bounds) {
            map.fitBounds(chosenBuilding.bounds, { padding: 40, duration: 0 });
          }
        } else {
          badgeEl.textContent = "Belum ada data denah";
        }

        // Resolve optional ?dari=... & ?ke=... query params passed from / or /mulai/
        var lookups = [];
        ["start", "end"].forEach(function (role) {
          var q = (init[role] || "").trim();
          if (!q) return;
          var inputEl = role === "start" ? startInput : endInput;
          inputEl.value = q;
          lookups.push(
            getJSON(config.api.pois + "?q=" + encodeURIComponent(q))
              .then(function (r) {
                if (r.ok && r.data.features && r.data.features.length > 0) {
                  var first = r.data.features[0];
                  state[role] = {
                    node_id: first.properties.node_id,
                    label: first.properties.label || first.properties.name || first.properties.node_id,
                    floor_index: Number(first.properties.floor_index),
                    floor_label: first.properties.floor_label || "",
                    building_id: first.properties.building_id || "",
                    coords: first.geometry.coordinates,
                  };
                  inputEl.value = formatPointInput(first.properties);
                }
              })
              .catch(function () {})
          );
        });
        if (lookups.length) {
          Promise.all(lookups).then(function () {
            if (state.start && state.end) {
              requestRoute();
            }
          });
        }
      })
      .catch(function () {
        showError("Gagal memuat konfigurasi peta.");
      });
  });
})();
