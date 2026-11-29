"""Local statements: real HTTP shape, separate caches, resume and zero API spend."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fixture_store
import invented_profile
from door import cli, index, store
from door import local_embeddings as local
from test_door_index import fake_embedder


class FakeOpener:
    def __init__(self, payload=None, error=None):
        self.payload = payload
        self.error = error
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        if self.error:
            raise self.error
        return io.BytesIO(json.dumps(self.payload).encode())


class LocalClientTest(unittest.TestCase):
    def setUp(self):
        invented_profile.use_profile('[features]\nembeddings = "ollama"\n')
        self.addCleanup(invented_profile.restore)

    def test_document_and_bilingual_query_payloads_have_distinct_instructions(self):
        vectors = [[2.0] + [0.0] * 1023, [0.0, 3.0] + [0.0] * 1022]
        opener = FakeOpener(
            {"model": local.MODEL, "embeddings": vectors, "prompt_eval_count": 7}
        )
        with mock.patch.object(
            local.urllib.request, "build_opener", return_value=opener
        ) as build:
            actual, tokens = local.embed_local_texts(
                ["Invented English statement.", "Erfundener Satz."]
            )
            local.embed_local_texts(["Wider spacing?", "Mehr Abstand?"], query=True)
        self.assertEqual(tokens, 7)
        self.assertEqual(actual[0][0], 1)
        document, build_timeout = opener.requests[0]
        question, query_timeout = opener.requests[1]
        self.assertEqual(document.full_url, "http://127.0.0.1:11434/api/embed")
        self.assertEqual(
            json.loads(document.data)["input"],
            ["Invented English statement.", "Erfundener Satz."],
        )
        body = json.loads(question.data)
        self.assertEqual(
            body["input"],
            [
                f"Instruct: {local.QUERY_INSTRUCTION}\nQuery: {q}"
                for q in ["Wider spacing?", "Mehr Abstand?"]
            ],
        )
        self.assertFalse(body["truncate"])
        self.assertEqual(body["model"], local.MODEL)
        self.assertEqual((build_timeout, query_timeout), (120, 30))
        self.assertNotIn("Authorization", document.headers)
        self.assertEqual(build.call_args.args[0].proxies, {})

    def test_remote_credentialled_and_malformed_urls_are_refused_before_http(self):
        for url in [
            "https://127.0.0.1:11434",
            "http://example.org:11434",
            "http://localhost:11434",
            "http://user:pass@127.0.0.1:11434",
            "http://127.0.0.1:11434/private",
            "http://127.0.0.1:11434?token=example",
            "http://127.0.0.1:11434/#x",
            "http://127.0.0.1:0",
            "http://[invalid",
            3,
        ]:
            with (
                self.subTest(url=url),
                mock.patch.object(local.profile, "given", return_value={"url": url}),
                mock.patch.object(local.urllib.request, "build_opener") as build,
            ):
                with self.assertRaises(store.StoreError):
                    local.embed_local_texts(["Invented text"])
                build.assert_not_called()

    def test_invalid_vectors_and_usage_are_not_cached(self):
        valid = [[1.0] + [0.0] * 1023]
        payloads = [
            {},
            {"embeddings": []},
            {"embeddings": [[1.0] * 768]},
            {"embeddings": [[0.0] * 1024]},
            {"embeddings": [[float("nan")] * 1024]},
            {"embeddings": [[True] * 1024]},
            {"embeddings": valid, "model": "wrong"},
            {"embeddings": valid, "prompt_eval_count": -1},
            {"embeddings": valid, "prompt_eval_count": True},
        ]
        for payload in payloads:
            with (
                self.subTest(payload_kind=list(payload)),
                mock.patch.object(
                    local.urllib.request,
                    "build_opener",
                    return_value=FakeOpener(payload),
                ),
                self.assertRaises(store.StoreError),
            ):
                local.embed_local_texts(["Invented text"])

    def test_missing_model_oversized_input_and_offline_errors_are_explicit(self):
        for error, message in [
            (
                urllib.error.HTTPError("http://127.0.0.1", 404, "missing", {}, None),
                "ollama pull",
            ),
            (
                urllib.error.HTTPError("http://127.0.0.1", 400, "too long", {}, None),
                "no text was silently truncated",
            ),
            (urllib.error.URLError("offline"), "lexical search remains available"),
        ]:
            with (
                self.subTest(message=message),
                mock.patch.object(
                    local.urllib.request,
                    "build_opener",
                    return_value=FakeOpener(error=error),
                ),
                self.assertRaisesRegex(store.StoreError, message),
            ):
                local.embed_local_texts(["Invented text"])

    def test_http_redirect_is_never_followed(self):
        paths = []

        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):
                paths.append(self.path)
                self.send_response(307)
                self.send_header("Location", "/other")
                self.end_headers()

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with (
                mock.patch.object(
                    local,
                    "read_ollama_url",
                    return_value=f"http://127.0.0.1:{server.server_port}",
                ),
                self.assertRaisesRegex(store.StoreError, "HTTP 307"),
            ):
                local.embed_local_texts(["Invented text"])
            self.assertEqual(paths, ["/api/embed"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


class LocalIndexTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = fixture_store.build(Path(self.tmp.name) / "store")
        self.store = store.load_store(self.root)
        self.use("ollama")
        self.addCleanup(invented_profile.restore)

    def use(self, provider):
        invented_profile.use_profile(f'[features]\nembeddings = "{provider}"\n')

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["--store", str(self.root), *args])
        return code, out.getvalue(), err.getvalue()

    def test_local_build_refresh_and_model_switch_keep_separate_vector_caches(self):
        self.use("openai")
        index.refresh(self.root, self.store, embedder=fake_embedder)
        original_hash = index.text_hash("Invented text")
        self.assertEqual(
            original_hash,
            hashlib.sha256(f"{index.MODEL}\n1024\nInvented text".encode()).hexdigest(),
        )
        self.use("ollama")
        self.assertFalse(index.status(self.root, self.store)["fresh"])
        self.assertNotEqual(original_hash, index.text_hash("Invented text"))
        with mock.patch.object(
            index, "openai_embedder", side_effect=AssertionError("no remote fallback")
        ):
            done = index.refresh(self.root, self.store, embedder=fake_embedder)
        self.assertEqual(done.embedded, len(self.store.statements))
        self.assertEqual(done.spend_usd, 0)
        report = index.status(self.root, self.store)
        self.assertEqual(report["model"], local.MODEL)
        self.assertEqual(report["provider"], "ollama")
        self.assertGreater(report["local_input_tokens"], 0)
        with index.connect(self.root) as conn:
            self.assertEqual(
                {r[0] for r in conn.execute("SELECT DISTINCT model FROM vectors")},
                {index.MODEL, local.MODEL},
            )
        for provider in ["openai", "ollama"]:
            self.use(provider)
            unused = mock.Mock(side_effect=AssertionError("must reuse"))
            done = index.refresh(self.root, self.store, embedder=unused)
            self.assertEqual(done.embedded, 0)
            unused.assert_not_called()

    def test_existing_openai_cache_without_model_metadata_remains_compatible(self):
        self.use("openai")
        index.refresh(self.root, self.store, embedder=fake_embedder)
        with index.connect(self.root) as conn:
            conn.execute("DELETE FROM meta WHERE key='embedding_model'")
        self.assertTrue(index.status(self.root, self.store)["fresh"])
        unused = mock.Mock(side_effect=AssertionError("legacy vectors must be reused"))
        self.assertEqual(
            index.refresh(self.root, self.store, embedder=unused).embedded, 0
        )
        unused.assert_not_called()

    def test_changed_wording_embeds_only_its_new_haystack(self):
        index.refresh(self.root, self.store, embedder=fake_embedder)
        self.store.statements[0].record["text"] = "Ein neuer erfundener Wortlaut."
        embed = mock.Mock(side_effect=fake_embedder)
        done = index.refresh(self.root, self.store, embedder=embed)
        self.assertEqual(done.embedded, 1)
        self.assertEqual(
            embed.call_args.args[0],
            [index.haystack(self.store, self.store.statements[0])],
        )
        self.assertEqual(done.spend_usd, 0)

    def test_failed_batch_resumes_only_missing_vectors(self):
        calls = []

        def fail_second(texts):
            calls.append(texts)
            if len(calls) == 2:
                raise store.StoreError("invented interruption")
            return fake_embedder(texts)

        with (
            mock.patch.object(local, "MAX_BATCH", 2),
            self.assertRaisesRegex(store.StoreError, "interruption"),
        ):
            index.refresh(self.root, self.store, embedder=fail_second)
        self.assertEqual(
            index.status(self.root, self.store)["to_embed"],
            len(self.store.statements) - 2,
        )
        done = index.refresh(self.root, self.store, embedder=fake_embedder)
        self.assertEqual(done.embedded, len(self.store.statements) - 2)
        self.assertEqual(index.status(self.root, self.store)["to_embed"], 0)

    def test_semantic_and_hybrid_cli_use_local_provider_and_report_zero_spend(self):
        calls = []

        def embed(texts, *, query=False):
            calls.append((texts, query))
            return fake_embedder(texts)

        with (
            mock.patch.object(
                index, "api_key", side_effect=AssertionError("no remote key")
            ),
            mock.patch.object(local, "embed_local_texts", side_effect=embed),
        ):
            for mode in ["semantic", "hybrid"]:
                code, out, err = self.run_cli(
                    "ask",
                    "Sollwert",
                    "--also",
                    "required safety",
                    "--mode",
                    mode,
                    "--json",
                )
                self.assertEqual(code, 0, err)
                answer = json.loads(out)
                self.assertEqual(answer["index"]["model"], local.MODEL)
                self.assertEqual(answer["index"]["provider"], "ollama")
                self.assertEqual(answer["index"]["query_spend_usd"], 0)
                self.assertTrue(answer["roots"])
        self.assertEqual([q for _, q in calls], [False, True, True])
        self.assertEqual(calls[-1][0], ["Sollwert", "required safety"])

    def test_backend_failure_never_calls_openai_and_lexical_still_works(self):
        with (
            mock.patch.object(
                index,
                "openai_embedder",
                side_effect=AssertionError("no remote fallback"),
            ),
            mock.patch.object(
                local,
                "embed_local_texts",
                side_effect=store.StoreError("Ollama is unavailable"),
            ),
        ):
            code, _, err = self.run_cli("ask", "Sollwert", "--mode", "semantic")
            self.assertEqual(code, 1)
            self.assertIn("Ollama is unavailable", err)
            code, _, err = self.run_cli("ask", "Sollwert", "--mode", "lexical")
            self.assertEqual(code, 0, err)

    def test_off_profile_never_embeds_and_preserves_local_cached_vectors(self):
        index.refresh(self.root, self.store, embedder=fake_embedder)
        self.use("off")
        with (
            mock.patch.object(
                local, "embed_local_texts", side_effect=AssertionError("off")
            ),
            mock.patch.object(
                index, "openai_embedder", side_effect=AssertionError("off")
            ),
        ):
            code, _, err = self.run_cli("ask", "Sollwert", "--mode", "semantic")
            self.assertEqual(code, 1)
            self.assertIn('features.embeddings = "off"', err)
            code, _, err = self.run_cli("ask", "Sollwert", "--mode", "lexical")
            self.assertEqual(code, 0, err)
        self.use("ollama")
        self.assertEqual(
            index.refresh(self.root, self.store, embedder=fake_embedder).embedded, 0
        )

    def test_direct_search_refuses_a_different_models_index_before_a_query_call(self):
        self.use("openai")
        index.refresh(self.root, self.store, embedder=fake_embedder)
        self.use("ollama")
        with (
            mock.patch.object(
                local,
                "embed_local_texts",
                side_effect=AssertionError("no query before refresh"),
            ),
            self.assertRaisesRegex(store.StoreError, "index model differs"),
        ):
            index.search(
                self.root,
                self.store,
                ["invented"],
                "semantic",
                self.store.statements,
                3,
            )


if __name__ == "__main__":
    unittest.main()
