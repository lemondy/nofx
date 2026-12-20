// Qora Brand Constants (derived from upstream NoFxAiOS/nofx)

export const OFFICIAL_LINKS = {
  twitter: 'https://x.com/nofx_official',
  telegram: 'https://t.me/nofx_dev_community',
  github: 'https://github.com/lemondy/nofx',
} as const

export const BRAND_INFO = {
  name: 'Qora',
  tagline: 'AI Quantitative Trading Desk',
  version: '1.0.0',
  social: {
    x: () => OFFICIAL_LINKS.twitter,
    tg: () => OFFICIAL_LINKS.telegram,
    gh: () => OFFICIAL_LINKS.github,
  },
} as const
