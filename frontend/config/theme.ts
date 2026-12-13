/** Authoritative frontend identity and design tokens. Used by Vite HTML and React. */
export const theme = {
  brand: {
    name: 'Gallup Again',
    companyName: 'Viridian Financial Group',
    descriptor: 'Performance Reviews Prep Assistant',
    description: 'Gallup Again helps managers prepare evidence-grounded performance conversations using permitted employee records.',
    mark: 'overlapping circles',
  },
  color: {
    primary: '#003057',
    dashboardNavigation: '#002D62',
    primaryHover: '#00233F',
    secondaryBlue: '#245E88',
    lightBlue: '#E4EFF8',
    blueHover: '#EDF4FA',
    sky: '#92C1E9',
    silver: '#7C878E',
    night: '#101820',
    textOnDark: '#C5D5E1',
    navigationHover: '#23435D',
    background: '#F4F7FA',
    surface: '#FFFFFF',
    surfaceSubtle: '#F4F7FA',
    text: '#101820',
    textMuted: '#4E606D',
    textSubtle: '#566975',
    border: '#D5DFE6',
    borderSubtle: '#E2E9EF',
    borderStrong: '#70838F',
    success: '#216346',
    successSurface: '#E9F4ED',
    successBorder: '#B8D8C5',
    error: '#9B3833',
    errorSurface: '#FFF2F0',
    errorBorder: '#E2B8B3',
    warning: '#805B13',
    warningSurface: '#FFF6DF',
    warningBorder: '#E7CF94',
  },
  font: {
    family: "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
    display: "'Inter Tight', 'Inter', -apple-system, sans-serif",
    mono: 'ui-monospace, SFMono-Regular, Consolas, monospace',
    bodySize: '16px',
    regular: '400',
    medium: '500',
    semibold: '600',
    heading: '600',
    bold: '600',
    brand: '600',
    lineHeight: '1.6',
  },
  radius: { small: '4px', control: '6px', button: '7px', card: '16px', panel: '20px', large: '28px', pill: '20px', round: '50%' },
  shadow: {
    workspace: '0 12px 32px rgb(0 48 87 / 4%)',
    popover: '0 16px 48px rgb(0 48 87 / 16%)',
  },
  motion: {
    entranceDuration: '420ms',
    chartDuration: '850ms',
    stagger: '65ms',
    glowDuration: '1400ms',
    feedbackDuration: '150ms',
    easing: 'ease-out',
  },
  space: { 1: '4px', 2: '8px', 3: '12px', 4: '16px', 5: '20px', 6: '24px', 7: '28px', 8: '32px' },
} as const

/** CSS custom properties are generated from the groups above, not maintained separately. */
export const themeCss = ':root {\n' + Object.entries(theme)
  .filter(([group]) => group !== 'brand')
  .flatMap(([group, values]) => Object.entries(values).map(([key, value]) =>
    `  --${group}-${key.replace(/[A-Z]/g, letter => `-${letter.toLowerCase()}`)}: ${value};`,
  ))
  .join('\n') + '\n}'
