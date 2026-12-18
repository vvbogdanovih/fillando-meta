# Git Workflow

How we branch, commit and release across the Fillando repositories. Both
application components (`fillando-be`, `fillando-fe`) follow the same model.

## Branches

| Branch | Purpose |
|--------|---------|
| `dev` | Everyday work. Commit straight to `dev` and push it — no feature branches, no PRs (owner, 14.12.2026). |
| `production` | What is live. Railway deploys from it. The owner releases by merging `dev` into `production` (a GitHub PR `dev → production`). |
| `main` | Not used. Do not plan or describe releases as `dev → main`. |

GitHub's default branch is still `main`; ignore it.

## Day-to-day flow

```bash
cd repos/fillando-be                    # or repos/fillando-fe
git checkout dev && git pull
# ...tests / lint / build, then commit...
git push origin dev                     # never force-push dev or production
```

- Read code on `dev` too. When a question is about what is live, read
  `origin/production` as well and say which branch each fact comes from.
- **One commit = one repo.** Backend and frontend change in their own repos.
- Releasing to `production` is the owner's step.

## Commit messages

[Conventional Commits](https://www.conventionalcommits.org/): `<type>(<scope>): <short summary>`.
Common types: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `ci`. Examples:

```
feat(catalog): add product search with filters
fix(cart): merge guest cart on login
```

## Meta repository

This meta repo uses a single `main` branch (docs and tooling); its commits use
`docs:`, `scripts:`, `chore:` prefixes. `repos/` is git-ignored, so components are
committed and pushed from inside their own folders. The branch each component is
checked out to is declared in [`repos.manifest`](../repos.manifest) (`dev`) and
applied by `scripts/checkout-all.sh`.
