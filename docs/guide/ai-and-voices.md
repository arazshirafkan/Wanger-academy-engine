# AI and voices

[فارسی](ai-and-voices.fa.md)

Both are optional. The whole path from research to a finished video works without the internet and
without cost, using your own text and the eSpeak NG voices.

## Text AI

AI page → choose a provider → enter the key and model → **Test connection**.

| Provider | Key | Cost |
|---|---|---|
| Google Gemini | from aistudio.google.com | Set by Google; billed to you |
| OpenAI | from platform.openai.com | Set by OpenAI; billed to you |
| Local model (Ollama, LM Studio) | not needed | Free; needs a strong computer |
| Other compatible API | from that service | Set by that service |
| Offline rules | not needed | Free; simple checks, not AI |

For Ollama use the address `http://127.0.0.1:11434/v1`, for LM Studio `http://127.0.0.1:1234/v1`,
and start the program first.

- “Test connection” only lists models. It does not use paid tokens.
- A rate limit or server problem is tried three times, then the administrator's fallback is used if
  there is one. A wrong key is reported at once and not repeated.
- Each project can have a request, token, and cost limit. The cost is an estimate; the provider's
  bill is what counts.
- AI text is always a draft. An AI-written section must be accepted by a person before the script
  can be approved. The evidence check compares text with your saved evidence and never declares a
  fact true.

## Voices

| Voice | Quality | What you need |
|---|---|---|
| eSpeak NG | Clear but robotic; Persian and English | Installed with the application's requirements; offline |
| Piper | More natural; depends on the voice file | The Piper program and `.onnx` voice files in the folder named by `WANGER_PIPER_VOICES`; offline |
| Cloud voice | Natural | A provider with an `/audio/speech` address; billed to you |
| Your own recording | Best | Upload a file for each section |

Check a voice's license before publishing: Piper voices have different licenses. Fix a mispronounced
word with the pronunciation note beside the text, then listen before approving.

## Verified so far

Persian and English eSpeak NG voices run for real in every automated check. Gemini, OpenAI, Ollama,
LM Studio, cloud voices, and Piper were tested only against simulated programs on a test computer,
because no key or model was available. Use “Test connection” and one short text first.
