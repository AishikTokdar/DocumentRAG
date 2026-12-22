"""Small isolated parser. Only bounded text and page numbers leave this process."""

import ctypes
import json
import re
import sys
from ctypes import Structure, byref, c_longlong, c_size_t, c_ulonglong, sizeof
from ctypes.wintypes import BOOL, DWORD, HANDLE, LPCWSTR, LPVOID


def windows_memory_api():
    if sys.platform == "win32":
        return ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinError
    raise OSError("Windows Job Objects are available on Windows only")


def limit_windows_worker_memory(memory: int) -> None:
    """Apply the commit limit before the parser reads or decompresses a PDF."""

    class BasicLimits(Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", c_longlong),
            ("PerJobUserTimeLimit", c_longlong),
            ("LimitFlags", DWORD),
            ("MinimumWorkingSetSize", c_size_t),
            ("MaximumWorkingSetSize", c_size_t),
            ("ActiveProcessLimit", DWORD),
            ("Affinity", c_size_t),
            ("PriorityClass", DWORD),
            ("SchedulingClass", DWORD),
        ]

    class ExtendedLimits(Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits),
            ("IoInfo", c_ulonglong * 6),
            ("ProcessMemoryLimit", c_size_t),
            ("JobMemoryLimit", c_size_t),
            ("PeakProcessMemoryUsed", c_size_t),
            ("PeakJobMemoryUsed", c_size_t),
        ]

    kernel, windows_error = windows_memory_api()
    kernel.CreateJobObjectW.argtypes = (LPVOID, LPCWSTR)
    kernel.CreateJobObjectW.restype = HANDLE
    kernel.SetInformationJobObject.argtypes = (HANDLE, DWORD, LPVOID, DWORD)
    kernel.SetInformationJobObject.restype = BOOL
    kernel.GetCurrentProcess.argtypes = ()
    kernel.GetCurrentProcess.restype = HANDLE
    kernel.AssignProcessToJobObject.argtypes = (HANDLE, HANDLE)
    kernel.AssignProcessToJobObject.restype = BOOL
    kernel.CloseHandle.argtypes = (HANDLE,)
    kernel.CloseHandle.restype = BOOL

    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise windows_error()
    try:
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        limits.ProcessMemoryLimit = memory
        if not kernel.SetInformationJobObject(job, 9, byref(limits), sizeof(limits)):
            raise windows_error()  # 9 is JobObjectExtendedLimitInformation.
        if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
            raise windows_error()
    finally:
        kernel.CloseHandle(job)


def extract(path: str, max_pages: int, max_chars: int) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(path)
    total = len(reader.pages)
    if total > max_pages:
        raise ValueError("PDF exceeds the page limit")
    pages = []
    layout_pages = []
    chars = 0
    for number, page in enumerate(reader.pages):
        contents = page.get_contents()
        stream = contents.get_data() if contents is not None else b""
        if len(stream) > 10_000_000:
            raise ValueError("PDF page exceeds the content processing limit")
        text = page.extract_text(extraction_mode="layout") or ""
        chars += len(text)
        if chars > max_chars:
            raise ValueError("PDF exceeds the extracted text limit")
        # PDF operators Do and BI draw external objects and inline images.
        if text.strip() and (
            re.search(rb"\b(?:Do|BI)\b", stream)
            or sum(bool(re.search(r"\S {3,}\S", line)) for line in text.splitlines()) >= 2
            or sum(1 for _ in re.finditer(rb"\b(?:re|l)\b", stream)) >= 4
        ):
            layout_pages.append(number)
        if text.strip():
            pages.append({"page": number, "text": text.strip()})
    return {
        "pages": pages,
        "total_pages": total,
        "complete": len(pages) == total,
        "layout_pages": layout_pages,
    }


def recognize(path: str, targets: str, max_pages: int, max_chars: int) -> dict:
    from liteparse import LiteParse, models

    if not any(
        m.name == "ocria-nano" and m.complete and (m.version or "").startswith("1.5.")
        for m in models.list()
    ):
        raise ValueError("OCRia Nano 1.5 is not installed on this server")
    parser = LiteParse(
        ocr_backend="ocria-nano",
        ocr_enabled=True,
        target_pages=targets,
        output_format="markdown",
        extract_links=False,
        keep_headers_footers=True,
        max_pages=max_pages,
        num_workers=1,
        quiet=True,
        ocr_failure_fatal=True,
    )
    requested = {int(n) for n in targets.split(",")}
    pages = []
    line_budget = max_chars
    for page in parser.parse(path).pages:
        text = re.sub(r"(?m)^(?:!\[\]\(img_p\d+_\d+\.png\)|---)[ \t]*$", "", page.markdown).strip()
        text = text or page.text.strip()
        if page.page_num not in requested or not text:
            continue
        requested.remove(page.page_num)
        max_chars -= len(text)
        if max_chars < 0:
            return {"text_limit_exceeded": True}
        lines = [
            item.text.strip()
            for item in page.text_items
            if item.confidence is not None and item.text.strip()
        ]
        line_budget -= sum(map(len, lines))
        if line_budget < 0:
            return {"text_limit_exceeded": True}
        pages.append({"page": page.page_num - 1, "text": text, "ocr_lines": lines})
    return {"pages": pages}


if __name__ == "__main__":
    try:
        memory = int(sys.argv[4]) * 1024 * 1024
        if sys.platform == "win32":
            limit_windows_worker_memory(memory)
        else:
            import resource

            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            seconds = int(sys.argv[5])
            resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
        if len(sys.argv) > 6:
            result = recognize(sys.argv[1], sys.argv[6], int(sys.argv[2]), int(sys.argv[3]))
        else:
            result = extract(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    except MemoryError:
        result = {"error": "PDF extraction exceeded the worker memory limit"}
    except Exception as exc:
        result = {"error": str(exc) if isinstance(exc, ValueError) else "PDF could not be parsed"}
    print(json.dumps(result, ensure_ascii=True))
