"use strict";
(function () {
  var UNLOCK_TIMEOUT_MS = 8000;
  var submitting = false;
  var unlockTimer = null;

  function setButtonsDisabled(form, disabled) {
    var buttons = form.querySelectorAll('button[type="submit"]');
    var i;
    for (i = 0; i < buttons.length; i += 1) {
      buttons[i].disabled = disabled;
      if (disabled) {
        buttons[i].setAttribute("aria-busy", "true");
      } else {
        buttons[i].removeAttribute("aria-busy");
      }
    }
  }

  function unlockForm(form) {
    if (unlockTimer !== null) {
      window.clearTimeout(unlockTimer);
      unlockTimer = null;
    }
    submitting = false;
    setButtonsDisabled(form, false);
  }

  function lockForm(form) {
    submitting = true;
    setButtonsDisabled(form, true);
    if (unlockTimer !== null) {
      window.clearTimeout(unlockTimer);
    }
    unlockTimer = window.setTimeout(function () {
      unlockForm(form);
    }, UNLOCK_TIMEOUT_MS);
  }

  function hasValidHttpsAction(form) {
    var action = form.getAttribute("action") || "";
    return action.indexOf("https://") === 0 && action.length > 8;
  }

  function initGrantForm() {
    var form = document.getElementById("swm-grant-form");
    if (!form) {
      return;
    }

    form.addEventListener("submit", function (event) {
      if (submitting || !hasValidHttpsAction(form)) {
        event.preventDefault();
        return;
      }
      lockForm(form);
    });

    window.addEventListener("pageshow", function () {
      unlockForm(form);
    });

    if (form.getAttribute("data-autosubmit") !== "true") {
      return;
    }
    if (!hasValidHttpsAction(form)) {
      return;
    }
    lockForm(form);
    HTMLFormElement.prototype.submit.call(form);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initGrantForm);
  } else {
    initGrantForm();
  }
})();
