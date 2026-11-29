"""The world import's modules (client/tools/verity_worldtool.py; docs/server/EOSERV_IMPORT.md, sections 4, 5 and 8.3).

eo           the original's numbers (EO_EncodeNumber, DecodeNumber)
pubs         the client pubs (EIF, ENF, ESF, ECF): read in any parts, written in the 0.0.28 client's parts
serverpubs   the server pubs (shops, skill masters, inns, drops, talk) as the original's loaders read them
eoserv_config  EOSERV's and etheos's INI files, read as EOSERV's Config::Read reads them
eoserv       the import of an EOSERV or etheos world
report       the report envelope, issue codes and exit codes (section 8.5, 8.6)

Standard library only: the tool ships in the tools package beside assets.py.
"""
