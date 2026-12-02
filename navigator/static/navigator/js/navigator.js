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

  function formatPoiMeta(props) {
    var parts = [];
    if (state.buildings.length > 1 && props.building_id) {
      var b = state.buildingMap[props.building_id];
      parts.push(b ? b.building_name : props.building_id);
    }
    if (props.floor_label) {
      parts.push(props.floor_label);
    }
    if (props.type_label || props.node_type) {
      parts.push(props.type_label || props.node_type);
    }
    return parts.join(" · ");
  }

  function resetRouteDisplay() {
    state.lastRoute = null;
    if (map.getSource("route")) {
      map.getSource("route").setData(EMPTY_FC);
    }
    if (map.getSource("route-ends")) {
      map.getSource("route-ends").setData(EMPTY_FC);
    }
    summaryTimeEl.textContent = "– mnt";
    summaryMetaEl.textContent = "Pilih titik awal & tujuan";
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
    ["route-casing", "route-line", "route-ends"].forEach(function (layerId) {
      if (map.getLayer(layerId)) {
        map.setFilter(layerId, filter);
      }
    });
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

    badgeEl.textContent = floor.floor_label + " · " + (floor.building_name || floor.building_id);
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
      building_id: props.building_id || "",
      coords: coords,
    };
    inputEl.value = state[role].label;
    hideResults(inputEl, listEl);
    clearError();

    if (state.start && state.end) {
      requestRoute();
    }
  }

  function renderResults(role, inputEl, listEl, features) {
    clearChildren(listEl);
    var slice = (features || []).slice(0, 8);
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

    function runQuery() {
      var q = inputEl.value.trim();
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
      timer = setTimeout(runQuery, 200);
    });

    inputEl.addEventListener("focus", function () {
      if (timer) clearTimeout(timer);
      runQuery();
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
    var multiBuilding = state.buildings.length > 1;
    var trail = [];

    features.forEach(function (feat) {
      var p = feat.properties || {};
      var label = p.floor_label || ("Lantai " + p.floor_index);
      if (!p.building_id) {
        label = "Outdoor";
      } else if (multiBuilding) {
        var b = state.buildingMap[p.building_id];
        label = (b ? b.building_name : p.building_id) + " " + label;
      }
      if (!trail.length || trail[trail.length - 1] !== label) {
        trail.push(label);
      }
    });

    if (!trail.length && routeData.start && routeData.start.floor_label) {
      trail.push(routeData.start.floor_label);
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
    if (!coords.length && routeData.start) {
      coords.push([routeData.start.lng, routeData.start.lat]);
    }
    if (!coords.length) return;

    var bounds = new maplibregl.LngLatBounds(coords[0], coords[0]);
    coords.forEach(function (c) {
      bounds.extend(c);
    });
    map.fitBounds(bounds, { padding: 80, maxZoom: 20.5 });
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

        if (map.getSource("route")) {
          map.getSource("route").setData(data.route || EMPTY_FC);
        }

        var endFeatures = [];
        if (data.start) {
          endFeatures.push({
            type: "Feature",
            geometry: { type: "Point", coordinates: [data.start.lng, data.start.lat] },
            properties: {
              role: "start",
              building_id: data.start.building_id || "",
              floor_index: data.start.floor_index,
            },
          });
        }
        if (data.end) {
          endFeatures.push({
            type: "Feature",
            geometry: { type: "Point", coordinates: [data.end.lng, data.end.lat] },
            properties: {
              role: "end",
              building_id: data.end.building_id || "",
              floor_index: data.end.floor_index,
            },
          });
        }
        (data.transitions || []).forEach(function (tr) {
          endFeatures.push({
            type: "Feature",
            geometry: { type: "Point", coordinates: [tr.from_lng, tr.from_lat] },
            properties: {
              role: "connector",
              building_id: tr.from_building_id || "",
              floor_index: tr.from_floor_index,
            },
          });
          endFeatures.push({
            type: "Feature",
            geometry: { type: "Point", coordinates: [tr.lng, tr.lat] },
            properties: {
              role: "connector",
              building_id: tr.building_id || "",
              floor_index: tr.floor_index,
            },
          });
        });
        if (map.getSource("route-ends")) {
          map.getSource("route-ends").setData({
            type: "FeatureCollection",
            features: endFeatures,
          });
        }

        var secs = Number(data.estimated_time_s || 0);
        summaryTimeEl.textContent = secs < 60 ? "< 1 mnt" : Math.round(secs / 60) + " mnt";
        var trail = buildLegTrail(data);
        summaryMetaEl.textContent =
          Math.round(Number(data.distance_m || 0)) +
          " m" +
          (trail.length ? " · " + trail.join(" → ") : "");

        clearChildren(stepsListEl);
        var steps = data.steps || [];
        steps.forEach(function (step, idx) {
          var li = document.createElement("li");
          li.className = "steps__item";

          var num = document.createElement("span");
          num.className = "steps__num";
          num.textContent = String(idx + 1);

          var text = document.createElement("span");
          text.textContent = step.text;

          li.append(num, text);

          var targetFloor = findFloor(step.building_id, step.floor_index);
          if (targetFloor) {
            li.classList.add("steps__item--clickable");
            li.addEventListener("click", function () {
              setActiveFloor(targetFloor);
              fitRouteOnFloor(data, targetFloor);
            });
          }

          stepsListEl.appendChild(li);
        });
        stepsEmptyEl.hidden = steps.length > 0;

        var startFloor = data.start ? findFloor(data.start.building_id, data.start.floor_index) : null;
        if (startFloor) {
          setActiveFloor(startFloor);
          fitRouteOnFloor(data, startFloor);
        } else if (state.activeFloor) {
          applyRouteFilter(state.activeFloor);
        }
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
                    building_id: first.properties.building_id || "",
                    coords: first.geometry.coordinates,
                  };
                  inputEl.value = state[role].label;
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
