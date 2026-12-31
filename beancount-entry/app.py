import io
import itertools
import logging
import mimetypes
import os
import re
import subprocess
import threading
from collections import Counter, defaultdict
from pathlib import Path

from beancount import loader
from beancount.core import data
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ValidationError

REPO_DIR = Path(os.environ.get("BEAN_REPO_DIR", "/path/to/your/beancount-repo")).resolve()
LEDGER_PATH = Path(os.environ.get("BEAN_LEDGER_PATH", str(REPO_DIR / "main.beancount"))).resolve()
TARGET_FILE = Path(os.environ.get("BEAN_TARGET_FILE", str(REPO_DIR / "web-entries.beancount"))).resolve()
RECEIPTS_DIR = REPO_DIR / "receipts"
DEFAULT_CURRENCY = os.environ.get("BEAN_DEFAULT_CURRENCY", "USD")

app = FastAPI(title="Beancount Mobile Entry")
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))

RECEIPT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
MAX_RECEIPT_BYTES = 20 * 1024**2
# Limit area rather than width/height, so long narrow receipts stay readable.
MAX_RECEIPT_PIXELS = 4_000_000
RECEIPT_JPEG_QUALITY = 75

_CACHE: dict = {"mtime": None, "index": None}
_WRITE_LOCK = threading.Lock()
logger = logging.getLogger("uvicorn.error")


class TransactionIn(BaseModel):
    date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    payee: str = Field(default="", max_length=200)
    narration: str = Field(default="", max_length=300)
    amount: float = Field(..., gt=0)
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=1, max_length=20)
    from_account: str = Field(..., min_length=3)
    to_account: str = Field(..., min_length=3)


def build_index() -> dict:
    entries, _, _ = loader.load_file(str(LEDGER_PATH))

    open_accounts = set()
    closed_accounts = set()
    account_freq = Counter()
    account_currencies = defaultdict(Counter)
    payee_freq = Counter()
    payee_expenses = defaultdict(Counter)
    payee_sources = defaultdict(Counter)
    payee_last_narration = {}

    for entry in entries:
        if isinstance(entry, data.Open):
            open_accounts.add(entry.account)
            if entry.currencies:
                for curr in entry.currencies:
                    account_currencies[entry.account][curr] += 1
        elif isinstance(entry, data.Close):
            closed_accounts.add(entry.account)
        elif isinstance(entry, data.Transaction):
            if entry.payee:
                payee_freq[entry.payee] += 1
                if entry.narration:
                    payee_last_narration[entry.payee] = entry.narration

            for posting in entry.postings:
                acct = posting.account
                account_freq[acct] += 1
                if posting.units:
                    account_currencies[acct][posting.units.currency] += 1
                    if entry.payee:
                        if posting.units.number > 0:
                            payee_expenses[entry.payee][acct] += 1
                        elif posting.units.number < 0:
                            payee_sources[entry.payee][acct] += 1

    active_accounts = sorted(
        open_accounts - closed_accounts,
        key=lambda a: (-account_freq[a], a),
    )

    account_meta = {}
    for acct in active_accounts:
        curr_top = account_currencies[acct].most_common(1)
        account_meta[acct] = {
            "count": account_freq[acct],
            "currency": curr_top[0][0] if curr_top else DEFAULT_CURRENCY,
        }

    payees = []
    for payee, count in payee_freq.most_common():
        top_exp = payee_expenses[payee].most_common(1)
        top_src = payee_sources[payee].most_common(1)
        payees.append({
            "payee": payee,
            "count": count,
            "top_expense": top_exp[0][0] if top_exp else "",
            "top_source": top_src[0][0] if top_src else "",
            "last_narration": payee_last_narration.get(payee, ""),
        })

    return {
        "accounts": active_accounts,
        "account_meta": account_meta,
        "payees": payees,
        "default_currency": DEFAULT_CURRENCY,
    }


def get_index(force: bool = False) -> dict:
    try:
        mtime = LEDGER_PATH.stat().st_mtime
    except OSError:
        mtime = None

    if force or _CACHE["index"] is None or _CACHE["mtime"] != mtime:
        _CACHE["index"] = build_index()
        _CACHE["mtime"] = mtime
    return _CACHE["index"]


def escape_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def format_beancount_tx(tx: TransactionIn, receipt: str | None = None) -> str:
    payee_part = f'"{escape_str(tx.payee.strip())}" ' if tx.payee.strip() else ""
    narration_part = f'"{escape_str(tx.narration.strip())}"' if tx.narration.strip() else '""'
    # Fava links metadata keys starting with "document" to the file.
    receipt_part = f'  document: "{escape_str(receipt)}"\n' if receipt else ""
    amt = f"{tx.amount:.2f}"
    return (
        f'\n{tx.date} * {payee_part}{narration_part}\n'
        f"{receipt_part}"
        f"  {tx.to_account}  {amt} {tx.currency}\n"
        f"  {tx.from_account}\n"
    )


def run_git(args: list[str]) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(REPO_DIR),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"git {' '.join(args)} failed")
    return proc.stdout.strip()


def pull_ledger() -> None:
    """Pull the latest ledger, dropping the cached index if anything changed. Hold _WRITE_LOCK."""
    before = run_git(["rev-parse", "HEAD"])
    run_git(["pull", "--rebase", "--autostash"])
    if run_git(["rev-parse", "HEAD"]) != before:
        _CACHE["index"] = None


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.get("/api/index")
def api_index(refresh: bool = False):
    with _WRITE_LOCK:
        try:
            pull_ledger()
        except Exception as exc:
            if refresh:
                raise HTTPException(status_code=500, detail=f"Git pull failed: {exc}")
            # Still show the page, using the local copy of the ledger.
            logger.warning("Git pull failed, using local ledger: %s", exc)
        try:
            return get_index(force=refresh)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to load ledger: {exc}")


def receipt_extension(receipt: UploadFile) -> str:
    ext = Path(receipt.filename or "").suffix.lower()
    if not ext:  # Some phone cameras supply a name without an extension.
        ext = mimetypes.guess_extension(receipt.content_type or "") or ""
    if ext not in RECEIPT_EXTENSIONS:
        allowed = ", ".join(sorted(RECEIPT_EXTENSIONS))
        raise HTTPException(status_code=400, detail=f"Unsupported receipt type. Allowed: {allowed}")
    if receipt.size is None or receipt.size > MAX_RECEIPT_BYTES:
        raise HTTPException(status_code=413, detail=f"Receipt must be under {MAX_RECEIPT_BYTES // 1024**2} MB.")
    if receipt.size == 0:
        raise HTTPException(status_code=400, detail="Receipt file is empty.")
    return ext


def compress_receipt(original: bytes, ext: str) -> tuple[bytes, str]:
    """Shrink to a JPEG. Keeps the original if it can't be decoded (e.g. HEIC) or wouldn't get smaller."""
    try:
        with Image.open(io.BytesIO(original)) as img:
            scale = min(1, (MAX_RECEIPT_PIXELS / (img.width * img.height)) ** 0.5)
            size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
            icc_profile = img.info.get("icc_profile") if img.mode == "RGB" else None
            img.draft("RGB", size)  # Decodes large JPEGs at reduced size, saving memory.
            if img.has_transparency_data:
                rgba = img.convert("RGBA")
                rgb = Image.new("RGB", rgba.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = img.convert("RGB")
            rgb = rgb.resize(size, Image.Resampling.LANCZOS)
            # Apply the camera's rotation flag, since metadata (including location) isn't saved.
            rgb.getexif()[0x0112] = img.getexif().get(0x0112, 1)
            rgb = ImageOps.exif_transpose(rgb)
            out = io.BytesIO()
            rgb.save(out, "JPEG", quality=RECEIPT_JPEG_QUALITY, optimize=True, icc_profile=icc_profile)
    except Exception as exc:
        logger.warning("Storing receipt uncompressed: %s", exc)
        return original, ext
    compressed = out.getvalue()
    return (compressed, ".jpg") if len(compressed) < len(original) else (original, ext)


def slugify(value: str) -> str:
    value = re.sub(r"['\u2019]", "", value.lower())
    return re.sub(r"[\W_]+", "-", value)[:50].strip("-")


def create_receipt_file(tx: TransactionIn, ext: str) -> Path:
    """Reserve receipts/YYYY/YYYY-MM-DD-company[-N].ext without overwriting an existing file."""
    folder = RECEIPTS_DIR / tx.date[:4]
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{tx.date}-{slugify(tx.payee) or slugify(tx.narration) or 'receipt'}"
    for n in itertools.count(1):
        path = folder / (f"{stem}{ext}" if n == 1 else f"{stem}-{n}{ext}")
        try:
            path.touch(exist_ok=False)
            return path
        except FileExistsError:
            continue


@app.post("/api/transactions")
def create_transaction(tx: str = Form(...), receipt: UploadFile | None = File(default=None)):
    """Multipart form: `tx` is a JSON-encoded TransactionIn, `receipt` is an optional file."""
    try:
        parsed = TransactionIn.model_validate_json(tx)
    except ValidationError as exc:
        msgs = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
        raise HTTPException(status_code=422, detail=f"Invalid transaction: {msgs}")

    # Rollback resets the repo, so submissions must not overlap.
    with _WRITE_LOCK:
        return save_transaction(parsed, receipt)


def save_transaction(tx: TransactionIn, receipt: UploadFile | None) -> dict:
    if tx.from_account == tx.to_account:
        raise HTTPException(status_code=400, detail="From and To accounts must be different.")

    # Pull before checking accounts, so newly opened or renamed ones are recognized.
    try:
        pull_ledger()
        base_commit = run_git(["rev-parse", "HEAD"])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Git pull failed: {exc}")

    index = get_index()
    valid_set = set(index["accounts"])
    if tx.from_account not in valid_set or tx.to_account not in valid_set:
        raise HTTPException(status_code=400, detail="One or more accounts are not open in the ledger.")

    receipt_data, receipt_ext = b"", ""
    if receipt:
        receipt_ext = receipt_extension(receipt)
        receipt_data, receipt_ext = compress_receipt(receipt.file.read(), receipt_ext)

    TARGET_FILE.parent.mkdir(parents=True, exist_ok=True)
    previous_content = TARGET_FILE.read_text(encoding="utf-8") if TARGET_FILE.exists() else None
    receipt_path: Path | None = None

    def rollback() -> None:
        # Restore the files first, so they are clean even if git itself is what's failing.
        if previous_content is None:
            TARGET_FILE.unlink(missing_ok=True)
        else:
            TARGET_FILE.write_text(previous_content, encoding="utf-8")
        if receipt_path:
            receipt_path.unlink(missing_ok=True)
        # Unstage, and drop the local commit if only the push failed.
        run_git(["reset", "--quiet", base_commit])

    try:
        paths = [str(TARGET_FILE.relative_to(REPO_DIR))]
        receipt_rel = None
        if receipt:
            receipt_path = create_receipt_file(tx, receipt_ext)
            receipt_path.write_bytes(receipt_data)
            receipt_rel = receipt_path.relative_to(REPO_DIR).as_posix()
            paths.append(receipt_rel)

        with TARGET_FILE.open("a", encoding="utf-8") as f:
            f.write(format_beancount_tx(tx, receipt_rel))

        _, errors, _ = loader.load_file(str(LEDGER_PATH))
        if errors:
            msgs = "; ".join(e.message for e in errors[:3])
            raise HTTPException(status_code=400, detail=f"Beancount validation failed: {msgs}")

        label = tx.payee.strip() or tx.narration.strip() or tx.to_account
        commit_msg = f"tx: {tx.date} {label} ({tx.amount:.2f} {tx.currency})"

        # --force so an ignore rule for e.g. *.jpg can't block a receipt.
        run_git(["add", "--force", "--", *paths])
        run_git(["commit", "-m", commit_msg])
        run_git(["push"])
    except Exception as exc:
        try:
            rollback()
        except Exception as rollback_exc:
            raise HTTPException(status_code=500, detail=f"Save failed: {exc}; rollback also failed: {rollback_exc}")
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(status_code=500, detail=f"Save/push failed: {exc}")

    # The transaction is pushed by now, so an indexing problem must not trigger a rollback.
    try:
        updated = get_index(force=True)
    except Exception:
        updated = None
    return {"ok": True, "commit_message": commit_msg, "receipt": receipt_rel, "index": updated}
