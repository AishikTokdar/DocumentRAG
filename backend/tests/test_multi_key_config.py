import unittest
from app.config import parse_api_keys, AIProvider, get_settings, AI_PROVIDERS, PROVIDER_PRIORITY, DEFAULT_MODEL
from app.services.embedding_clients import GeminiEmbeddings, GroqEmbeddings

class TestMultiKeyAndGeminiDefaults(unittest.TestCase):
    def test_parse_api_keys(self):
        self.assertEqual(parse_api_keys("key1"), ["key1"])
        self.assertEqual(parse_api_keys("key1, key2, key3"), ["key1", "key2", "key3"])
        self.assertEqual(parse_api_keys("key1; key2  key3"), ["key1", "key2", "key3"])
        self.assertEqual(parse_api_keys("key1, key2, key1, key3"), ["key1", "key2", "key3"])
        self.assertEqual(parse_api_keys(""), [])
        self.assertEqual(parse_api_keys(None), [])

    def test_gemini_defaults(self):
        settings = get_settings()
        self.assertEqual(settings.default_model, DEFAULT_MODEL)
        self.assertEqual(settings.default_provider, "gemini")
        self.assertEqual(DEFAULT_MODEL, "gemini-4-hydrogen")
        self.assertEqual(PROVIDER_PRIORITY[0], "gemini")
        self.assertEqual(AI_PROVIDERS["gemini"].models[0], DEFAULT_MODEL)

    def test_embedding_multi_keys(self):
        gem_emb = GeminiEmbeddings(api_key=["key1", "key2"], model="gemini-embedding-001")
        self.assertEqual(gem_emb._keys, ["key1", "key2"])

    def test_paid_providers_cannot_be_reenabled_by_old_settings(self):
        import os
        from unittest.mock import patch
        from app.config import Settings, provider_is_allowed, get_all_provider_api_keys
        with patch.dict(os.environ, {"ALLOW_CREDIT_PROVIDERS": "true", "RETIRED_API_KEY": "test"}):
            provider = AIProvider("retired", "https://example.invalid", "RETIRED_API_KEY", ["retired-model"], access_tier="credits")
            self.assertEqual(get_all_provider_api_keys(provider.name, "custom"), [])
            self.assertFalse(provider_is_allowed(provider))
            settings = Settings(_env_file=None, default_provider=provider.name, default_model="retired-model")
            self.assertEqual(settings.default_provider, "gemini")
            self.assertEqual(settings.default_model, DEFAULT_MODEL)

    def test_catalogue_and_failover_remain_free_only(self):
        from app.config import provider_is_allowed
        from app.services.llm_service import LLMService
        from unittest.mock import patch
        self.assertEqual(set(AI_PROVIDERS), {"gemini", "groq", "openrouter"})
        self.assertTrue(all(provider_is_allowed(p) for p in AI_PROVIDERS.values()))
        self.assertTrue(all(m == "openrouter/free" or m.endswith(":free") for m in AI_PROVIDERS["openrouter"].models))
        with patch.object(LLMService, "_resolve_llm_api_keys", return_value=["fixture-key"]):
            service = LLMService()
            self.assertEqual(service._llm_attempt_sequence("paid/unknown"), [])
            attempts = service._llm_attempt_sequence(None)
        self.assertTrue(attempts)
        self.assertTrue(all(model in provider.models for provider, model in attempts))

    def test_llm_attempt_sequence_fallback(self):
        from unittest.mock import patch
        from app.services.llm_service import LLMService
        service = LLMService()
        with patch.object(service, "_resolve_llm_api_keys", return_value=["fixture-key"]):
            with patch.object(service.settings, "allow_cross_provider_failover", False):
                attempts = service._llm_attempt_sequence(DEFAULT_MODEL)
                self.assertEqual(attempts[0][1], DEFAULT_MODEL)
                self.assertEqual({provider.name for provider, _ in attempts}, {"gemini"})
            with patch.object(service.settings, "allow_cross_provider_failover", True):
                attempts = service._llm_attempt_sequence(DEFAULT_MODEL)
                self.assertEqual({provider.name for provider, _ in attempts}, set(AI_PROVIDERS))

    def test_openai_credentials_are_not_used_for_openrouter(self):
        import os
        from unittest.mock import patch
        from app.config import Settings, get_all_provider_api_keys

        provider = AIProvider("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", [])
        with patch.dict(os.environ, {"OPENAI_API_KEY": "unrelated", "OPENAI_API_BASE": "https://example.invalid"}, clear=True):
            settings = Settings(_env_file=None)
            with patch("app.config.get_settings", return_value=settings):
                self.assertIsNone(provider.api_key)
                self.assertEqual(get_all_provider_api_keys("openrouter"), [])
                self.assertEqual(settings.openrouter_api_base, "https://openrouter.ai/api/v1")

    def test_provider_allowlist_applies_even_with_configured_credentials(self):
        from unittest.mock import patch

        from app.config import Settings, get_all_provider_api_keys

        settings = Settings(_env_file=None, allowed_ai_providers="groq")
        with patch("app.config.get_settings", return_value=settings):
            self.assertEqual(get_all_provider_api_keys("gemini", "fixture-key"), [])
            self.assertIn("fixture-key", get_all_provider_api_keys("groq", "fixture-key"))

    def test_gemini_four_omits_sampling_and_bounds_reasoning(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from app.services.llm_service import LLMService
        service = LLMService()
        service.settings = SimpleNamespace(
            stream_usage_providers="", openrouter_api_base="https://example.invalid",
            temperature=0, max_tokens=800, llm_timeout_seconds=10,
        )
        with patch("app.services.llm_service.ChatOpenAI") as client:
            service._build_llm_with_key(AI_PROVIDERS["gemini"], "gemini-4-hydrogen", "fixture-key")
            self.assertIsNone(client.call_args.kwargs["temperature"])
            self.assertEqual(client.call_args.kwargs["reasoning_effort"], "low")
            service._build_llm_with_key(AI_PROVIDERS["gemini"], "gemini-3.8-flash", "fixture-key")
            self.assertIsNone(client.call_args.kwargs["temperature"])
            self.assertEqual(client.call_args.kwargs["reasoning_effort"], "low")
            service._build_llm_with_key(AI_PROVIDERS["groq"], "qwen/qwen3.8-27b", "fixture-key")
            self.assertEqual(client.call_args.kwargs["temperature"], 0)
            self.assertIsNone(client.call_args.kwargs["reasoning_effort"])

if __name__ == "__main__":
    unittest.main()
