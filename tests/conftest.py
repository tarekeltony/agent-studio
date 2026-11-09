"""Every test run uses a temporary data folder, whichever test file pytest collects first (09-Nov-2026).

test_studio sets STUDIO_DATA (a fresh temp folder), the fixture adapters and the test token. A test file that imports a
studio module before test_studio (test_artifact_diff did) froze config.DATA on the source folder's own data/ and wrote
test rows there. Importing test_studio here, before any test module, makes that impossible.
"""
import test_studio  # noqa: F401
from studio import config

assert "AgentStudio" not in str(config.DATA) and config.DATA.resolve() != (config.ROOT / "data").resolve(), \
    f"tests must run on a temp data folder, not {config.DATA}"
