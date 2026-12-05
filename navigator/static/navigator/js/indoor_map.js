/*
 * Indoor navigator map.
 * Design phase: OSM basemap centred on the selected building.
 * Later: fetch() the floor plan overlay / GeoJSON and route for
 * config.building + config.floor, and swap floors without a page reload.
 */
(function () {
  "use strict";

  var config = NavMap.readConfig();
  NavMap.createMap("indoor-map", config);
})();
