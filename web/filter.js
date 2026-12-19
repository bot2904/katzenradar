const filters = document.querySelector('#filters');
if (filters) {
  const search = document.querySelector('#search');
  const source = document.querySelector('#source');
  const sex = document.querySelector('#sex');
  const recent = document.querySelector('#recent');
  const cards = Array.from(document.querySelectorAll('article.card[data-source]'), element => ({
    element,
    text: element.textContent.toLocaleLowerCase('de-AT').replace(/\s+/g, ' '),
    sources: element.dataset.source.split(' '),
    sexes: (element.dataset.sex || '').split(' '),
    recent: element.dataset.recent === 'yes',
  }));
  const results = document.querySelector('#results');
  const nothing = document.querySelector('#nothing');

  function filter() {
    const terms = search.value.toLocaleLowerCase('de-AT').trim().split(/\s+/);
    let shown = 0;
    for (const card of cards) {
      const match = (!source.value || card.sources.includes(source.value))
        && (!sex?.value || card.sexes.includes(sex.value))
        && (!recent.checked || card.recent)
        && terms.every(term => card.text.includes(term));
      card.element.hidden = !match;
      if (match) shown++;
    }
    results.textContent = `${shown} von ${cards.length} Inseraten`;
    nothing.hidden = shown !== 0;
  }
  filters.addEventListener('input', filter);
  filters.hidden = false;
  filter();
}