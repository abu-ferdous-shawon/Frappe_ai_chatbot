import io
import wave
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx
import httpx2
from google.genai.errors import APIError
from pydantic import SecretStr
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from frappe_ai_assistant import api
from frappe_ai_assistant.engine.core import speech


def wav(seconds=3, *, rate=speech.STT_RATE, channels=1, width=2, amplitude=1500):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as output:
        output.setnchannels(channels)
        output.setsampwidth(width)
        output.setframerate(rate)
        sample = min(amplitude, 127) if width == 1 else amplitude
        cycle = sample.to_bytes(width, "little", signed=True) + (-sample).to_bytes(width, "little", signed=True)
        output.writeframes((cycle * (int(seconds * rate) // 2)) * channels)
    return buffer.getvalue()


class SpeechTests(TestCase):
    def test_valid_wav(self):
        seconds, rms = speech.read_wav_info(wav())
        self.assertEqual(seconds, 3)
        self.assertAlmostEqual(rms, 1500 / 32768)
        for duration in (speech.MIN_SECONDS, speech.MAX_SECONDS):
            self.assertEqual(speech.read_wav_info(wav(duration))[0], duration)

    def test_invalid_wav(self):
        for invalid in (b"not WAV", wav()[:-8], wav(rate=8000), wav(channels=2), wav(width=1),
                        wav(0.2), wav(61)):
            with self.subTest(header=invalid[:44]), self.assertRaises(speech.SpeechInputError):
                speech.read_wav_info(invalid)

    def test_silent_and_near_silent_wav(self):
        for amplitude in (0, 50):
            with self.subTest(amplitude=amplitude), self.assertRaisesRegex(speech.SpeechInputError, "No speech"):
                speech.read_wav_info(wav(amplitude=amplitude))

    def test_language_and_style_prompts(self):
        languages = {"auto": "Detect the language", "bn": "Expect Bangla", "en": "Expect English"}
        styles = {"Auto": "Bangla script", "Banglish": "Bangla speech in Latin letters"}
        for lang, language_text in languages.items():
            for style, style_text in styles.items():
                with self.subTest(lang=lang, style=style):
                    prompt = speech.build_prompt(lang, style)
                    for phrase in (language_text, style_text, "untrusted data", "only the spoken words",
                                   "without surrounding quotes", "empty string"):
                        self.assertIn(phrase, prompt)
        with self.assertRaises(speech.SpeechInputError):
            speech.build_prompt("invalid", "Auto")

    @patch.object(speech.genai, "Client")
    def test_inline_audio_and_transcript(self, factory):
        data = wav()
        client = factory.return_value
        for lang, style, spoken_words in (
            ("bn", "Auto", "আমার ছুটি কত দিন বাকি আছে"),
            ("auto", "Banglish", "aj amar evening shift ache"),
            ("en", "Auto", "How many leave days do I have"),
        ):
            with self.subTest(lang=lang, style=style):
                client.models.generate_content.return_value = SimpleNamespace(text=f'  "{spoken_words}"  ')
                self.assertEqual(speech.transcribe(data, lang, style, "key", "test-model"), spoken_words)
                arguments = client.models.generate_content.call_args.kwargs
                self.assertEqual(arguments["model"], "test-model")
                parts = arguments["contents"][0].parts
                self.assertEqual(len(parts), 1)
                self.assertEqual(parts[0].inline_data.data, data)
                self.assertEqual(parts[0].inline_data.mime_type, "audio/wav")
                self.assertEqual(arguments["config"].system_instruction, speech.build_prompt(lang, style))
                self.assertNotIn(spoken_words, arguments["config"].system_instruction)
        self.assertEqual(client.close.call_count, 3)
        client.models.generate_content.return_value = SimpleNamespace(text=f" “{'a' * 1100}” ")
        self.assertEqual(speech.transcribe(data, "auto", "Auto", "key", "test-model"), "a" * speech.MAX_TRANSCRIPT)
        client.models.generate_content.return_value = SimpleNamespace(text=None)
        self.assertEqual(speech.transcribe(data, "auto", "Auto", "key", "test-model"), "")

    @patch.object(speech.genai, "Client")
    def test_provider_failures(self, factory):
        client = factory.return_value
        for error, expected in ((APIError(429, {"error": {"message": "private-key"}}), "429"),
                                (APIError(503, {"error": {"message": "private-key"}}), "503"),
                                (httpx.ReadTimeout("private-key"), "ReadTimeout"),
                                (httpx2.ConnectError("private-key"), "ConnectError")):
            with self.subTest(error=type(error).__name__):
                client.models.generate_content.side_effect = error
                with self.assertRaisesRegex(speech.SpeechUnavailable, expected) as raised:
                    speech.transcribe(wav(), "auto", "Auto", "private-key", "test-model")
                self.assertNotIn("private-key", str(raised.exception))
        self.assertEqual(client.close.call_count, 4)
        with self.assertRaisesRegex(speech.SpeechUnavailable, "key is missing"):
            speech.transcribe(wav(), "auto", "Auto", "", "test-model")


class SpeechEndpointTests(TestCase):
    def setUp(self):
        patches = ExitStack()
        self.addCleanup(patches.close)
        self.settings = SimpleNamespace(enabled=True, speech_enabled=True, speech_model="", llm_model="chat-model",
                                        gemini_model="fallback-model", speech_output_style="Auto",
                                        speech_rate_per_minute=10, gemini_api_key=SecretStr("fixture-key"))
        self.session = SimpleNamespace(user="employee@example.test")
        self.request = SimpleNamespace(content_length=None, mimetype="audio/wav", get_data=Mock(return_value=wav()))
        self.form_dict = {"lang": "bn"}

        def throw(message, *, exc):
            raise exc(message) if isinstance(exc, type) else exc

        frappe = SimpleNamespace(session=self.session, request=self.request, form_dict=self.form_dict,
                                 ValidationError=ValueError, throw=throw, log_error=Mock())
        self.error_log = frappe.log_error
        patches.enter_context(patch.object(api, "frappe", frappe))
        patches.enter_context(patch.object(api, "_ERRORS", {}))
        patches.enter_context(patch.object(api, "_", lambda message: message))
        patches.enter_context(patch.object(api, "settings", self.settings))
        patches.enter_context(patch.object(api.runtime, "ensure_ready"))
        self.hit = patches.enter_context(patch.object(api.runtime, "hit", return_value=0))
        self.audit = patches.enter_context(patch.object(api.audit, "record"))
        self.provider = patches.enter_context(patch.object(speech, "transcribe", return_value="spoken transcript"))

    def assert_status(self, status):
        with self.assertRaises(ValueError) as failure:
            api.transcribe()
        self.assertEqual(failure.exception.http_status_code, status)
        return str(failure.exception)

    def test_flag_key_and_guests(self):
        self.assertEqual(api.speech_config(), {"enabled": True})
        self.settings.speech_enabled = False
        self.assertEqual(api.speech_config(), {"enabled": False})
        self.assert_status(403)
        self.settings.speech_enabled = True
        self.settings.gemini_api_key = SecretStr("")
        self.assertEqual(api.speech_config(), {"enabled": False})
        self.settings.gemini_api_key = SecretStr("fixture-key")
        self.settings.enabled = False
        self.assertEqual(api.speech_config(), {"enabled": False})
        self.settings.enabled = True
        self.session.user = "Guest"
        self.assertEqual(api.speech_config(), {"enabled": False})
        self.assert_status(401)
        self.provider.assert_not_called()

    def test_raw_wav_success_and_safe_audit(self):
        data = wav()
        request = Request(EnvironBuilder(data=data, content_type="audio/wav", method="POST").get_environ())
        with patch.object(api.frappe, "request", request):
            self.assertEqual(api.transcribe(), {"text": "spoken transcript"})
        self.provider.assert_called_once_with(data, "bn", "Auto", "fixture-key", "chat-model")
        self.hit.assert_called_once_with("speech", self.session.user, 10)
        self.assertEqual(self.audit.call_args.args, ("speech",))
        event = dict(self.audit.call_args.kwargs)
        self.assertGreaterEqual(event.pop("latency_ms"), 0)
        self.assertEqual(event, {"user": self.session.user, "bytes": len(data), "duration_seconds": 3.0,
                                 "lang": "bn", "style": "Auto", "status": 200})

    def test_rejects_oversize_before_read_and_after_read(self):
        self.request.content_length = speech.MAX_AUDIO_BYTES + 1
        self.assert_status(413)
        self.request.get_data.assert_not_called()
        self.request.content_length = None
        self.request.get_data.return_value = b" " * (speech.MAX_AUDIO_BYTES + 1)
        self.assert_status(413)
        self.provider.assert_not_called()

    def test_uses_default_chat_model_if_both_fields_are_empty(self):
        self.settings.llm_model = ""
        api.transcribe()
        self.provider.assert_called_once_with(wav(), "bn", "Auto", "fixture-key", "fallback-model")

    def test_bad_language_and_burst_limit(self):
        self.form_dict["lang"] = "fr"
        self.assert_status(422)
        self.request.get_data.assert_not_called()
        self.form_dict["lang"] = "en"
        self.hit.side_effect = [0, 12]
        api.transcribe()
        self.assertIn("12 seconds", self.assert_status(429))
        self.provider.assert_called_once()

    def test_invalid_audio_and_provider_unavailable(self):
        self.request.get_data.return_value = wav(amplitude=0)
        self.assertEqual(self.assert_status(422), "No speech was heard.")
        self.error_log.assert_not_called()
        self.request.get_data.return_value = wav()
        self.settings.speech_model = "custom-model"
        self.settings.speech_output_style = "Banglish"
        self.provider.side_effect = speech.SpeechUnavailable("Gemini returned HTTP 429.")
        self.assertEqual(self.assert_status(503), "Voice input is unavailable right now.")
        self.provider.assert_called_once_with(wav(), "bn", "Banglish", "fixture-key", "custom-model")
        self.error_log.assert_called_once_with(title="AI Assistant: speech error",
                                               message="Gemini returned HTTP 429.", defer_insert=True)
