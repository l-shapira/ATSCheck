"""Merged public skill taxonomy (O*NET, ESCO, Stack Exchange, NICE, BLS OOH, CareerOneStop) used for ATS-style
concept matching. Build it with `python -m ats_checker taxonomy build`; everything degrades to the hand-written
ontology when taxonomy.sqlite is absent."""
from .match import available, concepts_in, satisfies, lookup, label_of, ancestors, is_hot, use_db  # noqa: F401
