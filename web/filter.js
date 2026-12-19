const filters = document.querySelector('#filters');
if (filters) {
  const search = document.querySelector('#search');
  const source = document.querySelector('#source');
  const sex = document.querySelector('#sex');
  const place = document.querySelector('#location');
  const recent = document.querySelector('#recent');
  const cards = Array.from(document.querySelectorAll('article.card[data-source]'), element => ({
    element,
    text: element.textContent.toLocaleLowerCase('de-AT').replace(/\s+/g, ' '),
    sources: element.dataset.source.split(' '),
    sexes: (element.dataset.sex || '').split(' '),
    location: element.dataset.location,
    recent: element.dataset.recent === 'yes',
  }));
  const results = document.querySelector('#results');
  const nothing = document.querySelector('#nothing');

  function restoreFilters() {
    const params = new URLSearchParams(window.location.search);
    search.value = params.get(search.name) || '';
    recent.checked = params.get(recent.name) === '1';
    for (const select of [source, sex, place]) {
      select.querySelector('[data-from-url]')?.remove();
      const value = params.get(select.name) || '';
      if (value && !Array.from(select.options).some(option => option.value === value)) {
        // A saved filter may refer to a source or location missing in this refresh.
        // Keep it selected so the old link returns no matches, not all cards.
        const option = new Option(value, value);
        option.dataset.fromUrl = '';
        select.add(option);
      }
      select.value = value;
    }
  }

  function updateUrl() {
    const url = new URL(window.location.href);
    for (const control of [search, source, sex, place, recent]) {
      const value = control === recent ? (recent.checked ? recent.value : '') : control.value.trim();
      if (value) url.searchParams.set(control.name, value);
      else url.searchParams.delete(control.name);
    }
    if (url.href !== window.location.href) window.history.replaceState(window.history.state, '', url);
  }

  function filter() {
    const terms = search.value.toLocaleLowerCase('de-AT').trim().split(/\s+/);
    let shown = 0;
    for (const card of cards) {
      const match = (!source.value || card.sources.includes(source.value))
        && (!sex.value || card.sexes.includes(sex.value))
        && (!place.value || card.location === place.value)
        && (!recent.checked || card.recent)
        && terms.every(term => card.text.includes(term));
      card.element.hidden = !match;
      if (match) shown++;
    }
    results.textContent = `${shown} von ${cards.length} Inseraten`;
    nothing.hidden = shown !== 0;
  }
  filters.addEventListener('input', () => {
    filter();
    updateUrl();
  });
  window.addEventListener('popstate', () => {
    restoreFilters();
    filter();
  });
  restoreFilters();
  filters.hidden = false;
  filter();
}