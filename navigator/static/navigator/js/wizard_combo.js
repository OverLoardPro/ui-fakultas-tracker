(function () {
  "use strict";

  var form = document.querySelector(".wizard__form");
  if (!form) return;
  var poisUrl = form.getAttribute("data-pois-url") || "/api/pois/";

  function selectedBuilding() {
    var checked = form.querySelector('input[name="building"]:checked');
    return checked ? checked.value : "";
  }

  function formatDisplay(props) { // display format
    var name = props.label || props.name || props.node_id;
    return props.floor_label ? name + " [" + props.floor_label + "]" : name;
  }

  function attachCombo(inputId, hiddenId, listId) {
    var inputEl = document.getElementById(inputId);
    var hiddenEl = document.getElementById(hiddenId);
    var listEl = document.getElementById(listId);
    if (!inputEl || !hiddenEl || !listEl) return;

    var timer = null;
    var items = [];
    var activeIdx = -1;

    function closeList() {
      listEl.hidden = true;
      activeIdx = -1;
    }

    function choose(feat) {
      var props = feat.properties;
      inputEl.value = formatDisplay(props);   // e.g. "Female Musholla [D]"
      hiddenEl.value = props.node_id;         // exact node_id for /navigasi/
      closeList();
    }

    function render(features) {
      while (listEl.firstChild) listEl.removeChild(listEl.firstChild);
      items = (features || []).slice(0, 8);
      activeIdx = -1;
      if (!items.length) {
        closeList();
        return;
      }

      items.forEach(function (feat) {
        var props = feat.properties;
        var li = document.createElement("li");
        li.setAttribute("role", "option");

        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "combo-list__btn";

        var left = document.createElement("span");
        var title = document.createElement("span");
        title.className = "combo-list__title";
        title.textContent = props.label || props.name || props.node_id;

        var sub = document.createElement("span");
        sub.className = "combo-list__sub";
        sub.textContent = props.type_label || props.node_type || "";
        left.append(title, sub);

        var tag = document.createElement("span");
        tag.className = "floor-tag";
        tag.textContent = (props.floor_label || props.floor_index);

        btn.append(left, tag);
        btn.addEventListener("mousedown", function (ev) {
          ev.preventDefault();
          choose(feat);
        });

        li.appendChild(btn);
        listEl.appendChild(li);
      });

      listEl.hidden = false;
    }

    function fetchOptions() {
      var params = new URLSearchParams();
      var bldg = selectedBuilding();
      var q = hiddenEl.value ? "" : inputEl.value.replace(/\s*\[[^\]]+\]\s*$/, "").trim();
      if (bldg) params.set("building", bldg);
      if (q) params.set("q", q);

      fetch(poisUrl + "?" + params.toString(), { headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) { if (data) render(data.features); })
        .catch(function () {});
    }

    inputEl.addEventListener("focus", fetchOptions);
    inputEl.addEventListener("input", function () {
      hiddenEl.value = "";
      if (timer) clearTimeout(timer);
      timer = setTimeout(fetchOptions, 180);
    });

    inputEl.addEventListener("keydown", function (ev) {
      if (listEl.hidden || !items.length) return;
      var buttons = listEl.querySelectorAll(".combo-list__btn");
      if (ev.key === "ArrowDown") {
        ev.preventDefault();
        activeIdx = (activeIdx + 1) % items.length;
      } else if (ev.key === "ArrowUp") {
        ev.preventDefault();
        activeIdx = (activeIdx - 1 + items.length) % items.length;
      } else if (ev.key === "Enter") {
        ev.preventDefault();
        choose(items[activeIdx >= 0 ? activeIdx : 0]);
        return;
      } else if (ev.key === "Escape") {
        closeList();
        return;
      } else {
        return;
      }
      buttons.forEach(function (b, i) { b.classList.toggle("is-active", i === activeIdx); });
    });

    inputEl.addEventListener("blur", function () {
      setTimeout(closeList, 150);
    });

    // Clear stale choices if the user switches to a different building card
    form.querySelectorAll('input[name="building"]').forEach(function (radio) {
      radio.addEventListener("change", function () {
        inputEl.value = "";
        hiddenEl.value = "";
        closeList();
      });
    });
  }

  attachCombo("id_dari", "start-node-id", "dari-results");
  attachCombo("id_ke", "end-node-id", "ke-results");
})();