"""A made-up pre-filled file in the shape the tax department's utility downloads."""
import copy
import json

PAN = "ABCPE1234F"
EMPLOYER_TAN, BANK_TAN, FUND_TAN = "BLRA00000Z", "MUMB00000C", "PNED00000D"


def _party(tan, name):
    return {"tan": tan, "employerOrDeductorOrCollecterName": name}


DOCUMENT = {
    "personalInfo": {
        "pan": PAN, "dob": "1985-04-12", "aadhaarCardNo": "AbCdEfG1hIj2kLm3", "fatherName": "TEST FATHER",
        "assesseeName": {"firstName": "TEST", "middleName": None, "surNameOrOrgName": "TAXPAYER"},
        "assesseeVerName": "TEST TAXPAYER", "assesseVerPan": PAN, "capacity": "S", "status": "I",
        "address": {"residenceNo": "1 Test House", "residenceName": "Test Building", "roadOrStreet": "Test Road",
                    "localityOrArea": "Indiranagar", "cityOrTownOrDistrict": "Bengaluru", "stateCode": "15",
                    "pinCode": 560038, "countryCode": "91", "mobileNo": 9876543210, "emailAddress": "taxpayer@example.com"},
        "filingStatus": {"residentialStatus": "RES"},
        "orgFirmInfo": {"DateOFFormOrIncorp": "1985-04-12"},
    },
    "form26as": {
        "taxPayments": {"taxPayment": [
            {"bsrCode": "0510308", "dateDep": "2026-06-20", "srlNoOfChaln": 1234, "amt": 26000}]},
        "tdsOnOthThanSals": {"tdSonOthThanSal": [
            {"TDSCreditName": "S", "sectionCode": "94A", "grossAmount": 60000, "headOfIncome": "OS",
             "taxDeductCreditDtls": {"taxDeductedOwnHands": 6000, "taxClaimedOwnHands": 6000},
             "employerOrDeductorOrCollectDetl": _party(BANK_TAN, "TEST BANK LIMITED")},
            {"TDSCreditName": "S", "sectionCode": "2AA", "grossAmount": 20000, "headOfIncome": "OS",
             "taxDeductCreditDtls": {"taxDeductedOwnHands": 2000, "taxClaimedOwnHands": 2000},
             "employerOrDeductorOrCollectDetl": _party(FUND_TAN, "TEST PROVIDENT FUND")}]},
        "tdsOnSalaries": {"tdsOnSalary": [
            {"totalTDSSal": 400000, "incChrgSal": 2425000,
             "employerOrDeductorOrCollectDetl": _party(EMPLOYER_TAN, "ACME TECHNOLOGIES PRIVATE LIMITED")}]},
        "incomeDeductionsOthersInc": [
            {"othSrcNatureDesc": "DIV", "othSrcOthAmount": 9000}, {"othSrcNatureDesc": "SAV", "othSrcOthAmount": 15000},
            {"othSrcNatureDesc": "IFD", "othSrcOthAmount": 60000}],
        "intrstFrmTermDeposit": 60000,
    },
    "insights": {"UsrDeductUndChapVIAType": {"Section80TTB": 50000}},
    "form24q": {
        "salaries": {"salary": [{
            "nameOfEmployer": "ACME TECHNOLOGIES PRIVATE LIMITED", "tanOfEmployer": EMPLOYER_TAN,
            "addressDetail": {"addDetail": "5 Example Park", "cityOrTownOrDistrict": "Bengaluru", "stateCode": "15",
                              "pinCode": "560001"},
            "salarys": {"salary": 2000000, "valueOfPerquisites": 480000, "profitsinLieuOfSalary": 20000}}]},
        "incomeDeductions": {"professionalTaxUs16Iii": 2500},
        "usrDeductUndChapVIAType": {"section80C": 150000, "section80CCDEmployer": 100000, "section80TTA": 10000,
                                    "section80E": 0},
    },
    "scheduleCFL": {"CarryFwdLossDetail": [
        {"AssessmentYear": "2023-24", "DateOfFiling": "2023-06-26", "StcgLossCF": 300000, "LtcgLossCF": 100000,
         "HpLossCF": 0, "OthSrcLossRaceHorseCF": 0}]},
    "bankAccountDtls": [{"addtnlBankDetails": [
        {"bankName": "TEST BANK", "bankAccountNo": "00123456789", "ifsccode": "TEST0000001", "AccountType": "SB",
         "useForRefund": "true"}]}],
    "filingStatus": {"returnFileSec": 11, "receiptNo": None, "origRetFiledDate": None, "SeventhProvisio139": "N"},
    "incDeductionsOthIncCPC": [{"itrAy": "2026", "othSrcNatureDesc": "TAX", "othSrcOthAmount": 0}],
    "ais": None,
}


def prefill(**changes) -> dict:
    return {**copy.deepcopy(DOCUMENT), **changes}


def upload(client, return_id: int, document: dict | None = None):
    raw = json.dumps(prefill() if document is None else document).encode()
    return client.post(f"/itr/returns/{return_id}/prefill", files={"file": ("prefill.json", raw, "application/json")})
