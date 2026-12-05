/* Campus overview map: OSM basemap + one marker per Fasilkom building. */
(function () {
  "use strict";

  var config = NavMap.readConfig();
  var map = NavMap.createMap("campus-map", config);

  (config.buildings || []).forEach(function (building) {
    var popup = document.createElement("div");
    var name = document.createElement("div");
    var desc = document.createElement("div");
    name.className = "building-popup__name";
    desc.className = "building-popup__desc";
    name.textContent = building.name;
    desc.textContent = building.description;
    popup.append(name, desc);

    new maplibregl.Marker({ color: "#1f6feb" })
      .setLngLat([building.lng, building.lat])
      .setPopup(new maplibregl.Popup({ offset: 28 }).setDOMContent(popup))
      .addTo(map);
  });
})();
