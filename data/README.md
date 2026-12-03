# Demo data

Repositories we analyze are cloned into `data/repos/` (ignored by Git).

For metadata only (no file contents) we use a "blobless" clone, which is much smaller and faster:

    git clone --filter=blob:none --no-checkout https://github.com/django/django.git data/repos/django

Django is licensed under BSD-3-Clause.
