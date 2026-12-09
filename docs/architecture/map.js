// Draws every diagram on the page (Mermaid) in robin-site's colors, always light, and makes each zoomable.
  (function () {
    var hasMermaid = !!window.mermaid;
    if (hasMermaid) mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", theme: "base",
      themeVariables: { fontFamily: "Inter, system-ui, sans-serif", fontSize: "14px", background: "#ffffff",
        primaryColor: "#ffffff", primaryBorderColor: "#2a7576", primaryTextColor: "#1c2024", lineColor: "#6a7178",
        secondaryColor: "#d6ecea", tertiaryColor: "#fbfaf6", edgeLabelBackground: "#fbfaf6", clusterBkg: "#fbfaf6",
        actorBkg: "#ffffff", actorBorder: "#2a7576", noteBkgColor: "#fbe7dc", noteBorderColor: "#d4622a",
        signalColor: "#1c2024", signalTextColor: "#1c2024" },
      flowchart: { htmlLabels: true, useMaxWidth: true }, sequence: { useMaxWidth: true }
    });

    async function drawAll() {
      if (!hasMermaid) return;
      var pres = Array.prototype.slice.call(document.querySelectorAll("pre.mermaid"));
      if (!pres.length) return;
      // Labels are measured as they're drawn: wait for the page's fonts, or longer labels are cut off.
      if (document.fonts && document.fonts.ready) { try { await document.fonts.ready; } catch (e) {} }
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
      // No taller than the diagram drawn a little larger than its own size, so a narrow diagram isn't blown up.
      var natural = vb && vb.width ? vb.height * Math.min(1.25, width / vb.width) : Infinity;
      var tall = Math.round(Math.min(Math.max(width * ratio, 320), window.innerHeight * 0.8, Math.max(natural, 320)));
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
