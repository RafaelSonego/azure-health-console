# Contributing

Thanks for taking a look. The console is read-only and local by design; contributions that keep it that way are
welcome.

## Reporting a problem or an idea

[Open an issue](https://github.com/RafaelSonego/azure-health-console/issues/new/choose) and pick *Bug report* or
*Idea*. Leave out anything that identifies your organization: tenant and subscription IDs, resource names, people,
IP addresses. A description like "a function app in a VNet with a private endpoint" is enough to reproduce most
things in the [demo](README.md#try-it-without-azure-the-demo).

For a security problem, don't open a public issue: use GitHub's *Report a vulnerability* (the repository's
Security tab).

## Changing the code

Start with the [demo](README.md#try-it-without-azure-the-demo): it runs the whole console against a fake Azure, with
no tenant or cost, and is where a change should be shown working. Then:

- [Development](README.md#development): setting up, the tests, lint and the layout of the code.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): the seams, and how to add a feature end to end.
- [AZURE-CALLS.md](AZURE-CALLS.md): every request the console sends. A new one goes there.

What a change needs before it's merged:

- **It only reads.** Every request goes through a guard that refuses anything else; don't add a way around it.
  Features need **Reader**; when Reader isn't enough, the part is left out and the page says so
  ([Permissions](docs/features/permissions.md)).
- **It works for someone who has never used it.** The page says what's wrong in plain words, and what to do.
- **Generic.** No tenant, subscription, tag or company names in code, defaults or tests; conventions come from the
  data.
- **Tested.** `pytest` passes and fails when the behaviour breaks (`tools/mutation.py` checks that), `flake8
  --select=E` is clean, and the change is checked in Chrome and Safari, light and dark.
- **Documented.** What a user sees changing is described once in [docs/features](docs/features/README.md) (the
  README links there) and in the [CHANGELOG](CHANGELOG.md).

## How a pull request lands

This GitHub repository is the published copy: each release replaces `main` with the release's code. So a pull request
here isn't merged as is: it's reviewed here, then applied to the source and shipped in the next release, with the
change credited in the CHANGELOG.
