# How to Submit This (GitHub Repo Instructions)

The assignment asks for a **public GitHub repo link**. I can't create or
push to GitHub on your behalf, but here's exactly what to run — should take
about 2 minutes.

## 1. Create a new repo on GitHub
Go to https://github.com/new, name it something like `payout-management-system-lld`,
set visibility to **Public**, and click "Create repository" (don't add a
README/gitignore there — we already have our own).

## 2. Push this code

From inside this folder (`payout_system/`):

```bash
git init
git add .
git commit -m "LLD: User Payout Management System + Failed Payout Recovery"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo-name>.git
git push -u origin main
```

(Replace `<your-username>` and `<your-repo-name>` with your actual GitHub
username and the repo name you picked in step 1.)

## 3. Sanity-check it
Open the repo URL in a private/incognito browser tab to confirm it's
actually public and the README renders properly on GitHub.

## 4. Submit
Paste the repo URL (e.g. `https://github.com/yourname/payout-management-system-lld`)
into the assignment submission form.

---

### Optional: a quick sentence for your submission email/form
> "Repo includes the LLD write-up, DB schema, class design, a working
> Python implementation with a Flask API, a demo script that reproduces
> the example from the assignment PDF, and a unit test suite covering the
> business rules and edge cases (idempotent advance payouts, one
> withdrawal per 24h, failed-payout recovery)."
