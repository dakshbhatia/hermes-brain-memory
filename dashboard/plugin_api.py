"""Hermes mounts this router behind its authenticated, profile-scoped dashboard."""
import hashlib
import importlib.util
from pathlib import Path
import sys

from fastapi import APIRouter
from fastapi.responses import JSONResponse

root = Path(__file__).resolve().parents[1]
# Hermes loads dashboard routes by filename, outside the memory provider's package.
name = "brain_hermes_setup_" + hashlib.sha256(str(root).encode()).hexdigest()[:16]
spec = importlib.util.spec_from_file_location(name, root / "native_setup.py", submodule_search_locations=[str(root)])
native = importlib.util.module_from_spec(spec)
sys.modules[name] = native
spec.loader.exec_module(native)
router = APIRouter()


@router.post("/setup")
def setup(retry: bool = False):
    try:
        return native.setup(poll=True, retry=retry)
    except (ValueError, native.brain.BrainError, OSError, native.http.client.HTTPException):
        # Preserve the local link when an issuer is temporarily unreachable.
        try:
            outcome = native.setup()
        except (ValueError, native.brain.BrainError, OSError):
            return {"status": "unavailable"}
        return {**outcome, "warning": "Could not finish setup. Check this profile and its Brain issuer."}

@router.post("/launch")
def launch():
    # The stock dashboard authenticates every /api/plugins/ request before this route.
    try:
        outcome = native.setup(launch=True)
    except (ValueError, OSError, native.brain.BrainError):
        outcome = {"status": "unavailable"}
    return JSONResponse(outcome, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


# Hermes mounts enabled dashboard routers at server startup, before normal browser traffic.
native.start()
