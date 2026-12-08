import { describe, expect, it, vi, beforeEach } from 'vitest'
import { configApi } from './config'
import { CryptoService, httpClient } from './helpers'

describe('configApi.updateModelConfigs', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('preserves backend validation error message on plaintext update failure', async () => {
    vi.spyOn(CryptoService, 'fetchCryptoConfig').mockResolvedValue({
      transport_encryption: false,
    } as any)
    vi.spyOn(httpClient, 'put').mockResolvedValue({
      success: false,
      message:
        'Invalid custom_api_url for model custom: SSRF blocked: http://127.0.0.1:3425/v1 - blocked hostname: 127.0.0.1',
      statusCode: 400,
    })

    await expect(
      configApi.updateModelConfigs({
        models: {
          custom: {
            enabled: true,
            api_key: 'test-key',
            custom_api_url: 'http://127.0.0.1:3425/v1',
            custom_model_name: 'group/nofx-decision',
          },
        },
      })
    ).rejects.toThrow(
      'Invalid custom_api_url for model custom: SSRF blocked: http://127.0.0.1:3425/v1 - blocked hostname: 127.0.0.1'
    )
  })
})
