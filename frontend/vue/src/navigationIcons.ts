/** Icon geometry: each entry is a list of SVG path definitions. */
export const ICONS: Record<string, string[]> = {
  home: ['M2 6.5L7 2l5 4.5V13H2z', 'M5.5 13V8.5h3V13'],
  markets: [
    'M7 1.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 0 0 0-11',
    'M1.5 7h11',
    'M7 1.5c2.2 2 2.2 9 0 11',
    'M7 1.5c-2.2 2-2.2 9 0 11',
  ],
  factors: ['M7 1v5l3 4H4l3-4V1z', 'M3 11h8'],
  data: [
    'M2 3.5a5 2 0 0 0 10 0a5 2 0 0 0-10 0',
    'M2 3.5v7a5 2 0 0 0 10 0v-7',
    'M2 7a5 2 0 0 0 10 0',
  ],
  indicators: ['M1 10l2.5-4 2 6 2.5-9 2 7 3-3'],
  strategies: ['M1 3h12l-4.5 5.5v4L6 14V8.5z'],
  backtest: ['M7 2a5 5 0 1 1-4.7 3.3', 'M2 2v3.6h3.6', 'M7 4.5V7l2 1.4'],
  trading: ['M3 11V6', 'M7 11V3', 'M11 11V8', 'M1 12.5h12'],
  tasks: ['M2 2h12', 'M2 5.5h12', 'M2 9h8', 'M2 12.5h5', 'M11.5 8.5v4', 'M9.5 10.5h4'],
  config: [
    'M7 5a2 2 0 1 0 0 4a2 2 0 0 0 0-4',
    'M7 1v2',
    'M7 11v2',
    'M1 7h2',
    'M11 7h2',
    'M2.8 2.8l1.4 1.4',
    'M9.8 9.8l1.4 1.4',
    'M2.8 11.2l1.4-1.4',
    'M9.8 4.2l1.4-1.4',
  ],
  pulse: ['M1 7h3l1.5-4 2.5 8 1.5-4H13'],
  accounts: ['M7 1.5a2.5 2.5 0 1 0 0 5a2.5 2.5 0 0 0 0-5', 'M2 12.5c0-2.2 2.2-3.5 5-3.5s5 1.3 5 3.5'],
}

export function iconPaths(icon: string): string[] {
  return ICONS[icon] || ICONS.config
}
