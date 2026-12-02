/* Campus overview map: OSM basemap + one marker per Fasilkom zone. */
(function () {
  "use strict";

  var config = NavMap.readConfig();
  var map = NavMap.createMap("campus-map", config);

  (config.zones || []).forEach(function (zone) {
    var popup = document.createElement("div");
    var name = document.createElement("div");
    var desc = document.createElement("div");
    name.className = "zone-popup__name";
    desc.className = "zone-popup__desc";
    name.textContent = zone.name;
    desc.textContent = zone.description;
    popup.append(name, desc);

    new maplibregl.Marker({ color: "#1f6feb" })
      .setLngLat([zone.lng, zone.lat])
      .setPopup(new maplibregl.Popup({ offset: 28 }).setDOMContent(popup))
      .addTo(map);
  });
})();
