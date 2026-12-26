# Connecting publishing platforms

[فارسی](platform-connections.fa.md)

Every platform requires **your own** developer app. Wanger Academy cannot create one
for you. In Publishing center → Accounts and platforms:

1. Open “OAuth app settings” and copy the redirect URI shown there.
2. Create the app in the platform's console and register that exact URI.
3. Paste the client ID and secret into the same dialog. They are encrypted on the
   server and never shown again. Administrators can set
   `WANGER_<PLATFORM>_CLIENT_ID` and `WANGER_<PLATFORM>_CLIENT_SECRET` instead.
4. Press “Connect account” and allow access.

Most platforms accept only an `https://` redirect URI. YouTube (Google) also accepts a
loopback address, so it works on a personal computer. For the others, install the
application behind HTTPS ([deployment](deployment.md)).

| Platform | What you need | Limits outside this application |
|---|---|---|
| YouTube | Google Cloud project, YouTube Data API v3, OAuth *web* client | Uploads from an unaudited project stay private. Custom thumbnails need a verified channel. Daily API quota applies. |
| Instagram | Professional account linked to a Facebook Page, Meta app | App Review before people outside the app team can publish. Reels only. No scheduling API, so Wanger waits until the time. |
| Facebook | Page you manage, Meta app | App Review as above. Personal profiles have no publishing API. |
| TikTok | TikTok developer app with Content Posting API | Direct posts are visible only to the owner until TikTok audits the app. Sending to the inbox lets the creator finish in TikTok. |
| LinkedIn | App with “Sign In with LinkedIn” and “Share on LinkedIn” | Personal profile only; company pages need separate approval. |
| X | Developer app | X bills API use under your plan; check it before connecting. |
| Pinterest | App with standard access | Trial access cannot make public Pins. |
| WordPress | HTTPS site, username, application password | The site's upload limit applies. |
| Generic publishing API | Your HTTPS endpoint and a secret of 16+ characters | Your endpoint verifies `X-Wanger-Signature` (HMAC-SHA256) and returns JSON with an `id`. |

## Verification status

The adapters are tested against simulated servers that follow the official documentation.
**None has been accepted against a live account in this repository**, because that needs the
owner's credentials. Make the first post private, or a draft where supported, and check it on
the platform.

## States

`draft → (scheduled) → queued → uploading → processing → published`. `delivered` means the
platform received a draft or inbox item that a person must finish there. If the connection drops
at the moment of publishing, the post asks for a manual check and is never resent automatically.
