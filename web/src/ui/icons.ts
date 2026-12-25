// Inline line icons, without a font or sprite request.
const paths: Record<string, string> = {
  waves: 'M2 6q2-3 5 0t5 0t5 0t5 0M2 12q2-3 5 0t5 0t5 0t5 0M2 18q2-3 5 0t5 0t5 0t5 0',
  calendar:
    'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM8 3v4m8-4v4M3 10h18M8 15h3v3H8Z',
  grid: 'M3 3h18v18H3ZM9 3v18M15 3v18M3 9h18M3 15h18',
  place: 'M19 10c0 5-7 12-7 12S5 15 5 10a7 7 0 1 1 14 0ZM15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z',
  download: 'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
  prev: 'M5 5v14m14-14L8 12l11 7Z',
  next: 'M19 5v14M5 5l11 7-11 7Z',
  gear: 'M10 2h4l.6 2.5 2 .9L19 4.2l2.8 3-1.2 2.2.9 2.2 1.1.4v2l-2.2.7-.9 2 1.1 2-2.8 2.5-2.1-1.2-1.5.6-.5 1.4h-3.4l-.6-2-2-.8-2.2 1-2.5-2.7 1.1-2.1-.7-1.8L1.5 13v-3l2.1-.6.9-2-1-1.8L6 3.3l2 1.2 1.5-.6ZM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
  upload: 'M12 16V3M6.5 8.5 12 3l5.5 5.5M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5m0-9v.3',
  temp: 'M14 13.3V5a3 3 0 0 0-6 0v8.3a5 5 0 1 0 6 0ZM11 9v8m6-11h3m-3 4h2',
  drop: 'M12 2C10 6 5 10 5 15a7 7 0 0 0 14 0c0-5-5-9-7-13ZM8.5 15q.3 2.4 2.6 3',
  depth: 'M3 5q2-2 4 0t4 0t4 0t5 0M12 9v12m-4-4 4 4 4-4M3 10h2m-2 5h2m14-5h2m-2 5h2',
  screen: 'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5',
  layers: 'M2 7l10-5 10 5-10 5ZM2 12l10 5 10-5M2 17l10 5 10-5',
  right: 'M9 5l7 7-7 7',
  down: 'm5 9 7 7 7-7',
  close: 'm6 6 12 12M6 18 18 6',
  reset: 'M4 5v6h6M4 11a8 8 0 1 1 1 6',
  refresh: 'M4 5v6h6M4 11a8 8 0 0 1 14-5M20 19v-6h-6m6 0a8 8 0 0 1-14 5',
  plus: 'M5 12h14M12 5v14',
  minus: 'M5 12h14',
  world: 'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 0 1 19 0ZM2.5 12h19M12 2.5c-5 5-5 14 0 19 5-5 5-14 0-19Z',
  repeat: 'M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3',
  play: 'M6 3v18l15-9Z',
  pause: 'M5 4h4v16H5zm10 0h4v16h-4z',
}
export const icon = (id: string) =>
  '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' + paths[id] + '"/></svg>'
export function icons() {
  document
    .querySelectorAll<HTMLElement>('[data-icon]')
    .forEach((el) => (el.innerHTML = icon(el.dataset.icon!)))
}
