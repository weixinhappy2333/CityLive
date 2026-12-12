import contextvars
import json
import logging
import sys
from pathlib import Path
from datetime import datetime, timezone

request_id = contextvars.ContextVar('request_id', default='background')
logger = logging.getLogger('citylive')
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler(sys.stdout))
    Path('runtime').mkdir(exist_ok=True)
    logger.addHandler(logging.FileHandler('runtime/events.jsonl', encoding='utf-8'))


def event(name, **fields):
    # Only explicitly chosen fields enter logs. No bodies, authorization or passwords.
    logger.info(json.dumps({'time': datetime.now(timezone.utc).isoformat(), 'event': name,
                            'request_id': request_id.get(), **fields}, ensure_ascii=False, default=str))
