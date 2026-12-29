import { describe, expect, it } from 'vitest'
import { safeHttpUrl } from './format'

describe('safeHttpUrl', () => {
  it.each(['https://example.com/shop', 'http://example.org/'])('keeps the web URL %s', (url) => {
    expect(safeHttpUrl(url)).toBe(url)
  })

  it.each(['javascript:alert(1)', 'file:///etc/passwd', 'data:text/html,x', 'not a url', '', undefined])(
    'drops %s so it never becomes a link',
    (url) => {
      expect(safeHttpUrl(url)).toBeUndefined()
    },
  )
})
