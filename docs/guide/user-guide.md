# Wanger Academy user guide

For people who want to make an educational video without a terminal.
[نسخهٔ فارسی](user-guide.fa.md)

## 1. Install and open

1. Install **Python 3.11+** from python.org. On Windows, tick “Add Python to PATH”.
2. Install **FFmpeg** (makes the video). Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`; Ubuntu: `sudo apt install ffmpeg`.
3. Install **eSpeak NG** (free Persian and English voices). Windows: the installer on its GitHub releases page; macOS: `brew install espeak-ng`; Ubuntu: `sudo apt install espeak-ng`.
4. Download this project and unpack it.
5. Double-click `start-windows.bat`, or run `start.sh` on macOS and Linux. The first start needs the internet and takes a few minutes.

The browser opens by itself. If not, open `http://127.0.0.1:8765`. Keep the program window open while you work.

## 2. Create the owner account

The first page creates the owner. Use an email and a password of at least 12 characters. The account exists only in this installation. “Getting started” shows whether FFmpeg and the voices were found.

## 3. From project to video

| Step | Page | What to do |
|---|---|---|
| Project | Home | Create a project. Its page always shows the next step. |
| Research | Research | Add and rate sources. Write each factual claim and link it to a page or quotation. |
| Plan | Planning | Set the audience, goals, and chapters; link claims; submit and approve. |
| Script | Scripts | Create it from the approved plan, write each section (saved automatically), approve. |
| Voice | Narration | Choose a voice, generate, listen, clear the audio rights, confirm the timing, approve. |
| Media | Media library | Drop files in. Only media with cleared rights can enter a video. |
| Scenes | Storyboard | Build scenes automatically and choose a visual for each. Title cards can fill gaps. |
| Edit | Video editor | “Start from storyboard”, change what you like, then “Export video”. |
| Result | Videos & rendering | Follow progress, watch, and download. |

## 4. Editing

Drag a clip to move it and drag an edge to trim it. `S` splits at the playhead, `Space` plays, `Delete` removes, `Ctrl+Z` undoes. Select a clip for size, motion, transitions, text, and volume. Add volume points at the playhead for changes over time. `⋯` beside the music track lowers music automatically under speech. Changes save automatically, “Versions” restores earlier states, and unsaved work is offered for recovery after a crash. The browser preview is approximate; the exported file is the result.

## 5. Publishing

Connect an account under Publishing center → Accounts and platforms ([platform guide](platform-connections.md)). Create a post from a finished video, review and approve it, then send or schedule it. “Published” appears only after the platform confirms it. Send your first YouTube upload as Private. The application must be running at the scheduled time.

## 6. Repurposing and AI

“Repurpose content” makes short vertical clips, thumbnails, descriptions, hashtags, articles, and a website package. AI is optional: choose Gemini, OpenAI, another compatible service, or a model on your own computer, then “Test connection”. The provider bills you directly. AI text is a draft; check facts against your sources.

## 7. Backup and problems

Settings → Download backup covers the databases. Copy the `data` folder too: it holds media files. For lost passwords, blocked accounts, and server installation see [deployment](deployment.md).
