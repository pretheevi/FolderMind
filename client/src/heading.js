// headings are compared by their letters and digits, without any formatting
const letters = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');

// Scroll to the first of `elements` that is this heading, and light it up briefly
export function goToHeading(elements, heading, color = 'var(--selected)') {
  const found = [...elements].find((el) => letters(el.textContent) === letters(heading));
  found?.scrollIntoView({ block: 'start' });
  found?.animate([{ background: color }, { background: 'transparent' }], 2500);
}
