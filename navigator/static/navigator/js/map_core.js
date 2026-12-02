/* Shared MapLibre GL JS setup using OpenFreeMap Positron vector tiles. */
(function () {
  "use strict";

  var BASEMAP_STYLE = "https://tiles.openfreemap.org/styles/positron";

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
      maxZoom: 22,
      attributionControl: { compact: true },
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
