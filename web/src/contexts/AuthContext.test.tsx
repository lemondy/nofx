import { act, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi, beforeEach } from 'vitest'
import {
  AuthProvider,
  parseSavedUser,
  sanitizeReturnUrl,
  useAuth,
} from './AuthContext'

vi.mock('../lib/config', () => ({
  getSystemConfig: vi.fn().mockResolvedValue({}),
  invalidateSystemConfig: vi.fn(),
}))

vi.mock('./LanguageContext', () => ({
  useLanguage: () => ({ language: 'zh' }),
}))

function Probe() {
  const { user, token, logout, isLoading } = useAuth()
  if (isLoading) return <div>loading</div>
  return (
    <div>
      <span data-testid="user">{user ? user.email : 'none'}</span>
      <span data-testid="token">{token ?? 'none'}</span>
      <button onClick={logout}>logout</button>
    </div>
  )
}

describe('AuthContext helpers and safety', () => {
  beforeEach(() => {
    localStorage.clear()
    sessionStorage.clear()
  })

  it('rejects malformed or incomplete saved user JSON', () => {
    expect(parseSavedUser('{bad json')).toBeNull()
    expect(parseSavedUser('{"id":"1"}')).toBeNull()
    expect(parseSavedUser('{"id":"u1","email":"a@b.c"}')).toEqual({
      id: 'u1',
      email: 'a@b.c',
    })
  })

  it('sanitizes returnUrl to same-origin relative paths only', () => {
    expect(sanitizeReturnUrl('/dashboard?tab=1')).toBe('/dashboard?tab=1')
    expect(sanitizeReturnUrl('https://evil.example/phish')).toBeNull()
    expect(sanitizeReturnUrl('//evil.example/phish')).toBeNull()
    expect(sanitizeReturnUrl('/\\evil.example')).toBeNull()
    expect(sanitizeReturnUrl('javascript:alert(1)')).toBeNull()
    expect(sanitizeReturnUrl('relative/path')).toBeNull()
  })

  it('does not crash on corrupted localStorage auth_user and clears stale keys', async () => {
    localStorage.setItem('auth_token', 'tok')
    localStorage.setItem('auth_user', '{corrupt')
    localStorage.setItem('user_id', 'u1')

    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>
    )

    await waitFor(() =>
      expect(screen.getByTestId('user').textContent).toBe('none')
    )
    expect(localStorage.getItem('auth_token')).toBeNull()
    expect(localStorage.getItem('auth_user')).toBeNull()
    expect(localStorage.getItem('user_id')).toBeNull()
  })

  it('clears user_id on logout', async () => {
    localStorage.setItem('auth_token', 'tok')
    localStorage.setItem(
      'auth_user',
      JSON.stringify({ id: 'u1', email: 'qora@local' })
    )
    localStorage.setItem('user_id', 'u1')

    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>
    )

    await waitFor(() =>
      expect(screen.getByTestId('user').textContent).toBe('qora@local')
    )
    act(() => {
      screen.getByText('logout').click()
    })
    await waitFor(() =>
      expect(localStorage.getItem('user_id')).toBeNull()
    )
    expect(localStorage.getItem('auth_token')).toBeNull()
    expect(localStorage.getItem('auth_user')).toBeNull()
  })
})
