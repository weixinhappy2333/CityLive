import time
import uuid
import os
from app.config import settings
from app.logging import event
from app.queue import recover_published, publish_pending, consume_once
from app.cache_tasks import retry_cache_deletes


def main():
    consumer = 'worker-' + uuid.uuid4().hex[:10]
    event('worker_started', consumer=consumer, pid=os.getpid())
    while True:
        try:
            retry_cache_deletes()
        except Exception as exc:
            event('cache_delete_loop_error', error_type=type(exc).__name__)
        try:
            recover_published()
            publish_pending()
            consume_once(consumer=consumer)
        except Exception as exc:
            event('worker_loop_error', error_type=type(exc).__name__)
        time.sleep(settings().worker_poll_seconds)


if __name__ == '__main__':
    main()
