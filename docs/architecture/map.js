// Draws every diagram on the page (Mermaid) in the page's light or dark colors, and makes each zoomable.
  (function () {
    var forced = document.documentElement.getAttribute("data-theme");
    var dark = forced ? forced === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    var hasMermaid = !!window.mermaid;
    if (hasMermaid) mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", theme: dark ? "dark" : "default",
      themeVariables: { fontFamily: "IBM Plex Sans, system-ui, sans-serif", fontSize: "14px" },
      flowchart: { htmlLabels: true, useMaxWidth: true }, sequence: { useMaxWidth: true }
    });

    async function drawAll() {
      if (!hasMermaid) return;
      var pres = Array.prototype.slice.call(document.querySelectorAll("pre.mermaid"));
      if (!pres.length) return;
      await mermaid.run({ nodes: pres });
      if (!window.svgPanZoom) return;  // the diagrams still show, just not zoomable
      document.querySelectorAll(".diagram").forEach(zoomable);
    }

    function zoomable(box) {
      var svg = box.querySelector("svg");
      if (!svg || box.classList.contains("zoomable")) return;
      var vb = svg.viewBox && svg.viewBox.baseVal;
      var ratio = vb && vb.width ? vb.height / vb.width : 0.6;
      var width = box.clientWidth;
      var tall = Math.round(Math.min(Math.max(width * ratio, 320), window.innerHeight * 0.8));
      box.classList.add("zoomable");
      box.style.height = tall + "px";
      svg.removeAttribute("height");
      svg.style.maxWidth = "none";

      var pz = svgPanZoom(svg, { zoomEnabled: true, mouseWheelZoomEnabled: false, dblClickZoomEnabled: true,
                                 controlIconsEnabled: false, fit: true, center: true, minZoom: 0.3, maxZoom: 20,
                                 zoomScaleSensitivity: 0.3 });
      var bar = document.createElement("div");
      bar.className = "zoombar";
      [["+", "Zoom in", function () { pz.zoomIn(); }],
       ["−", "Zoom out", function () { pz.zoomOut(); }],
       ["Fit", "Fit to the box", function () { pz.resize(); pz.fit(); pz.center(); }],
       ["⛶", "Full screen", function () {
          if (document.fullscreenElement) document.exitFullscreen(); else if (box.requestFullscreen) box.requestFullscreen();
       }]].forEach(function (b) {
        var btn = document.createElement("button");
        btn.type = "button"; btn.textContent = b[0]; btn.title = b[1]; btn.setAttribute("aria-label", b[1]);
        btn.addEventListener("click", b[2]);
        bar.appendChild(btn);
      });
      box.appendChild(bar);
      var hint = document.createElement("div");
      hint.className = "zoomhint";
      hint.textContent = "Drag to move · pinch or ⌘/Ctrl + scroll to zoom · double-click to zoom in";
      box.appendChild(hint);

      // Pinch on a trackpad arrives as a wheel event with ctrlKey; a plain scroll keeps scrolling the page.
      box.addEventListener("wheel", function (e) {
        if (!(e.ctrlKey || e.metaKey || document.fullscreenElement === box)) return;
        e.preventDefault();
        var r = svg.getBoundingClientRect();
        var factor = Math.exp(-e.deltaY * (e.ctrlKey && !e.metaKey ? 0.01 : 0.002));
        pz.zoomAtPointBy(factor, { x: e.clientX - r.left, y: e.clientY - r.top });
      }, { passive: false });

      box.addEventListener("fullscreenchange", function () {
        box.style.height = document.fullscreenElement === box ? "100vh" : tall + "px";
        setTimeout(function () { pz.resize(); pz.fit(); pz.center(); }, 50);
      });
      window.addEventListener("resize", function () { pz.resize(); pz.fit(); pz.center(); });
    }

    drawAll();
  })();
