import { describe, expect, it } from 'vitest'
import { apiPrefix } from '../config/api-prefix'
import { theme, themeCss } from '../config/theme'

it('exports the motion tokens as CSS custom properties', () => {
  expect(themeCss).toContain(`--motion-glow-duration: ${theme.motion.glowDuration};`)
  expect(themeCss).toContain(`--motion-feedback-duration: ${theme.motion.feedbackDuration};`)
  expect(themeCss).toContain(`--motion-easing: ${theme.motion.easing};`)
})

describe('public API prefix', () => {
  it('defaults to /api and normalizes a trailing slash', () => {
    expect(apiPrefix()).toBe('/api')
    expect(apiPrefix('/local/api/')).toBe('/local/api')
  })

  it.each(['', '/', '//example.com', 'https://example.com', '/api?key=value', '/api/../private'])('rejects %j', (value) => {
    expect(() => apiPrefix(value)).toThrow('relative path')
  })
})
