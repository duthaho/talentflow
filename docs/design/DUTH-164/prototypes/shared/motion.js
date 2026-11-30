(function () {
  "use strict";

  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  var root = document.documentElement;

  function wait(ms) {
    return new Promise(function (r) {
      setTimeout(r, reduce.matches ? 0 : ms);
    });
  }

  // Adds .is-in once an element enters the viewport. CSS scroll timelines do the scroll-linked
  // work where supported; this is the fallback and the trigger for one-shot reveals.
  function reveal(selector) {
    var items = document.querySelectorAll(selector);
    if (!("IntersectionObserver" in window)) {
      items.forEach(function (el) {
        el.classList.add("is-in");
      });
      return;
    }
    var io = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (e) {
          if (e.isIntersecting) {
            e.target.classList.add("is-in");
            io.unobserve(e.target);
          }
        });
      },
      { threshold: 0.2 }
    );
    items.forEach(function (el) {
      io.observe(el);
    });
  }

  function countUp(selector) {
    document.querySelectorAll(selector).forEach(function (el) {
      var end = Number(el.dataset.to);
      var decimals = (el.dataset.to.split(".")[1] || "").length;
      el.textContent = (reduce.matches ? end : 0).toFixed(decimals);
      if (reduce.matches) return;
      var io = new IntersectionObserver(function (entries) {
        if (!entries[0].isIntersecting) return;
        io.disconnect();
        var start = performance.now();
        (function tick(now) {
          var t = Math.min(1, (now - start) / 1400);
          el.textContent = (end * (1 - Math.pow(1 - t, 3))).toFixed(decimals);
          if (t < 1) requestAnimationFrame(tick);
        })(start);
      });
      io.observe(el);
    });
  }

  function typeOut(el, text) {
    if (reduce.matches) {
      el.textContent = text;
      return Promise.resolve();
    }
    el.textContent = "";
    return new Promise(function (resolve) {
      var i = 0;
      (function step() {
        el.textContent = text.slice(0, ++i);
        if (i < text.length) setTimeout(step, 28 + Math.random() * 40);
        else resolve();
      })();
    });
  }

  function terminal(selector) {
    document.querySelectorAll(selector).forEach(function (term) {
      var lines = Array.prototype.slice.call(term.querySelectorAll("[data-line]"));
      lines.forEach(function (l) {
        l.dataset.text = l.textContent;
        if (!reduce.matches) l.textContent = "";
      });
      var io = new IntersectionObserver(function (entries) {
        if (!entries[0].isIntersecting) return;
        io.disconnect();
        lines.reduce(function (p, l) {
          return p.then(function () {
            return l.hasAttribute("data-type") ? typeOut(l, l.dataset.text) : wait(260).then(function () {
              l.textContent = l.dataset.text;
            });
          });
        }, Promise.resolve());
      });
      io.observe(term);
    });
  }

  function copyButtons() {
    document.querySelectorAll("[data-copy]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var text = btn.dataset.copy;
        var done = function () {
          var label = btn.textContent;
          btn.textContent = "Copied";
          setTimeout(function () {
            btn.textContent = label;
          }, 1600);
        };
        if (navigator.clipboard) navigator.clipboard.writeText(text).then(done, done);
        else done();
      });
    });
  }

  // A looping hero sequence the visitor can pause (WCAG 2.2.2); it also pauses off-screen.
  // `run(ctl)` must only advance through ctl.wait() and ctl.step(), so a pause holds the
  // sequence exactly where it is: timers stop counting, pending steps wait, and every
  // running animation in `root` (and in the same-origin iframes inside it) is paused.
  function loop(button, root, run) {
    var playing = !reduce.matches;
    var visible = true;
    var held = [];
    var waiters = [];

    function active() {
      return playing && visible;
    }

    function animations() {
      var list = root.getAnimations({ subtree: true });
      root.querySelectorAll("iframe").forEach(function (f) {
        var d = f.contentDocument;
        if (d && d.getAnimations) list = list.concat(d.getAnimations());
      });
      return list;
    }

    function apply() {
      if (active()) {
        held.forEach(function (a) {
          if (a.playState === "paused") a.play();
        });
        held = [];
        var ready = waiters;
        waiters = [];
        ready.forEach(function (resolve) { resolve(); });
      } else {
        animations().forEach(function (a) {
          if (a.playState === "running") {
            a.pause();
            held.push(a);
          }
        });
      }
      button.setAttribute("aria-pressed", String(!playing));
      button.querySelector("[data-label]").textContent = playing ? "Pause" : "Play";
    }

    function gate() {
      return active() ? Promise.resolve() : new Promise(function (resolve) { waiters.push(resolve); });
    }

    function wait(ms) {
      return new Promise(function (resolve) {
        var left = ms;
        var last = performance.now();
        (function tick() {
          var now = performance.now();
          if (active()) left -= now - last;
          last = now;
          if (left <= 0) gate().then(resolve);
          else setTimeout(tick, Math.min(40, Math.max(1, left)));
        })();
      });
    }

    var ctl = {
      wait: wait,
      step: function (fn) {
        return gate().then(fn);
      },
    };

    button.addEventListener("click", function () {
      playing = !playing;
      apply();
    });
    new IntersectionObserver(function (entries) {
      visible = entries[0].isIntersecting;
      apply();
    }).observe(root);
    apply();

    (function cycle() {
      gate()
        .then(function () { return run(ctl); })
        .then(function () { return wait(900); })
        .then(cycle);
    })();
  }

  function themeToggle(defaultTheme, onChange) {
    var toggle = document.querySelector("[data-theme-toggle]");
    var params = new URLSearchParams(location.search);
    var requested = params.get("theme");
    var prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = requested === "light" || requested === "dark" ? requested : defaultTheme === "system" ? (prefersDark ? "dark" : "light") : defaultTheme;
    function sync() {
      var dark = root.dataset.theme === "dark";
      toggle.querySelector("[data-label]").textContent = dark ? "Light" : "Dark";
      toggle.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
    }
    toggle.addEventListener("click", function () {
      root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
      sync();
      if (onChange) onChange();
    });
    sync();
  }

  window.TFMotion = { wait: wait, reveal: reveal, countUp: countUp, terminal: terminal, copyButtons: copyButtons, loop: loop, themeToggle: themeToggle, reduce: reduce };
})();
