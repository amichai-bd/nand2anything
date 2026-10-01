"""Lazy dashboard adapter; importing or browsing never starts a supervisor."""
from pathlib import Path
import sys


def client(root):
    source = str(Path(__file__).resolve().parents[2])
    if source not in sys.path:
        sys.path.insert(0, source)
    from tools.build.campaign_client import CampaignClient
    return CampaignClient(Path(root))


def clean_output(text):
    """Display tool text literally, not terminal escapes or Rich markup."""
    import re
    text = re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)', '', text)
    text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', text)
    return ''.join(c for c in text if c in '\n\t' or ord(c) >= 32 and not 127 <= ord(c) <= 159)
