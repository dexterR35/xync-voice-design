# Xync Voice Design

## Screenshots

![Voice studio](docs/screenshots/studio.png)

| Voice design | Dubbing |
|---|---|
| ![Voice design](docs/screenshots/voice-design.png) | ![Dubbing](docs/screenshots/dubbing.png) |

| Production | Training |
|---|---|
| ![Production](docs/screenshots/production.png) | ![Training](docs/screenshots/training-voice.png) |

![Models](docs/screenshots/models.png)

## Start on Windows

Double-click **Start Studio.cmd**. The launcher prepares Python 3.12 and the studio server, waits for it to respond, then opens your default browser. Each speech engine installs its own runtime and downloads missing models when you first render with it. Keep an internet connection available for that first render. The status panel shows setup progress. To create a Start menu shortcut on another PC, run `& '.\Start Studio.ps1' -StartMenuShortcut` in PowerShell.

## Develop the frontend

Start the personal studio with **Start Studio.cmd**. With Node.js 22.12 or later, run `npm ci` and `npm start` from the project directory to edit the React UI with Vite at `http://127.0.0.1:5173`. Vite proxies requests to the local Python server on port 7865. If you configured another personal studio port, set `STUDIO_PORT` in the Vite terminal as well.

Run `npm run build` to update the frontend served by the Windows launchers. The built files are included in `static`, so normal studio use needs only the Python launcher.

## Share one machine with a team

Double-click **Start Team Studio.cmd** on the host. It selects a private network address and shows the team URL, username and password in the console. Have everyone use that URL. The default team port is 7866. Windows may need an inbound rule for that port on the private network profile. The personal launcher uses loopback port 7865.

The team launcher uses HTTP by default. The password, scripts and audio travel unencrypted in this mode. Use it on a trusted private network. For encrypted access, set `STUDIO_TLS_CERT` and `STUDIO_TLS_KEY` to the host's PEM certificate and key before launching. The certificate must cover the configured address and be trusted by the clients. Set `STUDIO_HOST` to select a specific private IPv4 address, `STUDIO_PORT` to select a port, or `STUDIO_PASSWORD` to supply a team password.

Up to 16 render jobs can be active or waiting in each server. Each browser can hold two. The server processes takes in submission order and the owner can see the position, refresh the page or cancel the job. Rendering and the host's Applio training steps share one compute slot across both launchers. Queued jobs live in memory. Restarting the server clears pending work. Saved takes stay on disk.

The team password grants access to the studio. A separate HttpOnly browser cookie identifies each person's new takes and uploads. Use the same browser profile to find them again. Bundled references and installed RVC models are shared. The host can also see recordings created by earlier versions on the local machine.

## Render and convert

- **Chatterbox Turbo** accepts the sound cues `[laugh]`, `[chuckle]`, `[gasp]`, `[sigh]`, `[shush]`, `[groan]` and `[cough]`. Use `[whispering]` immediately before a spoken phrase. Its delivery can vary with voice and seed. Custom Turbo reference recordings must be longer than five seconds.
- **Fish Speech** supports inline voice directions. The studio maps `[whispering]` to `[whisper]` and `[laugh]` to `[laughing]`. S2 Pro uses substantially more memory than the other engines, including system RAM on GPU hosts.
- **Chatterbox, Kokoro and F5-TTS** use their own voice controls. Selecting a recognized expressive cue on an incompatible engine gives a message before the job enters the queue. Kokoro reads the script on CPU. Choosing a recorded reference adds a local Chatterbox voice-conversion pass, which prefers NVIDIA and can run on CPU. F5 and Fish require the spoken transcript when using a recorded reference.
- **Applio / RVC** converts a WAV or FLAC performance, preserving its words and timing. Upload a performance or open a take in **History** and choose **Convert take**. Select a trained voice, adjust pitch and choose **Convert recording**. The host can open **Training** and add a completed checkpoint to the studio.
- **Script assistant** runs Qwen 3 8B locally. Its first use prepares Ollama and pulls the model when needed. It can summarize, polish a script or suggest performance notes.

The studio releases each render process when its take finishes. If NVIDIA is unavailable or free VRAM falls below the engine's minimum loading estimate, supported engines use CPU. A recoverable CUDA allocation or compatibility failure retries once on CPU with the original seed. CPU speed and usable model size depend on host RAM.

## Voice design and casting

Open **Voice design** in the studio. Describe the speaker or audition one of 18 starting voices. Change the language, direction and audition script, then generate a performance with the local Qwen3-TTS VoiceDesign model. Save the audition as a named voice to reuse its recording and transcript with Chatterbox, Turbo, Fish Speech or F5. GPU is preferred when available. The first audition downloads the model, and CPU auditions take longer.

The voice picker includes 54 native Kokoro voices across nine language and accent groups, reusable reference recordings, and normal, whispered and narration performances. The 18 Voice Design starter recordings are available in Kokoro, Chatterbox, Turbo, F5 and Fish. In Voice studio, choose the spoken language for Kokoro or standard Chatterbox and enter the script in that language. Standard Chatterbox prepares its multilingual weights on first use. Turbo reads English. Use search, style and voice filters to narrow the list and play a sample before casting. Applio includes 108 distinct speaker embeddings from the bundled RVC Base checkpoint and ten separately downloadable VCTK models. Speaker numbers identify embeddings within the checkpoint. Each conversion keeps the source performance's words and timing. The voice credits page lists the sources.

## Dubbing and narration

In **Dubbing**, choose an audio or video file (up to 30 minutes and 256 MiB), record a microphone, or load a direct HTTPS media link that permits browser downloads. Choose the spoken language and speaker count or let the studio detect them. Check the transcript against the source, assign each speaker a voice per language, and edit caption times or import an SRT. **Dub all languages** transcribes when needed, translates missing lines and renders each target. Use the linked players to compare the original and dubbed performances. Exports include the dub, subtitles and a video when the source has picture.

Under **Translation and mix settings**, Qwen accepts dialect and delivery instructions. Argos downloads a local translation pack for supported language pairs. Supply a music and effects track to mix new dialogue over a clean backing track, or use the original-track level to retain some of the full source mix. A saved project can be reopened to revise its captions, cast and exports.

In **Production**, import a script, dictate, or enter chapters. Cast each chapter, arrange them, set the gap between chapters, and render a WAV master, a chapter-marked M4B audiobook and a ZIP of individual tracks. Finished chapter renders can be reused when retrying a project. The studio accepts up to 100 chapters and four hours per audiobook.

On the host, open **Training** to prepare data, train and export a voice into the studio. Choose a batch size that yields at least three batches of usable segments. Training and extraction retry recognized NVIDIA allocation failures on CPU.

**Connections** provides local MCP setup for Claude Desktop, Claude Code and Codex. The stdio connection installs its own dependencies on first use and speaks to the personal studio on port 7865. It can list and prepare models, design voices, render takes and chaptered narration, dub a local spoken video into target languages, and export a finished motion graphic with a voiceover. For a silent animation, export the visuals to a local video file, render a Xync Voice Design take, then call `narrate_video` with the video path and take ID. It replaces the soundtrack and holds the final frame if the narration runs longer. MCP exports are saved under `Xync exports` in the Windows user folder. To batch-produce saved narration recipes, open **Watch a folder** in Chrome or Edge and choose their directory. Keep the tab open. The watcher processes new or changed recipes and writes chaptered M4B files under `Xync exports`. Production also has a separate dictation window that keeps the narration editor open as you record.

## Local storage and troubleshooting

In **Connections → Model packs**, check which models are already present and prepare individual engines before a session. Downloads and verification use the studio queue. Argos language pairs download when first requested.

Completed WAV files and settings go under `takes`. References go under `voices`, and conversion sources under `performances`. Back up these directories and your trained voices in `engines/applio/models`. The browser's studio cookie is required to list its private files through the app. Use the files directly on the host if the cookie is lost.

Back up `dubbing-projects` and `production-projects` to retain source media, edits and exports. Host and team launchers share the same compute slot. Each browser profile sees its own private projects and saved voice designs.

In Applio, **Saved recordings** lets you preview, reuse and remove earlier inputs. You can remove an uploaded voice from its selected-voice panel. Each browser has 512 MiB for references and another 512 MiB for conversion inputs.

For a setup or render error, check `engine.log` for the personal studio or `engine-7866.log` for the default team studio. Check `engines/applio/training.log` for training startup errors. To prepare a specific engine before a session, use the installed studio Python, for example `.\.venv\Scripts\python.exe studio_setup.py turbo`.
