"""Pruebas unitarias offline para validar todos los módulos del bot."""

import calendar
import html
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

import requests

import main
from src import ai_generator, config, image_extractor, linkedin_client, news_fetcher, storage, telegram_notifier


class TestConfig(unittest.TestCase):
    """Pruebas para la carga y validación de variables de entorno."""

    def test_load_environment_preserves_existing_env_vars(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_file = Path(tmp_dir) / ".env"
            env_file.write_text("GEMINI_MODEL=desde-archivo\nEXTRA_VAR=valor-nuevo\n", encoding="utf-8")
            with patch.dict(os.environ, {"GEMINI_MODEL": "desde-sistema"}, clear=True):
                config.load_environment(dotenv_path=env_file)
                self.assertEqual(os.environ.get("GEMINI_MODEL"), "desde-sistema")
                self.assertEqual(os.environ.get("EXTRA_VAR"), "valor-nuevo")

    def test_load_config_defaults_and_validation(self):
        with patch.dict(os.environ, {}, clear=True):
            cfg = config.load_config()
            self.assertEqual(cfg.gemini_model, "gemini-3.5-flash")
            self.assertEqual(cfg.linkedin_api_version, "202601")
            self.assertEqual(cfg.published_news_file, Path("data/published_news.json"))
            self.assertEqual(
                config.validate_required_config(cfg),
                ["GEMINI_API_KEY", "LINKEDIN_ACCESS_TOKEN", "LINKEDIN_ORG_ID"],
            )

        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "g-key",
                "LINKEDIN_ACCESS_TOKEN": "li-token",
                "LINKEDIN_ORG_ID": "12345",
            },
            clear=True,
        ):
            cfg = config.load_config()
            self.assertEqual(config.validate_required_config(cfg), [])

    def test_load_config_whitespace_only_optional_vars_fallback_to_defaults(self):
        """Verifica que variables opcionales con solo espacios usen los valores por defecto."""
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "g-key",
                "LINKEDIN_ACCESS_TOKEN": "li-token",
                "LINKEDIN_ORG_ID": "12345",
                "GEMINI_MODEL": "   ",
                "LINKEDIN_API_VERSION": " \t ",
                "PUBLISHED_NEWS_FILE": "   ",
            },
            clear=True,
        ):
            cfg = config.load_config()
            self.assertEqual(cfg.gemini_model, "gemini-3.5-flash")
            self.assertEqual(cfg.linkedin_api_version, "202601")
            self.assertEqual(cfg.published_news_file, Path("data/published_news.json"))
            self.assertEqual(config.validate_required_config(cfg), [])

    def test_validate_required_config_rejects_invalid_org_id_and_api_version(self):
        """Comprueba que la validación inicial rechace formatos inválidos de LinkedIn."""
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "g-key",
                "LINKEDIN_ACCESS_TOKEN": "li-token",
                "LINKEDIN_ORG_ID": "urn:li:organization:123",
                "LINKEDIN_API_VERSION": "2026-01",
            },
            clear=True,
        ):
            cfg = config.load_config()
            errors = config.validate_required_config(cfg)
            self.assertEqual(len(errors), 2)
            self.assertTrue(any("LINKEDIN_ORG_ID" in err for err in errors))
            self.assertTrue(any("LINKEDIN_API_VERSION" in err for err in errors))


class TestStorage(unittest.TestCase):
    """Pruebas para la normalización de URLs y persistencia del historial."""

    def test_normalize_news_url_strips_tracking_and_normalizes_host(self):
        raw = " HTTPS://Example.COM/agua/noticia/?utm_source=x&fbclid=1&id=42&gclid=9#sec "
        self.assertEqual(
            storage.normalize_news_url(raw),
            "https://example.com/agua/noticia?id=42",
        )
        self.assertEqual(storage.normalize_news_url("https://example.com"), "https://example.com/")

    def test_load_and_save_published_news_with_limit(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_file = Path(tmp_dir) / "data" / "published_news.json"
            with patch.dict(os.environ, {"PUBLISHED_NEWS_FILE": str(state_file)}, clear=True):
                self.assertEqual(storage.load_published_news(), [])

                urls = [f"https://example.com/news/{i:03d}" for i in range(510)]
                self.assertTrue(storage.save_published_news(urls))
                self.assertTrue(state_file.exists())

                saved_payload = json.loads(state_file.read_text(encoding="utf-8"))
                self.assertEqual(len(saved_payload["published_urls"]), 500)
                loaded = storage.load_published_news()
                self.assertIsInstance(loaded, list)
                self.assertEqual(len(loaded), 500)
                self.assertIn("https://example.com/news/509", loaded)
                self.assertNotIn("https://example.com/news/000", loaded)

    def test_save_published_news_retains_chronological_order_over_alphabetical(self):
        """Asegura que al llegar a 500 URLs se conserve la más reciente sin importar el dominio."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_file = Path(tmp_dir) / "data" / "published_news.json"
            initial_urls = [f"https://www.waterworld.com/article-{i:03d}" for i in range(500)]
            self.assertTrue(storage.save_published_news(initial_urls, file_path=state_file))

            loaded = storage.load_published_news(file_path=state_file)
            self.assertIsNotNone(loaded)
            nasa_url = "https://earthobservatory.nasa.gov/blogs/new-water-article"
            loaded.append(nasa_url)
            self.assertTrue(storage.save_published_news(loaded, file_path=state_file))

            reloaded = storage.load_published_news(file_path=state_file)
            self.assertEqual(len(reloaded), 500)
            self.assertIn(nasa_url, reloaded)
            self.assertEqual(reloaded[-1], nasa_url)
            self.assertNotIn("https://www.waterworld.com/article-000", reloaded)

    def test_load_published_news_handles_corrupt_json(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_file = Path(tmp_dir) / "broken.json"
            state_file.write_text("{json invalido", encoding="utf-8")
            self.assertIsNone(storage.load_published_news(file_path=state_file))

    def test_load_published_news_handles_non_dict_json(self):
        """Comprueba que un JSON válido sin objeto raíz devuelva None de forma segura."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            for raw_json in ("[]", "null", '"texto"', "123"):
                state_file = Path(tmp_dir) / "non_dict.json"
                state_file.write_text(raw_json, encoding="utf-8")
                self.assertIsNone(storage.load_published_news(file_path=state_file))


class TestImageExtractor(unittest.TestCase):
    """Pruebas para detección, limpieza y extracción de imágenes de noticias."""

    def test_cropped_detection_and_url_cleaning(self):
        wp_thumb = "https://cdn.example.com/photo-300x200.jpg?w=300&fit=crop&id=7"
        self.assertTrue(image_extractor._is_cropped_or_thumbnail_url(wp_thumb))
        self.assertEqual(
            image_extractor._clean_image_url_to_original(wp_thumb),
            "https://cdn.example.com/photo.jpg?id=7",
        )
        full_url = "https://cdn.example.com/photo.jpg?w=1200"
        self.assertFalse(image_extractor._is_cropped_or_thumbnail_url(full_url))

    def test_parse_best_srcset_and_valid_image_filter(self):
        srcset = "https://ex.com/sm.jpg 400w, https://ex.com/lg.jpg 1600w, https://ex.com/md.jpg 800w"
        self.assertEqual(image_extractor._parse_best_srcset_url(srcset), "https://ex.com/lg.jpg")
        self.assertFalse(image_extractor._is_valid_article_image("https://ex.com/logo.png"))
        self.assertFalse(image_extractor._is_valid_article_image("https://ex.com/img.svg"))
        self.assertTrue(image_extractor._is_valid_article_image("https://ex.com/hero.jpg"))

    def test_image_meta_parser_prioritizes_og_image_over_content_img(self):
        html_doc = """
        <html><head>
            <meta name="twitter:image" content="https://ex.com/tw.jpg">
            <meta property="og:image" content="https://ex.com/og.jpg">
        </head><body>
            <img src="https://ex.com/body.jpg" width="800" height="600">
        </body></html>
        """
        parser = image_extractor._ImageMetaParser()
        parser.feed(html_doc)
        self.assertEqual(parser.image_url, "https://ex.com/og.jpg")

    def test_get_news_image_url_prefers_full_page_image_over_cropped_rss(self):
        entry = {
            "media_content": [{"url": "https://ex.com/thumb-300x200.jpg", "medium": "image"}],
        }
        with patch.object(
            image_extractor,
            "_fetch_page_image",
            return_value="https://ex.com/original-full.jpg",
        ):
            result = image_extractor.get_news_image_url(entry, "https://ex.com/articulo")
        self.assertEqual(result, "https://ex.com/original-full.jpg")

    def test_download_best_image_tries_cleaned_original_and_checks_content_type(self):
        not_image_resp = MagicMock(headers={"Content-Type": "text/html"}, content=b"<html></html>")
        not_image_resp.raise_for_status = MagicMock()
        image_resp = MagicMock(headers={"Content-Type": "image/jpeg; charset=binary"}, content=b"JPGDATA")
        image_resp.raise_for_status = MagicMock()

        with patch.object(image_extractor.requests, "get", side_effect=[not_image_resp, image_resp]) as mock_get:
            data, ctype = image_extractor.download_best_image("https://ex.com/pic-300x200.jpg")

        self.assertEqual(data, b"JPGDATA")
        self.assertEqual(ctype, "image/jpeg")
        self.assertEqual(mock_get.call_args_list[0].args[0], "https://ex.com/pic.jpg")
        self.assertEqual(mock_get.call_args_list[1].args[0], "https://ex.com/pic-300x200.jpg")


class TestNewsFetcher(unittest.TestCase):
    """Pruebas para la lectura de feeds RSS y selección de noticias."""

    def test_fetch_latest_news_uses_timeout_headers_and_updated_parsed_fallback(self):
        older_time = time.gmtime(calendar.timegm((2026, 11, 1, 10, 0, 0, 0, 0, 0)))
        newer_time = time.gmtime(calendar.timegm((2026, 12, 1, 10, 0, 0, 0, 0, 0)))

        mock_resp = MagicMock(content=b"<rss></rss>")
        mock_resp.raise_for_status = MagicMock()

        parsed_feed = MagicMock(
            entries=[
                {
                    "title": "Ya publicada",
                    "link": "https://ex.com/published?utm_source=rss",
                    "published_parsed": newer_time,
                    "summary": "old",
                },
                {
                    "title": "Noticia Atom reciente",
                    "link": "https://ex.com/new-atom",
                    "published_parsed": None,
                    "updated_parsed": newer_time,
                    "summary": "Resumen reciente",
                },
                {
                    "title": "Noticia antigua",
                    "link": "https://ex.com/older",
                    "published_parsed": older_time,
                    "summary": "Resumen antiguo",
                },
            ]
        )

        with (
            patch.object(news_fetcher, "RSS_FEEDS", ["https://feed-fail.test/rss", "https://feed-ok.test/rss"]),
            patch.object(
                news_fetcher.requests,
                "get",
                side_effect=[requests.RequestException("timeout"), mock_resp],
            ) as mock_get,
            patch.object(news_fetcher.feedparser, "parse", return_value=parsed_feed),
            patch.object(news_fetcher, "get_news_image_url", return_value="https://ex.com/hero.jpg"),
        ):
            title, link, summary, image_url = news_fetcher.fetch_latest_news({"https://ex.com/published"})

        self.assertEqual(title, "Noticia Atom reciente")
        self.assertEqual(link, "https://ex.com/new-atom")
        self.assertEqual(summary, "Resumen reciente")
        self.assertEqual(image_url, "https://ex.com/hero.jpg")
        for call in mock_get.call_args_list:
            self.assertEqual(call.kwargs["timeout"], 15)
            self.assertEqual(call.kwargs["headers"], config.DEFAULT_HTTP_HEADERS)


class TestAiGenerator(unittest.TestCase):
    """Pruebas para la generación de publicaciones con Google Gemini."""

    def test_generate_post_with_gemini_success_and_error(self):
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = MagicMock(text="  Post generado para SOINNTECH  ")

        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "secret-key", "GEMINI_MODEL": "gemini-3.5-flash"},
            clear=True,
        ):
            with patch.object(ai_generator.genai, "Client", return_value=mock_client) as mock_cls:
                result = ai_generator.generate_post_with_gemini("Título", "Resumen")

        self.assertEqual(result, "Post generado para SOINNTECH")
        mock_cls.assert_called_once_with(api_key="secret-key")
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        self.assertEqual(call_kwargs["model"], "gemini-3.5-flash")
        self.assertIn("SOINNTECH", call_kwargs["contents"])

        with patch.object(ai_generator.genai, "Client", side_effect=RuntimeError("API caída")):
            self.assertIsNone(ai_generator.generate_post_with_gemini("Título", "Resumen", api_key="k", model="m"))


class TestLinkedInClient(unittest.TestCase):
    """Pruebas para subida de imágenes y publicación en LinkedIn."""

    def test_upload_image_to_linkedin_success(self):
        reg_resp = MagicMock()
        reg_resp.raise_for_status = MagicMock()
        reg_resp.json.return_value = {
            "value": {
                "asset": "urn:li:digitalmediaAsset:999",
                "uploadMechanism": {
                    "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest": {
                        "uploadUrl": "https://upload.linkedin.test/put"
                    }
                },
            }
        }
        put_resp = MagicMock()
        put_resp.raise_for_status = MagicMock()

        with (
            patch.object(linkedin_client, "download_best_image", return_value=(b"PNG", "image/png")),
            patch.object(linkedin_client.requests, "post", return_value=reg_resp),
            patch.object(linkedin_client.requests, "put", return_value=put_resp),
        ):
            asset = linkedin_client.upload_image_to_linkedin(
                "https://ex.com/img.png",
                access_token="tok",
                org_id="12345",
                api_version="202601",
            )

        self.assertEqual(asset, "urn:li:digitalmediaAsset:999")

    def test_post_to_linkedin_page_201_variants_and_errors(self):
        base_env = {
            "LINKEDIN_ACCESS_TOKEN": "tok",
            "LINKEDIN_ORG_ID": "12345",
            "LINKEDIN_API_VERSION": "202601",
        }
        with patch.dict(os.environ, base_env, clear=True):
            resp_header = MagicMock(status_code=201, headers={"x-restli-id": "urn:li:ugcPost:111"})
            with patch.object(linkedin_client.requests, "post", return_value=resp_header):
                self.assertEqual(
                    linkedin_client.post_to_linkedin_page("Texto", "https://ex.com/1"),
                    "https://www.linkedin.com/feed/update/urn:li:ugcPost:111",
                )

            resp_json_id = MagicMock(status_code=201, headers={})
            resp_json_id.json.return_value = {"id": "urn:li:ugcPost:222"}
            with patch.object(linkedin_client.requests, "post", return_value=resp_json_id):
                self.assertEqual(
                    linkedin_client.post_to_linkedin_page("Texto", "https://ex.com/2"),
                    "https://www.linkedin.com/feed/update/urn:li:ugcPost:222",
                )

            resp_no_id = MagicMock(status_code=201, headers={})
            resp_no_id.json.return_value = {}
            with patch.object(linkedin_client.requests, "post", return_value=resp_no_id):
                res = linkedin_client.post_to_linkedin_page("Texto", "https://ex.com/3")
                self.assertTrue(res)
                self.assertEqual(res, linkedin_client.PUBLISHED_WITHOUT_ID)

            resp_401 = MagicMock(status_code=401, text="UNAUTHORIZED")
            with patch.object(linkedin_client.requests, "post", return_value=resp_401):
                self.assertIsNone(linkedin_client.post_to_linkedin_page("Texto", "https://ex.com/4"))

    def test_post_to_linkedin_page_validates_org_id_and_version(self):
        self.assertIsNone(
            linkedin_client.post_to_linkedin_page(
                "Texto",
                "https://ex.com/1",
                access_token="tok",
                org_id="abc",
                api_version="202601",
            )
        )
        self.assertIsNone(
            linkedin_client.post_to_linkedin_page(
                "Texto",
                "https://ex.com/1",
                access_token="tok",
                org_id="123",
                api_version="2026",
            )
        )


class TestTelegramNotifier(unittest.TestCase):
    """Pruebas para notificaciones HTML seguras en Telegram."""

    def test_notify_telegram_escapes_html_and_truncates_within_4096(self):
        mock_resp = MagicMock(status_code=200)
        long_content = ("Agua <potable> & sensores *_`[]`_* " * 250).strip()

        with (
            patch.dict(
                os.environ,
                {"TELEGRAM_BOT_TOKEN": "bot123", "TELEGRAM_CHAT_ID": "999"},
                clear=True,
            ),
            patch.object(telegram_notifier.requests, "post", return_value=mock_resp) as mock_post,
        ):
            ok = telegram_notifier.notify_telegram(
                news_title="Título <especial> & único",
                linkedin_post_url="https://www.linkedin.com/feed/update/123?a=1&b=2",
                post_content=long_content,
            )

        self.assertTrue(ok)
        payload = mock_post.call_args.kwargs["json"]
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertLessEqual(len(payload["text"]), 4096)
        self.assertIn(html.escape("Título <especial> & único", quote=True), payload["text"])
        self.assertIn("https://www.linkedin.com/feed/update/123?a=1&amp;b=2", payload["text"])
        self.assertNotIn("<especial>", payload["text"])

    def test_notify_telegram_skips_when_credentials_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(telegram_notifier.notify_telegram("Noticia"))

    def test_notify_telegram_respects_utf16_limit_with_non_bmp_emojis(self):
        """Comprueba que muchos emojis fuera del BMP no superen 4096 unidades UTF-16."""
        mock_resp = MagicMock(status_code=200)
        emoji_flood = "💧🌊🛰️" * 1500

        with (
            patch.dict(
                os.environ,
                {"TELEGRAM_BOT_TOKEN": "bot123", "TELEGRAM_CHAT_ID": "999"},
                clear=True,
            ),
            patch.object(telegram_notifier.requests, "post", return_value=mock_resp) as mock_post,
        ):
            ok = telegram_notifier.notify_telegram(
                news_title="💧" * 400,
                linkedin_post_url="https://www.linkedin.com/feed/update/123",
                post_content=emoji_flood,
            )

        self.assertTrue(ok)
        text = mock_post.call_args.kwargs["json"]["text"]
        utf16_units = len(text.encode("utf-16-le")) // 2
        self.assertLessEqual(len(text), 4096)
        self.assertLessEqual(utf16_units, 4096)
        self.assertIn("Ver publicación en LinkedIn</a>", text)


class TestMainEntrypoint(unittest.TestCase):
    """Pruebas del flujo principal en main.py."""

    def test_main_returns_1_when_required_env_missing(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(main.main(), 1)

    def test_main_returns_1_on_invalid_linkedin_config_before_rss_or_gemini(self):
        """Verifica que main falle antes de consultar RSS o Gemini si LinkedIn es inválido."""
        invalid_cases = [
            {
                "GEMINI_API_KEY": "g",
                "LINKEDIN_ACCESS_TOKEN": "l",
                "LINKEDIN_ORG_ID": "not-digits",
            },
            {
                "GEMINI_API_KEY": "g",
                "LINKEDIN_ACCESS_TOKEN": "l",
                "LINKEDIN_ORG_ID": "123",
                "LINKEDIN_API_VERSION": "2026",
            },
        ]
        for env in invalid_cases:
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(main, "fetch_latest_news") as mock_fetch,
                patch.object(main, "generate_post_with_gemini") as mock_gemini,
            ):
                self.assertEqual(main.main(), 1)
                mock_fetch.assert_not_called()
                mock_gemini.assert_not_called()

    def test_main_returns_0_when_no_unpublished_news(self):
        env = {
            "GEMINI_API_KEY": "g",
            "LINKEDIN_ACCESS_TOKEN": "l",
            "LINKEDIN_ORG_ID": "123",
        }
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(main, "load_published_news", return_value=[]),
            patch.object(main, "fetch_latest_news", return_value=(None, None, None, None)),
        ):
            self.assertEqual(main.main(), 0)

    def test_main_saves_url_even_when_linkedin_201_has_no_id(self):
        env = {
            "GEMINI_API_KEY": "g",
            "LINKEDIN_ACCESS_TOKEN": "l",
            "LINKEDIN_ORG_ID": "123",
        }
        published = []
        with (
            patch.dict(os.environ, env, clear=True),
            patch.object(main, "load_published_news", return_value=published),
            patch.object(
                main,
                "fetch_latest_news",
                return_value=("Noticia", "https://ex.com/news?utm_source=test", "Resumen", None),
            ),
            patch.object(main, "generate_post_with_gemini", return_value="Contenido generado"),
            patch.object(
                main,
                "post_to_linkedin_page",
                return_value=linkedin_client.PUBLISHED_WITHOUT_ID,
            ),
            patch.object(main, "save_published_news", return_value=True) as mock_save,
            patch.object(main, "notify_telegram", return_value=False) as mock_notify,
        ):
            exit_code = main.main()

        self.assertEqual(exit_code, 0)
        self.assertIn("https://ex.com/news", published)
        mock_save.assert_called_once_with(published)
        mock_notify.assert_called_once_with(
            "Noticia",
            linkedin_post_url="",
            post_content="Contenido generado",
        )


if __name__ == "__main__":
    unittest.main()
