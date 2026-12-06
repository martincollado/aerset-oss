# Versions and releases

The Community images (`postgres`, `api`, `mcp`, `worker`, `agent`, `web`) are versioned **per service**,
with the same scheme as Lightwake.

## Scheme

- Every service has its own SemVer line and its own annotated git tag **`<service>-vX.Y.Z`**
  (`api-v1.2.0`). The image built from it is `<service>:X.Y.Z`, and that tag is never overwritten.
- What belongs to a service is `release.toml`: the paths its Dockerfile copies. A commit that touches none
  of them (docs, scripts, CI, the mobile app, the extension) releases nothing. Tests never count.
- Since the service's last tag, from the commits that touch its paths:
  - a `feat` or a breaking change (`!` or a `BREAKING CHANGE:` footer) bumps **MINOR** before 1.0 and
    a breaking change bumps **MAJOR** from 1.0;
  - anything else bumps **PATCH**;
  - a service without a tag starts at `0.1.0`, or at the version given (`api=1.0.0`).
- `main` is squash-only and the squash commit takes the **PR title**, so the PR title is the
  conventional commit (`feat(api): …`, `fix(web): …`) the version is computed from.

`python3 scripts/next_version.py status` shows, per service, its tag, the commits pending and the next
version; `plan` is what a release would do.

## Making a release

Actions → **Release** → Run workflow, on `main`:

- `dry_run` (on by default) prints the plan and changes nothing;
- `services` releases exactly those (`api,web`); empty means every service with pending commits;
- `versions` overrides versions (`api=1.0.0,web=1.0.0`).

With `dry_run` off it tags the head of `main` once per service and writes each GitHub Release with
git-cliff notes (`scripts/release_notes.sh`, configuration in `cliff.toml`). Before tagging it refuses an
image whose Dockerfile copies something missing from this tree (`next_version.py dockerfile-check`).

The images are built and published from these tags by the maintainer's deployment, outside this
repository (its Actions logs and registry credentials are not public).

## Protection

Applied by `scripts/apply_rulesets.sh OWNER/REPO` from `.github/rulesets/`:

- **`main`**: only through a pull request, squash only, the CI checks green, linear history, no
  force-push, no deletion. Nobody bypasses it, not even an admin. No approval is required while there is
  one maintainer.
- **Tags `*-v*` and `v*`**: anyone with write access can create one; nobody can move or delete one. A
  version is spent the moment it is tagged: a broken release is fixed by the next PATCH, never by moving
  the tag.

## Where the code comes from

This repository is a cut of the maintainer's private repository (the hosted edition lives there too). A
sync arrives as **one pull request** (`sync/aerset-<sha>`) whose title says what it brings; it never
rewrites history. Contributions are welcome here as pull requests; the maintainer carries each merged one
upstream so that the next sync keeps it (see CONTRIBUTING.md).
