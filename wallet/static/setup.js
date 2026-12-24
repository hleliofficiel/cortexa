'use strict';
const form = document.querySelector('[data-wizard]');
if (form) {
  const steps = [...form.querySelectorAll('.wizard-step')];
  const nav = document.createElement('div');
  nav.className = 'wizard-nav';
  const status = document.createElement('p');
  status.setAttribute('aria-live', 'polite');
  status.className = 'eyebrow wizard-status';
  const previous = document.createElement('button');
  previous.type = 'button';
  previous.className = 'secondary';
  previous.textContent = 'Back';
  const next = document.createElement('button');
  next.type = 'button';
  next.textContent = 'Continue';
  form.before(status);
  form.append(nav);
  nav.append(previous, next);
  let index = 0;
  const review = form.querySelector('[data-review]');
  function summarize() {
    const values = new FormData(form);
    const enabled = [];
    for (let i = 0; i < Number(values.get('rows')); i += 1) {
      if (values.get(`m${i}_enabled`) && values.get(`m${i}_alias`)) enabled.push(values.get(`m${i}_alias`));
    }
    const credentialChanges = ['OPENAI_API_KEY', 'ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'SMTP_PASSWORD']
      .filter((key) => values.get(key) || values.get(`clear_${key}`)).length;
    const summary = [
      ['Canonical URL', `https://${values.get('domain')}/`],
      ['Extra TLS entry port', values.get('extra_tls_port') || 'None'],
      ['Enabled aliases', enabled.join(', ') || 'None'],
      ['New wallet credit', `$${values.get('initial')}`],
      ['Verified self-registration', values.get('registration') ? 'Enabled' : 'Closed'],
      ['Credential fields changing', String(credentialChanges)],
    ];
    review.replaceChildren();
    for (const [name, value] of summary) {
      const term = document.createElement('dt');
      term.textContent = name;
      const detail = document.createElement('dd');
      detail.textContent = value;
      review.append(term, detail);
    }
    review.hidden = false;
  }
  function select(value, focus) {
    index = value;
    steps.forEach((step, i) => { step.hidden = i !== index; });
    previous.hidden = index === 0;
    next.hidden = index === steps.length - 1;
    status.textContent = `Step ${index + 1} of ${steps.length}`;
    if (review && index === steps.length - 1) summarize();
    if (focus) {
      const h2 = steps[index].querySelector('h2');
      h2.tabIndex = -1;
      h2.focus();
    }
  }
  function validate(step) {
    for (const control of step.querySelectorAll('input, select')) {
      if (!control.checkValidity()) {
        const details = control.closest('details');
        if (details) details.open = true;
        control.reportValidity();
        return false;
      }
    }
    return true;
  }
  form.noValidate = true;
  previous.addEventListener('click', () => select(index - 1, true));
  next.addEventListener('click', () => {
    if (validate(steps[index])) select(index + 1, true);
  });
  form.addEventListener('submit', (event) => {
    if (index < steps.length - 1) {
      event.preventDefault();
      if (validate(steps[index])) select(index + 1, true);
      return;
    }
    for (let i = 0; i < steps.length; i += 1) {
      const invalid = steps[i].querySelector('input:invalid, select:invalid');
      if (invalid) {
        event.preventDefault();
        select(i, false);
        validate(steps[i]);
        return;
      }
    }
  });
  select(0, false);
}
