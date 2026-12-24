"""
Importer module - all submodules must be imported for decorators to register importers.
"""
# Import all importer classes to trigger @register_importer decorators
from app.importers.base import ValidationResult
from app.importers.zerodha_importer import ZerodhaImporter
from app.importers.contract_note_importer import ZerodhaContractNoteImporter
from app.importers.cas_importer import CASImporter
from app.importers.cdsl_importer import CDSLImporter
from app.importers.mfcentral_importer import MFCentralImporter
from app.importers.nps_csv_importer import NPSImporter
from app.importers.nps_pdf_importer import NPSPDFImporter
from app.importers.fd_advice_importer import HDFCFDImporter, ICICIFDImporter, SBIFDImporter
from app.importers.ppf_csv_importer import PPFCSVImporter
from app.importers.epf_pdf_importer import EPFPDFImporter
from app.importers.fidelity_lots_importer import FidelityOpenLotsImporter
from app.importers.fidelity_lots_importer import FidelityClosedLotsImporter
from app.importers.ibkr_csv_importer import IBKRTradesImporter
from app.importers.paasa_importer import PaasaOrderImporter, PaasaSnapshotImporter

__all__ = [
    "ZerodhaImporter",
    "ZerodhaContractNoteImporter",
    "CASImporter",
    "CDSLImporter",
    "NPSImporter",
    "NPSPDFImporter",
    "PPFCSVImporter",
    "EPFPDFImporter",
    "FidelityOpenLotsImporter",
    "FidelityClosedLotsImporter",
    "IBKRTradesImporter",
    "ValidationResult",
]
