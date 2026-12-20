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

  // 1. Offline-resilient IndexedDB upload queue + auto-submit (FR-CAP-09)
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

  function idbGetAll() {
    return openQueueDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE_NAME, "readonly");
        var req = tx.objectStore(STORE_NAME).getAll();
        req.onsuccess = function () { db.close(); resolve(req.result || []); };
        req.onerror = function () { db.close(); reject(req.error); };
      });
    });
  }

  function idbPut(item) {
    return openQueueDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).put(item);
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }

  function idbDelete(id) {
    return openQueueDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).delete(id);
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }

  function idbClearAll() {
    return openQueueDb().then(function (db) {
      return new Promise(function (resolve, reject) {
        var tx = db.transaction(STORE_NAME, "readwrite");
        tx.objectStore(STORE_NAME).clear();
        tx.oncomplete = function () { db.close(); resolve(); };
        tx.onerror = function () { db.close(); reject(tx.error); };
      });
    });
  }

  function refreshRetryBanner() {
    if (!retryBanner) return Promise.resolve();
    return idbGetAll()
      .then(function (items) {
        if (!items || items.length === 0) {
          retryBanner.hidden = true;
          return;
        }
        var tpl = retryBanner.getAttribute("data-msg-queued") || "{count} upload(s) queued.";
        if (retryText) retryText.textContent = tpl.replace("{count}", String(items.length));
        retryBanner.hidden = false;
      })
      .catch(function () {});
  }

  function sendQueuedItem(item) {
    var fd = new FormData();
    (item.fields || []).forEach(function (pair) {
      fd.append(pair[0], pair[1]);
    });
    (item.files || []).forEach(function (f) {
      var blob = new Blob([f.bytes], { type: f.type || "application/octet-stream" });
      fd.append("files", blob, f.name || "upload.bin");
    });
    return fetch(item.actionUrl, {
      method: "POST",
      credentials: "same-origin",
      headers: { "x-pharmabill-ajax": "1" },
      body: fd
    }).then(function (resp) {
      return resp.json().then(function (data) {
        return { ok: resp.ok, status: resp.status, data: data };
      });
    });
  }

  // One flush at a time, so two quick photos are never sent twice; each queued item keeps
  // its own callbacks (the counter on the Add bill screen).
  var flushChain = Promise.resolve();
  var itemHooks = {};
  function flushUploadQueue(redirectOnSuccess, hooks) {
    flushChain = flushChain.then(function () {
      return flushUploadQueueNow(redirectOnSuccess, hooks);
    }, function () {
      return flushUploadQueueNow(redirectOnSuccess, hooks);
    });
    return flushChain;
  }

  function flushUploadQueueNow(redirectOnSuccess, defaultHooks) {
    return idbGetAll()
      .then(function (items) {
        if (!items || items.length === 0) {
          return refreshRetryBanner();
        }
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
              if (res.status >= 400 && res.status < 500) {
                delete itemHooks[item.id];
                return idbDelete(item.id).then(function () {
                  var msg = (res.data && res.data.error) || "Upload rejected.";
                  if (hooks.onError) { hooks.onError(msg); return; }
                  throw { validationError: msg };
                });
              }
              throw new Error("server_error");
            });
          });
        });
        return chain
          .then(function () {
            return refreshRetryBanner();
          })
          .then(function () {
            if (redirectOnSuccess && lastRedirect) {
              window.location.href = lastRedirect;
            }
          });
      })
      .catch(function (err) {
        refreshRetryBanner();
        if (err && err.validationError) {
          window.alert(err.validationError);
        }
      });
  }

  function serializeAndQueueForm(form, hooks) {
    var rawFields = [];
    var rawFiles = [];
    var fd = new FormData(form);
    fd.forEach(function (val, key) {
      if (val instanceof File) {
        if (val.name) rawFiles.push(val);
      } else {
        rawFields.push([key, String(val)]);
      }
    });
    if (rawFiles.length === 0) {
      return Promise.resolve(false);
    }
    return Promise.all(
      rawFiles.map(function (file) {
        return file.arrayBuffer().then(function (buf) {
          return { name: file.name, type: file.type, bytes: buf };
        });
      })
    )
      .then(function (serializedFiles) {
        var entry = {
          id: "q_" + Date.now() + "_" + Math.random().toString(36).slice(2, 8),
          actionUrl: form.getAttribute("action") || "/bills/new",
          fields: rawFields,
          files: serializedFiles,
          createdAt: Date.now()
        };
        if (hooks) itemHooks[entry.id] = hooks;
        return idbPut(entry).then(function () {
          // "Stay here" mode: send in the background and keep the camera screen open.
          return flushUploadQueue(!hooks, hooks);
        });
      })
      .then(function () {
        return true;
      });
  }

  document.querySelectorAll('form[data-upload-queue="1"]').forEach(function (qForm) {
    qForm.addEventListener("submit", function (evt) {
      if (!window.indexedDB || !window.fetch) return;
      evt.preventDefault();
      serializeAndQueueForm(qForm).catch(function () {
        qForm.submit();
      });
    });
  });

  // Add bill: "Stay here for the next photo" switch, remembered on this device (default on).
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
    if (!session) return;
    session.hidden = false;
    var countEl = document.getElementById("capture-sent-count");
    var statusEl = document.getElementById("capture-status");
    if (countEl) countEl.textContent = session.getAttribute("data-msg-sent").replace("{count}", String(sessionSent));
    if (statusEl) {
      var parts = [];
      if (sessionPending > 0) parts.push(session.getAttribute("data-msg-sending").replace("{count}", String(sessionPending)));
      if (extraMsg) parts.push(extraMsg);
      statusEl.textContent = parts.join(" ");
      statusEl.className = isError ? "capture-status error-text" : "capture-status muted";
    }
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

  document.querySelectorAll('input[type="file"][data-auto-submit="1"]').forEach(function (inp) {
    inp.addEventListener("change", function () {
      if (inp.files && inp.files.length > 0 && inp.form) {
        if (inp.form.getAttribute("data-upload-queue") === "1" && window.indexedDB && window.fetch) {
          var stay = stayToggle && stayToggle.checked && session;
          var hooks = stay ? stayHooks(inp.files.length) : undefined;
          serializeAndQueueForm(inp.form, hooks).then(function () {
            if (stay) inp.value = "";  // ready for the next photo
          }).catch(function () {
            inp.form.submit();
          });
        } else {
          inp.form.submit();
        }
      }
    });
  });

  if (retryNowBtn) {
    retryNowBtn.addEventListener("click", function () { flushUploadQueue(true); });
  }
  if (retryClearBtn) {
    retryClearBtn.addEventListener("click", function () {
      idbClearAll().then(refreshRetryBanner).catch(function () {});
    });
  }
  window.addEventListener("online", function () { flushUploadQueue(true); });
  refreshRetryBanner().then(function () {
    if (navigator.onLine !== false) {
      flushUploadQueue(false);
    }
  });

  // 2. Image Viewer: page switching, zoom, pinch-zoom polish, and PC shortcuts (FR-REV-02 / FR-REV-07)
  var previewImg = document.getElementById("bill-preview-img");
  var viewerCanvas = document.getElementById("viewer-canvas");
  if (previewImg) {
    var zoomScale = 1.0;
    var rotDeg = 0;

    function applyTransform() {
      previewImg.style.transform = "scale(" + zoomScale.toFixed(2) + ") rotate(" + rotDeg + "deg)";
    }

    var zoomIn = document.getElementById("zoom-in");
    var zoomOut = document.getElementById("zoom-out");
    var zoomReset = document.getElementById("zoom-reset");
    var rotateBtn = document.getElementById("rotate-view");

    if (zoomIn) zoomIn.addEventListener("click", function () { zoomScale = Math.min(4.0, zoomScale + 0.25); applyTransform(); });
    if (zoomOut) zoomOut.addEventListener("click", function () { zoomScale = Math.max(0.5, zoomScale - 0.25); applyTransform(); });
    if (zoomReset) zoomReset.addEventListener("click", function () { zoomScale = 1.0; rotDeg = 0; applyTransform(); });
    if (rotateBtn) rotateBtn.addEventListener("click", function () { rotDeg = (rotDeg + 90) % 360; applyTransform(); });

    if (viewerCanvas) {
      var pinchStartDist = 0;
      var pinchStartScale = 1.0;
      var lastTapTime = 0;

      function touchDist(t1, t2) {
        var dx = t1.clientX - t2.clientX;
        var dy = t1.clientY - t2.clientY;
        return Math.sqrt(dx * dx + dy * dy);
      }

      viewerCanvas.addEventListener("touchstart", function (e) {
        if (e.touches.length === 2) {
          pinchStartDist = touchDist(e.touches[0], e.touches[1]);
          pinchStartScale = zoomScale;
        } else if (e.touches.length === 1) {
          var now = Date.now();
          if (now - lastTapTime < 280) {
            zoomScale = zoomScale > 1.2 ? 1.0 : 2.0;
            applyTransform();
            lastTapTime = 0;
          } else {
            lastTapTime = now;
          }
        }
      }, { passive: true });

      viewerCanvas.addEventListener("touchmove", function (e) {
        if (e.touches.length === 2 && pinchStartDist > 0) {
          e.preventDefault();
          var dist = touchDist(e.touches[0], e.touches[1]);
          zoomScale = Math.max(0.5, Math.min(4.0, pinchStartScale * (dist / pinchStartDist)));
          applyTransform();
        }
      }, { passive: false });
    }

    function updatePageActionForm(formId, docId, suffix) {
      var fm = document.getElementById(formId);
      if (!fm || !docId) return;
      var parts = fm.action.split("/pages/");
      if (parts.length === 2) {
        fm.action = parts[0] + "/pages/" + docId + "/" + suffix;
      }
    }

    document.querySelectorAll(".page-tab-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        document.querySelectorAll(".page-tab-btn").forEach(function (b) {
          b.classList.remove("btn-primary");
          b.classList.add("btn-secondary");
        });
        btn.classList.remove("btn-secondary");
        btn.classList.add("btn-primary");
        previewImg.src = btn.getAttribute("data-preview-url");
        rotDeg = 0;
        applyTransform();

        var docId = btn.getAttribute("data-doc-id");
        updatePageActionForm("delete-active-page-form", docId, "delete");
        updatePageActionForm("rotate-active-page-form", docId, "rotate");
        updatePageActionForm("move-page-left-form", docId, "move");
        updatePageActionForm("move-page-right-form", docId, "move");
      });
    });
  }

  // Keyboard shortcuts (FR-REV-07): Ctrl+Enter submits Confirm/Save Changes, Alt+R rotates view
  document.addEventListener("keydown", function (e) {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      var formEl = document.getElementById("review-form");
      if (!formEl) return;
      e.preventDefault();
      var primaryBtn = formEl.querySelector('[data-primary-submit="1"]');
      if (primaryBtn) {
        primaryBtn.click();
      } else {
        formEl.requestSubmit ? formEl.requestSubmit() : formEl.submit();
      }
    } else if (e.altKey && (e.key === "r" || e.key === "R")) {
      var rBtn = document.getElementById("rotate-view");
      if (rBtn) {
        e.preventDefault();
        rBtn.click();
      }
    }
  });

  // 3. Track user-touched fields on Review form (never clobbered by polling)
  var reviewForm = document.getElementById("review-form");
  var touchedSet = new Set();
  var touchedHidden = document.getElementById("touched-fields-csv");

  if (reviewForm) {
    reviewForm.querySelectorAll("[data-field-name]").forEach(function (el) {
      function markTouched() {
        el.dataset.touched = "1";
        touchedSet.add(el.getAttribute("data-field-name"));
        if (touchedHidden) {
          touchedHidden.value = Array.from(touchedSet).join(",");
        }
      }
      el.addEventListener("input", markTouched);
      el.addEventListener("change", markTouched);
    });
  }

  // 4. Inline Add & Edit Supplier toggles & AJAX submits (preserves typed form fields)
  var supplierSel = document.getElementById("supplier_id");
  var toggleSupBtn = document.getElementById("toggle-inline-supplier");
  var inlineSupPanel = document.getElementById("inline-supplier-panel");
  var inlineSupForm = document.getElementById("inline-supplier-form");
  var toggleEditSupBtn = document.getElementById("toggle-edit-supplier");
  var editSupPanel = document.getElementById("inline-edit-supplier-panel");
  var editSupForm = document.getElementById("inline-edit-supplier-form");

  function setOptionSupplierData(opt, data) {
    opt.value = data.id;
    opt.textContent = data.name + (data.gstin ? " (" + data.gstin + ")" : "");
    opt.dataset.name = data.name || "";
    opt.dataset.gstin = data.gstin || "";
    opt.dataset.phone = data.phone || "";
    opt.dataset.creditDays = String(data.credit_days != null ? data.credit_days : 0);
  }

  function syncEditSupplierToggle() {
    if (!supplierSel || !toggleEditSupBtn) return;
    var hasSelection = Boolean(supplierSel.value);
    toggleEditSupBtn.hidden = !hasSelection;
    if (!hasSelection && editSupPanel) editSupPanel.hidden = true;
  }

  function populateEditSupplierPanel() {
    if (!supplierSel || !supplierSel.value) return;
    var opt = supplierSel.options[supplierSel.selectedIndex];
    if (!opt) return;
    var idInp = document.getElementById("edit-sup-id");
    var nameInp = document.getElementById("edit-sup-name");
    var gstinInp = document.getElementById("edit-sup-gstin");
    var phoneInp = document.getElementById("edit-sup-phone");
    var daysInp = document.getElementById("edit-sup-credit-days");
    if (idInp) idInp.value = opt.value;
    if (nameInp) nameInp.value = opt.dataset.name || opt.textContent.replace(/\s*\([^)]*\)\s*$/, "").trim();
    if (gstinInp) gstinInp.value = opt.dataset.gstin || "";
    if (phoneInp) phoneInp.value = opt.dataset.phone || "";
    if (daysInp) daysInp.value = opt.dataset.creditDays || "0";
  }

  if (supplierSel) {
    supplierSel.addEventListener("change", function () {
      syncEditSupplierToggle();
      if (editSupPanel && !editSupPanel.hidden) populateEditSupplierPanel();
    });
    syncEditSupplierToggle();
  }

  if (toggleSupBtn && inlineSupPanel) {
    toggleSupBtn.addEventListener("click", function () {
      inlineSupPanel.hidden = !inlineSupPanel.hidden;
      if (!inlineSupPanel.hidden && editSupPanel) editSupPanel.hidden = true;
    });
  }
  if (toggleEditSupBtn && editSupPanel) {
    toggleEditSupBtn.addEventListener("click", function () {
      var opening = editSupPanel.hidden;
      editSupPanel.hidden = !opening;
      if (opening) {
        if (inlineSupPanel) inlineSupPanel.hidden = true;
        populateEditSupplierPanel();
      }
    });
  }

  function bindAjaxSupplierForm(formEl, panelEl, errBoxId, fallbackMsg, isEdit) {
    if (!formEl) return;
    formEl.addEventListener("submit", function (evt) {
      evt.preventDefault();
      var errBox = document.getElementById(errBoxId);
      if (errBox) errBox.hidden = true;
      fetch(formEl.action, {
        method: "POST",
        headers: { "Accept": "application/json" },
        body: new FormData(formEl)
      })
        .then(function (resp) { return resp.json().then(function (data) { return { ok: resp.ok, data: data }; }); })
        .then(function (res) {
          if (!res.ok) {
            if (errBox) {
              errBox.textContent = res.data.error || fallbackMsg;
              errBox.hidden = false;
            }
            return;
          }
          if (supplierSel) {
            var opt = null;
            if (isEdit) {
              for (var i = 0; i < supplierSel.options.length; i++) {
                if (supplierSel.options[i].value === res.data.id) {
                  opt = supplierSel.options[i];
                  break;
                }
              }
            }
            if (!opt) {
              opt = document.createElement("option");
              supplierSel.appendChild(opt);
            }
            setOptionSupplierData(opt, res.data);
            opt.selected = true;
            supplierSel.dispatchEvent(new Event("change"));
          }
          if (panelEl) panelEl.hidden = true;
        })
        .catch(function () {
          formEl.submit();
        });
    });
  }

  bindAjaxSupplierForm(inlineSupForm, inlineSupPanel, "inline-sup-error", "Could not add supplier.", false);
  bindAjaxSupplierForm(editSupForm, editSupPanel, "edit-sup-error", "Could not update supplier.", true);

  // 5. Non-destructive OCR polling on Review screen (D15 / FR-REV-09)
  var statusBanner = document.getElementById("ocr-status-banner");
  var moreHeaderDetails = document.getElementById("more-header-details");
  var moreHeaderSummary = document.getElementById("more-header-summary");
  if (moreHeaderDetails && moreHeaderSummary) {
    moreHeaderSummary.addEventListener("click", function () {
      moreHeaderDetails.dataset.userToggled = "1";
    });
  }

  function updateFieldConfidence(wrapKey, confVal, lowConfTpl) {
    var wrap = document.querySelector('[data-field-wrap="' + wrapKey + '"]');
    if (!wrap) return;
    var row = wrap.querySelector(".field-label-row");
    var existingBadge = wrap.querySelector(".conf-badge");
    if (confVal !== undefined && confVal !== null && Number(confVal) < 80) {
      wrap.classList.add("field-low-conf");
      if (row) {
        if (!existingBadge) {
          existingBadge = document.createElement("span");
          existingBadge.className = "conf-badge";
          row.appendChild(existingBadge);
        }
        existingBadge.textContent = (lowConfTpl || "Check OCR ({pct}%)").replace("{pct}", String(confVal));
      }
    } else {
      wrap.classList.remove("field-low-conf");
      if (existingBadge) existingBadge.remove();
    }
  }

  // The server renders the lines table (same template as the page), so there is one layout.
  function renderLineItems(lineCount, linesHtml, summaryTpl) {
    var summary = document.getElementById("line-items-summary");
    var body = document.getElementById("line-items-body");
    if (summary) {
      summary.textContent = (summaryTpl || "Expand line items ({count})").replace("{count}", String(lineCount));
    }
    if (body && typeof linesHtml === "string") {
      body.innerHTML = linesHtml;
    }
  }

  function updateWarnings(warnings) {
    var slot = document.getElementById("ocr-warnings-slot");
    if (!slot) return;
    var existingDup = document.getElementById("biz-dup-banner");
    if (warnings && warnings.biz_dup_message && warnings.biz_dup_url) {
      if (!existingDup) {
        existingDup = document.createElement("div");
        existingDup.className = "alert alert-warn";
        existingDup.id = "biz-dup-banner";
        slot.appendChild(existingDup);
      }
      while (existingDup.firstChild) existingDup.removeChild(existingDup.firstChild);
      existingDup.appendChild(document.createTextNode(warnings.biz_dup_message + " "));
      var link = document.createElement("a");
      link.href = warnings.biz_dup_url;
      link.textContent = (statusBanner && statusBanner.getAttribute("data-msg-view-bill")) || "View existing bill";
      existingDup.appendChild(link);
    } else if (existingDup) {
      existingDup.remove();
    }

    var existing = document.getElementById("total-mismatch-banner");
    if (warnings && warnings.total_mismatch && warnings.total_mismatch_message) {
      if (!existing) {
        existing = document.createElement("div");
        existing.className = "alert alert-warn";
        existing.id = "total-mismatch-banner";
        slot.appendChild(existing);
      }
      existing.textContent = warnings.total_mismatch_message;
    } else if (existing) {
      existing.remove();
    }
  }

  if (statusBanner && statusBanner.getAttribute("data-ocr-running") === "1") {
    var billId = statusBanner.getAttribute("data-bill-id");
    var statusText = document.getElementById("ocr-status-text");
    var applyBox = document.getElementById("ocr-apply-box");
    var pollTimerId = null;
    var pollInFlight = false;

    function applyCompletedPayload(st, payload) {
      var b = payload.bill || {};
      var draft = payload.ocr_draft || {};
      var warnings = payload.warnings || {};
      var fieldMap = {
        supplier_id: b.supplier_id,
        bill_no: b.bill_no,
        bill_date: b.bill_date,
        subtotal_rupees: b.subtotal_rupees,
        discount_rupees: b.discount_rupees,
        taxable_rupees: b.taxable_rupees,
        tax_total_rupees: b.tax_total_rupees,
        round_off_rupees: b.round_off_rupees,
        total_rupees: b.total_rupees
      };
      var hadTouchedConflict = false;
      Object.keys(fieldMap).forEach(function (id) {
        var el = document.getElementById(id);
        var val = fieldMap[id];
        if (!el || val === undefined || val === null || val === "") return;
        if (el.dataset.touched === "1" || document.activeElement === el) {
          if (el.value !== String(val)) hadTouchedConflict = true;
        } else {
          el.value = String(val);
        }
      });

      var supNameInp = document.getElementById("inline-sup-name");
      var supGstinInp = document.getElementById("inline-sup-gstin");
      if (supNameInp && !supNameInp.value && draft.supplier_name) supNameInp.value = draft.supplier_name;
      if (supGstinInp && !supGstinInp.value && draft.supplier_gstin) supGstinInp.value = draft.supplier_gstin;
      syncEditSupplierToggle();

      var confs = draft.field_confidences || {};
      var lowConfTpl = statusBanner.getAttribute("data-msg-low-conf");
      ["supplier", "bill_no", "bill_date", "total", "taxable", "tax"].forEach(function (k) {
        updateFieldConfidence(k, confs[k], lowConfTpl);
      });

      updateWarnings(warnings);

      if (moreHeaderDetails && warnings.has_taxable && moreHeaderDetails.dataset.userToggled !== "1") {
        moreHeaderDetails.open = true;
      }

      var gstinRow = document.getElementById("ocr-gstin-note-row");
      var gstinCode = document.getElementById("ocr-gstin-code");
      var gstinValidity = document.getElementById("ocr-gstin-validity");
      if (gstinRow && draft.supplier_gstin) {
        if (gstinCode) gstinCode.textContent = draft.supplier_gstin;
        if (gstinValidity) {
          gstinValidity.textContent = draft.gstin_valid
            ? (statusBanner.getAttribute("data-msg-gstin-valid") || "valid")
            : (statusBanner.getAttribute("data-msg-gstin-invalid") || "check digit failed");
        }
        gstinRow.hidden = false;
      }

      renderLineItems(
        payload.line_count || 0,
        payload.lines_html,
        statusBanner.getAttribute("data-msg-line-items")
      );

      var rawDetails = document.getElementById("ocr-raw-details");
      var rawPre = document.getElementById("ocr-raw-pre");
      if (rawDetails && rawPre) {
        rawPre.textContent = b.ocr_raw_text || "";
        rawDetails.hidden = !(b.ocr_raw_text && b.ocr_raw_text.length > 0);
      }

      statusBanner.setAttribute("data-ocr-running", "0");
      if (st.state === "failed" || draft.ocr_failed) {
        statusBanner.className = "alert alert-warn";
        if (statusText) statusText.textContent = statusBanner.getAttribute("data-msg-failed") || "";
        if (applyBox) applyBox.hidden = true;
      } else {
        statusBanner.className = "alert alert-info";
        if (statusText) statusText.textContent = statusBanner.getAttribute("data-msg-done") || "";
        if (applyBox) {
          applyBox.hidden = !(draft.ocr_pending_apply || hadTouchedConflict);
        }
      }
    }

    function pollOcrOnce() {
      if (pollInFlight) return;
      pollInFlight = true;
      fetch("/bills/" + billId + "/ocr-status", { credentials: "same-origin" })
        .then(function (r) {
          if (!r.ok) throw new Error("status_http_" + r.status);
          return r.json();
        })
        .then(function (st) {
          if (st.running) {
            if (statusText) {
              var tpl = statusBanner.getAttribute("data-msg-running") || "Reading ({done}/{total})...";
              statusText.textContent = tpl.replace("{done}", st.done_pages).replace("{total}", st.total_pages);
            }
            pollInFlight = false;
            pollTimerId = window.setTimeout(pollOcrOnce, 1200);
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
          pollTimerId = window.setTimeout(pollOcrOnce, 2000);
        });
    }

    pollTimerId = window.setTimeout(pollOcrOnce, 600);
  }

  // 6. Drafts list stays live: OCR progress every 1.2 s while reading, otherwise a check every
  // 5 s; when drafts are added (another phone) or removed (confirmed elsewhere) the list reloads.
  var draftsSection = document.querySelector("[data-drafts-poll='1']");
  if (draftsSection) {
    var draftsBusy = false;
    var pollDrafts = function () {
      if (draftsBusy || document.hidden) { window.setTimeout(pollDrafts, 5000); return; }
      draftsBusy = true;
      fetch("/drafts/poll", { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          (data.items || []).forEach(function (item) {
            var row = document.querySelector('.draft-row[data-bill-id="' + item.bill_id + '"]');
            if (!row) return;
            var lbl = row.querySelector('[data-role="ocr-label"]');
            if (lbl) {
              lbl.textContent = item.label;
              lbl.className = "badge " + (item.running ? "badge-info" : (item.state === "failed" ? "badge-warn" : "badge-ok"));
            }
            var sup = row.querySelector('[data-role="supplier-name"]');
            if (sup && item.supplier_name) sup.textContent = item.supplier_name;
            var bno = row.querySelector('[data-role="bill-no"]');
            if (bno && item.bill_no) bno.textContent = item.bill_no;
            var tot = row.querySelector('[data-role="total"]');
            if (tot && item.total) {
              tot.textContent = "\u20B9" + item.total;
              tot.hidden = false;
            }
            var entered = row.querySelector('[data-role="entered-as"]');
            if (entered) {
              entered.hidden = !item.entered_as_url;
              if (item.entered_as_url) entered.setAttribute("href", item.entered_as_url);
            }
          });
          var onPage = Array.prototype.map.call(document.querySelectorAll(".draft-row[data-bill-id]"), function (r) {
            return r.getAttribute("data-bill-id");
          }).sort().join(",");
          var onServer = (data.items || []).map(function (i) { return i.bill_id; }).sort().join(",");
          if (onPage !== onServer) { window.location.reload(); return; }
          draftsBusy = false;
          window.setTimeout(pollDrafts, data.any_running ? 1200 : 5000);
        })
        .catch(function () { draftsBusy = false; window.setTimeout(pollDrafts, 5000); });
    };
    window.setTimeout(pollDrafts, 1200);
  }
})();
// == end P1 ==

// == P2 bills-lists ==
(function () {
  "use strict";

  // Batch Search: the result rows refresh while typing (no Enter, no pop-up), and when the
  // Medicine / Batch / Both choice changes. The address bar keeps the search, so Back works.
  var batchForm = document.querySelector("form[data-batch-search]");
  var batchResults = document.getElementById("batch-results");
  if (batchForm && batchResults) {
    var bsInput = batchForm.querySelector("input[name='q']");
    var bsTimer = null;
    var bsSeq = 0;
    var bsMode = function () {
      var c = batchForm.querySelector("input[name='mode']:checked");
      return c ? c.value : "both";
    };
    var bsRefresh = function () {
      var params = "q=" + encodeURIComponent((bsInput.value || "").trim()) + "&mode=" + encodeURIComponent(bsMode());
      var mySeq = ++bsSeq;
      fetch("/batch-search?" + params + "&partial=1", { credentials: "same-origin" })
        .then(function (r) { if (!r.ok) { throw new Error("search failed"); } return r.text(); })
        .then(function (html) {
          if (mySeq !== bsSeq) { return; }  // a newer search is on its way
          batchResults.innerHTML = html;
          window.history.replaceState(null, "", "/batch-search?" + params);
        })
        .catch(function () {});
    };
    bsInput.addEventListener("input", function () {
      if (bsTimer) { window.clearTimeout(bsTimer); }
      bsTimer = window.setTimeout(bsRefresh, 150);
    });
    batchForm.addEventListener("submit", function (e) {
      e.preventDefault();
      if (bsTimer) { window.clearTimeout(bsTimer); }
      bsRefresh();
    });
    batchForm.querySelectorAll("input[name='mode']").forEach(function (radio) {
      radio.addEventListener("change", function () {
        var checked = batchForm.querySelector("input[name='mode']:checked");
        batchForm.querySelectorAll(".mode-option").forEach(function (lbl) {
          lbl.classList.toggle("is-active", lbl.contains(checked));
        });
        var ph = bsInput.getAttribute("data-placeholder-" + bsMode());
        if (ph) { bsInput.placeholder = ph; }
        bsRefresh();
      });
    });
  }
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
