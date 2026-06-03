/* ============================================================
   AGROSHIELD – Complete JavaScript
   ============================================================ */

/* ---- Flash auto-dismiss ---- */
document.addEventListener('DOMContentLoaded', () => {
  setTimeout(() => {
    document.querySelectorAll('.flash').forEach(f => f.remove());
  }, 5000);
});

/* ============================================================
   CHATBOT WIDGET
   ============================================================ */
const chatWidget = {
  isOpen: false,

  toggle() {
    this.isOpen = !this.isOpen;
    const win = document.getElementById('chatWindow');
    if (win) win.classList.toggle('open', this.isOpen);
    const btn = document.getElementById('chatToggleBtn');
    if (btn) btn.textContent = this.isOpen ? '✕' : '💬';
  },

  async send() {
    const input = document.getElementById('chatInput');
    const msg = input?.value.trim();
    if (!msg) return;
    input.value = '';
    this.appendMsg(msg, 'user');
    this.showTyping();
    try {
      const res = await fetch('/chatbot', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: msg })
      });
      const data = await res.json();
      this.hideTyping();
      this.appendMsg(data.reply || 'Sorry, I could not understand that.', 'bot');
    } catch {
      this.hideTyping();
      this.appendMsg('Unable to connect. Please try again.', 'bot');
    }
  },

  appendMsg(text, type) {
    const box = document.getElementById('chatMessages');
    if (!box) return;
    const div = document.createElement('div');
    div.className = 'chat-msg ' + type;
    div.textContent = text;
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
  },

  showTyping() {
    const box = document.getElementById('chatMessages');
    if (!box) return;
    const t = document.createElement('div');
    t.className = 'chat-msg bot chat-typing';
    t.id = 'typingIndicator';
    t.innerHTML = '<div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div>';
    box.appendChild(t);
    box.scrollTop = box.scrollHeight;
  },

  hideTyping() {
    document.getElementById('typingIndicator')?.remove();
  }
};

/* Global sendChat function (called from base.html) */
function sendChat() {
  chatWidget.send();
}

/* Enter key to send chatbot message */
document.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && document.activeElement?.id === 'chatInput') {
    chatWidget.send();
  }
});

/* ============================================================
   AUDIO RECORDER (Complaint Page)
   ============================================================ */
let mediaRecorder = null;
let audioChunks = [];
let recordingTimer = null;
let seconds = 0;

function startRecording() {
  navigator.mediaDevices.getUserMedia({ audio: true })
    .then(stream => {
      mediaRecorder = new MediaRecorder(stream);
      audioChunks = [];
      mediaRecorder.ondataavailable = e => audioChunks.push(e.data);
      mediaRecorder.onstop = () => {
        const blob = new Blob(audioChunks, { type: 'audio/webm' });
        const url = URL.createObjectURL(blob);
        const preview = document.getElementById('audioPreview');
        if (preview) { preview.src = url; preview.style.display = 'block'; }
        // Put blob into hidden input
        const dt = new DataTransfer();
        const file = new File([blob], 'complaint.webm', { type: 'audio/webm' });
        dt.items.add(file);
        const fi = document.getElementById('audioFile');
        if (fi) fi.files = dt.files;
      };
      mediaRecorder.start();
      seconds = 0;
      clearInterval(recordingTimer);
      recordingTimer = setInterval(() => {
        seconds++;
        const el = document.getElementById('recordingTime');
        if (el) el.textContent = formatTime(seconds);
      }, 1000);
      document.getElementById('recordBtn').style.display = 'none';
      document.getElementById('stopBtn').style.display = 'inline-block';
      document.getElementById('audioRecorder').classList.add('recording');
      const status = document.getElementById('audioStatus');
      if (status) status.textContent = 'Recording...';
    })
    .catch(() => alert('Microphone access denied. Please allow microphone permission.'));
}

function stopRecording() {
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop();
    mediaRecorder.stream.getTracks().forEach(t => t.stop());
  }
  clearInterval(recordingTimer);
  document.getElementById('recordBtn').style.display = 'inline-block';
  document.getElementById('stopBtn').style.display = 'none';
  document.getElementById('audioRecorder').classList.remove('recording');
  const status = document.getElementById('audioStatus');
  if (status) status.textContent = `Recording saved (${formatTime(seconds)})`;
}

function formatTime(s) {
  return `${Math.floor(s / 60).toString().padStart(2, '0')}:${(s % 60).toString().padStart(2, '0')}`;
}

/* ============================================================
   PAYMENT OPTION SELECTION
   ============================================================ */
function selectPayment(value, el) {
  document.querySelectorAll('.pay-option').forEach(o => o.classList.remove('selected'));
  el.classList.add('selected');
  const input = document.getElementById('paymentMethod');
  if (input) input.value = value;
  const razorpaySection = document.getElementById('razorpaySection');
  if (razorpaySection) {
    razorpaySection.style.display = value === 'online' ? 'block' : 'none';
  }
}

/* ============================================================
   FARMER LOOKUP (Phone Booking Page)
   ============================================================ */

/* Called by admin_phone_booking.html "Search" button */
function searchFarmerByPhone() {
  const phone = document.getElementById('farmerPhoneSearch')?.value.trim();
  if (!phone) return;
  fetch('/api/farmer-search?phone=' + encodeURIComponent(phone))
    .then(r => r.json())
    .then(data => {
      const result = document.getElementById('farmerSearchResult');
      if (!result) return;
      if (!data.farmer) {
        result.style.display = 'none';
        // Show the error via flash-style alert
        const area = document.querySelector('.content-area');
        if (area) {
          const existing = document.getElementById('farmerNotFoundAlert');
          if (existing) existing.remove();
          const alertDiv = document.createElement('div');
          alertDiv.id = 'farmerNotFoundAlert';
          alertDiv.className = 'custom-alert custom-alert-error';
          alertDiv.innerHTML = 'Farmer not found. Please check the phone number. <button onclick="this.parentElement.remove()" style="background:none;border:none;cursor:pointer;opacity:0.6;"><i class="fa-solid fa-xmark"></i></button>';
          area.insertBefore(alertDiv, area.firstChild);
        }
        return;
      }
      // Remove any previous "not found" alert
      document.getElementById('farmerNotFoundAlert')?.remove();
      const f = data.farmer;
      result.style.display = 'block';
      document.getElementById('found_name').textContent = f.name;
      document.getElementById('found_village').textContent = f.village;
      document.getElementById('found_land').textContent = f.land_area + ' acres';
      document.getElementById('found_crop').textContent = f.crop_type;
      document.getElementById('found_eligible').textContent = f.eligible_bags;
      document.getElementById('found_farmer_id').value = f.id;
      // Update max bags for the booking form
      const maxInput = document.getElementById('max_bags');
      if (maxInput) maxInput.value = f.eligible_bags;
    });
}

/* Legacy function name kept for backward compat */
function lookupFarmer() {
  searchFarmerByPhone();
}

/* ============================================================
   VILLAGE STOCK SEARCH (Admin Phone Booking Page)
   ============================================================ */
let adminStockTimer;
function liveStockSearch() {
  const village = document.getElementById('villageSearchInput')?.value.trim();
  clearTimeout(adminStockTimer);
  if (!village || village.length < 2) {
    const container = document.getElementById('stockResults');
    if (container) container.innerHTML = '';
    return;
  }
  adminStockTimer = setTimeout(() => {
    fetch('/api/stock-search?village=' + encodeURIComponent(village))
      .then(r => r.json())
      .then(data => {
        const results = data.results || [];
        const container = document.getElementById('stockResults');
        if (!container) return;
        if (!results.length) {
          container.innerHTML = '<p style="color:var(--text-muted);padding:8px 0;">No stock found for "' + village + '"</p>';
          return;
        }
        let html = '';
        results.forEach(s => {
          html += `<div style="background:#F8FAFC;padding:12px 16px;border-radius:8px;margin-bottom:8px;border:1px solid var(--border-light);">
            <strong>${s.pesticide_name}</strong>
            <span style="float:right;color:var(--india-green);font-weight:700;">${s.remaining} bags left</span>
            <div style="color:var(--text-muted);font-size:0.85rem;margin-top:4px;">Village: ${s.village} • Total: ${s.total} • Price: ₹${s.price || 'N/A'}/bag</div>
          </div>`;
        });
        container.innerHTML = html;
      });
  }, 400);
}

/* Enforce bag limit on phone booking page */
function enforceBagLimit() {
  const input = document.getElementById('num_bags');
  const maxInput = document.getElementById('max_bags');
  const warning = document.getElementById('bagLimitWarning');
  if (!input || !maxInput) return;
  const max = parseInt(maxInput.value) || 999;
  const val = parseInt(input.value);
  if (val > max) {
    input.value = max;
    if (warning) warning.style.display = 'block';
  } else {
    if (warning) warning.style.display = 'none';
  }
}

/* ============================================================
   AI PREDICTION (Booking Page)
   ============================================================ */
function getPrediction() {
  const land = document.querySelector('[name=land_area]')?.value ||
    document.getElementById('farmerLandArea')?.dataset.land;
  const fertilizer = document.querySelector('[name=pesticide_name]')?.value || 'Urea';
  const season = document.querySelector('[name=season]')?.value || 'Kharif';
  if (!land) return;
  const btn = document.getElementById('predictBtn');
  if (btn) btn.textContent = '⟳ Predicting...';
  fetch('/predict', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ land_area: parseFloat(land), season: season, fertilizer: fertilizer })
  })
    .then(r => r.json())
    .then(data => {
      if (btn) btn.textContent = '🤖 Check My Requirement';
      const result = document.getElementById('predictResult');
      const numEl = document.getElementById('predictedNum');
      if (result && numEl) {
        numEl.textContent = data.predicted_bags;
        result.style.display = 'block';
      }
    })
    .catch(() => { if (btn) btn.textContent = '🤖 Check My Requirement'; });
}

/* ============================================================
   VILLAGE STOCK SEARCH (User side)
   ============================================================ */
let stockTimer;
let currentSeasonFilter = 'all';

function setSeasonFilter(season, el) {
  currentSeasonFilter = season;
  document.querySelectorAll('.season-filter-btn').forEach(b => b.classList.remove('active'));
  el.classList.add('active');
  searchUserStock();
}

function searchUserStock() {
  const village = document.getElementById('userVillageSearch')?.value.trim();
  clearTimeout(stockTimer);
  if (!village || village.length < 2) return;
  stockTimer = setTimeout(() => {
    fetch('/api/stock-search?village=' + encodeURIComponent(village))
      .then(r => r.json())
      .then(data => renderUserStockResults(data.results || [], village));
  }, 400);
}

function renderUserStockResults(data, village) {
  const container = document.getElementById('userStockResults');
  if (!container) return;

  // Apply Season Filter
  let filteredData = data;
  if (currentSeasonFilter !== 'all') {
    filteredData = data.filter(s => (s.season || '').toLowerCase() === currentSeasonFilter.toLowerCase());
  }

  if (!filteredData.length) {
    const msg = currentSeasonFilter === 'all' 
      ? `No stock records found for "${village}"`
      : `No ${currentSeasonFilter.toUpperCase()} stock found for "${village}"`;

    container.innerHTML = `<div style="text-align:center;padding:60px 40px;color:#94A3B8;background:#fff;border-radius:16px;border:1px dashed #E2E8F0;">
      <i class="fa-solid fa-folder-open fa-3x" style="opacity:0.2;margin-bottom:16px;display:block;"></i>
      <p style="font-weight:600;">${msg}</p>
      <p style="font-size:0.85rem;">Try another village or change the season filter.</p>
    </div>`;
    return;
  }

  let html = `
    <div class="user-stock-card">
      <div class="user-stock-header">
        <div class="user-stock-title">
          <i class="fa-solid fa-warehouse"></i> Live Stock in ${village}
        </div>
        <div style="font-size:0.7rem; font-weight:800; color:#94A3B8; text-transform:uppercase; letter-spacing:1px;">Inventory Status</div>
      </div>
      <div class="user-stock-body">`;

  filteredData.forEach((s) => {
    const pct_raw = Math.round((s.remaining / s.total) * 100);
    const pct = pct_raw > 100 ? 100 : pct_raw;
    const themeColor = pct > 50 ? '#10B981' : pct > 20 ? '#F59E0B' : '#EF4444';
    const bgTheme = pct > 50 ? '#D1FAE5' : pct > 20 ? '#FEF3C7' : '#FEE2E2';
    const textTheme = pct > 50 ? '#065F46' : pct > 20 ? '#92400E' : '#991B1B';
    const label = pct > 50 ? 'Healthy' : pct > 20 ? 'Critical' : 'Depleted';

    html += `
      <div class="st-inventory-row">
        <div class="st-item-meta">
          <div style="width:36px; height:36px; background:${bgTheme}; color:${themeColor}; border-radius:8px; display:flex; align-items:center; justify-content:center; font-weight:800; font-size:0.85rem; border:1px solid ${themeColor}33;">
            ${s.pesticide_name.charAt(0)}
          </div>
          <div>
            <div class="st-item-name">${s.pesticide_name}</div>
            <div style="font-size:0.65rem; font-weight:800; color:#64748B; text-transform:uppercase; margin-top:2px; letter-spacing:0.5px;">
              <i class="fa-solid fa-calendar-day"></i> ${s.season || 'Kharif'}
            </div>
          </div>
        </div>
        <div class="st-progress-track">
          <div class="st-progress-fill" style="width:${pct}%; background:linear-gradient(90deg, ${themeColor}CC, ${themeColor});"></div>
        </div>
        <div class="st-qty-readout">
          <span class="st-qty-num">${s.remaining}</span>
          <span class="st-qty-label">Bags Available</span>
        </div>
        <div style="display:flex; justify-content:center;">
          <span class="badge-pill" style="background:${bgTheme}; color:${textTheme};">${label}</span>
        </div>
      </div>`;
  });

  html += `</div></div>`;
  container.innerHTML = html;
}

/* ============================================================
   INLINE TABLE SEARCH (reusable)
   ============================================================ */
function searchTable(inputId, tableId) {
  const val = document.getElementById(inputId)?.value.toLowerCase() || '';
  document.querySelectorAll('#' + tableId + ' tbody tr').forEach(row => {
    row.style.display = row.textContent.toLowerCase().includes(val) ? '' : 'none';
  });
}

/* ============================================================
   BAG LIMIT ENFORCER (booking form)
   ============================================================ */
document.addEventListener('DOMContentLoaded', () => {
  const bagInput = document.getElementById('numBagsInput');
  const maxBags = parseInt(document.getElementById('maxBagsAllowed')?.dataset.max || '999');
  if (bagInput) {
    bagInput.addEventListener('input', () => {
      const val = parseInt(bagInput.value);
      const warning = document.getElementById('bagsWarning');
      if (val > maxBags) {
        bagInput.value = maxBags;
        if (warning) { warning.textContent = `Maximum allowed: ${maxBags} bags`; warning.style.display = 'block'; }
      } else {
        if (warning) warning.style.display = 'none';
      }
    });
  }
});