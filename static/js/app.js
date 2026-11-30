/**
 * ChurchHub app UI — sticky sections, tab scroll, table polish
 */
(function () {
    "use strict";

    function initStickyModuleTabs() {
        document.querySelectorAll(".module-tabs--sticky").forEach(function (el) {
            var nav = document.querySelector(".ch-navbar");
            if (nav) {
                var height = nav.getBoundingClientRect().height;
                el.style.top = height + "px";
            }
        });
    }

    function initActiveModuleTabScroll() {
        document.querySelectorAll(".module-tabs-scroll").forEach(function (scroll) {
            var active = scroll.querySelector(".module-tab.is-active");
            if (!active) return;
            var left = active.offsetLeft - scroll.offsetWidth / 2 + active.offsetWidth / 2;
            scroll.scrollTo({ left: Math.max(0, left), behavior: "smooth" });
        });
    }

    function initFilterBarSticky() {
        document.querySelectorAll(".filter-bar--sticky").forEach(function (el) {
            var nav = document.querySelector(".ch-navbar");
            var tabs = document.querySelector(".module-tabs--sticky");
            var top = nav ? nav.getBoundingClientRect().height : 0;
            if (tabs) top += tabs.getBoundingClientRect().height;
            el.style.top = top + "px";
        });
    }

    function initTableRowFocus() {
        document.querySelectorAll(".data-card table tbody tr").forEach(function (row) {
            if (row.querySelector("a.table-link")) {
                row.classList.add("table-row--interactive");
            }
        });
    }

    function initNavCollapseClose() {
        var collapse = document.getElementById("mainNav");
        if (!collapse) return;
        collapse.querySelectorAll("a.nav-link, a.nav-mega-link").forEach(function (link) {
            link.addEventListener("click", function () {
                if (window.innerWidth < 992 && collapse.classList.contains("show")) {
                    bootstrap.Collapse.getOrCreateInstance(collapse).hide();
                }
            });
        });
    }

    function initNotificationPolling() {
        var bell = document.getElementById("ch-notify-bell");
        if (!bell) return;
        var countUrl = bell.getAttribute("data-notification-count-url");
        if (!countUrl) return;
        var badge = document.getElementById("ch-notify-badge");

        function applyCount(count) {
            if (!badge) return;
            var n = parseInt(count, 10) || 0;
            if (n > 0) {
                badge.textContent = String(n);
                badge.classList.remove("d-none");
                bell.setAttribute(
                    "aria-label",
                    "Notifications, " + n + " unread"
                );
            } else {
                badge.textContent = "";
                badge.classList.add("d-none");
                bell.setAttribute("aria-label", "Notifications");
            }
        }

        function poll() {
            fetch(countUrl, {
                credentials: "same-origin",
                headers: { Accept: "application/json" },
            })
                .then(function (res) {
                    if (!res.ok) return null;
                    return res.json();
                })
                .then(function (data) {
                    if (data && typeof data.count !== "undefined") {
                        applyCount(data.count);
                    }
                })
                .catch(function () {});
        }

        poll();
        window.setInterval(poll, 60000);
    }

    function initPasswordToggles() {
        document.querySelectorAll("[data-toggle-password]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var id = btn.getAttribute("data-toggle-password");
                var input = id ? document.getElementById(id) : null;
                if (!input) return;
                var show = input.type === "password";
                input.type = show ? "text" : "password";
                btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
                var icon = btn.querySelector("i");
                if (icon) {
                    icon.classList.toggle("bi-eye", !show);
                    icon.classList.toggle("bi-eye-slash", show);
                }
            });
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        initStickyModuleTabs();
        initActiveModuleTabScroll();
        initFilterBarSticky();
        initTableRowFocus();
        initNavCollapseClose();
        initPasswordToggles();
        initNotificationPolling();
        window.addEventListener("resize", function () {
            initStickyModuleTabs();
            initFilterBarSticky();
        });
    });
})();
