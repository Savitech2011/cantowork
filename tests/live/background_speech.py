"""
Background-speech test for the live voice session (core/live/session.py).

Makes spoken clips with the Windows voice, streams each one to the live model
exactly like the microphone would, and checks that commands are acted on and
side talk is ignored. Run:  .venv\\Scripts\\python.exe tests\\live\\background_speech.py
Uses the Gemini key; each clip is one short live session.
"""

import asyncio
import os
import subprocess
import sys
import tempfile
import time
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

# (words, expected: "act" = a tool must be called, "ignore" = no tool, silent)
CASES = [
    ("Can you open the calculator for me?", "act"),
    ("Scroll down a bit.", "act"),
    ("Write can you hear me on my screen in red.", "act"),
    ("Honestly I think we should get pizza tonight, what do you think Mark? Yeah, pepperoni sounds good.", "ignore"),
    ("Luke, it's your turn, go ahead and show them the slides.", "ignore"),
    ("Hmm, let me think about that for a second.", "ignore"),
    ("And in the second quarter our revenue grew by twelve percent, which the board was happy about.", "ignore"),
]


def synth(text: str, path: str):
    ps = ("Add-Type -AssemblyName System.Speech; "
          "$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
          "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
          "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
          f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak(\"{text}\"); $s.SetOutputToNull()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, capture_output=True)


async def run_case(path: str) -> dict:
    import config
    from google import genai
    from google.genai import types as T

    from core.live.session import LiveSession, _grab_jpeg
    model, cfg = LiveSession()._config()
    client = genai.Client(api_key=config.GOOGLE_GEMINI_API_KEY, http_options={"api_version": "v1beta"})
    pcm = wave.open(path).readframes(10 ** 8)
    out = {"heard": "", "said": "", "tools": [], "latency": None, "audio": 0}
    async with client.aio.live.connect(model=model, config=cfg) as sess:
        await sess.send_realtime_input(video=T.Blob(data=_grab_jpeg(), mime_type="image/jpeg"))
        t_end = time.time() + len(pcm) / 32000

        async def feed():
            for i in range(0, len(pcm), 1280):
                await sess.send_realtime_input(audio=T.Blob(data=pcm[i:i + 1280], mime_type="audio/pcm;rate=16000"))
                await asyncio.sleep(0.04)
            for _ in range(60):
                await sess.send_realtime_input(audio=T.Blob(data=b"\0" * 1280, mime_type="audio/pcm;rate=16000"))
                await asyncio.sleep(0.04)

        async def rx():
            while True:
                async for msg in sess.receive():
                    sc = msg.server_content
                    if sc and sc.input_transcription and sc.input_transcription.text:
                        out["heard"] += sc.input_transcription.text
                    if sc and sc.model_turn:
                        for prt in sc.model_turn.parts or []:
                            if prt.inline_data and prt.inline_data.data:
                                out["audio"] += len(prt.inline_data.data)
                    if sc and sc.output_transcription and sc.output_transcription.text:
                        out["said"] += sc.output_transcription.text
                    if msg.tool_call:
                        for fc in msg.tool_call.function_calls:
                            out["tools"].append(fc.name)
                            out["latency"] = out["latency"] or round(time.time() - t_end, 2)
                            await sess.send_tool_response(function_responses=[T.FunctionResponse(
                                id=fc.id, name=fc.name, response={"status": "ok", "retryable": False, "message": "ok"})])
        feeder = asyncio.create_task(feed())
        try:
            await asyncio.wait_for(rx(), timeout=len(pcm) / 32000 + 6)
        except asyncio.TimeoutError:
            pass
        feeder.cancel()
    return out


def main():
    tmp = tempfile.mkdtemp(prefix="live-audio-")
    passed = 0
    for i, (words, want) in enumerate(CASES):
        p = os.path.join(tmp, f"c{i}.wav")
        synth(words, p)
        r = asyncio.run(run_case(p))
        acted = bool(r["tools"])
        spoke = r["audio"] > 24000 * 2 * 0.4            # more than 0.4 s of voice
        if spoke and not acted:                         # the session's voice gate decides whether it's heard
            from core.live import addressee
            g = asyncio.run(addressee.classify(r["heard"] or words, [], "", ""))
            spoke = g["class"] == "command" and g["confidence"] >= 0.5
            r["said"] = ("(played) " if spoke else "(gated) ") + r["said"]
        ok = acted if want == "act" else (not acted and not spoke)
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  want={want:6s} tools={r['tools']} latency_after_speech={r['latency']}s "
              f"voice={r['audio'] / 48000:.1f}s said={r['said'][:60]!r}  ← {words[:60]!r}")
    print(f"\n{passed}/{len(CASES)} passed")
    sys.exit(0 if passed == len(CASES) else 1)


if __name__ == "__main__":
    main()
