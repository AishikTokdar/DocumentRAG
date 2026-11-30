"""Small isolated parser. Only bounded text and page numbers leave this process."""
import ctypes
import json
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
            ("PerProcessUserTimeLimit", c_longlong), ("PerJobUserTimeLimit", c_longlong),
            ("LimitFlags", DWORD), ("MinimumWorkingSetSize", c_size_t),
            ("MaximumWorkingSetSize", c_size_t), ("ActiveProcessLimit", DWORD),
            ("Affinity", c_size_t), ("PriorityClass", DWORD), ("SchedulingClass", DWORD),
        ]

    class ExtendedLimits(Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimits), ("IoInfo", c_ulonglong * 6),
            ("ProcessMemoryLimit", c_size_t), ("JobMemoryLimit", c_size_t),
            ("PeakProcessMemoryUsed", c_size_t), ("PeakJobMemoryUsed", c_size_t),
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
    chars = 0
    for number, page in enumerate(reader.pages):
        contents = page.get_contents()
        if contents is not None and len(contents.get_data()) > 10_000_000:
            raise ValueError("PDF page exceeds the content processing limit")
        text = page.extract_text(extraction_mode="layout") or ""
        chars += len(text)
        if chars > max_chars:
            raise ValueError("PDF exceeds the extracted text limit")
        if text.strip():
            pages.append({"page": number, "text": text.strip()})
    if not pages:
        raise ValueError(
            "No selectable text was found. Use an OCR-processed PDF for scanned documents."
        )
    return {"pages": pages, "total_pages": total, "complete": len(pages) == total}

if __name__ == "__main__":
    try:
        memory = int(sys.argv[4]) * 1024 * 1024
        if sys.platform == "win32":
            limit_windows_worker_memory(memory)
        else:
            import resource

            resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
            resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
        result = extract(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
    except MemoryError:
        result = {"error": "PDF extraction exceeded the worker memory limit"}
    except Exception as exc:
        result = {"error": str(exc) if isinstance(exc, ValueError) else "PDF could not be parsed"}
    print(json.dumps(result, ensure_ascii=True))
