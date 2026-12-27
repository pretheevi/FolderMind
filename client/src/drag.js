// Follows the pointer from a press until it is let go, for moving and resizing.
// `onMove` gets the distance from the press.
// Previews in a frame (PDF, Word, HTML) would take the pointer, so they ignore it meanwhile.
export function drag(e, onMove) {
  e.preventDefault();
  e.currentTarget.setPointerCapture(e.pointerId);
  document.body.classList.add('dragging');
  const move = (event) => onMove(event.clientX - e.clientX, event.clientY - e.clientY);
  const stop = () => {
    document.body.classList.remove('dragging');
    window.removeEventListener('pointermove', move);
    window.removeEventListener('pointerup', stop);
    window.removeEventListener('pointercancel', stop);
  };
  window.addEventListener('pointermove', move);
  window.addEventListener('pointerup', stop);
  window.addEventListener('pointercancel', stop);
}
