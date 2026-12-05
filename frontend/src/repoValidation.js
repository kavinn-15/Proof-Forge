export const GITHUB_URL_RE =
  /^https:\/\/github\.com\/([A-Za-z0-9_.-]+)\/([A-Za-z0-9_.-]+?)(?:\.git)?\/?$/
export const SAFE_REF_RE = /^[A-Za-z0-9._/-]{1,120}$/

export function validateRepoFields(repoUrl, ref) {
  const errs = {}
  const trimmedUrl = (repoUrl || '').trim()
  if (!trimmedUrl) {
    errs.repo_url = 'GitHub repository URL is required.'
  } else if (!GITHUB_URL_RE.test(trimmedUrl) || trimmedUrl.includes('..')) {
    errs.repo_url = 'Enter a valid GitHub HTTPS URL (e.g. https://github.com/pallets/click).'
  }

  const trimmedRef = (ref || '').trim()
  if (
    trimmedRef &&
    (!SAFE_REF_RE.test(trimmedRef) ||
      trimmedRef.includes('..') ||
      trimmedRef.startsWith('-') ||
      trimmedRef.startsWith('/') ||
      trimmedRef.endsWith('/') ||
      trimmedRef.endsWith('.lock'))
  ) {
    errs.ref = 'Invalid branch, tag, or commit ref.'
  }
  return errs
}
