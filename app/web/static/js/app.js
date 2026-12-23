// PharmaBill browser code. The shared part comes first (read-only for page packages); each page
// package (docs/screens.md section 10) edits only between its own "// == Pn ==" markers.

// == shared ==
(function () {
  "use strict";

  // Yes/no box for any form or submit button with data-confirm="question" (data-confirm-ok="Discard"
  // names the yes button). Uses the one <dialog id="confirm-dialog"> in base.html.
  var confirmDlg = document.getElementById("confirm-dialog");
  var confirmOk = confirmDlg && confirmDlg.querySelector("[data-confirm-ok]");
  var confirmOkDefault = confirmOk ? confirmOk.textContent : "";
  function askYes(message, okLabel) {
    if (!confirmDlg || !confirmDlg.showModal) return Promise.resolve(window.confirm(message));
    confirmDlg.querySelector(".dialog-text").textContent = message;
    confirmOk.textContent = okLabel || confirmOkDefault;
    confirmDlg.returnValue = "";
    confirmDlg.showModal();
    return new Promise(function (resolve) {
      confirmDlg.addEventListener("close", function () { resolve(confirmDlg.returnValue === "ok"); }, { once: true });
    });
  }
  // Capture phase: runs before the one-press handler below, which then sees the cancelled send.
  document.addEventListener("submit", function (e) {
    var form = e.target;
    var btn = e.submitter || null;
    var asker = btn && btn.hasAttribute("data-confirm") ? btn : form;
    var msg = asker.getAttribute && asker.getAttribute("data-confirm");
    if (!msg || form.getAttribute("data-confirmed") === "1") return;
    e.preventDefault();
    askYes(msg, asker.getAttribute("data-confirm-ok")).then(function (yes) {
      if (!yes) return;
      form.setAttribute("data-confirmed", "1");
      if (form.requestSubmit) { form.requestSubmit(btn); } else { form.submit(); }
      form.removeAttribute("data-confirmed");
    });
  }, true);

  // Clicks: open/close dialogs, close menus, print.
  document.addEventListener("click", function (e) {
    var target = e.target;
    document.querySelectorAll("details.menu[open]").forEach(function (m) {
      if (!m.contains(target) || target.closest(".menu-item, .row-menu a")) m.open = false;
    });
    var opener = target.closest("[data-dialog-open]");
    if (opener) {
      // data-dialog-open="id", or empty for the <dialog> right after the button (confirm_button macro)
      var id = opener.getAttribute("data-dialog-open");
      var dlg = id ? document.getElementById(id) : opener.nextElementSibling;
      if (dlg && dlg.showModal) dlg.showModal();
      return;
    }
    var use = target.closest("[data-use-name]");
    if (use) {
      var nameBox = use.parentNode.querySelector("input[name='line_desc']");
      nameBox.value = use.getAttribute("data-use-name");
      nameBox.dispatchEvent(new Event("input", { bubbles: true }));
      use.remove();
      nameBox.focus();
      return;
    }
    var filters = target.closest("[data-filters-toggle]");
    if (filters) {
      filters.setAttribute("aria-expanded", filters.closest("form").classList.toggle("is-open"));
      return;
    }
    var closer = target.closest("[data-dialog-close]");
    if (closer) { closer.closest("dialog").close(); return; }
    if (target.tagName === "DIALOG" && target.open) {
      // A click on the dimmed backdrop lands on the <dialog> itself, outside its box.
      var r = target.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) target.close();
      return;
    }
    if (target.closest("[data-print]")) { window.print(); return; }
    var tClose = target.closest("[data-toast-close]");
    if (tClose) dismissToast(tClose.closest(".toast"));
  });
  // A row's menu stays open under its own dialog (a closed one would hide it) and closes with it.
  document.addEventListener("close", function (e) {
    var menu = e.target.closest("details.menu");
    if (menu) menu.open = false;
  }, true);
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    document.querySelectorAll("details.menu[open]").forEach(function (m) {
      m.open = false;
      m.querySelector("summary").focus();
    });
  });

  // Toasts: leave after 5 s (kept while the pointer rests on them); error toasts stay until closed.
  var toastRegion = document.querySelector(".toast-region");
  function dismissToast(el) {
    if (!el || el.classList.contains("is-leaving")) return;
    el.classList.add("is-leaving");
    window.setTimeout(function () { el.remove(); }, 220);
  }
  function armToast(el) {
    if (el.classList.contains("toast-error")) return;
    var timer = window.setTimeout(function () { dismissToast(el); }, 5000);
    el.addEventListener("pointerenter", function () { window.clearTimeout(timer); });
    el.addEventListener("pointerleave", function () { timer = window.setTimeout(function () { dismissToast(el); }, 2000); });
  }
  document.querySelectorAll(".toast-region .toast").forEach(armToast);

  // For page code: PB.toast("Saved"), PB.toast("Could not save", "error"); PB.confirm("Sure?").then(...)
  window.PB = {
    confirm: askYes,
    toast: function (text, tone) {
      if (!toastRegion) return;
      var el = document.createElement("div");
      el.className = "toast" + (tone ? " toast-" + tone : "");
      el.setAttribute("role", "status");
      var span = document.createElement("span");
      span.textContent = text;
      var close = document.createElement("button");
      close.type = "button";
      close.className = "toast-close";
      close.setAttribute("data-toast-close", "");
      close.textContent = toastRegion.getAttribute("data-close-label") || "Close";
      el.appendChild(span);
      el.appendChild(close);
      toastRegion.appendChild(el);
      armToast(el);
    }
  };
  // One press only: once a normal form is sent (Confirm, Save, Pay...), a second tap is ignored
  // and the buttons go grey until the next page loads. Forms sent in the background are skipped
  // because their own code already stopped the normal send.
  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (e.defaultPrevented || !form || (form.method || "").toLowerCase() !== "post") { return; }
    if (form.getAttribute("data-submitting") === "1") { e.preventDefault(); return; }
    form.setAttribute("data-submitting", "1");
    window.setTimeout(function () {
      form.querySelectorAll("button[type='submit'], input[type='submit']").forEach(function (b) {
        b.disabled = true;
        b.classList.add("is-busy");
      });
    }, 0);
    // If the network fails, let them try again after a while.
    window.setTimeout(function () {
      form.removeAttribute("data-submitting");
      form.querySelectorAll(".is-busy").forEach(function (b) { b.disabled = false; b.classList.remove("is-busy"); });
    }, 20000);
  });
  window.addEventListener("pageshow", function (e) {
    if (!e.persisted) { return; }  // came Back to a cached page: buttons must work again
    document.querySelectorAll("form[data-submitting]").forEach(function (f) {
      f.removeAttribute("data-submitting");
      f.querySelectorAll(".is-busy").forEach(function (b) { b.disabled = false; b.classList.remove("is-busy"); });
    });
  });
})();
// == end shared ==

// == P1 bills-check ==
(function () {
  "use strict";

  // 1. Upload queue (runs on every page on purpose): photos are kept in IndexedDB until the server
  // has them, so a photo taken with bad Wi-Fi is sent later instead of lost.
  var retryBanner = document.getElementById("upload-retry-banner");
  var retryText = document.getElementById("upload-retry-text");
  var retryNowBtn = document.getElementById("upload-retry-now");
  var retryClearBtn = document.getElementById("upload-retry-clear");
  var DB_NAME = "pharmabill_upload_queue";
  var STORE_NAME = "pending_uploads";

  function openQueueDb() {
    return new Promise(function (resolve, reject) {
      if (!window.indexedDB) {
        reject(new Error("no_indexeddb"));
        return;
      }
      var req = window.indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = function () {
        var db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME, { keyPath: "id" });
        }
      };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error || new Error("idb_error")); };
    });
  }

  // One transaction on the queue store; `work(store)` returns the request whose result is wanted (or nothing).
  function idbRun(mode, work) {
    return openQueueDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE_NAME, mode);
        var req = work(tx.objectStore(STORE_NAME));
        tx.oncomplete = function () { db.close(); resolve(req ? req.result : undefined); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }
  function idbGetAll() { return idbRun("readonly", function (s) { return s.getAll(); }).then(function (r) { return r || []; }); }
  function idbPut(item) { return idbRun("readwrite", function (s) { s.put(item); }); }
  function idbDelete(id) { return idbRun("readwrite", function (s) { s.delete(id); }); }
  function idbClearAll() { return idbRun("readwrite", function (s) { s.clear(); }); }

  function refreshRetryBanner() {
    if (!retryBanner) return Promise.resolve();
    return idbGetAll()
      .then(function (items) {
        retryBanner.hidden = items.length === 0;
        if (items.length && retryText) {
          retryText.textContent = retryBanner.getAttribute("data-msg-queued").replace("{count}", String(items.length));
        }
      })
      .catch(function () {});
  }

  function sendQueuedItem(item) {
    var fd = new FormData();
    (item.fields || []).forEach(function (pair) { fd.append(pair[0], pair[1]); });
    (item.files || []).forEach(function (f) {
      fd.append("files", new Blob([f.bytes], { type: f.type || "application/octet-stream" }), f.name || "upload.bin");
    });
    return fetch(item.actionUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: { "x-pharmabill-ajax": "1" },
      body: fd
    }).then(function (resp) {
      return resp.json().then(function (data) { return { ok: resp.ok, status: resp.status, data: data }; });
    });
  }

  // One flush at a time, so two quick photos are never sent twice; each queued item keeps
  // its own callbacks (the counter on the Add bill screen).
  var flushChain = Promise.resolve();
  var itemHooks = {};
  function flushUploadQueue(redirectOnSuccess, hooks) {
    var run = function () { return flushUploadQueueNow(redirectOnSuccess, hooks); };
    flushChain = flushChain.then(run, run);
    return flushChain;
  }

  function flushUploadQueueNow(redirectOnSuccess, defaultHooks) {
    return idbGetAll()
      .then(function (items) {
        var lastRedirect = null;
        var chain = Promise.resolve();
        items.forEach(function (item) {
          chain = chain.then(function () {
            var hooks = itemHooks[item.id] || defaultHooks || {};
            return sendQueuedItem(item).then(function (res) {
              if (res.ok) {
                if (res.data && res.data.redirect_url) lastRedirect = res.data.redirect_url;
                delete itemHooks[item.id];
                if (hooks.onResult) hooks.onResult(res.data || {});
                return idbDelete(item.id);
              }
              if (res.status >= 400 && res.status < 500) {  // rejected for good (bad file): drop it, say why
                delete itemHooks[item.id];
                return idbDelete(item.id).then(function () {
                  var msg = (res.data && res.data.error) || "Upload rejected.";
                  if (hooks.onError) { hooks.onError(msg); } else { window.PB.toast(msg, "error"); }
                });
              }
              throw new Error("server_error");
            });
          });
        });
        return chain.then(function () {
          if (redirectOnSuccess && lastRedirect) window.location.href = lastRedirect;
        });
      })
      .catch(function () {})
      .then(refreshRetryBanner);
  }

  function serializeAndQueueForm(form, hooks) {
    var rawFields = [];
    var rawFiles = [];
    new FormData(form).forEach(function (val, key) {
      if (val instanceof File) {
        if (val.name) rawFiles.push(val);
      } else {
        rawFields.push([key, String(val)]);
      }
    });
    if (rawFiles.length === 0) return Promise.resolve(false);
    return Promise.all(rawFiles.map(function (file) {
      return file.arrayBuffer().then(function (buf) { return { name: file.name, type: file.type, bytes: buf }; });
    })).then(function (serializedFiles) {
      var entry = {
        id: "q_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8),
        actionUrl: form.getAttribute("action") || "/bills/new",
        fields: rawFields,
        files: serializedFiles,
        createdAt: Date.now()
      };
      if (hooks) itemHooks[entry.id] = hooks;
      // "Stay here" mode (hooks): send in the background and keep the camera screen open.
      return idbPut(entry).then(function () { return flushUploadQueue(!hooks, hooks); });
    }).then(function () { return true; });
  }

  var canQueue = Boolean(window.indexedDB && window.fetch);
  document.querySelectorAll('form[data-upload-queue="1"]').forEach(function (qForm) {
    qForm.addEventListener("submit", function (evt) {
      if (!canQueue) return;
      evt.preventDefault();
      serializeAndQueueForm(qForm).catch(function () { qForm.submit(); });
    });
  });

  // Add bill: "Stay here for the next photo", remembered on this device (default on).
  var stayToggle = document.getElementById("stay-mode");
  var STAY_KEY = "pharmabill_stay_mode";
  if (stayToggle) {
    try { stayToggle.checked = window.localStorage.getItem(STAY_KEY) !== "0"; } catch (e) { /* private mode */ }
    stayToggle.addEventListener("change", function () {
      try { window.localStorage.setItem(STAY_KEY, stayToggle.checked ? "1" : "0"); } catch (e) { /* ignore */ }
    });
  }
  var session = document.getElementById("capture-session");
  var sessionSent = 0;
  var sessionPending = 0;
  function showSession(extraMsg, isError) {
    session.hidden = false;
    document.getElementById("capture-sent-count").textContent = session.getAttribute("data-msg-sent").replace("{count}", String(sessionSent));
    var statusEl = document.getElementById("capture-status");
    var parts = [];
    if (sessionPending > 0) parts.push(session.getAttribute("data-msg-sending").replace("{count}", String(sessionPending)));
    if (extraMsg) parts.push(extraMsg);
    statusEl.textContent = parts.join(" ");
    statusEl.className = isError ? "text-bad" : "";
  }
  function stayHooks(n) {
    sessionPending += n;
    showSession("");
    return {
      onResult: function (data) {
        sessionPending = Math.max(0, sessionPending - n);
        sessionSent += (data.created || []).length;
        var notes = [];
        if (data.skipped) notes.push(session.getAttribute("data-msg-skipped").replace("{count}", String(data.skipped)));
        (data.errors || []).forEach(function (m) { notes.push(m); });
        showSession(notes.join(" "), (data.errors || []).length > 0);
      },
      onError: function (msg) {
        sessionPending = Math.max(0, sessionPending - n);
        showSession(msg, true);
      }
    };
  }

  function sendPicked(inp) {
    if (!inp.files || inp.files.length === 0 || !inp.form) return;
    if (inp.form.getAttribute("data-upload-queue") !== "1" || !canQueue) { inp.form.submit(); return; }
    var stay = stayToggle && stayToggle.checked && session;
    serializeAndQueueForm(inp.form, stay ? stayHooks(inp.files.length) : undefined).then(function () {
      if (stay) inp.value = "";  // ready for the next photo
    }).catch(function () { inp.form.submit(); });
  }
  document.querySelectorAll('input[type="file"][data-auto-submit="1"]').forEach(function (inp) {
    inp.addEventListener("change", function () { sendPicked(inp); });
  });

  // Add bill on PC: photos and PDFs dropped on the box go the same way as Choose files.
  var drop = document.getElementById("bc-drop");
  if (drop) {
    var filesInput = drop.querySelector(".bc-files input");
    ["dragenter", "dragover"].forEach(function (type) {
      drop.addEventListener(type, function (e) { e.preventDefault(); drop.classList.add("is-over"); });
    });
    drop.addEventListener("dragleave", function (e) { if (!drop.contains(e.relatedTarget)) drop.classList.remove("is-over"); });
    drop.addEventListener("drop", function (e) {
      e.preventDefault();
      drop.classList.remove("is-over");
      if (!e.dataTransfer || !e.dataTransfer.files.length) return;
      filesInput.files = e.dataTransfer.files;
      sendPicked(filesInput);
    });
  }

  if (retryNowBtn) retryNowBtn.addEventListener("click", function () { flushUploadQueue(true); });
  if (retryClearBtn) {
    retryClearBtn.addEventListener("click", function () { idbClearAll().then(refreshRetryBanner).catch(function () {}); });
  }
  window.addEventListener("online", function () { flushUploadQueue(true); });
  refreshRetryBanner().then(function () {
    if (navigator.onLine !== false) flushUploadQueue(false);
  });

  // 2. Bill photo viewer: page chips, zoom (buttons, pinch, double tap), turn view, full screen.
  var previewImg = document.getElementById("bill-preview-img");
  if (previewImg) {
    var viewer = document.getElementById("bc-viewer");
    var fullBtn = document.getElementById("bc-full");
    var viewerCanvas = document.getElementById("viewer-canvas");
    var zoomScale = 1;
    var rotDeg = 0;
    // Zoom sets the width (not a scale transform), so the canvas can scroll to every corner.
    var applyView = function () {
      // Turned sideways: keep the width of the box, and the margins give the photo the height it then needs.
      var ratio = rotDeg % 180 ? previewImg.naturalWidth / previewImg.naturalHeight || 1 : 1;
      previewImg.style.width = Math.round(zoomScale * ratio * 100) + "%";
      previewImg.style.margin = ratio === 1 ? "" : zoomScale * (ratio - 1) * 50 + "% " + zoomScale * (1 - ratio) * 50 + "%";
      previewImg.style.transform = rotDeg ? "rotate(" + rotDeg + "deg)" : "";
    };
    var setZoom = function (z) { zoomScale = Math.max(0.5, Math.min(4, z)); applyView(); };
    document.getElementById("zoom-in").addEventListener("click", function () { setZoom(zoomScale + 0.25); });
    document.getElementById("zoom-out").addEventListener("click", function () { setZoom(zoomScale - 0.25); });
    document.getElementById("zoom-reset").addEventListener("click", function () { zoomScale = 1; rotDeg = 0; applyView(); });
    var rotateBtn = document.getElementById("rotate-view");
    rotateBtn.addEventListener("click", function () { rotDeg = (rotDeg + 90) % 360; applyView(); });

    var openLabel = fullBtn.textContent;
    var setFull = function (on) {
      viewer.classList.toggle("is-full", on);
      document.documentElement.classList.toggle("bc-noscroll", on);
      fullBtn.setAttribute("aria-pressed", on ? "true" : "false");
      fullBtn.textContent = on ? fullBtn.getAttribute("data-label-close") : openLabel;
    };
    fullBtn.addEventListener("click", function () { setFull(!viewer.classList.contains("is-full")); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && viewer.classList.contains("is-full") && !document.querySelector("dialog[open]")) setFull(false);
    });
    // Phone: a tap on the small photo opens it full screen, where pinch and double tap zoom.
    var phone = window.matchMedia("(max-width: 899px)");
    viewerCanvas.addEventListener("click", function () {
      if (phone.matches && !viewer.classList.contains("is-full")) setFull(true);
    });

    var pinchStartDist = 0;
    var pinchStartScale = 1;
    var lastTapTime = 0;
    var touchDist = function (a, b) { return Math.hypot(a.clientX - b.clientX, a.clientY - b.clientY); };
    viewerCanvas.addEventListener("touchstart", function (e) {
      if (e.touches.length === 2) {
        pinchStartDist = touchDist(e.touches[0], e.touches[1]);
        pinchStartScale = zoomScale;
      } else if (e.touches.length === 1 && viewer.classList.contains("is-full")) {
        var now = Date.now();
        if (now - lastTapTime < 280) { setZoom(zoomScale > 1.2 ? 1 : 2); lastTapTime = 0; } else { lastTapTime = now; }
      }
    }, { passive: true });
    viewerCanvas.addEventListener("touchmove", function (e) {
      if (e.touches.length === 2 && pinchStartDist > 0) {
        e.preventDefault();
        setZoom(pinchStartScale * (touchDist(e.touches[0], e.touches[1]) / pinchStartDist));
      }
    }, { passive: false });
    viewerCanvas.addEventListener("touchend", function (e) { if (e.touches.length < 2) pinchStartDist = 0; });

    // The Page menu acts on the page on screen: point its forms at that page's document.
    var updatePageActionForm = function (formId, docId, suffix) {
      var fm = document.getElementById(formId);
      if (!fm) return;
      var parts = fm.action.split("/pages/");
      if (parts.length === 2) fm.action = parts[0] + "/pages/" + docId + "/" + suffix;
    };
    var chips = document.querySelectorAll(".bc-page-chip");
    chips.forEach(function (chip) {
      chip.addEventListener("click", function () {
        chips.forEach(function (c) { c.setAttribute("aria-pressed", c === chip ? "true" : "false"); });
        previewImg.src = chip.getAttribute("data-preview-url");
        previewImg.alt = chip.getAttribute("aria-label");
        rotDeg = 0;
        applyView();
        var docId = chip.getAttribute("data-doc-id");
        updatePageActionForm("delete-active-page-form", docId, "delete");
        updatePageActionForm("rotate-active-page-form", docId, "rotate");
        updatePageActionForm("move-page-left-form", docId, "move");
        updatePageActionForm("move-page-right-form", docId, "move");
      });
    });

    document.addEventListener("keydown", function (e) {
      if (e.altKey && (e.key === "r" || e.key === "R")) { e.preventDefault(); rotateBtn.click(); }
    });
  }

  // Check a bill: Ctrl+Enter presses the main button (Confirm, or Save changes when editing).
  var reviewForm = document.getElementById("review-form");
  if (!reviewForm) return;  // everything below is for the bill form
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !document.querySelector("dialog[open]")) {
      e.preventDefault();
      reviewForm.querySelector('[data-primary-submit="1"]').click();
    }
  });
  // The duplicate question opens by itself after a blocked Confirm.
  document.querySelectorAll("dialog[data-bc-open]").forEach(function (d) { if (d.showModal) d.showModal(); });

  // 3. Fields the person typed in are never overwritten by a reading that finishes later.
  var touchedSet = new Set();
  var touchedHidden = document.getElementById("touched-fields-csv");
  reviewForm.querySelectorAll("[data-field-name]").forEach(function (el) {
    var markTouched = function () {
      el.dataset.touched = "1";
      touchedSet.add(el.getAttribute("data-field-name"));
      touchedHidden.value = Array.from(touchedSet).join(",");
    };
    el.addEventListener("input", markTouched);
    el.addEventListener("change", markTouched);
  });

  // 4. Supplier: a search box over the <select> (the select still holds the value), with
  // "+ New supplier" at the end of its list; the new/edit supplier sheets save in the background.
  var supplierSel = document.getElementById("supplier_id");
  var combo = document.getElementById("bc-combo");
  var comboInput = document.getElementById("bc-sup-search");
  var comboMenu = document.getElementById("bc-sup-list");
  var newSupDialog = document.getElementById("bc-sup-new");
  var editSupDialog = document.getElementById("bc-sup-edit");
  var editSupBtn = document.getElementById("toggle-edit-supplier");
  var comboActive = -1;

  var selectedOption = function () { return supplierSel.options[supplierSel.selectedIndex]; };
  var optionName = function (opt) { return (opt && opt.value && opt.dataset.name) || ""; };
  var syncCombo = function () {
    comboInput.value = optionName(selectedOption());
    if (editSupBtn) editSupBtn.hidden = !supplierSel.value;
  };
  var closeCombo = function () {
    comboMenu.hidden = true;
    comboInput.setAttribute("aria-expanded", "false");
    comboInput.removeAttribute("aria-activedescendant");
    comboActive = -1;
  };
  var pickSupplier = function (value) {
    supplierSel.value = value;
    supplierSel.dispatchEvent(new Event("change"));
    closeCombo();
  };
  var openNewSupplier = function () {
    var typed = comboInput.value.trim();
    closeCombo();
    var nameInp = document.getElementById("inline-sup-name");
    if (!nameInp.value && typed && typed !== optionName(selectedOption())) nameInp.value = typed;
    syncCombo();
    newSupDialog.showModal();
  };
  var comboItems = function () { return comboMenu.querySelectorAll("[role='option']"); };
  var highlight = function (i) {
    var items = comboItems();
    comboActive = (i + items.length) % items.length;
    items.forEach(function (el, k) { el.setAttribute("aria-selected", k === comboActive ? "true" : "false"); });
    comboInput.setAttribute("aria-activedescendant", items[comboActive].id);
    items[comboActive].scrollIntoView({ block: "nearest" });
  };
  var addOption = function (id, text, sub, cls) {
    var item = document.createElement("div");
    item.className = "bc-combo-option" + (cls ? " " + cls : "");
    item.id = id;
    item.setAttribute("role", "option");
    item.textContent = text;
    if (sub) {
      var s = document.createElement("span");
      s.className = "bc-combo-sub";
      s.textContent = sub;
      item.appendChild(s);
    }
    comboMenu.appendChild(item);
    return item;
  };
  var renderCombo = function () {
    var q = comboInput.value.trim().toLowerCase();
    if (q && q === optionName(selectedOption()).toLowerCase()) q = "";  // just focused: show them all
    comboMenu.textContent = "";
    var shown = 0;
    Array.prototype.forEach.call(supplierSel.options, function (opt) {
      var gstin = opt.dataset.gstin || "";
      if (!opt.value || (q && (optionName(opt) + " " + gstin).toLowerCase().indexOf(q) === -1)) return;
      addOption("bc-sup-opt-" + shown, optionName(opt), gstin).dataset.value = opt.value;
      shown += 1;
    });
    if (!shown) {
      var none = document.createElement("div");
      none.className = "bc-combo-empty";
      none.textContent = combo.getAttribute("data-msg-none");
      comboMenu.appendChild(none);
    }
    addOption("bc-sup-opt-new", combo.getAttribute("data-msg-new"), "", "bc-combo-new").dataset.new = "1";
    comboMenu.hidden = false;
    comboInput.setAttribute("aria-expanded", "true");
    comboActive = -1;
    if (q) highlight(0);
  };
  var chooseItem = function (item) {
    if (!item) return;
    if (item.dataset.new) { openNewSupplier(); } else { pickSupplier(item.dataset.value); }
  };

  supplierSel.hidden = true;
  comboInput.hidden = false;
  syncCombo();
  supplierSel.addEventListener("change", syncCombo);
  comboInput.addEventListener("focus", renderCombo);
  comboInput.addEventListener("input", renderCombo);
  comboInput.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") { e.preventDefault(); if (comboMenu.hidden) renderCombo(); highlight(comboActive + 1); }
    else if (e.key === "ArrowUp" && !comboMenu.hidden) { e.preventDefault(); highlight(comboActive - 1); }
    else if (e.key === "Enter" && !comboMenu.hidden) { e.preventDefault(); chooseItem(comboItems()[comboActive]); }
    else if (e.key === "Escape" && !comboMenu.hidden) { e.preventDefault(); closeCombo(); syncCombo(); }
  });
  // pointerdown + preventDefault keeps focus in the box, so blur does not close the list first.
  comboMenu.addEventListener("pointerdown", function (e) { e.preventDefault(); });
  comboMenu.addEventListener("click", function (e) { chooseItem(e.target.closest("[role='option']")); });
  comboInput.addEventListener("blur", function () {
    if (comboMenu.hidden) return;
    closeCombo();
    if (!comboInput.value.trim() && supplierSel.value) { pickSupplier(""); } else { syncCombo(); }
  });

  if (editSupBtn) {
    editSupBtn.addEventListener("click", function () {
      var opt = selectedOption();
      document.getElementById("edit-sup-id").value = opt.value;
      document.getElementById("edit-sup-name").value = optionName(opt);
      document.getElementById("edit-sup-gstin").value = opt.dataset.gstin || "";
      document.getElementById("edit-sup-phone").value = opt.dataset.phone || "";
      document.getElementById("edit-sup-credit-days").value = opt.dataset.creditDays || "0";
    });
  }

  var bindSupplierSheet = function (dialog, errBoxId) {
    if (!dialog) return;
    var formEl = dialog.querySelector("form");
    var errBox = document.getElementById(errBoxId);
    var showError = function (msg) { errBox.textContent = msg || combo.getAttribute("data-msg-failed"); errBox.hidden = false; };
    formEl.addEventListener("submit", function (evt) {
      evt.preventDefault();
      errBox.hidden = true;
      fetch(formEl.action, { method: "POST", headers: { "Accept": "application/json" }, body: new FormData(formEl) })
        .then(function (resp) { return resp.json().then(function (data) { return { ok: resp.ok, data: data }; }); })
        .then(function (res) {
          if (!res.ok) { showError(res.data.error); return; }
          var d = res.data;
          var opt = Array.prototype.find.call(supplierSel.options, function (o) { return o.value === d.id; });
          if (!opt) { opt = document.createElement("option"); supplierSel.appendChild(opt); }
          opt.value = d.id;
          opt.textContent = d.name + (d.gstin ? " (" + d.gstin + ")" : "");
          opt.dataset.name = d.name || "";
          opt.dataset.gstin = d.gstin || "";
          opt.dataset.phone = d.phone || "";
          opt.dataset.creditDays = String(d.credit_days != null ? d.credit_days : 0);
          pickSupplier(d.id);
          dialog.close();
          closeCombo();  // closing gives focus back to the search box, which opened the list again
        })
        .catch(function () { showError(""); });
    });
  };
  bindSupplierSheet(newSupDialog, "inline-sup-error");
  bindSupplierSheet(editSupDialog, "edit-sup-error");

  // 5. While the bill is being read, poll and fill the fields that nobody has touched.
  var statusBanner = document.getElementById("ocr-status-banner");
  var moreDetails = document.getElementById("more-header-details");
  document.getElementById("more-header-summary").addEventListener("click", function () {
    moreDetails.dataset.userToggled = "1";
  });

  function updateFieldConfidence(wrapKey, confVal, lowConfTpl) {
    var wrap = document.querySelector('[data-field-wrap="' + wrapKey + '"]');
    if (!wrap) return;
    var badge = wrap.querySelector(".bc-conf");
    var low = confVal !== undefined && confVal !== null && Number(confVal) < 80;
    wrap.classList.toggle("bc-low", low);
    if (!low) { if (badge) badge.remove(); return; }
    if (!badge) {
      badge = document.createElement("span");
      badge.className = "badge badge-warn bc-conf";
      var label = wrap.querySelector(".bc-label");
      label.appendChild(document.createTextNode(" "));
      label.appendChild(badge);
    }
    badge.textContent = lowConfTpl.replace("{pct}", String(confVal));
  }

  function setWarning(id, message, url, atStart) {
    var slot = document.getElementById("ocr-warnings-slot");
    var box = document.getElementById(id);
    if (!message) { if (box) box.remove(); return; }
    if (!box) {
      box = document.createElement("div");
      box.className = "alert alert-warn";
      box.id = id;
      if (atStart) { slot.insertBefore(box, slot.firstChild); } else { slot.appendChild(box); }
    }
    box.textContent = message + " ";
    if (url) {
      var link = document.createElement("a");
      link.href = url;
      link.textContent = statusBanner.getAttribute("data-msg-view-bill");
      box.appendChild(link);
    }
  }

  if (statusBanner && statusBanner.getAttribute("data-ocr-running") === "1") {
    var billId = statusBanner.getAttribute("data-bill-id");
    var statusText = document.getElementById("ocr-status-text");
    var spin = document.getElementById("bc-ocr-spin");
    var applyBox = document.getElementById("ocr-apply-box");
    var pollInFlight = false;

    var applyCompletedPayload = function (st, payload) {
      var b = payload.bill || {};
      var draft = payload.ocr_draft || {};
      var warnings = payload.warnings || {};
      var hadTouchedConflict = false;
      ["supplier_id", "bill_no", "bill_date", "subtotal_rupees", "discount_rupees", "taxable_rupees",
       "tax_total_rupees", "round_off_rupees", "total_rupees"].forEach(function (id) {
        var el = document.getElementById(id);
        var val = b[id];
        if (!el || val === undefined || val === null || val === "") return;
        var busy = document.activeElement === el || (id === "supplier_id" && document.activeElement === comboInput);
        if (el.dataset.touched === "1" || busy) {
          if (el.value !== String(val)) hadTouchedConflict = true;
        } else {
          el.value = String(val);
        }
      });
      if (document.activeElement !== comboInput) syncCombo();

      var supNameInp = document.getElementById("inline-sup-name");
      var supGstinInp = document.getElementById("inline-sup-gstin");
      if (!supNameInp.value && draft.supplier_name) supNameInp.value = draft.supplier_name;
      if (!supGstinInp.value && draft.supplier_gstin) supGstinInp.value = draft.supplier_gstin;

      var confs = draft.field_confidences || {};
      var lowConfTpl = statusBanner.getAttribute("data-msg-low-conf");
      ["supplier", "bill_no", "bill_date", "total", "taxable", "tax"].forEach(function (k) {
        updateFieldConfidence(k, confs[k], lowConfTpl);
      });

      setWarning("biz-dup-banner", warnings.biz_dup_message, warnings.biz_dup_url, true);
      setWarning("total-mismatch-banner", warnings.total_mismatch ? warnings.total_mismatch_message : "", "", false);

      if (warnings.has_taxable && moreDetails.dataset.userToggled !== "1") moreDetails.open = true;

      if (draft.supplier_gstin) {
        document.getElementById("ocr-gstin-code").textContent = draft.supplier_gstin;
        document.getElementById("ocr-gstin-validity").textContent =
          statusBanner.getAttribute(draft.gstin_valid ? "data-msg-gstin-valid" : "data-msg-gstin-invalid");
        document.getElementById("ocr-gstin-note-row").hidden = false;
      }

      // The server renders the lines table (same template as the page), so there is one layout.
      document.getElementById("line-items-summary").textContent =
        statusBanner.getAttribute("data-msg-line-items").replace("{count}", String(payload.line_count || 0));
      if (typeof payload.lines_html === "string") document.getElementById("line-items-body").innerHTML = payload.lines_html;
      if (payload.line_count) document.getElementById("line-items-details").open = true;

      document.getElementById("ocr-raw-pre").textContent = b.ocr_raw_text || "";
      document.getElementById("ocr-raw-details").hidden = !b.ocr_raw_text;

      statusBanner.setAttribute("data-ocr-running", "0");
      spin.hidden = true;
      var failed = st.state === "failed" || draft.ocr_failed;
      statusBanner.className = "alert " + (failed ? "alert-warn" : "alert-info");
      statusText.textContent = statusBanner.getAttribute(failed ? "data-msg-failed" : "data-msg-done");
      applyBox.hidden = failed || !(draft.ocr_pending_apply || hadTouchedConflict);
    };

    var pollOcrOnce = function () {
      if (pollInFlight) return;
      pollInFlight = true;
      fetch("/bills/" + billId + "/ocr-status", { credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) throw new Error("status_http_" + r.status);
          return r.json();
        })
        .then(function (st) {
          if (st.running) {
            statusText.textContent = statusBanner.getAttribute("data-msg-running")
              .replace("{done}", st.done_pages).replace("{total}", st.total_pages);
            pollInFlight = false;
            window.setTimeout(pollOcrOnce, 1200);
            return null;
          }
          return fetch("/bills/" + billId + "/ocr-data", { credentials: "same-origin" })
            .then(function (r) {
              if (!r.ok) throw new Error("data_http_" + r.status);
              return r.json();
            })
            .then(function (payload) {
              pollInFlight = false;
              applyCompletedPayload(st, payload);
            });
        })
        .catch(function () {
          pollInFlight = false;
          window.setTimeout(pollOcrOnce, 2000);
        });
    };
    window.setTimeout(pollOcrOnce, 600);
  }
})();

// 6. To check list stays live: reading chips every 1.2 s while reading, otherwise a check every
// 5 s; when drafts are added (another phone) or removed (confirmed elsewhere) the list reloads.
(function () {
  "use strict";
  if (!document.querySelector("[data-drafts-poll='1']")) return;
  var chipClass = function (item) {
    if (item.running) return "badge-info";
    return { failed: "badge-warn", done: "badge-ok" }[item.state] || "badge-muted";
  };
  var busy = false;
  var pollDrafts = function () {
    if (busy || document.hidden) { window.setTimeout(pollDrafts, 5000); return; }
    busy = true;
    fetch("/drafts/poll", { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        items.forEach(function (item) {
          var row = document.querySelector('.bc-draft[data-bill-id="' + item.bill_id + '"]');
          if (!row) return;
          var lbl = row.querySelector('[data-role="ocr-label"]');
          lbl.textContent = item.label;
          lbl.className = "badge " + chipClass(item);
          if (item.supplier_name) row.querySelector('[data-role="supplier-name"]').textContent = item.supplier_name;
          if (item.bill_no) row.querySelector('[data-role="bill-no"]').textContent = item.bill_no;
          row.querySelector('[data-role="total"]').textContent = item.total;
          var entered = row.querySelector('[data-role="entered-as"]');
          entered.hidden = !item.entered_as_url;
          if (item.entered_as_url) entered.setAttribute("href", item.entered_as_url);
        });
        var onPage = Array.prototype.map.call(document.querySelectorAll(".bc-draft[data-bill-id]"), function (r) {
          return r.getAttribute("data-bill-id");
        }).sort().join(",");
        var onServer = items.map(function (i) { return i.bill_id; }).sort().join(",");
        // Never reload under an open Discard question.
        if (onPage !== onServer && !document.querySelector("dialog[open]")) { window.location.reload(); return; }
        busy = false;
        window.setTimeout(pollDrafts, data.any_running ? 1200 : 5000);
      })
      .catch(function () { busy = false; window.setTimeout(pollDrafts, 5000); });
  };
  window.setTimeout(pollDrafts, 1200);
})();
// == end P1 ==

// == P2 bills-lists ==
(function () {
  "use strict";

  // A wrong box inside a closed section (Settings): open it, so the browser can show the message there.
  document.addEventListener("invalid", function (e) {
    var closed = e.target.closest("details:not([open])");
    if (closed) { closed.open = true; }
  }, true);

  // Search boxes (form[data-live]): the page around the form refreshes with every letter. The form itself is
  // never touched, so the cursor stays. The address bar keeps the search, so Back and Export follow it.
  var form = document.querySelector("#main > form[data-live]");
  var input = form && form.querySelector("input[name='q']");
  if (!input) return;
  var main = document.getElementById("main");
  var timer = null;
  var seq = 0;
  var said = document.createElement("p");  // read out by screen readers
  said.className = "visually-hidden";
  said.setAttribute("role", "status");
  form.appendChild(said);
  var refresh = function () {
    var url = form.getAttribute("action") + "?" + new URLSearchParams(new FormData(form));
    var mine = ++seq;
    main.setAttribute("aria-busy", "true");
    fetch(url, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) { throw new Error("search failed"); } return r.text(); })
      .then(function (html) {
        if (mine !== seq) { return; }  // a newer search is on its way
        var page = new DOMParser().parseFromString(html, "text/html");
        var fresh = page.querySelector("#main > form[data-live]");
        if (!fresh) { window.location.reload(); return; }  // signed out: the server decides what to show
        Array.from(main.children).forEach(function (n) { if (n !== form) { n.remove(); } });
        var after = false;
        Array.from(fresh.parentNode.children).forEach(function (n) {
          if (n === fresh) { after = true; } else if (after) { main.appendChild(n); } else { form.before(n); }
        });
        var first = form.nextElementSibling;
        said.textContent = first ? first.textContent.replace(/\s+/g, " ").trim().slice(0, 160) : "";
        window.history.replaceState(null, "", url);
      })
      .catch(function () {})
      .then(function () { if (mine === seq) { main.removeAttribute("aria-busy"); } });
  };
  input.addEventListener("input", function () {
    window.clearTimeout(timer);
    timer = window.setTimeout(refresh, 150);
  });
  var by = form.querySelector("select[name='by'], select[name='table']");  // Medicines: names or batch no.; Database: table
  if (by) { by.addEventListener("change", refresh); }
})();
// == end P2 ==

// == P3 money ==
(function () {
  "use strict";

  // Same rule as the server (app/core/money.py): "12,500.50" -> 1250050 paise.
  function toPaise(raw) {
    var n = parseFloat(String(raw || "").replace(/[,\u20B9\s]/g, ""));
    return isFinite(n) ? Math.round(n * 100) : 0;
  }
  // Like rupees() on the server: 18420000 -> "₹1,84,200.00".
  function fmtRs(paise) {
    return (paise < 0 ? "\u2212" : "") + "\u20B9" +
      (Math.abs(paise) / 100).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  // Like |dmy: "2026-12-19" -> "19 Dec 2026".
  function fmtDate(iso) {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(iso || "")) return "\u2013";
    return new Date(iso + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  }

  // Pay: the photo is read as soon as it is chosen.
  document.querySelectorAll("input[data-sp-autosubmit]").forEach(function (inp) {
    inp.addEventListener("change", function () {
      if (!inp.files || !inp.files.length) return;
      if (inp.form.requestSubmit) { inp.form.requestSubmit(); } else { inp.form.submit(); }
    });
  });

  // "Which bills" (Pay, Change split, Credit note): oldest-first preview, Pick bills, Pay full, live summary.
  document.querySelectorAll("form[data-sp-alloc]").forEach(function (form) {
    var amt = form.querySelector("[data-sp-amount]");
    var adj = form.querySelector("[data-sp-adj]");
    var preview = form.querySelector("[data-sp-preview]");
    function inputs() { return form.querySelectorAll(".sp-alloc-input"); }
    function mode() {
      var c = form.querySelector('input[name="split_mode"]:checked');
      return c ? c.value : "auto";
    }
    function settling() { return Math.max(0, toPaise(amt && amt.value) - toPaise(adj && adj.value)); }
    function setManual() {
      var r = form.querySelector('input[name="split_mode"][value="manual"]');
      if (r) r.checked = true;
    }
    function summary() {
      var used = 0;
      inputs().forEach(function (inp) {
        var v = toPaise(inp.value);
        used += v;
        inp.closest("tr").classList.toggle("is-selected-row", v > 0);
      });
      var total = settling();
      if (preview) {
        preview.textContent = total > 0 || used > 0
          ? preview.getAttribute("data-text").replace("{bills}", fmtRs(used)).replace("{advance}", fmtRs(Math.max(0, total - used)))
          : "";
      }
    }
    function recalc() {
      var m = mode();
      if (m !== "manual") {
        var rem = m === "auto" ? settling() : 0;  // "on_account" (credit note): nothing goes to bills
        inputs().forEach(function (inp) {
          var take = Math.max(0, Math.min(parseInt(inp.getAttribute("data-max-minor"), 10) || 0, rem));
          inp.value = take > 0 ? (take / 100).toFixed(2) : "";
          rem -= take;
        });
      }
      summary();
    }
    function pickRow(target) {
      setManual();
      var full = parseInt(target.getAttribute("data-max-minor"), 10) || 0;
      inputs().forEach(function (inp) { inp.value = inp === target && full > 0 ? (full / 100).toFixed(2) : ""; });
      if (amt && amt.type !== "hidden" && full > 0) amt.value = (Math.max(100, full + toPaise(adj && adj.value)) / 100).toFixed(2);
      summary();
    }
    form.addEventListener("input", function (e) {
      if (e.target.classList.contains("sp-alloc-input")) { setManual(); summary(); }
      else if (e.target === amt || e.target === adj) recalc();
    });
    form.addEventListener("change", function (e) { if (e.target.name === "split_mode") recalc(); });
    form.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-sp-pick]");
      if (btn) pickRow(btn.closest("tr").querySelector(".sp-alloc-input"));
    });
    recalc();
    if (form.id === "payment-form") payExtras(form, pickRow, recalc);
  });

  // Pay only: supplier combobox (loads its open bills live), bank hidden for Cash, "Latest bill".
  function payExtras(form, pickRow, recalc) {
    var modeSel = document.getElementById("pay-mode-select");
    var bankWrap = document.getElementById("pay-bank-wrap");
    var bankSel = document.getElementById("pay-bank-select");
    function syncBank() {
      if (!modeSel || !bankWrap) return;
      var isCash = modeSel.value.toLowerCase() === "cash";
      bankWrap.hidden = isCash;
      bankSel.disabled = isCash;
    }
    if (modeSel) modeSel.addEventListener("change", syncBank);
    syncBank();

    var latestBtn = document.getElementById("pay-pick-latest-btn");
    if (latestBtn) {
      latestBtn.addEventListener("click", function () {
        var id = form.getAttribute("data-latest-bill-id");
        var inp = id && form.querySelector('.sp-alloc-input[data-bill-id="' + id + '"]');
        if (inp) pickRow(inp);
      });
    }

    var wrap = form.querySelector(".sp-combo-wrap");
    var search = document.getElementById("pay-supplier-search");
    var select = document.getElementById("pay-supplier-select");
    var menu = document.getElementById("pay-supplier-menu");
    if (!wrap || !search || !select || !menu) return;
    var none = document.getElementById("pay-supplier-empty");
    var balance = document.getElementById("pay-supplier-balance");
    var noBills = document.getElementById("pay-no-bills-msg");
    var allocWrap = form.querySelector("[data-sp-alloc-wrap]");
    var body = form.querySelector("[data-sp-alloc-body]");
    var rowTpl = document.getElementById("sp-alloc-row");
    var options = Array.prototype.slice.call(menu.querySelectorAll(".sp-combo-option"));
    var hi = -1;
    wrap.classList.add("is-enhanced");
    select.required = false;

    function showMenu(open) {
      menu.hidden = !open;
      search.setAttribute("aria-expanded", open ? "true" : "false");
    }
    function visible() { return options.filter(function (o) { return !o.hidden; }); }
    function highlight(i) {
      var vis = visible();
      options.forEach(function (o) { o.classList.remove("is-highlighted"); });
      hi = i >= 0 && i < vis.length ? i : -1;
      if (hi >= 0) { vis[hi].classList.add("is-highlighted"); vis[hi].scrollIntoView({ block: "nearest" }); }
    }
    function filter(q) {
      q = (q || "").trim().toLowerCase();
      var shown = 0;
      options.forEach(function (o) {
        o.hidden = Boolean(q) && o.getAttribute("data-search").indexOf(q) === -1;
        if (!o.hidden) shown += 1;
      });
      if (none) none.hidden = shown > 0;
      highlight(shown > 0 ? 0 : -1);
    }
    function makeRow(label, date, due, pendingMinor, billId, latest) {
      var tr = rowTpl.content.firstElementChild.cloneNode(true);
      tr.querySelector('[data-f="label"]').textContent = label;
      tr.querySelector('[data-f="date"]').textContent = fmtDate(date);
      tr.querySelector('[data-f="due"]').textContent = fmtDate(due);
      tr.querySelector('[data-f="pending"]').textContent = fmtRs(pendingMinor);
      var inp = tr.querySelector(".sp-alloc-input");
      inp.name = billId ? "bill_alloc_" + billId : "opening_alloc_rupees";
      if (billId) inp.setAttribute("data-bill-id", billId);
      inp.setAttribute("data-max-minor", String(pendingMinor));
      if (!latest) tr.querySelector('[data-f="latest"]').remove();
      return tr;
    }
    function fillBills(data) {
      while (body.firstChild) body.removeChild(body.firstChild);
      var opening = (data && data.summary.opening_pending_minor) || 0;
      var bills = (data && data.open_bills) || [];
      var latestId = (data && data.latest_bill_id) || "";
      if (opening > 0) body.appendChild(makeRow(allocWrap.getAttribute("data-opening-label"), data.supplier.opening_balance_date, "", opening, "", false));
      bills.forEach(function (b) { body.appendChild(makeRow(b.bill_no, b.bill_date, b.due_date, b.pending_minor, b.id, b.id === latestId)); });
      form.setAttribute("data-latest-bill-id", latestId);
      if (latestBtn) latestBtn.hidden = !latestId;
      allocWrap.hidden = !(opening > 0 || bills.length);
      noBills.textContent = noBills.getAttribute(data ? "data-text-empty" : "data-text-none");
      noBills.hidden = !allocWrap.hidden;
      recalc();
    }
    function choose(id, name) {
      select.value = id || "";
      search.value = name || "";
      var fallback = document.getElementById("proof-fallback-supplier-id");
      if (fallback) fallback.value = id || "";
      var back = document.getElementById("pay-back-link");
      if (back && id) { back.href = "/suppliers?supplier_id=" + encodeURIComponent(id); back.textContent = name; }
      if (!id) {
        balance.textContent = "";
        fillBills(null);
        return;
      }
      fetch("/api/suppliers/" + encodeURIComponent(id) + "/open-items", { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !data.summary || select.value !== id) return;  // a newer choice won
          var s = data.summary;
          balance.textContent = s.on_account_minor > 0
            ? balance.getAttribute("data-text-advance").replace("{pending}", fmtRs(s.pending_minor)).replace("{advance}", fmtRs(s.on_account_minor))
            : balance.getAttribute("data-text").replace("{pending}", fmtRs(s.pending_minor));
          fillBills(data);
        })
        .catch(function () {});
    }

    search.addEventListener("focus", function () { filter(select.value ? "" : search.value); showMenu(true); });
    search.addEventListener("input", function () {
      if (select.value) choose("", search.value);
      filter(search.value);
      showMenu(true);
    });
    search.addEventListener("keydown", function (e) {
      var vis = visible();
      if (e.key === "ArrowDown") { e.preventDefault(); showMenu(true); highlight(Math.min(vis.length - 1, hi + 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); highlight(Math.max(0, hi - 1)); }
      else if (e.key === "Enter" && !menu.hidden && hi >= 0) {
        e.preventDefault();
        showMenu(false);
        choose(vis[hi].getAttribute("data-supplier-id"), vis[hi].getAttribute("data-name"));
      } else if (e.key === "Escape") { showMenu(false); }
    });
    options.forEach(function (o) {
      o.addEventListener("click", function () {
        showMenu(false);
        choose(o.getAttribute("data-supplier-id"), o.getAttribute("data-name"));
      });
    });
    document.addEventListener("click", function (e) { if (!wrap.contains(e.target)) showMenu(false); });
    // Runs before the one-press code (on document), so a missing supplier does not grey out Save.
    form.addEventListener("submit", function (e) {
      if (select.value) return;
      e.preventDefault();
      filter(search.value);
      showMenu(true);
      search.focus();
    });
  }
})();
// == end P3 ==

// == P4 bank-people ==
(function () {
  "use strict";
  if (!document.querySelector(".bk-page")) return;

  // The bank entry sheet opens by itself when the page comes back with a slip read into it.
  document.querySelectorAll("dialog[data-bk-autoopen]").forEach(function (d) {
    if (d.showModal) d.showModal();
  });

  function send(form) {
    if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
  }
  // Choosing a slip photo reads it at once (the "Read slip" button stays for slow phones).
  document.addEventListener("change", function (e) {
    var input = e.target;
    if (input.matches && input.matches("input[data-bk-autosubmit]") && input.files && input.files.length) send(input.form);
  });
  // PIN boxes are sent as soon as the 4th digit is typed.
  document.addEventListener("input", function (e) {
    var input = e.target;
    if (input.matches && input.matches("input[data-bk-pin]") && /^\d{4}$/.test(input.value)) send(input.form);
  });
  // Opening the owner's tile puts the cursor in its PIN box ("toggle" does not bubble: listen while capturing).
  document.addEventListener("toggle", function (e) {
    var tile = e.target;
    if (tile.matches && tile.matches("details.bk-tile-pin") && tile.open) {
      var pin = tile.querySelector("input[data-bk-pin]");
      if (pin) pin.focus();
    }
  }, true);
  // One void dialog serves every passbook row: point its form at the row that was pressed.
  document.addEventListener("click", function (e) {
    var btn = e.target.closest && e.target.closest("[data-bk-void]");
    var form = btn && document.querySelector("#bk-void form");
    if (form) form.setAttribute("action", btn.getAttribute("data-bk-void"));
  });
})();
// == end P4 ==
