// Small helpers. Every page also works without JavaScript.
const fileInput = document.querySelector('input[type=file]');
if (fileInput) fileInput.addEventListener('change', () => {
  document.getElementById('file-name').textContent = fileInput.files[0]?.name || 'Drop your file here or choose one';
});

// Show that something is happening, and stop double clicks.
document.querySelectorAll('form[data-busy]').forEach((form) => form.addEventListener('submit', (event) => {
  const button = event.submitter || form.querySelector('button');
  setTimeout(() => { // after the browser has collected the form
    button.dataset.label = button.textContent;
    button.textContent = form.dataset.busy;
    document.querySelectorAll('form[data-busy] button').forEach((b) => { b.disabled = true; });
  });
}));
// Coming back with the Back button should not leave the form locked.
window.addEventListener('pageshow', (event) => { if (event.persisted) location.reload(); });

document.querySelectorAll('form[data-confirm]').forEach((form) => form.addEventListener('submit', (event) => {
  if (!confirm(form.dataset.confirm)) event.preventDefault();
}));
document.querySelectorAll('select[data-submit]').forEach((s) => s.addEventListener('change', () => s.form.submit()));

// Show the question straight away while the coach writes its answer.
const chat = document.getElementById('chat');
if (chat) document.querySelectorAll('form[data-chat]').forEach((form) => form.addEventListener('submit', (event) => {
  const text = event.submitter?.name === 'question' ? event.submitter.value : form.elements.question.value;
  const add = (kind, words) => {
    const bubble = document.createElement('div');
    bubble.className = 'msg ' + kind;
    bubble.textContent = words;
    chat.append(bubble);
    return bubble;
  };
  add('me', text);
  add('ai waiting', 'Reading your resume and writing an answer…').scrollIntoView({ block: 'end' });
}));

// Copy buttons. Browsers only open the clipboard on https and localhost, so other addresses use the older way.
const copyText = async (text) => {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* not allowed on this address */ }
  const back = document.activeElement, box = document.createElement('textarea');
  box.value = text;
  box.className = 'away';
  document.body.append(box);
  box.select();
  const done = document.execCommand('copy');
  box.remove();
  back?.focus();
  return done;
};
const blanksIn = (text) => text.match(/\[[^\[\]]{3,}\]/g) || [];
document.querySelectorAll('[data-copy]').forEach((button) => {
  const label = button.textContent, said = document.createElement('small');
  said.setAttribute('role', 'status');
  button.after(said);
  button.hidden = false; // it needs this script, so it is not shown without it
  let timer;
  button.addEventListener('click', async () => {
    const text = button.dataset.copy || button.form.elements.text.value, blanks = blanksIn(text).length;
    const done = await copyText(text);
    button.textContent = done ? 'Copied ✓' : 'Not copied';
    said.textContent = !done ? 'Select the text and press Ctrl+C.' : blanks ? `Fill in the ${blanks === 1 ? 'placeholder' : blanks + ' placeholders'} before you use it.` : '';
    clearTimeout(timer);
    timer = setTimeout(() => { button.textContent = label; said.textContent = ''; }, 4000);
  });
});

// Editing a card changes only the text box. The resume changes when "Save to my improved copy" is pressed.
document.querySelectorAll('form[data-edit]').forEach((form) => {
  const box = form.elements.text, left = form.querySelector('[data-left]'), key = `draft ${form.action} ${form.dataset.edit}`;
  const find = (blank) => {
    const at = box.value.indexOf(blank);
    box.focus();
    if (at >= 0) box.setSelectionRange(at, at + blank.length);
  };
  const show = () => {
    const blanks = [...new Set(blanksIn(box.value))];
    left.className = blanks.length ? 'left' : 'left ok';
    left.textContent = blanks.length ? 'Still to fill in: ' : 'No placeholders left. Is every word true?';
    blanks.forEach((blank) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'blank';
      button.textContent = blank;
      button.addEventListener('click', () => find(blank));
      left.append(button);
    });
  };
  const draft = sessionStorage.getItem(key);
  if (draft !== null && draft !== box.value) { box.value = draft; form.parentElement.open = true; form.parentElement.dataset.kept = ''; }
  box.addEventListener('input', () => { sessionStorage.setItem(key, box.value); show(); });
  form.addEventListener('submit', (event) => {
    const blank = blanksIn(box.value)[0];
    if (!blank) { sessionStorage.removeItem(key); return; }
    event.preventDefault();
    find(blank); // it selects the first one, so typing replaces it
  });
  form.parentElement.addEventListener('toggle', () => { if (form.parentElement.open && box.value === box.defaultValue) find(blanksIn(box.value)[0] || ''); });
  show();
});
document.querySelector('form[action="/logout"]')?.addEventListener('submit', () => sessionStorage.clear());

// While the AI review runs, ask how it is going and show the notes when they are ready.
const progress = document.querySelector('[data-review-status]');
if (progress) {
  const started = Date.now() - 1000 * Number(progress.dataset.reviewStatus);
  const seconds = progress.querySelector('[data-seconds]');
  const clock = setInterval(() => {
    const passed = Math.round((Date.now() - started) / 1000);
    seconds.textContent = `(${passed} s)`;
    progress.querySelector('[data-slow]').hidden = passed < 70;
  }, 1000);
  const check = async () => {
    try {
      const reply = await fetch('/review/status', { headers: { accept: 'application/json' } });
      if (reply.redirected) { location.reload(); return; } // logged out in another tab
      const { state } = await reply.json();
      if (state !== 'running') {
        clearInterval(clock);
        // Do not reload under someone who is typing. Text they typed in a card is kept as a draft either way.
        const busy = document.querySelector('details[open]:not([data-kept])') || ['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName);
        const message = progress.querySelector(`[data-ready="${state}"]`);
        if (!busy || !message) { location.reload(); return; }
        message.hidden = false;
        progress.classList.add('finished');
        return;
      }
    } catch { /* the connection dropped: try again */ }
    setTimeout(check, 1500);
  };
  setTimeout(check, 1500);
}

// Dates are stored in UTC. Show them in the reader's own time.
document.querySelectorAll('time[datetime]').forEach((t) => {
  const day = new Date(t.dateTime);
  if (!isNaN(day)) t.textContent = day.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
});
