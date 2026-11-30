import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_db.name}"
os.environ.pop("SPR_BASE_URL", None)
os.environ.setdefault("TERMINOLOGY_DEMO_CONTROLS", "1")  # fault controls, synthetic environment only
os.environ["RECONCILE_LOOP"] = "0"  # tests trigger reassessment explicitly

import httpx  # noqa: E402
import pytest  # noqa: E402

from terminology import client as term_client  # noqa: E402


def failing_client(exc: type = httpx.ConnectError) -> httpx.Client:
    """A terminology client whose every call fails at the transport, as when the service is stopped."""
    def handler(request):
        raise exc("simulated", request=request)
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://terminology")


@pytest.fixture()
def term_live():
    """Remote terminology client talking to the terminology app in-process, faults reset afterwards."""
    from fastapi.testclient import TestClient
    from terminology import main as tm
    with TestClient(tm.app) as c:
        tm.FAULTS.clear()
        term_client.set_client(c)
        yield c
        tm.FAULTS.clear()
        tm.E.reload("2026.1")
        term_client.set_client(None)
        term_client.reset_policy()
