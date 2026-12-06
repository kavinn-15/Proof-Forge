let _csrfToken = ''

export function setCsrfToken(token) {
  _csrfToken = token || ''
}

export function getCsrfToken() {
  return _csrfToken
}

export function csrfHeaders(extra = {}) {
  return _csrfToken ? { ...extra, 'X-CSRF-Token': _csrfToken } : { ...extra }
}

export function validatePasswordStrength(password) {
  if (!password || password.length < 12) {
    return 'Password must be at least 12 characters.'
  }
  if (!/[A-Z]/.test(password)) {
    return 'Password must include at least one uppercase letter.'
  }
  if (!/[a-z]/.test(password)) {
    return 'Password must include at least one lowercase letter.'
  }
  if (!/\d/.test(password)) {
    return 'Password must include at least one digit.'
  }
  if (!/[^A-Za-z0-9]/.test(password)) {
    return 'Password must include at least one special character.'
  }
  return null
}
