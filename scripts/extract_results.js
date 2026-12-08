// immo-finder: read-only extraction of an ImmoScout24 search result page.
// Run through the browser's JavaScript tool on a /Suche/... page. Returns JSON; changes nothing.
(() => {
  const asList = (v) => (v == null ? [] : Array.isArray(v) ? v : [v]);
  const text = document.body ? document.body.innerText : "";
  const blocked =
    /captcha|ich bin kein roboter|ungewöhnliche aktivität|zugriff verweigert/i.test(text) &&
    !(window.IS24 && window.IS24.resultList);
  if (blocked) return { kind: "results", blocked: true, url: location.href };

  let rl = null;
  try {
    rl = window.IS24.resultList.resultListModel.searchResponseModel["resultlist.resultlist"];
  } catch (e) {
    rl = null;
  }

  if (!rl) {
    // Fallback: only expose links from the DOM.
    const ids = [
      ...new Set(
        [...document.querySelectorAll('a[href*="/expose/"]')]
          .map((a) => (a.getAttribute("href").match(/expose\/(\d+)/) || [])[1])
          .filter(Boolean)
      ),
    ];
    return {
      kind: "results",
      structured: false,
      url: location.href,
      loggedIn: !!(window.IS24 && window.IS24.resultList && window.IS24.resultList.isUserLoggedIn),
      entries: ids.map((id) => ({ id })),
    };
  }

  const entries = asList(rl.resultlistEntries && rl.resultlistEntries[0] && rl.resultlistEntries[0].resultlistEntry).map((e) => {
    const re = e["resultlist.realEstate"] || {};
    const attrs = {};
    asList(e.attributes && e.attributes[0] && e.attributes[0].attribute).forEach((a) => (attrs[a.key] = a.value));
    const coord = (re.address && re.address.wgs84Coordinate) || null;
    return {
      id: String(e.realEstateId),
      title: re.title || null,
      isNew: e.hasNewFlag === "true",
      address: (re.address && re.address.description && re.address.description.text) || null,
      lat: coord ? coord.latitude : null,
      lon: coord ? coord.longitude : null,
      coldRent: attrs.baseRent ?? null,
      warmRent: attrs.totalRent ?? null, // present when the search filters on warm rent
      priceAssessment: attrs.priceAssessment ?? null,
      livingSpace: attrs.livingSpace ?? null,
      rooms: attrs.rooms ?? null,
      privateOffer: re.privateOffer === "true",
      plusOnly: !!(re.paywallListing && re.paywallListing.active === "true"),
      photoCount: asList(re.galleryAttachments && re.galleryAttachments.attachment).length,
    };
  });

  return {
    kind: "results",
    structured: true,
    url: location.href,
    loggedIn: !!window.IS24.resultList.isUserLoggedIn,
    paging: rl.paging
      ? { page: rl.paging.pageNumber, pages: rl.paging.numberOfPages, hits: rl.paging.numberOfHits, next: rl.paging.next || null }
      : null,
    entries,
  };
})();
