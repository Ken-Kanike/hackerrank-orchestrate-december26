// Scroll effects for the home page below the hero: blocks rise into view and their numbers count up.
const BLOCKS = '.figures>div, .spec, .section>.label, .section>h2, .steps li, .feature, .section>.panel, .closing';

// Counts the first number in the element up from zero, then restores the exact original text.
function count(node) {
  const text = node.textContent, found = text.match(/\d[\d,]*/);
  if (!found) return;
  const target = Number(found[0].replaceAll(',', '')), began = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - began) / 1400);
    node.textContent = t < 1 ? text.replace(found[0], Math.round(target * (1 - (1 - t) ** 3)).toLocaleString('en-US')) : text;
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

export function reveal(root) {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return () => {};
  const watch = new IntersectionObserver((entries) => {
    for (const { isIntersecting, target } of entries) {
      if (!isIntersecting) continue;
      watch.unobserve(target);
      target.classList.add('in');
      target.querySelectorAll('strong').forEach((n) => count(n));
    }
  }, { threshold: .15 });
  for (const block of root.querySelectorAll(BLOCKS)) {
    block.style.setProperty('--d', `${[...block.parentNode.children].indexOf(block) * 90}ms`);
    block.classList.add('reveal');
    watch.observe(block);
  }
  return () => watch.disconnect();
}
