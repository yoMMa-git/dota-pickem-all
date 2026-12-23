'use strict';

const byId = id => document.getElementById(id);
const groups = {
  allies: {title: 'Союзники', limit: 5},
  enemies: {title: 'Противники', limit: 5},
  bans: {title: 'Баны', limit: Infinity}
};
const bans = new Set();
const roleNames = {carry: '1 · Керри', mid: '2 · Мид', offlane: '3 · Офлейн', soft_support: '4 · Роумер', hard_support: '5 · Саппорт'};
const positions = {allies: {}, enemies: {carry: 'phantom_lancer'}};
const factors = {meta: 'Мета', role: 'Позиция', synergy: 'Синергия', counter: 'Контрпики', lane: 'Линия', mechanics: 'Взаимодействия способностей'};
let catalog = {};
let active = 'allies';
let activeRole = 'carry';
let generation = 0;
let loading = false;
let pendingAnalysis;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

function portrait(id) {
  const image = node('img');
  image.src = '/static/heroes/' + encodeURIComponent(id) + '.png';
  image.alt = '';
  image.loading = 'lazy';
  return image;
}

function invalidate() {
  generation++;
  if (pendingAnalysis) {
    pendingAnalysis.abort();
    pendingAnalysis = null;
    loading = false;
    byId('analyze').disabled = false;
  }
  byId('results').hidden = true;
  byId('status').textContent = '';
}

function selectSlot(group, role) {
  active = group;
  activeRole = role;
  if (group === 'allies' && !positions.allies[role]) {
    byId('role').value = role;
    invalidate();
  }
  renderBoard();
  renderGallery();
}

function addHero(id) {
  if (active === 'bans') {
    bans.add(id);
  } else {
    positions[active][activeRole] = id;
    const free = Object.keys(roleNames).find(role => !positions[active][role]);
    if (free) activeRole = free;
    if (active === 'allies' && positions.allies[byId('role').value] && free) byId('role').value = free;
  }
  invalidate();
  renderBoard();
  renderGallery();
}

function renderGallery() {
  const gallery = byId('gallery');
  const search = byId('search').value.trim().toLowerCase();
  const attr = byId('attribute').value;
  const buttons = [];
  for (const [id, hero] of Object.entries(catalog)) {
    if ((attr && attr !== hero.attribute) || !(hero.name + ' ' + id).toLowerCase().includes(search)) continue;
    const owner = bans.has(id) ? 'bans' : Object.keys(positions).find(group => Object.values(positions[group]).includes(id));
    const button = node('button', undefined, 'portrait');
    button.setAttribute('aria-label', hero.name + ' · ' + (owner ? groups[owner].title : 'Добавить: ' + groups[active].title));
    button.dataset.hero = id;
    button.title = button.getAttribute('aria-label');
    button.append(portrait(id), node('span', hero.name));
    if (owner) {
      button.disabled = true;
      button.dataset.picked = owner;
      button.style.setProperty('--mark', 'var(--' + owner + ')');
    }
    button.onclick = () => addHero(id);
    buttons.push(button);
  }
  gallery.replaceChildren(...(buttons.length ? buttons : [node('p', 'Герои не найдены')]));
  byId('count').textContent = buttons.length + ' / ' + Object.keys(catalog).length;
}

function renderBoard() {
  const board = byId('lineups');
  board.replaceChildren();
  for (const group of Object.keys(positions)) {
    const team = positions[group];
    const section = node('section', undefined, 'team-panel');
    section.style.setProperty('--mark', 'var(--' + group + ')');
    const heading = node('div', undefined, 'group-title');
    heading.append(node('span', groups[group].title), node('small', Object.keys(team).length + ' / 5'));
    const slots = node('div', undefined, 'team-slots');
    for (const [role, title] of Object.entries(roleNames)) {
      const id = team[role];
      const cell = node('div', undefined, 'role-cell');
      const pick = node('button', undefined, 'role-pick');
      pick.dataset.team = group;
      pick.dataset.role = role;
      pick.setAttribute('aria-pressed', String(active === group && activeRole === role));
      pick.setAttribute('aria-label', groups[group].title + ' · ' + title + (id ? ' · ' + catalog[id].name : ''));
      const frame = node('span', undefined, 'slot-art');
      if (id) frame.append(portrait(id));
      pick.append(node('span', title, 'slot-role'), frame,
        node('span', id ? catalog[id].name : '+ Герой', 'slot-name'));
      pick.onclick = () => { selectSlot(group, role); byId('search').focus(); };
      cell.append(pick);
      if (id) {
        const remove = node('button', '×', 'remove-pick');
        remove.setAttribute('aria-label', 'Убрать ' + catalog[id].name);
        remove.onclick = () => { delete team[role]; invalidate(); selectSlot(group, role); };
        cell.append(remove);
      }
      slots.append(cell);
    }
    section.append(heading, slots);
    board.append(section);
  }
  const banRow = node('div', undefined, 'ban-row');
  banRow.append(node('strong', 'Баны'));
  for (const id of bans) {
    const remove = node('button', catalog[id].name + ' ×');
    remove.setAttribute('aria-label', 'Убрать бан ' + catalog[id].name);
    remove.onclick = () => { bans.delete(id); invalidate(); renderBoard(); renderGallery(); };
    banRow.append(remove);
  }
  const add = node('button', '+ Запретить героя');
  add.setAttribute('aria-pressed', String(active === 'bans'));
  add.onclick = () => { selectSlot('bans', null); byId('search').focus(); };
  banRow.append(add);
  board.append(banRow);
  byId('destination').textContent = active === 'bans' ? 'Выберите героя для бана' :
    'Выбор героя · ' + groups[active].title + ' · ' + roleNames[activeRole];
}

function renderLanes(data) {
  const panel = byId('lanes');
  panel.replaceChildren();
  if (!data.lanes.length) {
    panel.append(node('p', 'Назначьте позиции героям для разбора линий.'));
    return;
  }
  panel.append(node('h2', 'Разбор линий'), node('small', 'Стандартная расстановка 2–1–2. STRATZ · парные исходы линии по всем позициям, неделя ' + data.lane_week + '.'));
  const titles = {safe: 'Лёгкая линия', mid: 'Центр', off: 'Сложная линия'};
  const names = ids => ids.map(id => catalog[id].name).join(' + ') || 'Позиции не заданы';
  for (const lane of data.lanes) {
    const block = node('article', undefined, 'lane-card');
    block.append(node('h3', titles[lane.lane]), node('p', names(lane.allies) + '  /  ' + names(lane.enemies)));
    if (!lane.pairs.length) block.append(node('small', 'Для сравнения назначьте напарника или соперника.'));
    for (const pair of lane.pairs) {
      const row = node('p');
      const together = pair.relation === 'with';
      const label = catalog[pair.hero].name + (together ? ' + ' : ' против ') + catalog[pair.peer].name;
      row.append(node('strong', label));
      const [wins, draws, losses] = pair.counts || [0, 0, 0];
      const n = wins + draws + losses;
      if (n) {
        const result = wins > losses ? 'Чаще выигрывали' : wins < losses ? 'Чаще уступали' : 'Побед и поражений поровну';
        row.append(node('small', result + ' · ' + (wins * 100 / n).toFixed(1) + '% побед · ' +
          (draws * 100 / n).toFixed(1) + '% ничьих · ' + (losses * 100 / n).toFixed(1) + '% поражений · ' + n + ' линий'));
      } else row.append(node('small', 'Нет наблюдений этой пары.'));
      block.append(row);
    }
    panel.append(block);
  }
}

function renderDecision(data) {
  const panel = byId('decision-body');
  panel.replaceChildren();
  const names = {rules:'Локальные правила', single_agent:'Один агент', multi_agent:'Многоагентный анализ'};
  const types = {PROPOSAL:'Предложение', OBJECTION:'Возражение', REVISION:'Пересмотр', DECISION:'Решение'};
  const reasons = {model_not_configured:'Модель не настроена', total_budget_exceeded:'Истекло время анализа',
    provider_unavailable:'Провайдер недоступен', model_unavailable:'Модель отсутствует у провайдера',
    no_specialist_proposals:'Нет принятых предложений специалистов', provider_timeout:'Истекло время ответа модели'};
  panel.append(node('p', names[data.actual_mode] + ' · ' + (data.duration_ms / 1000).toFixed(2) + ' с' +
    (data.tokens == null ? '' : ' · токены: ' + data.tokens)));
  if (data.fallback_reason) panel.append(node('p', 'Причина резервного режима: ' + (reasons[data.fallback_reason] || data.fallback_reason)));
  function section(title, rows) {
    if (!rows.length) return;
    const list = node('ul');
    for (const row of rows) list.append(node('li', row));
    panel.append(node('h3', title), list);
  }
  section('Исходный рейтинг → итоговое место', data.initial_ranking.map(p => {
    const rank = data.final_top3.indexOf(p.hero) + 1;
    return catalog[p.hero].name + ' · ' + p.rank + ' → ' + (rank || 'вне топа');
  }));
  section('Участники', data.agents.map(a => a.agent + ' · ' + a.status + (a.reason ? ' · ' + a.reason : '')));
  section('Обращения к модели', data.model_calls.map(c => c.agent + ' · ' + c.endpoint + ' · ' + c.status));
  section('Вызовы инструментов', data.tool_calls.map(c => c.agent + ' → ' + c.tool + ' · ' + c.facts.join(', ')));
  section('Факты', Object.values(data.facts).map(f => f.id + ' · ' + catalog[f.hero].name + ' · ' + f.text + ' · ' + f.source +
    (f.sample == null ? '' : ' · выборка ' + f.sample)));
  section('Обсуждение и решение', data.messages.filter(m => types[m.type]).map(m =>
    m.id + ' · ' + types[m.type] + ' · ' + m.sender + ' → ' + m.recipient + ' · ' + catalog[m.hero].name +
    (m.target ? ' · к ' + m.target : '') + ' · ' + m.facts.join(', ')));
  const review = data.reviews.find(r => r.agent === 'Финальный агент');
  if (review) section('Итоговые объяснения', review.explanations.length ?
    review.explanations.map(e => catalog[e.hero].name + ' · ' + e.text) : review.findings);
}

function showResults(data) {
  renderDecision(data);
  renderLanes(data);
  const cards = byId('cards');
  cards.replaceChildren();
  byId('version').textContent = data.actual_mode + ' · ' + data.data_version + ' · Правила ' + data.rules_version;
  for (const pick of data.recommendations) {
    const card = node('article');
    const image = portrait(pick.hero);
    image.className = 'card-art';
    const body = node('div', undefined, 'card-body');
    const detail = node('details');
    detail.append(node('summary', 'Вклад факторов'));
    for (const [key, part] of Object.entries(pick.breakdown)) {
      detail.append(node('p', factors[key] + ' · ' + part.source + ' · ' + part.contribution.toFixed(3)));
      detail.append(node('small', 'Вес ' + (part.weight * 100).toFixed(1) + '%'));
      for (const fact of part.evidence) detail.append(node('p', fact));
    }
    body.append(node('span', 'Место ' + pick.rank, 'rank'), node('h3', catalog[pick.hero].name),
      node('p', 'Балл ' + pick.score.toFixed(3) + ' · ' + pick.wins + ' побед из ' + pick.games + ' (все позиции)'), detail);
    const build = data.builds[pick.hero];
    if (build) {
      const equipment = node('details');
      equipment.append(node('summary', 'Сборка по позиции и драфту'));
      const stages = {start:'Старт', boots:'Обувь', core:'Основные предметы'};
      equipment.append(node('small', build.source + ' · неделя ' + build.week));
      for (const [stage, choices] of Object.entries(build.stages)) {
        equipment.append(node('h4', stages[stage]));
        if (!choices.length) equipment.append(node('small', 'Недостаточно данных'));
        for (const item of choices) {
          const timing = item.minute === null ? '' : ' · около ' + item.minute + ' мин';
          equipment.append(node('p', item.name + timing + ' · ' + item.count + ' / ' + item.observations + ' покупок'));
        }
      }
      for (const option of build.alternatives) {
        equipment.append(node('p', option.name + ' (' + option.cost + ' зол.) ' + (option.relation === 'with' ? 'вместе с ' : 'против ') + catalog[option.peer].name +
          ' · ' + option.ability + '. ' + option.condition +
          (option.components.length ? ' Компоненты: ' + option.components.join(', ') + '.' : '') +
          (option.team_coverage.length ? ' Аналогичный эффект в команде: ' + option.team_coverage.join(', ') + '.' : '')));
      }
      equipment.append(node('small', build.limitations));
      body.append(equipment);
    }
    card.append(image, body);
    cards.append(card);
  }
  const reviews = byId('reviews');
  reviews.replaceChildren();
  for (const agent of data.reviews) {
    const detail = node('details', undefined, 'review');
    const modes = {llm: 'LLM · ' + agent.calls.join(', '), rules: 'Локальные правила', rules_after_model_error: 'Модель недоступна · локальные правила'};
    const list = node('ul');
    for (const explanation of agent.explanations || []) {
      detail.append(node('p', catalog[explanation.hero].name + ' · ' + explanation.text));
    }
    for (const fact of agent.findings) list.append(node('li', fact));
    detail.append(node('summary', agent.agent), node('small', modes[agent.mode]), list);
    reviews.append(detail);
  }
  byId('results').hidden = false;
  byId('results').scrollIntoView({block: 'start'});
}

async function analyze() {
  if (loading) return;
  invalidate();
  pendingAnalysis = new AbortController();
  loading = true;
  byId('analyze').disabled = true;
  const request = generation;
  byId('status').textContent = 'Идёт анализ драфта…';
  try {
    const response = await fetch('/analysis', {method: 'POST', signal: pendingAnalysis.signal, headers: {'Content-Type':'application/json'},
      body: JSON.stringify({patch: '7.42a', analysis_mode: byId('analysis-mode').value, target_role: byId('role').value, allies: Object.values(positions.allies), enemies: Object.values(positions.enemies), bans: [...bans], ally_positions: positions.allies, enemy_positions: positions.enemies})});
    if (!response.ok) throw Error('Не удалось разобрать драфт. Повторите запрос.');
    const data = await response.json();
    if (request !== generation) return;
    byId('status').textContent = data.recommendations.length ? '' : 'Для следующего пика свободных кандидатов на этой позиции нет.';
    showResults(data);
  } catch (error) {
    if (request === generation) byId('status').textContent = error.message;
  } finally {
    if (request === generation) {
      pendingAnalysis = null;
      loading = false;
      byId('analyze').disabled = false;
    }
  }
}

async function start() {
  byId('analyze').disabled = true;
  try {
    const response = await fetch('/static/heroes.json');
    if (!response.ok) throw Error();
    catalog = Object.fromEntries(Object.entries(await response.json()).sort((a,b) => a[1].name.localeCompare(b[1].name)));
    renderBoard();
    renderGallery();
    byId('analyze').disabled = false;
  } catch {
    byId('status').textContent = 'Не удалось загрузить каталог героев. Обновите страницу.';
    return;
  }
  byId('search').oninput = renderGallery;
  byId('attribute').onchange = renderGallery;
  byId('analysis-mode').onchange = invalidate;
  byId('role').onchange = () => { invalidate(); selectSlot('allies', byId('role').value); };
  byId('analyze').onclick = analyze;
  byId('clear').onclick = () => {
    bans.clear();
    active = 'allies';
    activeRole = byId('role').value;
    positions.allies = {};
    positions.enemies = {};
    invalidate();
    renderBoard();
    renderGallery();
  };
}
start();
