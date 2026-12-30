/* global chrome */
(() => {
  const hostStatusEl = document.getElementById("host-status");
  const cliListEl = document.getElementById("cli-list");
  const originsListEl = document.getElementById("origins-list");

  function refresh() {
    chrome.runtime.sendMessage({ type: "popup_get_state" }, (res) => {
      if (!res || !res.ok) {
        if (hostStatusEl) hostStatusEl.textContent = "Bridge worker unavailable.";
        return;
      }

      const health = res.nativeHealth || {};
      if (hostStatusEl) {
        hostStatusEl.textContent = "";
        const pill = document.createElement("span");
        pill.className = health.ok ? "pill ok" : "pill err";
        pill.textContent = health.ok ? "Native host connected" : "Native host not ready";
        hostStatusEl.appendChild(pill);
        if (!health.ok) {
          const detail = document.createElement("div");
          detail.className = "muted";
          detail.style.marginTop = "4px";
          detail.textContent = health.error || "Run install_native_host.sh";
          hostStatusEl.appendChild(detail);
        }
      }

      if (cliListEl) {
        cliListEl.textContent = "";
        const clis = Array.isArray(health.clis) ? health.clis : [];
        if (clis.length === 0) {
          const empty = document.createElement("div");
          empty.className = "muted";
          empty.textContent = "No CLI probe data yet.";
          cliListEl.appendChild(empty);
        } else {
          const title = document.createElement("strong");
          title.textContent = "Detected local CLIs";
          cliListEl.appendChild(title);
          for (const c of clis) {
            const row = document.createElement("div");
            row.className = "row";
            const code = document.createElement("code");
            code.textContent = String(c.id || "");
            const pill = document.createElement("span");
            pill.className = c.ready ? "pill ok" : "pill err";
            pill.textContent = c.ready ? "ready" : "missing";
            row.append(code, pill);
            cliListEl.appendChild(row);
          }
        }
      }

      if (originsListEl) {
        const origins = Object.keys(res.approved || {});
        if (origins.length === 0) {
          originsListEl.textContent = "None approved yet.";
        } else {
          originsListEl.innerHTML = "";
          for (const origin of origins) {
            const row = document.createElement("div");
            row.className = "row";
            const label = document.createElement("code");
            label.textContent = origin;
            const btn = document.createElement("button");
            btn.type = "button";
            btn.textContent = "Revoke";
            btn.addEventListener("click", () => {
              chrome.runtime.sendMessage({ type: "popup_revoke_origin", origin }, refresh);
            });
            row.append(label, btn);
            originsListEl.appendChild(row);
          }
        }
      }
    });
  }

  refresh();
})();
