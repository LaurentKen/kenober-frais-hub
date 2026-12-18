const state = {
  scope: "KEN",
  refac: "REFAC",
  savedClients: ["NAVAL", "ORLADE", "CIC", "CENTRALE", "STRUCTURE"],
  capturedFile: null // { base64, mimeType, ext }
};

function cleanToken(str) {
  if (!str) return "";
  return str.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase().replace(/[^A-Z0-9]/g, "");
}

function formatAmountToken(raw) {
  if (!raw) return "";
  const num = parseFloat(raw.toString().replace(",", ".").replace(/[^0-9.]/g, ""));
  if (isNaN(num) || num <= 0) return "";
  return num.toFixed(2).replace(".", "EUR");
}

function init() {
  const today = new Date().toISOString().split("T")[0];
  document.getElementById("dateInput").value = today;

  const url = localStorage.getItem("kenober_webhook");
  const key = localStorage.getItem("kenober_secret");
  if (!url || !key) {
    document.getElementById("configPanel").classList.remove("hidden");
  } else {
    document.getElementById("webhookUrlInput").value = url;
    document.getElementById("secretKeyInput").value = key;
  }

  renderClientChips(state.savedClients.map(c => ({ title: c, clientToken: c })));
  detectGPSLocation();
  updatePreview();
}

function toggleConfig() {
  document.getElementById("configPanel").classList.toggle("hidden");
}

function saveConfig() {
  localStorage.setItem("kenober_webhook", document.getElementById("webhookUrlInput").value.trim());
  localStorage.setItem("kenober_secret", document.getElementById("secretKeyInput").value.trim());
  toggleConfig();
  showStatus("Configuration enregistrée.", "bg-emerald-100 text-emerald-900");
}

function setToggle(type, val) {
  state[type] = val;
  if (type === "scope") {
    document.getElementById("btn-KEN").className = val === "KEN"
      ? "py-2 rounded-lg text-xs font-extrabold bg-kenober text-charcoal shadow-sm"
      : "py-2 rounded-lg text-xs font-bold text-slate-500";
    document.getElementById("btn-LJ").className = val === "LJ"
      ? "py-2 rounded-lg text-xs font-extrabold bg-purple-600 text-white shadow-sm"
      : "py-2 rounded-lg text-xs font-bold text-slate-500";
  } else {
    document.getElementById("btn-REFAC").className = val === "REFAC"
      ? "py-2 rounded-lg text-xs font-extrabold bg-emerald-600 text-white shadow-sm"
      : "py-2 rounded-lg text-xs font-bold text-slate-500";
    document.getElementById("btn-NONREFAC").className = val === "NONREFAC"
      ? "py-2 rounded-lg text-xs font-extrabold bg-slate-700 text-white shadow-sm"
      : "py-2 rounded-lg text-xs font-bold text-slate-500";
  }
  updatePreview();
}

function renderClientChips(choices) {
  const container = document.getElementById("clientChips");
  container.innerHTML = choices.map(item =>
    `<button type="button" onclick="selectClient('${item.clientToken}')"
       class="px-2.5 py-1 bg-slate-100 dark:bg-slate-900 border border-slate-300 dark:border-slate-700 rounded-full text-xs font-bold active:bg-kenober active:text-charcoal">
       ${item.title}
     </button>`
  ).join("");
}

function selectClient(token) {
  document.getElementById("clientInput").value = token;
  if (token === "STRUCTURE") setToggle("refac", "NONREFAC");
  updatePreview();
}

function getCurrentFilename() {
  const client = cleanToken(document.getElementById("clientInput").value) || "MISSION";
  const dateRaw = document.getElementById("dateInput").value.replace(/-/g, "") || "00000000";
  const lieu = cleanToken(document.getElementById("locationInput").value) || "FRANCE";
  const vendor = cleanToken(document.getElementById("vendorInput").value);
  const amount = formatAmountToken(document.getElementById("amountInput").value);
  const ext = (state.capturedFile && state.capturedFile.ext) ? state.capturedFile.ext : "jpg";

  const suffix = (vendor || amount) ? `_${vendor}${amount}` : "";
  return `${state.scope}_${state.refac}_${client}${dateRaw}${lieu}${suffix}.${ext}`;
}

function updatePreview() {
  document.getElementById("filenamePreview").innerText = getCurrentFilename();
}

function detectGPSLocation() {
  if (!navigator.geolocation) return;
  navigator.geolocation.getCurrentPosition(async (pos) => {
    try {
      const res = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${pos.coords.latitude}&lon=${pos.coords.longitude}`);
      const data = await res.json();
      const city = data.address.city || data.address.town || data.address.village || "";
      if (city && !document.getElementById("locationInput").value) {
        document.getElementById("locationInput").value = cleanToken(city);
        updatePreview();
      }
    } catch (e) {}
  });
}

// Compression photo côté mobile pour un OCR rapide (< 300 Ko)
function compressImage(file) {
  return new Promise((resolve) => {
    if (file.type === "application/pdf") {
      const reader = new FileReader();
      reader.onload = () => resolve({ base64: reader.result.split(",")[1], mimeType: "application/pdf", ext: "pdf" });
      reader.readAsDataURL(file);
      return;
    }
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const maxDim = 1400;
      let w = img.width, h = img.height;
      if (w > maxDim || h > maxDim) {
        if (w > h) { h = Math.round(h * maxDim / w); w = maxDim; }
        else { w = Math.round(w * maxDim / h); h = maxDim; }
      }
      canvas.width = w; canvas.height = h;
      canvas.getContext("2d").drawImage(img, 0, 0, w, h);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.82);
      resolve({ base64: dataUrl.split(",")[1], mimeType: "image/jpeg", ext: "jpg" });
    };
    img.src = URL.createObjectURL(file);
  });
}

// ÉTAPE 1 : Capture + Envoi pour OCR & Multi-Agenda
async function handleCapture(event) {
  const file = event.target.files[0];
  if (!file) return;

  const url = localStorage.getItem("kenober_webhook");
  const secret = localStorage.getItem("kenober_secret");
  if (!url || !secret) {
    alert("Configurez d'abord l'URL Web App et votre clé secrète dans ⚙️ Config.");
    return;
  }

  showStatus("⏳ Lecture OCR du ticket et vérification des 2 agendas...", "bg-amber-100 text-amber-950");
  document.getElementById("saveBtn").disabled = true;

  try {
    state.capturedFile = await compressImage(file);
    updatePreview();

    const dateInputEl = document.getElementById("dateInput");
    if (!dateInputEl.value) {
      dateInputEl.value = new Date().toISOString().split("T")[0];
    }
    const fallbackDateYMD = dateInputEl.value.replace(/-/g, "");
    const res = await fetch(url, {
      method: "POST",
      body: JSON.stringify({
        action: "analyze",
        secret: secret,
        base64: state.capturedFile.base64,
        mimeType: state.capturedFile.mimeType,
        fallbackDateYMD: fallbackDateYMD
      })
    });

    const data = await res.json();
    if (data.status === "ok" && data.extracted) {
      const ext = data.extracted;
      if (ext.vendor) document.getElementById("vendorInput").value = ext.vendor;
      if (ext.amountDisplay) document.getElementById("amountInput").value = ext.amountDisplay;
      if (ext.dateYMD && ext.dateYMD.length === 8) {
        document.getElementById("dateInput").value = `${ext.dateYMD.slice(0,4)}-${ext.dateYMD.slice(4,6)}-${ext.dateYMD.slice(6,8)}`;
      }
      if (ext.detectedCity) document.getElementById("locationInput").value = ext.detectedCity;

      if (ext.isStructural) {
        setToggle("refac", "NONREFAC");
        document.getElementById("clientInput").value = "STRUCTURE";
      } else if (ext.suggestedClient) {
        document.getElementById("clientInput").value = ext.suggestedClient;
      }

      if (ext.agendaChoices && ext.agendaChoices.length > 0) {
        const merged = [...ext.agendaChoices, ...state.savedClients.map(c => ({ title: c, clientToken: c }))];
        renderClientChips(merged);
      }

      document.getElementById("ocrBadge").classList.remove("hidden");
      updatePreview();
      showStatus("✅ Ticket lu ! Vérifiez les champs et validez ci-dessous.", "bg-emerald-100 text-emerald-900");
    } else {
      showStatus("⚠️ OCR partiel : complétez manuellement et validez.", "bg-amber-100 text-amber-900");
    }
  } catch (e) {
    showStatus("⚠️ Hors-ligne ou erreur réseau : complétez manuellement.", "bg-rose-100 text-rose-900");
  } finally {
    document.getElementById("saveBtn").disabled = false;
  }
}

async function refreshAgenda() {
  const url = localStorage.getItem("kenober_webhook");
  const secret = localStorage.getItem("kenober_secret");
  if (!url || !secret) return;
  const dateYMD = document.getElementById("dateInput").value.replace(/-/g, "");
  try {
    const res = await fetch(url, {
      method: "POST",
      body: JSON.stringify({ action: "calendar", secret: secret, dateStr: dateYMD })
    });
    const data = await res.json();
    if (data.status === "ok" && data.missions.length > 0) {
      document.getElementById("clientInput").value = data.missions[0].clientToken;
      renderClientChips([...data.missions, ...state.savedClients.map(c => ({ title: c, clientToken: c }))]);
      updatePreview();
    }
  } catch (e) {}
}

// ÉTAPE 2 : Enregistrement final sur Google Drive
async function confirmAndSaveToDrive() {
  if (!state.capturedFile) return;
  const url = localStorage.getItem("kenober_webhook");
  const secret = localStorage.getItem("kenober_secret");
  const finalFilename = getCurrentFilename();

  const btn = document.getElementById("saveBtn");
  btn.disabled = true;
  btn.innerText = "⏳ Enregistrement sur Drive...";

  try {
    const res = await fetch(url, {
      method: "POST",
      body: JSON.stringify({
        action: "save",
        secret: secret,
        base64: state.capturedFile.base64,
        mimeType: state.capturedFile.mimeType,
        finalFilename: finalFilename
      })
    });
    const data = await res.json();
    if (data.status === "ok") {
      showStatus(`🎉 Enregistré : ${data.file.name}`, "bg-emerald-600 text-white");
      // Réinitialise pour le ticket suivant
      state.capturedFile = null;
      document.getElementById("vendorInput").value = "";
      document.getElementById("amountInput").value = "";
      document.getElementById("ocrBadge").classList.add("hidden");
      document.getElementById("fileInput").value = "";
      btn.innerText = "2. Valider & Enregistrer sur Drive";
    } else {
      showStatus("❌ Erreur Drive : " + data.message, "bg-rose-600 text-white");
      btn.disabled = false;
      btn.innerText = "2. Réessayer l'envoi";
    }
  } catch (e) {
    showStatus("❌ Erreur réseau lors de l'envoi.", "bg-rose-600 text-white");
    btn.disabled = false;
    btn.innerText = "2. Réessayer l'envoi";
  }
}

function showStatus(msg, classes) {
  const el = document.getElementById("statusMsg");
  el.innerText = msg;
  el.className = `text-center text-xs font-bold p-3 rounded-xl ${classes}`;
  el.classList.remove("hidden");
}

window.onload = init;