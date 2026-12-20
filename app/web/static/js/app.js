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
      if (!m.contains(target) || target.closest(".menu-item")) m.open = false;
    });
    var opener = target.closest("[data-dialog-open]");
    if (opener) {
      // data-dialog-open="id", or empty for the <dialog> right after the button (confirm_button macro)
      var id = opener.getAttribute("data-dialog-open");
      var dlg = id ? document.getElementById(id) : opener.nextElementSibling;
      if (dlg && dlg.showModal) dlg.showModal();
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
      previewImg.style.width = Math.round(zoomScale * 100) + "%";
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

  // 5. While the bill is being read, poll and fill the fields that nobody has touched (D15 / FR-REV-09).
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

  // Batch search: the result rows refresh while typing (no Enter, no pop-up), and when the
  // Both / Medicine / Batch choice changes. The address bar keeps the search, so Back works.
  var form = document.querySelector("form[data-batch-search]");
  var results = document.getElementById("batch-results");
  if (!form || !results) return;
  var input = form.querySelector("input[name='q']");
  var timer = null;
  var seq = 0;
  var mode = function () {
    var c = form.querySelector("input[name='mode']:checked");
    return c ? c.value : "both";
  };
  var refresh = function () {
    var params = "q=" + encodeURIComponent((input.value || "").trim()) + "&mode=" + encodeURIComponent(mode());
    var mine = ++seq;
    results.setAttribute("aria-busy", "true");
    fetch("/batch-search?" + params + "&partial=1", { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) { throw new Error("search failed"); } return r.text(); })
      .then(function (html) {
        if (mine !== seq) { return; }  // a newer search is on its way
        results.innerHTML = html;
        window.history.replaceState(null, "", "/batch-search?" + params);
      })
      .catch(function () {})
      .then(function () { if (mine === seq) { results.removeAttribute("aria-busy"); } });
  };
  input.addEventListener("input", function () {
    window.clearTimeout(timer);
    timer = window.setTimeout(refresh, 150);
  });
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    window.clearTimeout(timer);
    refresh();
  });
  form.addEventListener("change", function (e) {
    if (e.target.name !== "mode") return;
    var ph = input.getAttribute("data-placeholder-" + mode());
    if (ph) { input.placeholder = ph; }
    refresh();
  });
})();
// == end P2 ==

// == P3 money ==
(function () {
  "use strict";

  // 7. Unified Make Payment: searchable supplier combobox, live bill load, +/- adjustment & waterfall
  var payForm = document.getElementById("payment-form");
  if (payForm) {
    var amtInput = document.getElementById("pay-amount-input");
    var adjInput = document.getElementById("pay-adj-input");
    var modeSelect = document.getElementById("pay-mode-select");
    var bankWrap = document.getElementById("pay-bank-wrap");
    var bankSelect = document.getElementById("pay-bank-select");
    var splitRadios = payForm.querySelectorAll('input[name="split_mode"]');
    var onAcctPreview = document.getElementById("pay-on-account-preview");
    var pickLatestBtn = document.getElementById("pay-pick-latest-btn");
    var allocTbody = document.getElementById("pay-alloc-tbody");
    var allocWrap = document.getElementById("pay-alloc-table-wrap");
    var noBillsMsg = document.getElementById("pay-no-bills-msg");
    var supWrap = payForm.querySelector(".combobox-wrap");
    var supSearch = document.getElementById("pay-supplier-search");
    var supSelect = document.getElementById("pay-supplier-select");
    var supMenu = document.getElementById("pay-supplier-menu");
    var supEmpty = document.getElementById("pay-supplier-empty");
    var supClear = document.getElementById("pay-supplier-clear");

    // Same rule as the server (app/core/money.py): "12,500.50" -> 1250050 paise.
    function toPaise(raw) {
      var txt = String(raw || "").replace(/[,\u20B9\s]/g, "");
      var n = parseFloat(txt);
      return isFinite(n) ? Math.round(n * 100) : 0;
    }

    function getAllocInputs() {
      return payForm.querySelectorAll(".pay-alloc-input");
    }

    function currentSplitMode() {
      var checked = payForm.querySelector('input[name="split_mode"]:checked');
      return checked ? checked.value : "auto";
    }

    function effectiveSettledPaise() {
      if (!amtInput) return 0;
      var paid = toPaise(amtInput.value);
      var adj = adjInput ? toPaise(adjInput.value) : 0;
      return Math.max(0, paid - adj);
    }

    function syncBankVisibility() {
      if (!modeSelect || !bankWrap || !bankSelect) return;
      var isCash = (modeSelect.value || "").toLowerCase() === "cash";
      bankWrap.style.opacity = isCash ? "0.55" : "1";
      bankSelect.disabled = isCash;
    }

    function updateRowHighlights() {
      getAllocInputs().forEach(function (inp) {
        var tr = inp.closest("tr");
        if (!tr) return;
        var v = toPaise(inp.value);
        if (v > 0) tr.classList.add("is-selected-row");
        else tr.classList.remove("is-selected-row");
      });
    }

    function updateOnAccountSummary() {
      if (!onAcctPreview || !amtInput) return;
      var effPaise = effectiveSettledPaise();
      var usedPaise = 0;
      getAllocInputs().forEach(function (inp) {
        usedPaise += toPaise(inp.value);
      });
      var remPaise = Math.max(0, effPaise - usedPaise);
      onAcctPreview.textContent =
        "Settling: \u20B9" + (effPaise / 100).toFixed(2) +
        " \u00B7 Allocated: \u20B9" + (usedPaise / 100).toFixed(2) +
        " \u00B7 On Account remainder: \u20B9" + (remPaise / 100).toFixed(2);
      updateRowHighlights();
    }

    function recalcOldestFirst() {
      if (currentSplitMode() !== "auto" || !amtInput) {
        updateOnAccountSummary();
        return;
      }
      var rem = effectiveSettledPaise();
      getAllocInputs().forEach(function (inp) {
        var maxP = parseInt(inp.getAttribute("data-max-minor") || "0", 10);
        var take = Math.max(0, Math.min(maxP, rem));
        inp.value = take > 0 ? (take / 100).toFixed(2) : "";
        rem -= take;
      });
      updateOnAccountSummary();
    }

    function pickSingleRow(targetKind, billId) {
      var manRadio = payForm.querySelector('input[name="split_mode"][value="manual"]');
      if (manRadio) manRadio.checked = true;
      var chosenMinor = 0;
      getAllocInputs().forEach(function (inp) {
        var isTarget =
          (targetKind === "opening" && inp.name === "opening_alloc_rupees") ||
          (targetKind === "bill" && inp.getAttribute("data-bill-id") === billId);
        if (isTarget) {
          chosenMinor = parseInt(inp.getAttribute("data-max-minor") || "0", 10);
          inp.value = chosenMinor > 0 ? (chosenMinor / 100).toFixed(2) : "";
        } else {
          inp.value = "";
        }
      });
      if (amtInput && chosenMinor > 0) {
        var adjP = adjInput ? toPaise(adjInput.value) : 0;
        var payP = Math.max(100, chosenMinor + adjP);
        amtInput.value = (payP / 100).toFixed(2);
      }
      updateOnAccountSummary();
    }

    function bindAllocTableEvents() {
      getAllocInputs().forEach(function (inp) {
        inp.addEventListener("input", function () {
          var manRadio = payForm.querySelector('input[name="split_mode"][value="manual"]');
          if (manRadio) manRadio.checked = true;
          updateOnAccountSummary();
        });
      });
      payForm.querySelectorAll(".pay-row-pick-btn").forEach(function (btn) {
        btn.addEventListener("click", function () {
          pickSingleRow(
            btn.getAttribute("data-pick-target") || "bill",
            btn.getAttribute("data-pick-bill-id") || ""
          );
        });
      });
    }

    function rebuildOpenItemsTable(data) {
      if (!allocTbody) return;
      while (allocTbody.firstChild) allocTbody.removeChild(allocTbody.firstChild);

      var openPend = (data.summary && data.summary.opening_pending_minor) || 0;
      var bills = data.open_bills || [];
      var latestId = data.latest_bill_id || "";
      payForm.setAttribute("data-latest-bill-id", latestId);
      if (pickLatestBtn) pickLatestBtn.hidden = !latestId;

      if (openPend > 0) {
        var trO = document.createElement("tr");
        var td1 = document.createElement("td");
        var stO = document.createElement("strong");
        stO.textContent = "Opening Balance (Oldest)";
        td1.appendChild(stO);
        var td2 = document.createElement("td");
        td2.textContent = (data.supplier && data.supplier.opening_balance_date) || "-";
        var td3 = document.createElement("td");
        td3.className = "num";
        td3.textContent = "\u20B9" + (openPend / 100).toFixed(2);
        var td4 = document.createElement("td");
        td4.className = "num";
        var inpO = document.createElement("input");
        inpO.type = "text";
        inpO.inputMode = "decimal";
        inpO.name = "opening_alloc_rupees";
        inpO.className = "pay-alloc-input alloc-amt-input";
        inpO.setAttribute("data-max-minor", String(openPend));
        inpO.placeholder = "0.00";
        td4.appendChild(inpO);
        var td5 = document.createElement("td");
        var btnO = document.createElement("button");
        btnO.type = "button";
        btnO.className = "btn btn-secondary btn-sm pay-row-pick-btn";
        btnO.setAttribute("data-pick-target", "opening");
        btnO.setAttribute("data-pick-minor", String(openPend));
        btnO.textContent = "Pay Full";
        td5.appendChild(btnO);
        trO.appendChild(td1);
        trO.appendChild(td2);
        trO.appendChild(td3);
        trO.appendChild(td4);
        trO.appendChild(td5);
        allocTbody.appendChild(trO);
      }

      bills.forEach(function (b) {
        var tr = document.createElement("tr");
        var td1 = document.createElement("td");
        var st = document.createElement("strong");
        st.textContent = b.bill_no + " ";
        td1.appendChild(st);
        if (b.id === latestId) {
          var badge = document.createElement("span");
          badge.className = "badge badge-info";
          badge.textContent = "Latest";
          td1.appendChild(badge);
        }
        var td2 = document.createElement("td");
        td2.textContent = b.bill_date + (b.due_date ? " (due " + b.due_date + ")" : "");
        var td3 = document.createElement("td");
        td3.className = "num";
        td3.textContent = "\u20B9" + (b.pending_minor / 100).toFixed(2);
        var td4 = document.createElement("td");
        td4.className = "num";
        var inp = document.createElement("input");
        inp.type = "text";
        inp.inputMode = "decimal";
        inp.name = "bill_alloc_" + b.id;
        inp.className = "pay-alloc-input alloc-amt-input";
        inp.setAttribute("data-bill-id", b.id);
        inp.setAttribute("data-max-minor", String(b.pending_minor));
        inp.placeholder = "0.00";
        td4.appendChild(inp);
        var td5 = document.createElement("td");
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary btn-sm pay-row-pick-btn";
        btn.setAttribute("data-pick-target", "bill");
        btn.setAttribute("data-pick-bill-id", b.id);
        btn.setAttribute("data-pick-minor", String(b.pending_minor));
        btn.textContent = "Pay This";
        td5.appendChild(btn);
        tr.appendChild(td1);
        tr.appendChild(td2);
        tr.appendChild(td3);
        tr.appendChild(td4);
        tr.appendChild(td5);
        allocTbody.appendChild(tr);
      });

      var hasRows = openPend > 0 || bills.length > 0;
      if (allocWrap) allocWrap.hidden = !hasRows;
      if (noBillsMsg) {
        noBillsMsg.textContent = "All confirmed bills for this supplier are paid. Any new payment stays On Account.";
        noBillsMsg.hidden = hasRows;
      }
      bindAllocTableEvents();
      recalcOldestFirst();
    }

    function applySelectedSupplier(supId, supName) {
      if (supSelect) supSelect.value = supId || "";
      if (supSearch) supSearch.value = supName || "";
      if (supClear) supClear.hidden = !supId;
      var proofFb = document.getElementById("proof-fallback-supplier-id");
      if (proofFb) proofFb.value = supId || "";
      var heading = document.getElementById("pay-page-heading");
      if (heading) heading.textContent = supName ? ("Record Payment: " + supName) : "Make Payment";
      var aliasSup = document.getElementById("pay-alias-supplier-name");
      if (aliasSup) aliasSup.textContent = supName || "selected supplier";
      var backLink = document.getElementById("pay-back-link");
      if (backLink) backLink.href = supId ? ("/suppliers?supplier_id=" + encodeURIComponent(supId)) : "/suppliers";
      if (!supId) {
        if (allocWrap) allocWrap.hidden = true;
        if (noBillsMsg) {
          noBillsMsg.textContent = "Select a supplier above to view open unpaid bills.";
          noBillsMsg.hidden = false;
        }
        if (pickLatestBtn) pickLatestBtn.hidden = true;
        var balLine = document.getElementById("pay-supplier-balance-line");
        if (balLine) balLine.textContent = "Pick a supplier below or upload a GPay / Cheque pic to auto-fill.";
        updateOnAccountSummary();
        return;
      }
      fetch("/api/suppliers/" + encodeURIComponent(supId) + "/open-items", { credentials: "same-origin" })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
          if (!data || !data.summary) return;
          var balLine = document.getElementById("pay-supplier-balance-line");
          if (balLine) {
            var txt = "Net Pending: \u20B9" + (data.summary.pending_minor / 100).toFixed(2);
            if (data.summary.on_account_minor > 0) {
              txt += " \u00B7 On Account Credit: \u20B9" + (data.summary.on_account_minor / 100).toFixed(2);
            }
            balLine.textContent = txt;
          }
          rebuildOpenItemsTable(data);
        })
        .catch(function () {});
    }

    if (supWrap && supSearch && supSelect && supMenu) {
      supWrap.classList.add("is-enhanced");
      supSelect.required = false;
      var supOptions = Array.prototype.slice.call(supMenu.querySelectorAll(".combobox-option"));
      var hiIdx = -1;

      function visibleOptions() {
        return supOptions.filter(function (o) { return !o.hidden; });
      }

      function setHighlight(idx) {
        var vis = visibleOptions();
        supOptions.forEach(function (o) { o.classList.remove("is-highlighted"); });
        if (idx >= 0 && idx < vis.length) {
          hiIdx = idx;
          vis[idx].classList.add("is-highlighted");
        } else {
          hiIdx = -1;
        }
      }

      function filterSupplierOptions(queryStr) {
        var q = (queryStr || "").trim().toLowerCase();
        var shown = 0;
        supOptions.forEach(function (opt) {
          var hay = opt.getAttribute("data-search") || "";
          var ok = !q || hay.indexOf(q) !== -1;
          opt.hidden = !ok;
          if (ok) shown += 1;
        });
        if (supEmpty) supEmpty.hidden = shown > 0;
        setHighlight(shown > 0 ? 0 : -1);
      }

      supSearch.addEventListener("focus", function () {
        var q = supSelect.value ? "" : supSearch.value;
        filterSupplierOptions(q);
        supMenu.hidden = false;
      });

      supSearch.addEventListener("input", function () {
        if (supSelect.value) {
          supSelect.value = "";
          if (supClear) supClear.hidden = true;
        }
        filterSupplierOptions(supSearch.value);
        supMenu.hidden = false;
      });

      supSearch.addEventListener("keydown", function (evt) {
        var vis = visibleOptions();
        if (evt.key === "ArrowDown") {
          evt.preventDefault();
          supMenu.hidden = false;
          setHighlight(Math.min(vis.length - 1, hiIdx + 1));
        } else if (evt.key === "ArrowUp") {
          evt.preventDefault();
          setHighlight(Math.max(0, hiIdx - 1));
        } else if (evt.key === "Enter" && !supMenu.hidden && hiIdx >= 0 && hiIdx < vis.length) {
          evt.preventDefault();
          var pick = vis[hiIdx];
          supMenu.hidden = true;
          applySelectedSupplier(pick.getAttribute("data-supplier-id"), pick.getAttribute("data-name"));
        } else if (evt.key === "Escape") {
          supMenu.hidden = true;
        }
      });

      supOptions.forEach(function (opt) {
        opt.addEventListener("click", function () {
          supMenu.hidden = true;
          applySelectedSupplier(opt.getAttribute("data-supplier-id"), opt.getAttribute("data-name"));
        });
      });

      if (supClear) {
        supClear.addEventListener("click", function () {
          applySelectedSupplier("", "");
          filterSupplierOptions("");
          supMenu.hidden = false;
          supSearch.focus();
        });
      }

      document.addEventListener("click", function (evt) {
        if (!supWrap.contains(evt.target)) {
          supMenu.hidden = true;
        }
      });

      payForm.addEventListener("submit", function (evt) {
        if (!supSelect.value) {
          evt.preventDefault();
          filterSupplierOptions(supSearch.value);
          supMenu.hidden = false;
          supSearch.focus();
        }
      });
    }

    if (pickLatestBtn) {
      pickLatestBtn.addEventListener("click", function () {
        var latestId = payForm.getAttribute("data-latest-bill-id") || "";
        if (latestId) pickSingleRow("bill", latestId);
      });
    }

    if (amtInput) amtInput.addEventListener("input", recalcOldestFirst);
    if (adjInput) adjInput.addEventListener("input", recalcOldestFirst);
    if (modeSelect) modeSelect.addEventListener("change", syncBankVisibility);
    splitRadios.forEach(function (rad) {
      rad.addEventListener("change", recalcOldestFirst);
    });
    bindAllocTableEvents();
    syncBankVisibility();
    recalcOldestFirst();
  }

  var sidebarSearch = document.getElementById("supplier-sidebar-search");
  if (sidebarSearch) {
    var supRows = document.querySelectorAll("[data-supplier-search]");
    sidebarSearch.addEventListener("input", function () {
      var q = (sidebarSearch.value || "").trim().toLowerCase();
      supRows.forEach(function (row) {
        var hay = row.getAttribute("data-supplier-search") || "";
        row.hidden = Boolean(q) && hay.indexOf(q) === -1;
      });
    });
  }

  var printStmtBtn = document.getElementById("print-statement-btn");
  if (printStmtBtn) {
    printStmtBtn.addEventListener("click", function () {
      window.print();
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
