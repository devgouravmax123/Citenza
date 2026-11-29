"""Run structured extraction in a bounded subprocess without service credentials."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from time import monotonic

from app.core.document_formats import FORMATS, OFFICE
from app.ingestion.structured_document import DocumentReadError
from app.schemas.document import ChunkRecord

_PROCESS_LIMIT = 95
_OUTPUT_LIMIT = 12_000_000


def _stop(child):
    if os.name == 'nt':
        child.kill()
    else:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def extract_chunks(path, document_id, kind):
    keys = {'PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL', 'TESSDATA_PREFIX', 'TESSERACT_EXECUTABLE'}
    env = {key: value for key, value in os.environ.items() if key.upper() in keys}
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[2])
    env.update(APP_ENV='worker', PYTHON_DOTENV_DISABLED='1', OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    env['PYTHONUTF8'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    with subprocess.Popen([sys.executable, '-m', __name__, str(path), document_id, kind],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                          start_new_session=os.name != 'nt') as child, ThreadPoolExecutor(max_workers=1) as reader:
        deadline = monotonic() + _PROCESS_LIMIT
        try:
            result = reader.submit(child.stdout.read, _OUTPUT_LIMIT + 1).result(timeout=_PROCESS_LIMIT)
            if len(result) > _OUTPUT_LIMIT:
                _stop(child)
                raise DocumentReadError('Structured extraction exceeded its output limit.')
            child.wait(timeout=max(0, deadline - monotonic()))
        except (TimeoutError, subprocess.TimeoutExpired) as exc:
            _stop(child)
            raise DocumentReadError('Structured extraction timed out.') from exc
    if child.returncode:
        raise DocumentReadError('Structured extraction could not finish within its resource budget.')
    try:
        payload = json.loads(result)
        if 'error' in payload:
            raise DocumentReadError(payload['error'])
        return [ChunkRecord.model_validate(chunk) for chunk in payload['chunks']]
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise DocumentReadError('Structured extraction returned an invalid result.') from exc


def parse_document(path, kind):
    if kind not in FORMATS:
        raise DocumentReadError('Unsupported document format.')
    if kind == 'pdf':
        from app.ingestion.structured_pdf import read_pdf
        from shutil import which

        return read_pdf(path, ocr_executable=os.environ.get('TESSERACT_EXECUTABLE') or which('tesseract'))
    from app.ingestion.structured_formats import read_office, read_plain

    return read_office(path, kind) if kind in OFFICE else read_plain(path, kind)


def main():
    path, document_id, kind = sys.argv[1:]
    if sys.platform == 'linux':
        import resource

        cap = 512 * 1024**2
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    try:
        if sys.platform == 'linux':
            from app.ingestion.parser_isolation import isolate_parser

            isolate_parser(Path(path))
        with redirect_stdout(sys.stderr):
            document = parse_document(Path(path), kind)
        chunks = document.chunks(document_id)
        if not chunks:
            raise DocumentReadError('The document contains no readable evidence.')
        encoded = json.dumps({'chunks': [chunk.model_dump(mode='json') for chunk in chunks]},
                             ensure_ascii=False).encode('utf-8')
        if len(encoded) > _OUTPUT_LIMIT:
            raise DocumentReadError('Structured evidence exceeds its publication limit.')
        sys.stdout.buffer.write(encoded)
    except DocumentReadError as exc:
        print(json.dumps({'error': str(exc)}))
    except MemoryError:
        print(json.dumps({'error': 'Structured extraction exceeded its memory budget.'}))
    except Exception:
        print(json.dumps({'error': 'The source file is malformed or its structure is unsupported.'}))


if __name__ == '__main__':
    main()
