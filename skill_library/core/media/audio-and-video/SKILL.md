---
name: audio-and-video
description: Everyday ffmpeg recipes — convert, trim, compress, extract audio, join clips, make GIFs, add subtitles — plus transcribing speech.
---

# Audio and video with ffmpeg

For the common edits (trim, cut, join, speed, crop/resize, text or captions, replace or mix
audio, extract audio, convert, frame grab) call `edit_media` instead: it runs FFmpeg directly,
never overwrites the input and hands the result to the chat. Use the recipes below for anything
else. `edit_media` action='info' reports the FFmpeg path when `ffmpeg` isn't on PATH; if there
is none: `winget install Gyan.FFmpeg` (then open a new shell). Always write to a new file; add
`-n` to never overwrite.

| Task | Command |
|---|---|
| Inspect a file | `ffprobe -hide_banner in.mp4` |
| Convert to MP4 (H.264/AAC) | `ffmpeg -i in.mov -c:v libx264 -crf 23 -preset medium -c:a aac -b:a 160k out.mp4` |
| Compress (smaller) | same, with `-crf 28`; add `-vf scale=-2:720` to downscale |
| Trim without re-encoding | `ffmpeg -ss 00:01:05 -to 00:02:30 -i in.mp4 -c copy clip.mp4` |
| Trim exactly | put `-ss`/`-to` after `-i` and drop `-c copy` |
| Extract audio | `ffmpeg -i in.mp4 -vn -c:a libmp3lame -q:a 2 audio.mp3` |
| Remove audio | `ffmpeg -i in.mp4 -an -c:v copy silent.mp4` |
| Replace audio | `ffmpeg -i video.mp4 -i music.mp3 -map 0:v -map 1:a -c:v copy -shortest out.mp4` |
| Join clips (same format) | list file with `file 'a.mp4'` lines, then `ffmpeg -f concat -safe 0 -i list.txt -c copy joined.mp4` |
| GIF | `ffmpeg -i in.mp4 -vf "fps=12,scale=640:-1:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse" out.gif` |
| Frame grab | `ffmpeg -ss 10 -i in.mp4 -frames:v 1 frame.png` |
| Burn subtitles | `ffmpeg -i in.mp4 -vf subtitles=subs.srt out.mp4` |
| Normalise loudness | `ffmpeg -i in.wav -af loudnorm=I=-16:TP=-1.5:LRA=11 out.wav` |
| Speed up 1.5× | `ffmpeg -i in.mp4 -vf setpts=PTS/1.5 -af atempo=1.5 out.mp4` |

Long encodes: run with `background=true` and poll with `manage_process`.

## Understanding a video
`analyze_video` samples frames with timestamps and describes or searches them.

## Transcribing speech
If `faster_whisper` is available (`run_python`):
```python
from faster_whisper import WhisperModel
m = WhisperModel("small", compute_type="int8")
segs, info = m.transcribe("audio.mp3", vad_filter=True)
with open("transcript.srt", "w", encoding="utf-8") as f:
    for i, s in enumerate(segs, 1):
        ts = lambda t: f"{int(t//3600):02}:{int(t%3600//60):02}:{int(t%60):02},{int(t%1*1000):03}"
        f.write(f"{i}\n{ts(s.start)} --> {ts(s.end)}\n{s.text.strip()}\n\n")
```
Otherwise ask the user whether to install it (`pip install faster-whisper`, ~200 MB
model download on first use).
