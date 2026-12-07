// immo-finder: read-only extraction of one ImmoScout24 expose page (/expose/<id>).
// Run through the browser's JavaScript tool. Returns JSON; changes nothing on the page.
(() => {
  const id = (location.pathname.match(/expose\/(\d+)/) || [])[1] || null;
  const text = document.body ? document.body.innerText : "";
  const h1 = document.querySelector("h1");
  const base = { kind: "expose", id, url: location.origin + location.pathname };

  if (/angebot nicht gefunden/i.test((h1 && h1.innerText) || document.title)) {
    return { ...base, removed: true };
  }
  if (!window.IS24 || !window.IS24.expose) {
    const blocked = /captcha|ich bin kein roboter|ungewöhnliche aktivität|zugriff verweigert/i.test(text);
    return { ...base, blocked, unknownPage: !blocked, title: document.title };
  }

  const pick = (obj, keys) => {
    const out = {};
    keys.forEach((k) => {
      if (obj && obj[k] !== undefined) out[k] = obj[k];
    });
    return out;
  };
  const utagKeys = [
    "obj_regio1", "obj_regio2", "obj_regio3", "obj_regio4", "obj_zipCode",
    "obj_baseRent", "obj_serviceCharge", "obj_heatingCosts", "obj_totalRent",
    "obj_noRooms", "obj_livingSpace", "obj_floor", "obj_hasKitchen", "obj_balcony",
    "obj_lift", "obj_cellar", "obj_garden", "obj_barrierFree", "obj_petsAllowed",
    "obj_picturecount", "obj_privateOffer", "obj_typeOfFlat", "obj_heatingType",
  ];
  const ex = window.IS24.expose;
  const clm = window.IS24.contactLayerModel || {};
  const cfg = clm.configuration || {};
  const formConfig = {};
  Object.keys(cfg).forEach((k) => {
    if (cfg[k] === "MANDATORY" || cfg[k] === "OPTIONAL") formConfig[k] = cfg[k];
  });

  // Visible key/value pairs (<dl><dt>label</dt><dd>value</dd></dl>), used as fallback.
  const labels = {};
  document.querySelectorAll("dl").forEach((dl) => {
    const dt = dl.querySelector("dt");
    const dd = dl.querySelector("dd");
    if (dt && dd) {
      const key = dt.innerText.replace(/\u00ad/g, "").replace(/\s+/g, " ").trim();
      const val = dd.innerText.replace(/\s+/g, " ").trim();
      if (key && !(key in labels)) labels[key] = val.slice(0, 200);
    }
  });

  // Free-text sections, trimmed. Only these headings are read.
  const wanted = ["Objektbeschreibung", "Ausstattung", "Lage", "Sonstiges"];
  const sections = {};
  document.querySelectorAll("h2, h3, h4").forEach((h) => {
    const name = h.innerText.trim();
    if (!wanted.includes(name) || sections[name]) return;
    let node = h.nextElementSibling;
    let body = "";
    while (node && !/^H[2-4]$/.test(node.tagName) && body.length < 1500) {
      body += " " + node.innerText;
      node = node.nextElementSibling;
    }
    if (!body.trim() && h.parentElement) body = h.parentElement.innerText.replace(name, "");
    sections[name] = body.replace(/\s+/g, " ").trim().slice(0, 1500);
  });

  const freemium = cfg.freemiumSettings || {};
  return {
    ...base,
    title: h1 ? h1.innerText.trim() : document.title,
    loggedIn: !!ex.userLoggedIn,
    utag: pick(window.utag_data || {}, utagKeys),
    expose: {
      isDeactivated: !!ex.isDeactivated,
      imageCount: ex.galleryData ? ex.galleryData.imageCount : null,
      baseRent: ex.baseRent ?? null,
      totalRent: ex.totalRent ?? null,
      startRentalDate: ex.startRentalDate ?? null,
      endRentalDate: ex.endRentalDate ?? null,
      minRentalTime: ex.minRentalTime ?? null,
      maxRentalTime: ex.maxRentalTime ?? null,
    },
    contact: {
      plusOnly: !!clm.isFreemium,
      plusWindowStart: freemium.dateStarted || null,
      plusWindowHours: freemium.duration ?? null,
      wbsRequired: !!clm.certificateOfEligibilityNeeded,
      formConfig,
    },
    onlineSince: (window.IS24.premiumStatsWidget && window.IS24.premiumStatsWidget.exposeOnlineSince) || null,
    labels,
    sections,
  };
})();
