"use strict";
(function () {
  function submitGrantForm() {
    var form = document.getElementById("swm-grant-form");
    if (!form) {
      return;
    }
    if (form.getAttribute("data-autosubmit") !== "true") {
      return;
    }
    var action = form.getAttribute("action") || "";
    if (action.indexOf("https://") !== 0 || action.length <= 8) {
      return;
    }
    HTMLFormElement.prototype.submit.call(form);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", submitGrantForm);
  } else {
    submitGrantForm();
  }
})();
