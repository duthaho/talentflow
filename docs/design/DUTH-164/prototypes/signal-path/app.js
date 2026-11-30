(function () {
  "use strict";

  var M = window.TFMotion;
  var UI = window.TFUI;
  var D = window.TalentFlowDemo;
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  M.themeToggle("dark", UI.refreshTheme);
  UI.init();
  $$(".inspect").forEach(function (el) { el.classList.add("reveal-zoom"); });

  /* Signature 1: a real card moves on the board, and a signal drops through every layer below it. */
  var LENA = "c0a8f1e2-0003-4f6b-8a10-000000000003";
  var STEPS = ["screening", "interviewing", "offer_pending_approval", "offer_approved"];
  var board = $("[data-hero-board]");
  var planes = $$("[data-plane]");
  var legend = $$("[data-legend]");
  var beam = $("[data-beam]");
  var chips = $$("[data-chip]");
  var signal = function () { return getComputedStyle(document.documentElement).getPropertyValue("--signal").trim(); };

  function clearLights() {
    planes.forEach(function (p) { p.classList.remove("is-lit"); });
    legend.forEach(function (l) { l.classList.remove("is-lit"); });
    chips.forEach(function (c) { c.classList.remove("is-on"); });
    beam.classList.remove("is-on");
    beam.classList.add("is-off");
  }

  function pulse(stage, ctl) {
    return ctl
      .step(function () {
        clearLights();
        legend[0].classList.add("is-lit");
        planes[0].classList.add("is-lit");
        return UI.moveCard(board, LENA, stage, signal());
      })
      .then(function () {
        return ctl.step(function () {
          beam.classList.remove("is-off");
          void beam.getBoundingClientRect();
          beam.classList.add("is-on");
        });
      })
      .then(function () {
        return [1, 2, 3].reduce(function (p, i) {
          return p
            .then(function () { return ctl.wait(420); })
            .then(function () {
              return ctl.step(function () {
                planes[i].classList.add("is-lit");
                legend[i].classList.add("is-lit");
              });
            });
        }, Promise.resolve());
      })
      .then(function () {
        return chips.reduce(function (p, c) {
          return p
            .then(function () { return ctl.wait(c === chips[0] ? 350 : 220); })
            .then(function () { return ctl.step(function () { c.classList.add("is-on"); }); });
        }, Promise.resolve());
      })
      .then(function () { return ctl.wait(1700); });
  }

  function journey(ctl) {
    return UI.ready(board).then(function () {
      return STEPS.reduce(function (p, stage) {
        return p.then(function () { return pulse(stage, ctl); });
      }, ctl.wait(500))
        .then(function () { return ctl.wait(1200); })
        .then(function () {
          return ctl.step(function () {
            clearLights();
            return UI.reset(board);
          });
        });
    });
  }

  if (M.reduce.matches) {
    $("[data-hero-toggle]").hidden = true;
    UI.ready(board).then(function () {
      STEPS.forEach(function (s) { UI.moveCard(board, LENA, s, signal()); });
      planes.forEach(function (p) { p.classList.add("is-lit"); });
      legend.forEach(function (l) { l.classList.add("is-lit"); });
      chips.forEach(function (c) { c.classList.add("is-on"); });
    });
  } else {
    M.loop($("[data-hero-toggle]"), $(".hero"), journey);
  }

  /* Signature 2: the stack opens with scroll (CSS view timeline); steps light as they pass. */
  var xsteps = $$(".xstep");
  var io = new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (e.isIntersecting) {
        xsteps.forEach(function (s) { s.classList.toggle("is-active", s === e.target); });
      }
    });
  }, { rootMargin: "-45% 0px -45% 0px" });
  xsteps.forEach(function (s) { io.observe(s); });
  xsteps[0].classList.add("is-active");

  M.reveal(".explode, .reveal, .reveal-zoom");
  M.countUp("[data-to]");
  M.terminal("[data-terminal]");
  M.copyButtons();

  /* Signature 3 + the live demo: the move travels the circuit, or stops at the rules. */
  var demo = D.createDemo();
  var lanes = $("[data-lanes]");
  var status = $("[data-status]");
  var nodes = $$("[data-node]");
  var fill = $("[data-fill]");
  var dot = $("[data-dot]");
  var track = $(".track");
  var refusal = $("[data-refusal]");
  var selected = null;
  var arrived = null;
  $("[data-req-title]").textContent = D.REQUISITION.title;

  function label(s) { return D.LABELS[s]; }

  function render() {
    lanes.textContent = "";
    D.STAGES.forEach(function (stage) {
      var li = document.createElement("li");
      li.className = "lane";
      var name = document.createElement("span");
      name.className = "lane__name";
      name.textContent = label(stage);
      var body = document.createElement("div");
      body.className = "lane__body";
      demo.candidates().filter(function (c) { return c.stage === stage; }).forEach(function (c) {
        var b = document.createElement("button");
        b.type = "button";
        b.className = "card" + (arrived === c.id ? " is-arrived" : "");
        b.dataset.card = c.id;
        b.setAttribute("aria-pressed", String(selected === c.id));
        b.textContent = c.name;
        b.setAttribute("aria-label", c.name + ", " + label(c.stage) + (selected === c.id ? ", selected" : ""));
        body.appendChild(b);
      });
      if (selected) {
        var cur = demo.find(selected);
        if (cur.stage !== stage) {
          var t = document.createElement("button");
          t.type = "button";
          t.className = "target";
          t.dataset.target = stage;
          t.textContent = "Move here";
          var sr = document.createElement("span");
          sr.className = "sr-only";
          sr.textContent = ": " + cur.name + " to " + label(stage);
          t.appendChild(sr);
          body.appendChild(t);
        }
      }
      li.append(name, body);
      lanes.appendChild(li);
    });
    arrived = null;
  }

  function resetCircuit() {
    nodes.forEach(function (n) { n.classList.remove("is-lit", "is-fail", "is-dim"); });
    fill.getAnimations().forEach(function (an) { an.cancel(); });
    dot.getAnimations().forEach(function (an) { an.cancel(); });
    fill.style.transform = "scaleY(0)";
    dot.style.opacity = "0";
    refusal.hidden = true;
  }

  // Runs the signal down the track to the centre of node `last`, lighting nodes as it passes them.
  function travel(last, onNode) {
    var top = track.getBoundingClientRect().top;
    var h = track.offsetHeight;
    var stops = nodes.map(function (n) {
      var r = n.getBoundingClientRect();
      return Math.min(h, Math.max(0, r.top + r.height / 2 - top));
    });
    var end = stops[last];
    var ms = M.reduce.matches ? 0 : 420 * (last + 1);
    fill.style.transform = "scaleY(" + end / h + ")";
    stops.slice(0, last + 1).forEach(function (y, i) {
      setTimeout(function () { onNode(i); }, end ? (ms * y) / end : 0);
    });
    if (!ms) return Promise.resolve();
    fill.animate([{ transform: "scaleY(0)" }, { transform: "scaleY(" + end / h + ")" }], { duration: ms, easing: "linear" });
    dot.style.opacity = "1";
    return dot.animate([{ transform: "translateY(0)" }, { transform: "translateY(" + end + "px)" }], { duration: ms, easing: "linear", fill: "forwards" })
      .finished.then(function () { dot.style.opacity = "0"; }, function () {});
  }

  function run(id, to) {
    var c = demo.find(id);
    var from = c.stage;
    var res = demo.move(id, to);
    resetCircuit();
    if (!res.ok) {
      travel(1, function (i) {
        if (i === 0) nodes[0].classList.add("is-lit");
        else {
          nodes[1].classList.add("is-fail");
          nodes[2].classList.add("is-dim");
          nodes[3].classList.add("is-dim");
        }
      });
      refusal.hidden = false;
      refusal.textContent = "";
      var b = document.createElement("b");
      b.textContent = "Stopped at the rules";
      refusal.append(b, document.createTextNode(res.detail));
      status.className = "board__status is-fail";
      status.textContent = c.name + " can't go from " + label(from) + " to " + label(to) + ".";
      selected = null;
      render();
      return;
    }
    travel(3, function (i) { nodes[i].classList.add("is-lit"); });
    status.className = "board__status";
    status.textContent = c.name + " moved to " + label(to) + ". Rules passed, history saved, everyone notified.";
    selected = null;
    arrived = id;
    render();
    var card = lanes.querySelector('[data-card="' + id + '"]');
    if (card) card.focus();
  }

  lanes.addEventListener("click", function (e) {
    var target = e.target.closest("[data-target]");
    if (target && selected) { run(selected, target.dataset.target); return; }
    var card = e.target.closest("[data-card]");
    if (!card) return;
    selected = selected === card.dataset.card ? null : card.dataset.card;
    var c = selected && demo.find(selected);
    status.className = "board__status";
    status.textContent = c ? c.name + " selected. Choose a stage to move to." : "Pick a candidate to start.";
    render();
    var again = lanes.querySelector('[data-card="' + card.dataset.card + '"]');
    if (again) again.focus();
  });
  lanes.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && selected) {
      var id = selected;
      selected = null;
      render();
      lanes.querySelector('[data-card="' + id + '"]').focus();
    }
  });
  $("[data-reset]").addEventListener("click", function () {
    demo.reset();
    selected = null;
    resetCircuit();
    status.className = "board__status";
    status.textContent = "Demo reset. Pick a candidate to start.";
    render();
  });

  render();
})();
