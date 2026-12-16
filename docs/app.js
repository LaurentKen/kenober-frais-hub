// Chargement des paramètres persistants sur le téléphone
let config = JSON.parse(localStorage.getItem("kenober_api_config")) || {
  webhookUrl: "",
  secretKey: ""
};

let state = JSON.parse(localStorage.getItem("kenober_last_state")) || {
  scope: "KEN",
  refac: "REFAC",
  client: "NAVAL",
  location: "NANTES",
  savedClients: ["NAVAL", "ORLADE", "CIC", "CENTRALE", "STRUCTURE"]
};

// Nettoyage strict : majuscules, sans accents, sans espaces ni caractères spéciaux
function cleanToken(str) {
  return (str || "")
    .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "");
}

window.onload = () => {
  if (!config.webhookUrl || !config.secretKey) {
    document.getElementById("configPanel").classList.remove("hidden");
  }
  document.getElementById("webhookUrlInput").value = config.webhookUrl;
  document.getElementById("secretKeyInput").value = config.secretKey;

  const today = new Date().toISOString().split("T")[0];
  document.getElementById("dateInput").value = today;
  document.getElementById("clientInput").value = state.client;
  document.getElementById("locationInput").value = state.location;

  setToggle("scope", state.scope);
  setToggle("refac", state.refac);
  renderClientChips();
  updatePreview();

  if (config.webhookUrl && config.secretKey) {
    fetchCalendarSuggestions();
  }
};

function toggleConfig() {
  document.getElementById("configPanel").classList.toggle("hidden");
}

function saveConfig() {
  config.webhookUrl = document.getElementById("webhookUrlInput").value.trim();
  config.secretKey = document.getElementById("secretKeyInput").value.trim();
  localStorage.setItem("kenober_api_config", JSON.stringify(config));
  document.getElementById("configPanel").classList.add("hidden");
  fetchCalendarSuggestions();
}

function setToggle(type, val) {
  state[type] = val;
  if (type === "scope") {
    document.getElementById("btn-KEN").className = val === "KEN" ? "py-2 rounded-md text-xs font-bold bg-blue-600" : "py-2 rounded-md text-xs font-bold text-slate-400";
    document.getElementById("btn-LJ").className = val === "LJ" ? "py-2 rounded-md text-xs font-bold bg-purple-600" : "py-2 rounded-md text-xs font-bold text-slate-400";
  } else {
    document.getElementById("btn-REFAC").className = val === "REFAC" ? "py-2 rounded-md text-xs font-bold bg-emerald-600" : "py-2 rounded-md text-xs font-bold text-slate-400";
    document.getElementById("btn-NONREFAC").className = val === "NONREFAC" ? "py-2 rounded-md text-xs font-bold bg-amber-600" : "py-2 rounded-md text-xs font-bold text-slate-400";
  }
  updatePreview();
}

function renderClientChips() {
  const container = document.getElementById("clientChips");
  container.innerHTML = state.savedClients.map(c =>
    `<button type="button" onclick="selectClient('${c}')" class="px-2.5 py-1 bg-slate-800 border border-slate-600 rounded-full text-xs font-semibold active:bg-blue-600">${c}</button>`
  ).join("");
}

function selectClient(c) {
  document.getElementById("clientInput").value = c;
  updatePreview();
}

function buildFilename(ext = "jpg") {
  const client = cleanToken(document.getElementById("clientInput").value) || "DIVERS";
  const dateRaw = document.getElementById("dateInput").value.replace(/-/g, "");
  const location = cleanToken(document.getElementById("locationInput").value) || "FRANCE";
  return `${state.scope}_${state.refac}_${client}${dateRaw}${location}.${ext}`;
}

function updatePreview() {
  document.getElementById("filenamePreview").innerText = buildFilename("jpg");
}

// Géolocalisation GPS -> Ville (sans caractères spéciaux)
function detectGPSLocation() {
  if (!navigator.geolocation) return;
  showStatus("📍 Recherche position...", "bg-slate-800 text-slate-300");
  navigator.geolocation.getCurrentPosition(async (pos) => {
    try {
      const { latitude, longitude } = pos.coords;
      const res = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${latitude}&lon=${longitude}`);
      const data = await res.json();
      const city = data.address.city || data.address.town || data.address.village || "";
      if (city) {
        document.getElementById("locationInput").value = cleanToken(city);
        updatePreview();
        document.getElementById("statusMsg").classList.add("hidden");
      }
    } catch (e) {
      showStatus("⚠️ GPS indisponible", "bg-amber-900/60 text-amber-200");
    }
  });
}

// Interrogation de Google Agenda via le pont Apps Script
async function fetchCalendarSuggestions() {
  if (!config.webhookUrl || !config.secretKey) return;
  const dateVal = document.getElementById("dateInput").value;
  try {
    const url = `${config.webhookUrl}?key=${encodeURIComponent(config.secretKey)}&date=${dateVal}`;
    const res = await fetch(url);
    const data = await res.json();
    if (data.events && data.events.length > 0) {
      data.events.forEach(ev => {
        const token = cleanToken(ev.split(/[\s\-:]+/)[0]);
        if (token.length > 2 && !state.savedClients.includes(token)) {
          state.savedClients.unshift(token);
        }
      });
      state.savedClients = state.savedClients.slice(0, 8);
      renderClientChips();
    }
  } catch (e) {
    console.warn("Erreur lecture agenda:", e);
  }
}

// Compression de l'image côté téléphone (max 1600px, qualité 0.82) pour envoi instantané (< 400 Ko)
function compressImageToBase64(file) {
  return new Promise((resolve, reject) => {
    if (file.type === "application/pdf") {
      const reader = new FileReader();
      reader.onload = () => resolve({ base64: reader.result.split(",")[1], mimeType: "application/pdf", ext: "pdf" });
      reader.onerror = reject;
      reader.readAsDataURL(file);
      return;
    }

    const img = new Image();
    const reader = new FileReader();
    reader.onload = (e) => { img.src = e.target.result; };
    img.onload = () => {
      const canvas = document.createElement("canvas");
      const maxDim = 1600;
      let { width, height } = img;
      if (width > maxDim || height > maxDim) {
        if (width > height) { height = Math.round((height * maxDim) / width); width = maxDim; }
        else { width = Math.round((width * maxDim) / height); height = maxDim; }
      }
      canvas.width = width;
      canvas.height = height;
      canvas.getContext("2d").drawImage(img, 0, 0, width, height);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.82);
      resolve({ base64: dataUrl.split(",")[1], mimeType: "image/jpeg", ext: "jpg" });
    };
    reader.readAsDataURL(file);
  });
}

// Capture, sauvegarde mémoire et envoi vers Apps Script -> Drive
async function handleFileSelect(event) {
  const file = event.target.files[0];
  if (!file) return;
  if (!config.webhookUrl || !config.secretKey) {
    toggleConfig();
    return;
  }

  showStatus("⏳ Compression & envoi vers Drive...", "bg-blue-900/80 text-blue-200");

  try {
    const { base64, mimeType, ext } = await compressImageToBase64(file);
    const finalName = buildFilename(ext);
    const currentClient = cleanToken(document.getElementById("clientInput").value);

    // Sauvegarde du réglage courant comme réglage par défaut pour la suite
    if (currentClient && !state.savedClients.includes(currentClient)) {
      state.savedClients.unshift(currentClient);
      state.savedClients = state.savedClients.slice(0, 8);
    }
    state.client = currentClient;
    state.location = cleanToken(document.getElementById("locationInput").value);
    localStorage.setItem("kenober_last_state", JSON.stringify(state));
    renderClientChips();

    // Envoi en text/plain pour éviter le blocage CORS preflight d'Apps Script
    const res = await fetch(config.webhookUrl, {
      method: "POST",
      headers: { "Content-Type": "text/plain;charset=utf-8" },
      body: JSON.stringify({
        key: config.secretKey,
        filename: finalName,
        mimeType: mimeType,
        base64: base64
      })
    });

    const result = await res.json();
    if (result.status === "ok") {
      showStatus(`✅ Enregistré : ${result.name}`, "bg-emerald-900/80 text-emerald-200");
    } else {
      showStatus(`❌ Erreur : ${result.error}`, "bg-red-900/80 text-red-200");
    }
  } catch (err) {
    showStatus(`❌ Échec réseau : ${err.message}`, "bg-red-900/80 text-red-200");
  } finally {
    event.target.value = ""; // Permet de reprendre une photo immédiatement
  }
}

function showStatus(text, classes) {
  const el = document.getElementById("statusMsg");
  el.innerText = text;
  el.className = `text-center text-sm font-medium p-3 rounded-xl ${classes}`;
  el.classList.remove("hidden");
}