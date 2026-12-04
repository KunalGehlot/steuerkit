"""Taxfix harness: prepare a German tax return for the Taxfix iPhone app, and fill it in under guardrails.

documents + bank statements -> cited ledger (ingest) -> your review -> advice and an entry sheet ->
the guarded phone runner (harness.phone) types the reviewed values into Taxfix one checked step at a time.
Submitting, paying and identifiers stay with you.
"""

__version__ = "0.1.0"
