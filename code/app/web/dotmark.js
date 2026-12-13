// The logo drawn in dots, with a wave of light running through it. Still when motion is reduced.
import { h } from './ui.js';
import { MARK, NODE } from './mark.js';

export function dotMark() {
  const canvas = h('canvas', { class: 'dotmark', width: 916, height: 540, role: 'img', 'aria-label': 'Allocation Desk' });
  const g = canvas.getContext('2d');
  const mark = new Path2D(MARK), node = new Path2D(NODE), dots = [];
  for (let y = 6; y < 270; y += 9) for (let x = 6; x < 458; x += 9) if (g.isPointInPath(mark, x, y) || g.isPointInPath(node, x, y, 'evenodd')) dots.push([x, y]);
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let seen = false;
  function draw(t) {
    g.setTransform(2, 0, 0, 2, 0, 0);
    g.clearRect(0, 0, 458, 270);
    g.fillStyle = '#10f566';
    for (const [x, y] of dots) {
      const wave = still ? 0.6 : (Math.sin((x + y) / 45 - t / 520) + 1) / 2;
      g.globalAlpha = 0.22 + 0.78 * wave ** 3;
      g.beginPath();
      g.arc(x, y, 1.6 + 1.7 * wave ** 3, 0, 7);
      g.fill();
    }
    if (still) return;
    seen ||= canvas.isConnected;
    if (!seen || canvas.isConnected) requestAnimationFrame(draw); // stops once the page is left
  }
  draw(0);
  return canvas;
}
