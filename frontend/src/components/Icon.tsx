const paths = {
  logo: 'M7 4h8l4 4v12H7z M15 4v5h4 M10 13h6 M10 16h4',
  menu: 'M4 6h16 M4 12h16 M4 18h16',
  panel: 'M4 5h16v14H4z M9 5v14',
  home: 'm3 11 9-7 9 7 M6 10v10h12V10 M10 20v-6h4v6',
  plus: 'M12 5v14 M5 12h14',
  folder: 'M3 7h7l2 2h9v10H3z',
  history: 'M3 12a9 9 0 1 1 3 7 M3 7v5h5 M12 7v5l3 2',
  refresh: 'M20 7v5h-5 M4 17v-5h5 M5.4 8a7 7 0 0 1 12-1l2.6 5 M4 12l2.6 5a7 7 0 0 0 12-1',
  settings: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 3v2 M12 19v2 M3 12h2 M19 12h2 M5.6 5.6 7 7 M17 17l1.4 1.4 M5.6 18.4 7 17 M17 7l1.4-1.4',
  user: 'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M4 20c0-4 3-6 8-6s8 2 8 6',
  search: 'M10 4a6 6 0 1 0 0 12 6 6 0 0 0 0-12 M14.5 14.5 20 20',
  arrow: 'M4 12h15m-6-6 6 6-6 6',
  down: 'm6 9 6 6 6-6',
  close: 'm6 6 12 12M18 6 6 18',
  sun: 'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5 19 19 M5 19l1.5-1.5 M17.5 6.5 19 5',
  moon: 'M20 15a8.5 8.5 0 0 1-11-11 9 9 0 1 0 11 11Z',
  source: 'M4 6h16v13H4z M8 10h8 M8 14h6',
  copy: 'M9 9h11v11H9z M5 15H4V4h11v1',
  external: 'M13 4h7v7 M20 4l-9 9 M10 4H4v16h16v-6',
  download: 'M12 4v11m-4-4 4 4 4-4 M5 16v4h14v-4',
  trash: 'M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13 M10 10v6 M14 10v6',
  check: 'm4 12 5 5L20 6',
  lock: 'M6 11h12v9H6z M9 11V8a3 3 0 0 1 6 0v3',
};

export type IconName = keyof typeof paths;

export function Icon({ name, size = 18 }: { name: IconName; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}
