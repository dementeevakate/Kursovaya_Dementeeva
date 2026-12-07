(() => {
  const form = document.querySelector('.decision-panel');
  if (!form) return;
  const inputs = [...form.querySelectorAll('.purchase-input, .marketing-input')];
  const costs = [...form.querySelectorAll('.purchase-cost')];
  const totalNode = document.getElementById('planned-total');
  const fill = document.getElementById('budget-fill');
  const message = document.getElementById('budget-message');
  const budget = Number(form.dataset.budget || 0);
  const fixed = Number(form.dataset.fixed || 0);
  const parseCents = value => {
    const normalized = String(value || '0').trim().replace(/\s/g, '').replace(',', '.');
    if (!/^\d+(\.\d{1,2})?$/.test(normalized)) return 0;
    const [rubles, cents = ''] = normalized.split('.');
    return Number(rubles) * 100 + Number((cents + '00').slice(0, 2));
  };
  const rubles = cents => (cents / 100).toLocaleString('ru-RU', {minimumFractionDigits:2, maximumFractionDigits:2}) + ' ₽';
  function update() {
    let total = fixed;
    costs.forEach((node, index) => {
      const row = node.closest('tr');
      const qty = Math.max(0, Number(row.querySelector('.purchase-input').value) || 0);
      const unitCost = Number(node.dataset.cost || 0);
      const purchase = qty * unitCost;
      node.textContent = rubles(purchase);
      total += purchase + parseCents(row.querySelector('.marketing-input').value);
    });
    totalNode.textContent = rubles(total);
    const ratio = budget > 0 ? Math.min(100, total / budget * 100) : (total ? 100 : 0);
    fill.style.width = ratio + '%';
    fill.classList.toggle('over', total > budget);
    message.textContent = total > budget ? 'Превышен бюджет на ' + rubles(total - budget) : 'Остаток бюджета до выручки: ' + rubles(budget - total);
    message.style.color = total > budget ? '#ff8c83' : '';
  }
  inputs.forEach(input => input.addEventListener('input', update));
  form.addEventListener('submit', event => {
    const button = form.querySelector('.submit-turn');
    const text = button?.dataset.confirm;
    if (text && !window.confirm(text)) event.preventDefault();
  });
  update();
})();
