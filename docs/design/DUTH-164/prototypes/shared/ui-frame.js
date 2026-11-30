// Embeds the script-free snapshots of the real web/ screens (ui/*.html, made by capture/snapshot-ui.cjs)
// and lets a concept crop, zoom and re-arrange them. The frames are sandboxed without scripts;
// same-origin access lets this file move a real board card from the outside.
(function () {
  "use strict";

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  var frames = [];

  function theme() {
    return document.documentElement.dataset.theme === "light" ? "light" : "dark";
  }

  function layout(wrap) {
    var iframe = wrap.querySelector("iframe");
    var w = Number(wrap.dataset.w || 1440);
    var h = Number(wrap.dataset.h || 1000);
    var cx = Number(wrap.dataset.cx || 0);
    var cy = Number(wrap.dataset.cy || 0);
    var cw = Number(wrap.dataset.cw || w);
    var s = wrap.clientWidth / cw;
    iframe.style.width = w + "px";
    iframe.style.height = h + "px";
    iframe.style.transform = "translate(" + -cx * s + "px," + -cy * s + "px) scale(" + s + ")";
  }

  function load(wrap) {
    var iframe = wrap.querySelector("iframe");
    var src = "../ui/" + wrap.dataset.screen + "-" + theme() + ".html";
    if (iframe.getAttribute("src") !== src) iframe.setAttribute("src", src);
  }

  function init(root) {
    (root || document).querySelectorAll("[data-ui-frame]").forEach(function (wrap) {
      if (wrap.querySelector("iframe")) return;
      var iframe = document.createElement("iframe");
      iframe.setAttribute("sandbox", "allow-same-origin");
      iframe.setAttribute("aria-hidden", "true");
      iframe.setAttribute("tabindex", "-1");
      iframe.setAttribute("title", wrap.dataset.title || "TalentFlow screen");
      iframe.setAttribute("loading", wrap.dataset.eager ? "eager" : "lazy");
      wrap.appendChild(iframe);
      frames.push(wrap);
      load(wrap);
      layout(wrap);
    });
  }

  function doc(wrap) {
    var iframe = wrap.querySelector("iframe");
    return iframe && iframe.contentDocument && iframe.contentDocument.readyState !== "loading" ? iframe.contentDocument : null;
  }

  function ready(wrap) {
    return new Promise(function (resolve) {
      var iframe = wrap.querySelector("iframe");
      function check() {
        var d = doc(wrap);
        if (d && d.querySelector("body *")) resolve(d);
        else setTimeout(check, 60);
      }
      iframe.addEventListener("load", check, { once: true });
      check();
    });
  }

  function recount(d) {
    d.querySelectorAll("section[data-stage]").forEach(function (section) {
      var badge = section.querySelector("header [aria-label$='candidates'], header [aria-label$='candidate']");
      if (badge) badge.textContent = String(section.querySelectorAll("li[data-candidate-id]").length);
    });
  }

  // FLIP-moves a real candidate card into another stage column inside the board snapshot.
  function moveCard(wrap, id, stage, accent) {
    var d = doc(wrap);
    if (!d) return Promise.resolve();
    var card = d.querySelector('li[data-candidate-id="' + id + '"]');
    var list = d.querySelector('section[data-stage="' + stage + '"] ul');
    if (!card || !list) return Promise.resolve();
    var first = card.getBoundingClientRect();
    list.insertBefore(card, list.firstChild);
    recount(d);
    var last = card.getBoundingClientRect();
    card.style.outline = "3px solid " + (accent || "#c2410c");
    card.style.outlineOffset = "2px";
    card.style.position = "relative";
    card.style.zIndex = "5";
    if (reduce.matches) return Promise.resolve();
    var anim = card.animate(
      [
        { transform: "translate(" + (first.left - last.left) + "px," + (first.top - last.top) + "px) rotate(0deg)", boxShadow: "0 0 0 rgba(0,0,0,0)" },
        { transform: "translate(" + (first.left - last.left) / 2 + "px," + ((first.top - last.top) / 2 - 28) + "px) rotate(-2.5deg) scale(1.06)", boxShadow: "0 24px 40px rgba(0,0,0,.28)", offset: 0.5 },
        { transform: "none", boxShadow: "0 0 0 rgba(0,0,0,0)" },
      ],
      { duration: 900, easing: "cubic-bezier(.3,.7,.2,1)" }
    );
    return anim.finished.catch(function () {});
  }

  function reset(wrap) {
    var iframe = wrap.querySelector("iframe");
    var src = iframe.getAttribute("src");
    iframe.setAttribute("src", "about:blank");
    iframe.setAttribute("src", src);
    return ready(wrap);
  }

  function refreshTheme() {
    frames.forEach(load);
  }

  var pending = false;
  window.addEventListener("resize", function () {
    if (pending) return;
    pending = true;
    requestAnimationFrame(function () {
      pending = false;
      frames.forEach(layout);
    });
  });

  window.TFUI = { init: init, ready: ready, moveCard: moveCard, reset: reset, refreshTheme: refreshTheme, layout: layout, reduce: reduce };
})();
