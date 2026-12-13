// Thin ECharts wrapper: themed from the CSS tokens, redrawn on theme change and resize.
import * as echarts from './vendor/echarts.js';
import { h } from './ui.js';

const token = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
export const palette = () => ['--accent', '--accent2', '--mint', '--sky', '--violet', '--coral', '--mute'].map(token);

export function charts() {
  const live = [];
  const draw = (c) => {
    if (!c.el.isConnected) return;
    c.chart ||= echarts.init(c.el, null, { renderer: 'svg' });
    const fg = token('--fg'), mute = token('--mute'), line = token('--line2'), surface = token('--surface2');
    const option = c.build({ fg, mute, line, surface, colors: palette(), token });
    for (const axis of [option.xAxis, option.yAxis].flat().filter(Boolean)) {
      axis.axisLabel = { color: mute, ...axis.axisLabel };
      axis.axisLine = { lineStyle: { color: line } };
      axis.axisTick = { show: false };
      axis.splitLine = { show: axis.type === 'value', lineStyle: { color: line, opacity: .5 } };
    }
    c.chart.setOption({
      color: palette(), backgroundColor: 'transparent', textStyle: { fontFamily: 'Manrope, sans-serif', color: fg },
      tooltip: { backgroundColor: surface, borderColor: line, textStyle: { color: fg, fontSize: 12 }, renderMode: 'richText', ...option.tooltip },
      ...option, ...(option.legend ? { legend: { textStyle: { color: mute }, icon: 'roundRect', itemWidth: 10, itemHeight: 10, ...option.legend } } : {}),
    }, true);
  };
  const all = () => live.forEach(draw);
  const resize = () => live.forEach((c) => c.chart?.resize());
  const observer = new MutationObserver(all);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
  addEventListener('resize', resize);
  return {
    /** A chart element; build(theme) returns the ECharts option. */
    add(build, cls = '', onClick) {
      const c = { el: h('div', { class: 'chart ' + cls }), build };
      if (onClick) c.onClick = onClick;
      live.push(c);
      return c.el;
    },
    start() { all(); for (const c of live) if (c.onClick) c.chart?.on('click', c.onClick); },
    update: all,
    stop() { observer.disconnect(); removeEventListener('resize', resize); live.forEach((c) => c.chart?.dispose()); live.length = 0; },
  };
}
