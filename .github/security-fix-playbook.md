# Security Fix Playbook (used by Bob Shell in `bob-security-autofix.yml`)

Rules for fixing alerts listed in `[IBM OSPO Security Notification]` issues.

## General rules
- Make the **smallest change** that resolves each alert. Do not refactor or bump unrelated packages.
- Work only on alerts listed in the issue, but address **every** one of them. Never skip an alert, including alerts that already have a "Fix PR" link (apply the fix in this branch too) and alerts with no patched version (`—` / null).
- **Zero-vulnerability policy:** the end state must have 0 open alerts. If no patched version exists, you must still eliminate the vulnerability: (1) upgrade to the newest release outside the affected range if one exists; otherwise (2) replace the package with a maintained, non-vulnerable alternative and change the code that uses it (imports, API calls, tests, requirements/lockfiles); otherwise (3) remove the dependency and implement the needed functionality directly or with the standard library. Never leave a vulnerable version in place, never dismiss an alert, and never pin to a version inside the affected range.
- Only if every option above is impossible, list the alert under "Needs manual review" with exactly what was tried and why it failed.
- Never print, log, or commit secrets. Never edit `.github/workflows/` files.
- Do not run `git commit`, `git push`, or open PRs. The workflow does that.

## Dependency alerts
- Each manifest directory is independent (`requirements.txt`, `pyproject.toml`, `package.json`, `uv.lock`, `package-lock.json`). Find every manifest that references the vulnerable package, including transitive entries in lockfiles.
- npm direct dependency: bump the version range in `package.json`, then `npm install --package-lock-only` (or `npm install`) in that directory.
- npm transitive dependency: add/raise an `overrides` entry in `package.json` to the patched version, then refresh the lockfile.
- Python `requirements*.txt` / `pyproject.toml`: raise the pin/lower bound to the patched version.
- `uv.lock`: `uv lock --upgrade-package <pkg>` in the directory containing `pyproject.toml`.
- Only use a version >= the patched version stated in the issue. If the bump needs a major upgrade that breaks the code, make the minimal compatible change or report it as "needs manual review".

## CodeQL alerts (fix patterns)
- `py/stack-trace-exposure`: do not return `str(e)` to clients. Use `logger.exception("...")` and return a generic message (`"Internal server error"` / `HTTPException(detail="Operation failed")`).
- `py/clear-text-logging-sensitive-data`: replace the sensitive value in log/print calls with `[REDACTED]`. Keep the log line.
- `py/flask-debug`: use `debug=False`.
- `py/incomplete-url-substring-sanitization`: parse with `urllib.parse.urlparse` and compare `hostname` exactly (or `endswith("." + domain)`).
- `py/polynomial-redos`: replace unbounded `(.+?)` / `(.*)` with bounded `[^\n]{1,100}`.
- `py/clear-text-storage-sensitive-data`: false positive for generated code only; add `# lgtm[py/clear-text-storage-sensitive-data]` with an explanatory comment.
- `js/request-forgery`: parse with `new URL()`, allow-list protocol and host from a constant list, sanitize the path, rebuild the URL from the matched constant host.
- `js/exposure-of-private-files`: never `express.static('.')` / `express.static(__dirname)`; serve explicit files or a dedicated `public/` dir.
- `js/missing-rate-limiting`: add `express-rate-limit` middleware.
- `js/insecure-randomness`: use `crypto.randomBytes` (Node) or `crypto.getRandomValues` / `crypto.randomUUID` (browser) instead of `Math.random()`.
- `js/clear-text-cookie`: add `; Secure; SameSite=Strict` to cookies.
- `js/functionality-from-untrusted-source`: add SRI `integrity` + `crossorigin="anonymous"` to CDN `<script>` tags.
- `js/incomplete-multi-character-sanitization` / `eval`: do not strip HTML with regex or use `eval`/`new Function`; use structured matching + `JSON.parse`.
- `js/xss`, `js/xss-through-dom`, `js/client-side-unvalidated-url-redirection`: validate `event.origin` in `message` listeners, allow-list URLs, use `textContent` instead of `innerHTML`.
- `js/unvalidated-dynamic-method-call`: check the key against an allow-list (or `Object.hasOwn` on a plain lookup table of handlers) and that it is a function before calling `obj[key](...)`.

## Commit message format
```
fix(security): <short summary>

- <package/rule>: <what changed> in <manifest or file path>
- Resolves <CVE-IDs / GHSA-IDs>, CodeQL rules <rule ids>
- Addresses #<issue number>
```
Always include `Addresses #<issue number>` (not `Closes`/`Fixes`; the OSPO bot closes the issue itself).
