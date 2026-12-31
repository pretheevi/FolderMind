// Asks for a short text, such as a new name. The browser's own prompt does not exist in
// the desktop app. Gives null when cancelled.
export function ask(question, value = '') {
  return new Promise((resolve) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'window m-auto w-80 max-w-[90vw] text-[var(--text)] backdrop:bg-black/30';
    dialog.innerHTML = `
      <form method="dialog" class="p-3 flex flex-col gap-3">
        <label class="text-sm"><span></span><input class="sunken mt-1 block w-full h-8 px-2 text-sm"></label>
        <div class="flex justify-end gap-2">
          <button value="" formnovalidate class="btn h-8 px-3 text-sm cursor-pointer">Cancel</button>
          <button value="ok" class="btn h-8 px-4 text-sm cursor-pointer">OK</button>
        </div>
      </form>`;
    dialog.querySelector('span').textContent = question;
    const input = dialog.querySelector('input');
    input.value = value;
    // Enter in the field means OK, not the first button
    input.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      dialog.close('ok');
    });
    dialog.addEventListener('close', () => {
      resolve(dialog.returnValue === 'ok' ? input.value : null);
      dialog.remove();
    });
    document.body.append(dialog);
    dialog.showModal();
    input.select();
  });
}
