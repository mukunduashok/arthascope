"""The child process that reads untrusted PDFs (see worker.py). Nothing else lives here: the child imports
this package, so it must not pull in the database or the parsers."""
