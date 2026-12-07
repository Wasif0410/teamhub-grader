/* Teamhub front-end helpers. Plain JavaScript, no build step. */
(function () {
  "use strict";

  /**
   * Error raised by Teamhub.api() for non-2xx responses. Mirrors the API's
   * error envelope: {"error": {"code", "message", "details"}}.
   */
  class ApiError extends Error {
    constructor(status, payload) {
      const error = (payload && payload.error) || {};
      super(error.message || "Request failed (" + status + ")");
      this.name = "ApiError";
      this.status = status;
      this.code = error.code || "http_error";
      this.details = error.details || {};
    }
  }

  /**
   * Call the JSON API with the current session cookie.
   *
   *   const task = await Teamhub.api("PATCH", "/api/v1/tasks/12", {status: "done"});
   *
   * Session-authenticated writes must carry X-Requested-With; the server
   * rejects them otherwise.
   */
  async function api(method, url, body) {
    const options = {
      method: method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        "X-Requested-With": "fetch",
      },
    };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    if (response.status === 204) {
      return null;
    }
    const text = await response.text();
    let payload = null;
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch (err) {
        payload = null;
      }
    }
    if (!response.ok) {
      throw new ApiError(response.status, payload);
    }
    return payload;
  }

  /** Show a transient flash message at the top of the page content. */
  function flash(message, category) {
    const content = document.querySelector(".content");
    if (!content) {
      return;
    }
    let container = content.querySelector(".flashes");
    if (!container) {
      container = document.createElement("div");
      container.className = "flashes";
      container.setAttribute("role", "status");
      content.prepend(container);
    }
    const item = document.createElement("div");
    item.className = "flash flash-" + (category || "info");
    item.setAttribute("data-dismissable", "");
    const text = document.createElement("span");
    text.textContent = message;
    const close = document.createElement("button");
    close.type = "button";
    close.className = "flash-close";
    close.setAttribute("aria-label", "Dismiss");
    close.setAttribute("data-dismiss", "");
    close.textContent = "×";
    item.append(text, close);
    container.append(item);
  }

  function on(selector, eventName, handler) {
    document.addEventListener(eventName, function (event) {
      const target = event.target.closest(selector);
      if (target) {
        handler(event, target);
      }
    });
  }

  // Dismissable flash messages.
  on("[data-dismiss]", "click", function (event, button) {
    const item = button.closest("[data-dismissable]");
    if (item) {
      item.remove();
    }
  });

  // Confirmation prompts for destructive forms.
  on("form[data-confirm]", "submit", function (event, form) {
    if (!window.confirm(form.getAttribute("data-confirm"))) {
      event.preventDefault();
    }
  });

  // Selects that submit their form when changed (e.g. member roles).
  on("form[data-autosubmit] select", "change", function (event, select) {
    select.form.requestSubmit();
  });

  // Copy-to-clipboard buttons: data-copy="<selector of element to copy>".
  on("[data-copy]", "click", async function (event, button) {
    const source = document.querySelector(button.getAttribute("data-copy"));
    if (!source) {
      return;
    }
    const original = button.textContent;
    try {
      await navigator.clipboard.writeText(source.textContent.trim());
      button.textContent = "✓";
    } catch (err) {
      const range = document.createRange();
      range.selectNodeContents(source);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
    window.setTimeout(function () {
      button.textContent = original;
    }, 1500);
  });

  // Workspace switcher dropdown.
  on("[data-switcher-toggle]", "click", function (event, toggle) {
    const menu = toggle.parentElement.querySelector("[data-switcher-menu]");
    const open = menu.hasAttribute("hidden");
    menu.toggleAttribute("hidden", !open);
    toggle.setAttribute("aria-expanded", String(open));
  });

  document.addEventListener("click", function (event) {
    if (event.target.closest("[data-switcher]")) {
      return;
    }
    document.querySelectorAll("[data-switcher-menu]").forEach(function (menu) {
      menu.setAttribute("hidden", "");
    });
    document.querySelectorAll("[data-switcher-toggle]").forEach(function (toggle) {
      toggle.setAttribute("aria-expanded", "false");
    });
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      document.querySelectorAll("[data-switcher-menu]").forEach(function (menu) {
        menu.setAttribute("hidden", "");
      });
    }
  });

  // Pre-fill the signup timezone from the browser.
  document.addEventListener("DOMContentLoaded", function () {
    const field = document.querySelector("[data-detect-timezone]");
    if (field && !field.value && window.Intl) {
      try {
        field.value = Intl.DateTimeFormat().resolvedOptions().timeZone || "";
      } catch (err) {
        field.value = "";
      }
    }
  });

  // Board drag and drop: moving a card calls the reorder endpoint with the
  // card's new neighbours. The DOM is updated optimistically and restored if
  // the API refuses the move.
  function initBoard(board) {
    let dragged = null;
    let origin = null;

    function refreshCounts() {
      board.querySelectorAll(".board-column").forEach(function (column) {
        const count = column.querySelector("[data-count]");
        if (count) {
          count.textContent = column.querySelectorAll(".board-card").length;
        }
      });
    }

    function cardAfter(list, y) {
      const cards = Array.from(list.querySelectorAll(".board-card:not(.is-dragging)"));
      return cards.find(function (card) {
        const box = card.getBoundingClientRect();
        return y < box.top + box.height / 2;
      });
    }

    board.addEventListener("dragstart", function (event) {
      const card = event.target.closest(".board-card");
      if (!card) {
        return;
      }
      dragged = card;
      origin = { list: card.parentElement, next: card.nextElementSibling };
      card.classList.add("is-dragging");
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", card.getAttribute("data-task-id"));
    });

    board.addEventListener("dragover", function (event) {
      const list = event.target.closest("[data-column]");
      if (!dragged || !list) {
        return;
      }
      event.preventDefault();
      const next = cardAfter(list, event.clientY);
      if (next) {
        list.insertBefore(dragged, next);
      } else {
        list.appendChild(dragged);
      }
    });

    board.addEventListener("dragend", async function () {
      if (!dragged) {
        return;
      }
      const card = dragged;
      const start = origin;
      dragged = null;
      card.classList.remove("is-dragging");
      if (card.parentElement === start.list && card.nextElementSibling === start.next) {
        return;
      }
      const previous = card.previousElementSibling;
      const following = card.nextElementSibling;
      const body = {
        status: card.parentElement.getAttribute("data-column"),
        after_id: previous ? Number(previous.getAttribute("data-task-id")) : null,
        before_id: following ? Number(following.getAttribute("data-task-id")) : null,
      };
      refreshCounts();
      try {
        await api("POST", "/api/v1/tasks/" + card.getAttribute("data-task-id") + "/reorder", body);
      } catch (err) {
        start.list.insertBefore(card, start.next);
        refreshCounts();
        flash(err.message, "error");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-board][data-editable]").forEach(initBoard);
  });

  window.Teamhub = { api: api, ApiError: ApiError, flash: flash, on: on };
})();
