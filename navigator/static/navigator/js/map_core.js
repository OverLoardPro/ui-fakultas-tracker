/* Shared MapLibre GL JS setup using OpenFreeMap Positron vector tiles. */
(function () {
  "use strict";

  var BASEMAP_STYLE = "https://tiles.openfreemap.org/styles/positron";

  var BOUNDS = [
    [106.8150, -6.3760], // [minLng (Kukusan), minLat (FT/Fasilkom)
    [106.8380, -6.3460], // [maxLng (Margonda), maxLat (Asrama UI)
  ];

  var CAMPUS_POLYGON = {
    type: "Polygon",
    coordinates: [[
      [106.8175, -6.3745], // Southwest (Kukusan / FT)
      [106.8345, -6.3745], // Southeast (Margonda / Fasilkom)
      [106.8345, -6.3480], // Northeast (UI Station / Asrama)
      [106.8175, -6.3480], // Northwest
      [106.8175, -6.3745], // Close ring (must match first point)
    ]],
  };

  function readConfig(id) {
    var el = document.getElementById(id || "map-config");
    return el ? JSON.parse(el.textContent) : {};
  }

  function createMap(containerId, config) {
    var center = config.center || { lng: 106.8275, lat: -6.365 };
    var map = new maplibregl.Map({
      container: containerId,
      style: BASEMAP_STYLE,
      center: [center.lng, center.lat],
      zoom: config.zoom || 18,
      minZoom: config.minZoom || 14.5,
      maxZoom: 22,
      maxBounds: config.maxBounds || BOUNDS,
      attributionControl: { compact: true },
    });
    
      map.on("load", function () {
      var withinCampus = ["within", CAMPUS_POLYGON];

      map.getStyle().layers.forEach(function (layer) {
        // Skip our own indoor POI label layers
        if (layer.id.indexOf("poi-labels-") === 0) return;

        // Hide all basemap text/POI labels outside UI_CAMPUS_POLYGON
        if (layer.type === "symbol") {
          var existing = map.getFilter(layer.id);
          map.setFilter(
            layer.id,
            existing ? ["all", existing, withinCampus] : withinCampus
          );
        }
      });
    });

    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    return map;
  }

  window.NavMap = {
    BASEMAP_STYLE: BASEMAP_STYLE,
    readConfig: readConfig,
    createMap: createMap,
  };
})();
