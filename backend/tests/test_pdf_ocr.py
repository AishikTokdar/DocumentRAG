import json
import os
import subprocess
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from langchain_core.documents import Document
from liteparse import models
from pypdf import PdfReader, PdfWriter

from app.agents.analyzer import AnalyzerAgent
from app.agents.optimizer import OptimizerAgent
from app.config import get_settings
from app.services.chunking import embedding_tokenizer, split_documents
from app.services.evidence import format_evidence
from app.services.hybrid_retrieval import HybridIndex
from app.services.llm_service import LLMService
from app.services.pdf_extraction import _merge_page, extract_pdf_bytes, prepare_space_ocr
from app.services.pdf_processor import PDFProcessor

MIXED = Path(__file__).parent / "fixtures" / "cedar-mixed.pdf"


def single_page(index):
    writer = PdfWriter()
    writer.add_page(PdfReader(MIXED).pages[index])
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class OCRTests(unittest.TestCase):
    @patch.dict(os.environ, {"SPACE_ID": "test/document"})
    @patch("app.services.pdf_extraction.subprocess.run")
    @patch("liteparse.models.list", return_value=[])
    def test_space_ocr_startup(self, installed, run):
        with patch.object(get_settings(), "pdf_ocr_enabled", False):
            prepare_space_ocr()
            installed.assert_not_called()
        with patch.object(get_settings(), "pdf_ocr_enabled", True):
            run.side_effect = subprocess.TimeoutExpired("pull", 180)
            with self.assertLogs("app.services.pdf_extraction", level="WARNING"):
                prepare_space_ocr()
            run.assert_called_once()
            self.assertIn("ocria-nano@1.5.2", run.call_args.args[0][-1])
            cached = Mock(version="1.5.2", complete=True)
            cached.name = "ocria-nano"
            installed.return_value = [cached]
            prepare_space_ocr()
            run.assert_called_once()

    def test_missing_layout_text_preserves_native_and_adds_image(self):
        result = _merge_page(
            {"text": "Deposit 15", "ocr_lines": ["Deposit 15", "Reference AX30"]},
            {"page": 0, "text": "Deposit 15\nBalance -240.50"},
        )
        self.assertEqual(result["text"], "Deposit 15\nBalance -240.50\n\nReference AX30")

    def test_long_table_repeats_headers_and_keeps_rows(self):
        header = "| Item | Amount |\n|---|---|"
        rows = [f"| Batch {i} | {100 + i} |" for i in range(30)]
        text = "## Inventory\n\n" + header + "\n" + "\n".join(rows) + "\n\nEnd of report."
        chunks = split_documents([Document(page_content=text)], chunk_size=48, overlap=4)
        tables = [c for c in chunks if c.metadata["block_type"] == "table"]
        self.assertGreater(len(tables), 1)
        recovered = []
        for chunk in tables:
            body = chunk.metadata["child_content"]
            self.assertTrue(body.startswith(header))
            self.assertEqual(chunk.metadata["section"], "## Inventory")
            self.assertLessEqual(
                len(embedding_tokenizer().encode(body, add_special_tokens=False)), 48
            )
            recovered.extend(body.splitlines()[2:])
        self.assertEqual(recovered, rows)
        self.assertIn("End of report.", chunks[-1].page_content)

    def test_native_only_skips_ocr(self):
        from app.services import pdf_extraction

        with patch.object(
            pdf_extraction, "_run_worker", wraps=pdf_extraction._run_worker
        ) as worker:
            result = extract_pdf_bytes(single_page(0))
        self.assertTrue(result["complete"])
        self.assertEqual(worker.call_count, 1)

    def test_disabled(self):
        with patch.object(get_settings(), "pdf_ocr_enabled", False):
            self.assertFalse(extract_pdf_bytes(MIXED.read_bytes())["complete"])
            with self.assertRaisesRegex(ValueError, "No readable text"):
                extract_pdf_bytes(single_page(1))

    def test_failed_ocr_preserves_native(self):
        native = {
            "layout_pages": [],
            "pages": [{"page": 0, "text": "Alice"}],
            "total_pages": 2,
            "complete": False,
        }
        with patch(
            "app.services.pdf_extraction._run_worker", side_effect=[native, ValueError("timeout")]
        ) as worker:
            result = extract_pdf_bytes(MIXED.read_bytes())
        self.assertFalse(result["complete"])
        self.assertEqual(result["pages"][0]["text"], "Alice")
        self.assertEqual(worker.call_args.args[-1], "2")


@unittest.skipUnless(
    any(
        m.name == "ocria-nano" and m.complete and (m.version or "").startswith("1.5.")
        for m in models.list()
    ),
    "Install OCRia Nano 1.5 to run real OCR",
)
class OCRIntegrationTests(unittest.TestCase):
    def test_image_and_table_on_selectable_page(self):
        path = MIXED.with_name("cedar-layout.pdf")
        native = PdfReader(path).pages[0].extract_text()
        self.assertIn("Alice", native)
        self.assertNotIn("crates", native)
        pdf = PDFProcessor().process_uploaded_file(path.read_bytes(), path.name)
        self.assertEqual(pdf.readable_pages, 1)
        self.assertTrue(pdf.complete)
        self.assertEqual(sum(c.page_content.count("275 crates") for c in pdf.chunks), 1)
        self.assertEqual(sum(c.page_content.count("region 0") for c in pdf.chunks), 1)
        store = Mock()
        store.similarity_search.return_value = []
        index = HybridIndex(pdf.chunks)
        for query, expected, label in [
            ("warehouse crates", "275 crates", "embedded image"),
            ("Paris reserved", "| Paris | 2700 | 145 |", "; table"),
            ("Alice", "Alice manages", "region 0"),
        ]:
            hits = index.search(store, query, 1)
            context = {}
            filtered = AnalyzerAgent().process(hits, context)
            _, docs = OptimizerAgent().process((query, filtered), context)
            evidence, citations = format_evidence(docs)
            messages = LLMService._messages("Use evidence", query, evidence)
            payload = json.loads(messages[-1].content)["untrusted_evidence"]
            self.assertIn(expected, payload)
            self.assertIn(label, payload)
            self.assertEqual("extracted by OCR" in payload, label == "embedded image")
            self.assertEqual(citations["E1"], "[cedar-layout.pdf - Page 1]")

    def test_scanned(self):
        scan = single_page(1)
        self.assertFalse(PdfReader(BytesIO(scan)).pages[0].extract_text().strip())
        result = extract_pdf_bytes(scan)
        self.assertTrue(result["complete"])
        self.assertTrue(result["pages"][0]["ocr"])
        self.assertIn("October", result["pages"][0]["text"])

    def test_combined_character_limit(self):
        with patch.object(get_settings(), "max_extracted_chars", 80):
            with self.assertRaisesRegex(ValueError, "extracted text limit"):
                extract_pdf_bytes(MIXED.read_bytes())

    def test_mixed_to_agent_prompt(self):
        pdf = PDFProcessor().process_uploaded_file(MIXED.read_bytes(), "cedar.pdf")
        self.assertTrue(pdf.complete)
        self.assertEqual(pdf.readable_pages, 2)
        self.assertEqual([c.metadata["ocr"] for c in pdf.chunks], [False, True])
        self.assertIn("Alice", pdf.chunks[0].page_content)
        query = "How many crates are in the warehouse?"
        store = Mock()
        store.similarity_search.return_value = []
        hits = HybridIndex(pdf.chunks).search(store, query, 2)
        context = {}
        filtered = AnalyzerAgent().process(hits, context)
        _, docs = OptimizerAgent().process((query, filtered), context)
        evidence, citations = format_evidence(docs)
        prompt = LLMService._messages("Answer from the PDF", query, evidence)
        payload = json.loads(prompt[-1].content)["untrusted_evidence"]
        self.assertIn("275 crates", payload)
        self.assertIn("page=2; extracted by OCR", payload)
        self.assertEqual(citations["E1"], "[cedar.pdf - Page 2]")
