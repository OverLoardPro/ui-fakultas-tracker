/* Shared MapLibre helpers. JavaScript is limited to map control only. */
(function () {
  "use strict";

  // OpenFreeMap "Positron" vector style (OpenStreetMap data, no API key).
  // Note: tile.openstreetmap.org blocks localhost/dev usage and CARTO now
  // requires an API key, so neither is used here.
  var BASEMAP_STYLE = "https://tiles.openfreemap.org/styles/positron";

  function readConfig(id) {
    var el = document.getElementById(id || "map-config");
    return el ? JSON.parse(el.textContent) : {};
  }

  function createMap(containerId, config) {
    var map = new maplibregl.Map({
      container: containerId,
      style: BASEMAP_STYLE,
      center: [config.center.lng, config.center.lat],
      zoom: config.zoom,
      maxZoom: 22,
      attributionControl: { compact: true },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "bottom-right");
    return map;
  }

  window.NavMap = { BASEMAP_STYLE: BASEMAP_STYLE, readConfig: readConfig, createMap: createMap };
})();
