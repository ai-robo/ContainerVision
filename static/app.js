(function () {
  // === Настройки ===
  const POLL_INTERVAL_MS = 5000; // автообновление каждые 5 секунд
  const NS = "/events";          // namespace Socket.IO

  // === Подключение Socket.IO (не критично; есть fallback на polling) ===
  let socket = null;
  try {
    socket = io(NS);
    socket.on("connect", () => console.log("SocketIO connected", socket.id));
    socket.on("state_update", (payload) => {
      if (!payload || !payload.id) return;
      upsertRow(payload);
    });
  } catch (e) {
    console.warn("Socket.IO not available, will rely on polling only.", e);
  }

  // === Polling раз в 5 секунд ===
  async function poll() {
    try {
      const res = await fetch(`/data/containers?t=${Date.now()}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      // синхронизируем список (обновим существующие, добавим новые)
      if (Array.isArray(data)) {
        const seen = new Set();
        data.forEach(item => {
          upsertRow(item);
          seen.add(item.id);
        });
        // опционально можно удалять строки, которых больше нет на сервере:
        // removeMissingRows(seen);
      }
    } catch (err) {
      console.warn("Polling error:", err);
    } finally {
      setTimeout(poll, POLL_INTERVAL_MS);
    }
  }
  poll();

  // === DOM helpers ===

  function bucketColor(pct) {
    if (pct < 40) return "#69c24a";   // green
    if (pct < 70) return "#f1c933";   // yellow
    if (pct < 90) return "#f39c12";   // orange
    return "#e74c3c";                 // red
  }

  function makeBinSvg(pct) {
    const p = clampInt(pct, 0, 100);
    const h = 42;
    const filled = Math.floor((h * p) / 100);
    const fillY = 46 - filled;
    const color = bucketColor(p);

    return `
      <svg class="bin" viewBox="0 0 64 64" aria-hidden="true">
        <rect x="14" y="18" width="36" height="38" rx="6" ry="6" fill="#2f7d79"/>
        <rect x="12" y="12" width="40" height="8" rx="3" ry="3" fill="#2f7d79"/>
        <rect x="20" y="${46 - 42}" width="24" height="42" rx="4" ry="4" fill="#e8efef"/>
        <rect x="20" y="${fillY}" width="24" height="${filled}" rx="4" ry="4" fill="${color}"/>
        <rect x="20" y="${46 - 42}" width="24" height="42" rx="4" ry="4" fill="none" stroke="#275b58" stroke-width="1.5"/>
      </svg>
      <div class="percent-label" data-field="percent">${p}%</div>
    `;
  }

  function upsertRow(data) {
    const list = document.getElementById("container-list");
    if (!list || !data || !data.id) return;

    let row = document.getElementById(`row-${data.id}`);
    if (!row) {
      row = document.createElement("div");
      row.className = "row";
      row.id = `row-${data.id}`;
      row.setAttribute("data-id", data.id);
      row.innerHTML = `
        <div class="addr" data-field="address"></div>
        <div class="bin-wrap" data-field="bin" title="">
          ${makeBinSvg(data.fill_percent)}
        </div>
        <div class="time" data-field="updated_at"></div>
        <div><a class="link" data-field="photo-link" href="/container/${data.id}">фото контейнера</a></div>
      `;
      list.appendChild(row);
    }

    // Обновляем поля
    const addr = row.querySelector('[data-field="address"]');
    const bin = row.querySelector('[data-field="bin"]');
    const tm = row.querySelector('[data-field="updated_at"]');

    if (addr) addr.textContent = data.address || data.id;
    if (tm) tm.textContent = data.updated_at || "";

    if (bin) {
      const p = clampInt(data.fill_percent, 0, 100);
      bin.setAttribute("title", `${p}%`);
      bin.innerHTML = makeBinSvg(p);
    }
  }

  // Если хочешь удалять строки, которых нет на сервере — раскоммень ниже и вызови в poll()
  /*
  function removeMissingRows(seenIds) {
    const list = document.getElementById("container-list");
    if (!list) return;
    [...list.querySelectorAll(".row")].forEach(row => {
      const id = row.getAttribute("data-id");
      if (id && !seenIds.has(id)) {
        row.remove();
      }
    });
  }
  */

  function clampInt(val, min, max) {
    const n = parseInt(val, 10);
    if (isNaN(n)) return min;
    return Math.max(min, Math.min(max, n));
  }
})();

