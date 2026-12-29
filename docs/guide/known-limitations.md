# Known limitations of version 1.0

[فارسی](known-limitations.fa.md)

## Preview and finished video

The editor's preview is drawn by the browser; the video is made by FFmpeg. They can differ:

| | Preview | Finished video |
|---|---|---|
| Loudness | As recorded | Levelled to about −16 LUFS |
| Music under speech | Fixed, simplified lowering | Follows the voice |
| Title font | The browser's version of Vazirmatn or a system font | Vazirmatn, included with the application |
| Blurred background, camera moves, transitions | Approximate | Exact |
| Timing | Can lag on a slow computer | Exact to the frame |

Watch the finished video before publishing.

## Editor

Included: several tracks, trimming, splitting, text, transitions, camera moves, volume points, versions, and recovery. Not included in 1.0: animating an object along a path (keyframes), masks, green screen, multi-camera editing, and two people editing the same edit at once. The second person gets a message instead of overwriting the first.

## Not verified with live accounts or services

YouTube, Instagram, Facebook, TikTok, LinkedIn, X, Pinterest, WordPress, and the signed webhook; Gemini, OpenAI, cloud voices, Ollama, LM Studio, and Piper have not passed owner acceptance against live accounts/services. Automated tests use simulated servers or deterministic local fakes. Treat every external connection as unverified until the owner completes the release checklist.

## Size and operation

- One computer runs one copy of the application. See [scaling design](../architecture/scaling-design.md) for what a larger service would need.
- Videos are rendered one after another. 4K takes several times longer than Full HD.
- Publishing at a planned time needs the application to be running.
- With media encryption on, whole files are held in memory while they are read.
- The application provides readiness/metrics endpoints, structured logs, and diagnostic reports; it does not include a hosted monitoring/alerting service.
- Email delivery requires the operator to configure an SMTP server. No email service or delivery account is bundled.
- Malware scanning is optional and requires an operator-configured scanner. Without one, uploaded files are not scanned for malware.

## Computers

The CI installation checks run on GitHub-hosted Windows and macOS runners and Ubuntu Linux. They are not a substitute for acceptance on the owner's home Windows 10/11 computer or a second physical computer. The Persian narration and full rendered video still require human listening and viewing.

## Security

The 1.0 security review is internal, not an independent penetration test or security certification. See [security review](../release/1.0-security-review.md). Do not expose the local-first installation as a public multi-user service without the additional controls and independent review described there.

## Not included

Payments and prices, subscription billing, a bundled email provider, hosted monitoring/alerting, and an independent security certificate.
