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

Included: several tracks, trimming, splitting, text, transitions, camera moves, volume points,
versions, and recovery. Not included in 1.0: animating an object along a path (keyframes), masks,
green screen, multi-camera editing, and two people editing the same edit at once. The second person
gets a message instead of overwriting the first.

## Not proven with real accounts

YouTube, Instagram, Facebook, TikTok, LinkedIn, X, Pinterest, WordPress, and the signed webhook;
Gemini, OpenAI, and cloud voices; Ollama, LM Studio, and Piper. They were tested with simulated
servers built from the official documentation.

## Size

- One computer runs one copy of the application. See
  [scaling design](../architecture/scaling-design.md) for what a larger service would need.
- Videos are rendered one after another. 4K takes several times longer than Full HD.
- Publishing at a planned time needs the application to be running.
- With media encryption on, whole files are held in memory while they are read.

## Computers

Windows was tested on GitHub's Windows Server machines, not on a home Windows 10 or 11 computer.
macOS was tested on GitHub's Apple machines. Linux was tested on Ubuntu.

## Not included

Payments and prices, an email provider, a malware scanner, monitoring service, legal documents,
and an independent security certificate.
