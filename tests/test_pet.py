"""Pet regressions; all preferences, chats and audio stay in temporary storage."""
import io
import sys
import tempfile
import threading
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
IMPORT_DIR = ROOT / "scratch" / "pet-test-import"
IMPORT_DIR.mkdir(parents=True, exist_ok=True)
with patch("utils.paths.get_data_dir", return_value=str(IMPORT_DIR)):
    from core.pet import PetError, PetManager


class PetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT / "scratch")
        self.addCleanup(self.tmp.cleanup)
        with patch("core.pet.get_data_dir", return_value=self.tmp.name):
            self.pet = PetManager()

    def test_first_show_requires_choice_and_settings_survive_reload(self):
        self.assertTrue(self.pet.show()["need_character"])
        with self.assertRaises(PetError):
            self.pet.set_character("unknown")
        self.pet.set_character("tempo")
        with patch("core.pet.get_data_dir", return_value=self.tmp.name):
            self.assertEqual(PetManager().state["character"], "tempo")

    def test_concurrent_preference_saves_are_atomic(self):
        failures = []
        def save():
            try:
                for _ in range(20):
                    self.pet.save()
            except Exception as error:
                failures.append(error)
        threads = [threading.Thread(target=save) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])

    def test_immediate_speech_is_recorded_and_silence_ends_recording(self):
        import numpy as np
        blocks = [np.full((1600, 1), 6000, dtype=np.int16)] * 4
        blocks += [np.zeros((1600, 1), dtype=np.int16)] * 15
        stream = Mock()
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        stream.read.side_effect = [(block, False) for block in blocks]
        with patch("sounddevice.InputStream", return_value=stream):
            audio = self.pet._record()
        with wave.open(io.BytesIO(audio)) as wav:
            self.assertEqual(wav.getframerate(), 16000)
            self.assertEqual(wav.getnchannels(), 1)
            self.assertGreater(wav.getnframes(), 16000)

    def test_listen_cleanup_and_fallback_errors(self):
        self.pet.level = 0.8
        with patch.object(self.pet, "_record", side_effect=RuntimeError("device missing")):
            with self.assertRaisesRegex(PetError, "microphone"):
                self.pet.listen()
        self.assertEqual(self.pet.level, 0)
        self.assertFalse(self.pet._listening)
        with patch.object(self.pet, "_record", return_value=b"wav"), \
             patch.object(self.pet, "_transcribe_gemini", side_effect=RuntimeError("offline")), \
             patch.object(self.pet, "_transcribe_windows", side_effect=RuntimeError("no language")):
            with self.assertRaisesRegex(PetError, "transcribe"):
                self.pet.listen()
        with patch.object(self.pet, "_record", return_value=b"wav"), \
             patch.object(self.pet, "_transcribe_gemini", return_value="Hello Echo"):
            self.assertEqual(self.pet.listen(), {"text": "Hello Echo", "heard": True})

    def test_second_listener_is_rejected(self):
        self.pet._listen_lock.acquire()
        try:
            with self.assertRaisesRegex(PetError, "Already listening"):
                self.pet.listen()
        finally:
            self.pet._listen_lock.release()

    def test_hide_stops_recording_and_clears_visibility(self):
        self.pet.state["visible"] = True
        self.pet.hide()
        self.assertTrue(self.pet._stop_listen.is_set())
        self.assertFalse(self.pet.public()["wanted"])

    def test_chat_reuse_expiry_and_new_conversation(self):
        from core import chat_store
        with patch.object(chat_store, "_chats_dir", return_value=self.tmp.name):
            first = self.pet.chat_id()
            self.assertEqual(first, self.pet.chat_id())
            self.pet.state["chat_at"] = 0
            second = self.pet.chat_id()
            self.assertNotEqual(first, second)
            self.assertNotEqual(second, self.pet.chat_id(new=True))

    def test_pet_socket_uses_shared_orchestrator_and_saves_voice_metadata(self):
        from fastapi.testclient import TestClient
        from core import chat_store, web_server
        orchestrator = SimpleNamespace(brain=Mock(), voice=SimpleNamespace(speak=AsyncMock()),
                                       _process_message=AsyncMock(return_value="Hello from the shared agent"))
        with patch.object(chat_store, "_chats_dir", return_value=self.tmp.name), \
             patch.object(web_server, "_orchestrator", orchestrator), \
             patch.object(web_server, "_use_chat_context"), \
             patch("core.pet.pet", self.pet):
            client = TestClient(web_server.app)
            cid = client.post("/api/pet/chat", json={}).json()["chat_id"]
            with client.websocket_connect("/ws/chat?client=pet") as socket:
                socket.receive_json()  # connection greeting
                socket.send_json({"type": "user", "content": "Hello Echo", "voice": True, "chat_id": cid})
                while True:
                    msg = socket.receive_json()
                    if msg["type"] == "reply":
                        break
                self.assertEqual(msg["content"], "Hello from the shared agent")
            messages = chat_store.get_chat(cid)["messages"]
            self.assertEqual([m["role"] for m in messages], ["user", "assistant"])
            self.assertEqual(messages[0]["meta"], {"pet": True, "voice": True})
            self.assertEqual(messages[1]["meta"], {"pet": True})
            orchestrator._process_message.assert_awaited_once()
            orchestrator.voice.speak.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
