# Security policy

## Reporting a vulnerability

Please report security problems **privately**, not in a public issue or pull request.

- Email **kunalsuri@outlook.com** with "local-ai-launchpad security" in the subject, or use GitHub's
  [private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
  on this repository if it is enabled.
- Include what you found, the steps to reproduce it, the version or commit, and your operating system.

This is a one-person project, so there is no fixed response time. Reports are read and handled on a best-effort basis.
Please give a reasonable time to fix a problem before you make it public.

## What is in scope

The project runs on your own computer and listens only on `127.0.0.1`. Problems that matter most: a way for a web page
or another program to make the setup page act without its token, writing or reading outside the project folder, a
command built from untrusted names, or a connection that leaves the computer when it should not.
[How the guard works and what it cannot do](docs/guides/security.md) describes the design and the known limits.

## Supported versions

Fixes go to two versions only:

- The latest release. Its list of changes is in [CHANGELOG.md](CHANGELOG.md).
- The latest commit on `main`.

Older releases do not get fixes. Until 0.1.0 is published, only the latest commit on `main` is supported.

To see the version you run, use `./launchpad.sh --version` on macOS or Linux, or `launchpad.bat --version` on Windows.
