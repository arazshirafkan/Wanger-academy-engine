# Wanger Academy user guide

For people who want to make an educational video without a terminal.
[نسخهٔ فارسی](user-guide.fa.md)

## 1. Install and open

1. Install **Python 3.11+** from python.org. On Windows, tick “Add Python to PATH”.
2. Install **FFmpeg** (makes the video). Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg-full` (plain `ffmpeg` may lack subtitle support); Ubuntu: `sudo apt install ffmpeg`.
3. Install **eSpeak NG** (free Persian and English voices). Windows: the installer on its GitHub releases page; macOS: `brew install espeak-ng`; Ubuntu: `sudo apt install espeak-ng`.
4. Download this project and unpack it.
5. Double-click `start-windows.bat`, or run `start.sh` on macOS and Linux. The first start needs the internet and takes a few minutes. It then lists what works and what is missing.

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

Drag a clip to move it and drag an edge to trim it. `S` splits at the playhead, `Space` plays, `Delete` removes, `Ctrl+Z` undoes. Select a clip for size, motion, transitions, text, and volume. Add volume points at the playhead for changes over time. `⋯` beside the music track lowers music automatically under speech. The keys also work with a Persian keyboard. Changes save automatically, “Versions” restores earlier states, and unsaved work is offered for recovery after a crash. The browser preview is approximate; the exported file is the result.

## 5. Publishing

Connect an account under Publishing center → Accounts and platforms ([platform guide](platform-connections.md)). Create a post from a finished video, review and approve it, then send or schedule it. “Published” appears only after the platform confirms it. Send your first YouTube upload as Private. The application must be running at the scheduled time.

## 6. Repurposing content

“Repurpose content” makes short vertical clips, thumbnails, descriptions, hashtags, articles, and a website package.

## 7. AI (optional)

Choose Gemini, OpenAI, another compatible service, or a model on your own computer, then press “Test connection”. Local models can run without a paid API key; cloud providers bill you directly. AI text is a draft; check facts against your sources.

Details, costs, and voices: [AI and voices](ai-and-voices.md).

## 8. Backup

Settings → Backup and restore → “Make a backup”. The file contains everything, media included.
Keep a copy on another disk. See [Backup and restore](backup-and-restore.md).

## 9. Problems

| Problem | Solution |
|---|---|
| The start window shows `LIMITED` or `MISSING` | The line below it names the missing program and how to install it. Start again afterwards. |
| “needs Python 3.11” | Install Python from python.org and tick “Add Python to PATH”. |
| Installation stopped or files are damaged | Start it again; it repairs itself. If that fails, delete the `.venv` folder, never the `data` folder. |
| The page does not open | Use the address in the start window. If port 8765 is busy, the next free one is used. |
| No voice is offered | Install eSpeak NG and start again. |
| The video failed | Read the message under Videos & rendering, check free disk space, and press “Retry”. |
| Text shows as boxes in a video | The font lacks that script. Vazirmatn covers Persian and Latin; set `WANGER_SUBTITLE_FONT` for others. |
| Lost password | [Security and accounts](security.md) |
| “Connect account” is disabled | Complete “OAuth app settings” first. |
| A post needs a manual check | The connection broke while sending. Look on the platform before retrying. |

To check the installation without opening it: `start-windows.bat --check` or `./start.sh --check`.
Settings → “Diagnostic report” gives a report without passwords or keys.

To update, make a backup, download the new version over the old program files, and keep the `data` folder. The first start updates the program and the database.

What the application cannot do is listed in [Known limitations](known-limitations.md).
