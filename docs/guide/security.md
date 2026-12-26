# Security and accounts

[فارسی](security.fa.md)

## On your own computer

- The application answers only on this computer (`127.0.0.1`). Other devices cannot open it.
- Accounts, projects, and media stay in the `data` folder. Anyone who can read your user files can
  read them too, so protect your computer account and use disk encryption.
- API keys and platform connections are encrypted. The key is kept by the system keyring, or comes
  from `WANGER_SECRETS_KEY`. Saved keys are never shown again.
- Text is sent to an AI or voice service only when you choose one and use it.

## Lost password

| Situation | What to do |
|---|---|
| Email is set up | “Reset password” on the sign-in page. The link works for 60 minutes. |
| No email | An administrator makes a one-hour link in Settings → Users. |
| The owner is locked out | Run `wanger-academy infra recover-account you@example.com` on that computer and open the printed link. |

Changing or resetting a password signs out every other device. After repeated wrong passwords an
account is locked for a while.

## Uploaded files

The file type is checked by its content, not its name. Without a scanner, files are **not** checked
for malware, and Settings says so. To add one, see `WANGER_UPLOAD_SCANNER` in the
[deployment guide](deployment.md). When a configured scanner does not answer, uploads are refused.

## What this is not

An internal review was done for version 1.0; its result is in the
[security review](../release/1.0-security-review.md). No independent company has tested or
certified the application. Have that done before offering it to the public.

Report a problem privately to the repository owner. Do not put passwords, keys, or personal data in
a GitHub issue.
